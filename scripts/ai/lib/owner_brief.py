"""Read-only owner authorization brief aggregator.

Shared by `GET /api/pm/owner-brief` and the `aq-owner-brief` CLI fallback.
Pure stdlib, strictly read-only (never mutates caches, SQLite, or JSON files),
and bounded to run well under 500ms.
"""
from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_MAX_ARTIFACT_BYTES = 1_048_576
_MAX_ROUND_FILES = 256
_SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
_CLOSED_BEADS_STATUSES = frozenset({"closed", "done", "shipped", "activated"})


def resolve_repo_root(repo_root: Path | str | None = None) -> Path:
    """Resolve repository root deterministically without spawning subprocesses."""
    if repo_root is not None:
        return Path(repo_root).resolve()
    env_root = os.environ.get("REPO_ROOT", "").strip()
    if env_root:
        p = Path(env_root)
        if p.is_dir():
            return p.resolve()
    prsi = os.environ.get("PRSI_POLICY_FILE", "").strip()
    if prsi:
        p = Path(prsi).resolve().parents[1]
        if p.is_dir():
            return p
    code_root = Path(__file__).resolve().parents[3]
    if (code_root / ".agents" / "plans").is_dir():
        return code_root
    # Packaged under /nix/store: check CWD ancestors, then default checkout path.
    cwd = Path.cwd().resolve()
    for candidate in (cwd, *cwd.parents):
        if (candidate / ".agents" / "plans").is_dir():
            return candidate
    default_repo = Path.home() / "Documents" / "NixOS-Dev-Quick-Deploy"
    if (default_repo / ".agents" / "plans").is_dir():
        return default_repo
    return code_root


def _read_json_bounded(path: Path) -> Any:
    try:
        if path.stat().st_size > _MAX_ARTIFACT_BYTES:
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None


def _collect_shipped_from_projected(
    projected_progress: dict[str, Any],
) -> tuple[list[dict[str, Any]], int, int]:
    plans = projected_progress.get("plans")
    if not isinstance(plans, list):
        return [], 0, 0

    grouped: list[dict[str, Any]] = []
    total_shipped = 0
    for plan in plans:
        if not isinstance(plan, dict):
            continue
        plan_id = str(plan.get("id") or "").strip()
        if not plan_id:
            continue
        plan_title = str(plan.get("title") or plan_id).strip()
        raw_items = plan.get("items")
        items: list[Any] = raw_items if isinstance(raw_items, list) else []
        shipped_items = [
            it
            for it in items
            if isinstance(it, dict)
            and str(it.get("status") or "").strip().upper() == "SHIPPED"
            and str(it.get("acceptance_assurance") or "").strip().upper() != "OWNER_VERIFIED"
        ]
        if not shipped_items:
            continue
        sample_titles = [
            str(it.get("name") or it.get("title") or it.get("id") or "").strip()
            for it in shipped_items[:5]
        ]
        sample_ids = [str(it.get("id") or "").strip() for it in shipped_items[:5] if it.get("id")]
        first_id = sample_ids[0] if sample_ids else "<item_id>"
        count = len(shipped_items)
        total_shipped += count
        grouped.append(
            {
                "plan_id": plan_id,
                "plan_title": plan_title,
                "count": count,
                "sample_titles": [t for t in sample_titles if t],
                "sample_item_ids": sample_ids,
                "ui_url": "/assets/aqos-progress-tracker.html",
                "cli_hint": (
                    f"aq-owner-sign sign .agents/plans/{plan_id}/tracker.json && "
                    f"aq-dev-tracker accept {plan_id} {first_id} --by hyperd --sig-file <sig>"
                ),
            }
        )

    grouped.sort(key=lambda row: (-row["count"], row["plan_id"]))
    return grouped, total_shipped, len(plans)


def _collect_shipped_from_trackers(repo_root: Path) -> tuple[list[dict[str, Any]], int, int]:
    plans_dir = repo_root / ".agents" / "plans"
    if not plans_dir.is_dir():
        return [], 0, 0

    tracker_files = sorted(plans_dir.glob("*/tracker.json"))
    grouped: list[dict[str, Any]] = []
    total_shipped = 0
    active_plans = 0

    for tracker_path in tracker_files:
        payload = _read_json_bounded(tracker_path)
        if not isinstance(payload, dict):
            continue
        active_plans += 1
        plan_id = str(payload.get("plan_id") or tracker_path.parent.name).strip()
        plan_title = str(payload.get("title") or plan_id).strip()
        raw_items = payload.get("items")
        items: list[Any] = raw_items if isinstance(raw_items, list) else []

        shipped_items: list[dict[str, Any]] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            status_val = str(it.get("status") or "").strip().upper()
            raw_acc = it.get("acceptance")
            acc = raw_acc if isinstance(raw_acc, dict) else {}
            acc_status = str(acc.get("status") or "").strip().lower()
            has_sig = isinstance(acc.get("signature"), dict) and bool(acc.get("signature"))
            has_approval_ref = isinstance(acc.get("approval_ref"), dict) and bool(acc.get("approval_ref"))
            owner_verified = has_sig or has_approval_ref
            if (status_val == "SHIPPED" or acc_status == "accepted") and not owner_verified:
                shipped_items.append(it)

        if not shipped_items:
            continue

        sample_titles = [
            str(it.get("name") or it.get("title") or it.get("id") or "").strip()
            for it in shipped_items[:5]
        ]
        sample_ids = [str(it.get("id") or "").strip() for it in shipped_items[:5] if it.get("id")]
        first_id = sample_ids[0] if sample_ids else "<item_id>"
        count = len(shipped_items)
        total_shipped += count
        grouped.append(
            {
                "plan_id": plan_id,
                "plan_title": plan_title,
                "count": count,
                "sample_titles": [t for t in sample_titles if t],
                "sample_item_ids": sample_ids,
                "ui_url": "/assets/aqos-progress-tracker.html",
                "cli_hint": (
                    f"aq-owner-sign sign .agents/plans/{plan_id}/tracker.json && "
                    f"aq-dev-tracker accept {plan_id} {first_id} --by hyperd --sig-file <sig>"
                ),
            }
        )

    grouped.sort(key=lambda row: (-row["count"], row["plan_id"]))
    return grouped, total_shipped, active_plans


