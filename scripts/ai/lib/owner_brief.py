"""Read-only owner authorization brief aggregator.

Shared by `GET /api/pm/owner-brief` and the `aq-owner-brief` CLI fallback.
Pure stdlib, strictly read-only (never mutates caches, SQLite, or JSON files),
and bounded to run well under 500ms.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_MAX_ARTIFACT_BYTES = 1_048_576
_MAX_ROUND_FILES = 256
_SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
_CLOSED_BEADS_STATUSES = frozenset({"closed", "done", "shipped", "activated"})
_WAVE_PREFIX_RE = re.compile(r"^wave-([a-z0-9]+)(?:-|$)", re.IGNORECASE)
_DEFAULT_OWNER_KEY = "~/.ssh/id_ed25519"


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


def _classify_wave_bundle(entry: dict[str, Any]) -> tuple[str, str]:
    """Map a shipped plan entry into a deterministic plan/wave release bundle."""
    explicit_wave = str(entry.get("wave") or "").strip()
    if explicit_wave:
        slug = re.sub(r"[^a-z0-9-]+", "-", explicit_wave.lower()).strip("-") or "general"
        return slug, explicit_wave

    plan_id = str(entry.get("plan_id") or "").strip().lower()
    wave_match = _WAVE_PREFIX_RE.match(plan_id)
    if wave_match:
        token = wave_match.group(1)
        return f"wave-{token}", f"Wave {token.upper()} Release Bundle"

    if plan_id.startswith("aqos-") and plan_id.endswith("-inventory"):
        return "aqos-inventory", "AqOS Inventory Release Bundle"
    if plan_id.startswith("aqos-"):
        return "aqos-platform", "AqOS Platform Release Bundle"
    if plan_id.startswith("factory-"):
        return "factory-toolchain", "Factory & Toolchain Release Bundle"
    if (
        plan_id in {"agent-auth", "approval-control-plane", "aq-decide"}
        or plan_id.startswith(("coordination-safety", "security-", "governance-"))
    ):
        return "governance-and-auth", "Governance, Auth & Safety Release Bundle"
    if plan_id.startswith(("durable-", "herdr-", "network-", "local-context-", "cluster-")):
        return "mesh-and-runtime", "Mesh, Runtime & Context Release Bundle"
    if plan_id.startswith(("capability-", "ecc-", "frontier-", "portfolio-")):
        return "capabilities-and-intake", "Capabilities & Evidence Intake Bundle"

    prefix = plan_id.split("-", 1)[0] if plan_id else "misc"
    return f"plan-{prefix}", f"{prefix.replace('-', ' ').title()} Release Bundle"


def _build_batch_sign_command(tracker_paths: list[str], key_path: str = _DEFAULT_OWNER_KEY) -> str:
    """Return a single copy-pasteable aq-owner-sign batch command for a bundle."""
    if not tracker_paths:
        return ""
    if len(tracker_paths) == 1:
        quoted = shlex.quote(tracker_paths[0])
        return f"aq-owner-sign sign --payload-file {quoted} --key {key_path}"
    quoted_list = " ".join(shlex.quote(path) for path in tracker_paths)
    return (
        f'for f in {quoted_list}; do '
        f'aq-owner-sign sign --payload-file "$f" --key {key_path} || break; '
        f"done"
    )


def group_shipped_by_wave(
    shipped_entries: list[dict[str, Any]],
    *,
    key_path: str = _DEFAULT_OWNER_KEY,
) -> list[dict[str, Any]]:
    """Group shipped_awaiting_acceptance plans into wave release bundles with batch sign-off commands."""
    buckets: dict[str, dict[str, Any]] = {}
    for entry in shipped_entries:
        if not isinstance(entry, dict):
            continue
        plan_id = str(entry.get("plan_id") or "").strip()
        if not plan_id:
            continue
        count = int(entry.get("count") or 0)
        if count <= 0:
            continue
        wave_id, wave_title = _classify_wave_bundle(entry)
        bucket = buckets.setdefault(
            wave_id,
            {
                "wave_id": wave_id,
                "wave_title": wave_title,
                "plan_count": 0,
                "item_count": 0,
                "plans": [],
            },
        )
        tracker_path = f".agents/plans/{plan_id}/tracker.json"
        bucket["plans"].append(
            {
                "plan_id": plan_id,
                "plan_title": str(entry.get("plan_title") or plan_id).strip(),
                "count": count,
                "tracker_path": tracker_path,
                "sample_item_ids": [
                    str(item_id)
                    for item_id in (entry.get("sample_item_ids") or [])
                    if str(item_id).strip()
                ],
            }
        )
        bucket["plan_count"] += 1
        bucket["item_count"] += count

    bundles: list[dict[str, Any]] = []
    for bucket in buckets.values():
        plans = sorted(bucket["plans"], key=lambda row: (-int(row["count"]), str(row["plan_id"])))
        tracker_paths = [str(p["tracker_path"]) for p in plans]
        bundles.append(
            {
                "wave_id": bucket["wave_id"],
                "wave_title": bucket["wave_title"],
                "plan_count": bucket["plan_count"],
                "item_count": bucket["item_count"],
                "plans": plans,
                "tracker_paths": tracker_paths,
                "batch_sign_command": _build_batch_sign_command(tracker_paths, key_path=key_path),
            }
        )

    bundles.sort(key=lambda row: (-int(row["item_count"]), str(row["wave_id"])))
    return bundles


def build_owner_brief(
    repo_root: Path | str | None = None,
    projected_progress: dict[str, Any] | None = None,
    *,
    by_wave: bool = False,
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

    payload: dict[str, Any] = {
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
    if by_wave:
        payload["wave_bundles"] = group_shipped_by_wave(shipped_grouped)
    return payload