def _collect_pending_alerts(repo_root: Path) -> list[dict[str, Any]]:
    env_dir = os.environ.get("ATTENTION_QUEUE_DIR", "").strip()
    queue_file = (
        Path(env_dir) / "ATTENTION.json"
        if env_dir
        else repo_root / ".agents" / "attention" / "ATTENTION.json"
    )
    if not queue_file.is_file():
        return []
    payload = _read_json_bounded(queue_file)
    if not isinstance(payload, dict):
        return []
    raw_alerts = payload.get("alerts")
    if not isinstance(raw_alerts, list):
        return []

    pending: list[dict[str, Any]] = []
    for alert in raw_alerts:
        if not isinstance(alert, dict):
            continue
        if str(alert.get("status") or "").strip().lower() != "pending":
            continue
        aid = str(alert.get("id") or "").strip()
        sev = str(alert.get("severity") or "medium").strip().lower()
        pending.append(
            {
                "id": aid,
                "severity": sev,
                "source": str(alert.get("source") or "").strip(),
                "title": str(alert.get("title") or "").strip(),
                "autonomy_boundary": str(alert.get("autonomy_boundary") or "").strip(),
                "created_at": str(alert.get("created_at") or "").strip(),
                "recommended_action": f"aq-review {aid} && aq-approve {aid}" if aid else "aq-alerts",
            }
        )

    pending.sort(key=lambda a: (_SEVERITY_ORDER.get(a["severity"], 99), a["created_at"]))
    return pending


def _collect_legacy_rounds(repo_root: Path) -> list[dict[str, Any]]:
    plans_dir = repo_root / ".agents" / "plans"
    if not plans_dir.is_dir():
        return []

    round_files = list(plans_dir.glob("*/round.json"))
    try:
        round_files.sort(key=lambda p: p.stat().st_mtime_ns, reverse=True)
    except OSError:
        round_files.sort()

    legacy: list[dict[str, Any]] = []
    for path in round_files[:_MAX_ROUND_FILES]:
        payload = _read_json_bounded(path)
        if not isinstance(payload, dict):
            continue
        state = str(payload.get("state") or "UNKNOWN").strip().upper()
        schema_ver = str(payload.get("schema_version") or "1.0").strip()
        if state == "CLOSED" or schema_ver.startswith("2."):
            continue
        round_id = path.parent.name
        legacy.append(
            {
                "round_id": round_id,
                "state": state,
                "schema_version": schema_ver,
                "recommended_action": (
                    f"Review .agents/plans/{round_id}/round.json and close or migrate to schema 2.0"
                ),
            }
        )
    return legacy


def _count_open_beads_tasks(repo_root: Path) -> int:
    beads_file = repo_root / ".beads" / "issues.jsonl"
    if not beads_file.is_file():
        return 0
    open_count = 0
    try:
        with beads_file.open("r", encoding="utf-8", errors="replace") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(row, dict):
                    continue
                status = str(row.get("status") or "").strip().lower()
                if status not in _CLOSED_BEADS_STATUSES:
                    open_count += 1
    except OSError:
        return 0
    return open_count


def build_owner_brief(
    repo_root: Path | str | None = None,
    projected_progress: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Aggregate live, read-only owner-action items from existing SSOTs."""
    t0 = time.monotonic()
    root = resolve_repo_root(repo_root)

    if isinstance(projected_progress, dict) and isinstance(projected_progress.get("plans"), list):
        shipped_grouped, shipped_count, active_plans = _collect_shipped_from_projected(projected_progress)
    else:
        shipped_grouped, shipped_count, active_plans = _collect_shipped_from_trackers(root)

    pending_alerts = _collect_pending_alerts(root)
    legacy_rounds = _collect_legacy_rounds(root)
    open_beads_tasks = _count_open_beads_tasks(root)

    pending_alerts_count = len(pending_alerts)
    legacy_rounds_count = len(legacy_rounds)
    total_action_items = shipped_count + pending_alerts_count + legacy_rounds_count

    return {
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "latency_ms": round((time.monotonic() - t0) * 1000.0, 2),
        "summary": {
            "total_action_items": total_action_items,
            "shipped_count": shipped_count,
            "pending_alerts_count": pending_alerts_count,
            "legacy_rounds_count": legacy_rounds_count,
            "active_plans": active_plans,
            "open_beads_tasks": open_beads_tasks,
        },
        "shipped_awaiting_acceptance": shipped_grouped,
        "pending_alerts": pending_alerts,
        "legacy_rounds": legacy_rounds,
    }
