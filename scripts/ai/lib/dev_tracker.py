#!/usr/bin/env python3
"""Beads-compatible JSONL task graph + OpenSpec lifecycle + fast SQLite read index.

Composes:
- steveyegge/beads: `.beads/issues.jsonl` git-native dependency graph, local
  SQLite read cache (`<5ms` reads, auto-rebuilt on mtime change), and
  `ready` / `claim` / `accept` workflow.
- @fission-ai/openspec: clean `active -> archive` PRD lifecycle via `shutil.move`
  (Rule 12: never delete).
- `aq-pm-tracker` ground-truth verifier: status is never hand-typed and owner
  acceptance records a proposed owner acceptance + audit log without forging
  `approval_ref` (`aq-approve` remains the sole approval-record producer;
  Rule 19).
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
ALLOWED_LANES = frozenset({"claude", "gemini", "codex", "qwen", "hyperd"})
ALLOWED_OWNERS = frozenset({"hyperd"})
ALLOWED_DOORS = frozenset({"chat", "terminal", "dashboard"})
# Normalized lowercase closed/satisfied status names (read-only recognition of
# aq-pm-tracker projections; this module never mints activation grants).
_CLOSED_STATUSES_LOWER = frozenset({"shipped", "activated"})
_PRIORITY_MAP = {
    "p0": 0,
    "critical": 0,
    "urgent": 0,
    "p1": 1,
    "high": 1,
    "p2": 2,
    "medium": 2,
    "normal": 2,
    "p3": 3,
    "low": 3,
    "p4": 4,
    "backlog": 4,
}


def resolve_repo_root(repo_root: Path | str | None = None) -> Path:
    """Resolve the repository root deterministically."""
    if repo_root is not None:
        return Path(repo_root).resolve()
    env_root = os.environ.get("REPO_ROOT", "").strip()
    if env_root and Path(env_root).is_dir():
        return Path(env_root).resolve()
    candidate = Path(__file__).resolve().parents[3]
    if (candidate / ".agents" / "plans").is_dir():
        return candidate
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return Path(proc.stdout.strip()).resolve()
    except OSError:
        pass
    return candidate


def default_cache_db_path(repo_root: Path | None = None) -> Path:
    """Return `${XDG_CACHE_HOME:-~/.cache}/ouros/dev-tracker.sqlite`."""
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    base = Path(xdg) if xdg else (Path.home() / ".cache")
    return base / "ouros" / "dev-tracker.sqlite"


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate_id(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value or not ID_RE.fullmatch(value):
        raise ValueError(f"invalid {field_name}: must match {ID_RE.pattern}")
    if value in (".", "..") or ".." in value:
        raise ValueError(f"invalid {field_name}: path traversal segment rejected")
    return value


def _assert_contained(root: Path, target: Path, label: str) -> Path:
    root_resolved = root.resolve()
    target_resolved = target.resolve()
    if os.path.commonpath([str(root_resolved), str(target_resolved)]) != str(root_resolved):
        raise ValueError(f"{label} escapes containment root")
    return target_resolved


@contextlib.contextmanager
def _file_lock(lock_path: Path) -> Iterator[None]:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, sort_keys=False, ensure_ascii=False)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    except Exception:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    except Exception:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


def _parse_priority(item: dict[str, Any], phase_order: int = 2) -> int:
    raw_prio = item.get("priority")
    if isinstance(raw_prio, int) and 0 <= raw_prio <= 4:
        return raw_prio
    lane = str(item.get("priority_lane") or "").strip().lower()
    for token, val in _PRIORITY_MAP.items():
        if lane == token or lane.startswith(f"{token}-") or lane.startswith(f"{token}:") or f" {token}" in lane:
            return val
    return max(0, min(4, phase_order))


def _check_detection_signals(repo_root: Path, detection: dict[str, Any]) -> tuple[bool, bool, bool]:
    """Return (has_tests, has_wired_caller, is_blocked) from repo ground truth."""
    tests = detection.get("tests") or []
    has_tests = False
    if isinstance(tests, list) and tests:
        valid_paths = [t for t in tests if isinstance(t, str) and t.strip()]
        if valid_paths:
            has_tests = all((repo_root / t).is_file() for t in valid_paths)

    has_wired_caller = False
    wc = detection.get("wired_caller")
    if isinstance(wc, dict):
        rel = str(wc.get("file") or "").strip()
        pat = str(wc.get("pattern") or "").strip()
        if rel and pat:
            fpath = repo_root / rel
            try:
                if fpath.is_file():
                    content = fpath.read_text(encoding="utf-8", errors="replace")
                    has_wired_caller = bool(re.search(pat, content)) or (pat in content)
            except OSError:
                has_wired_caller = False

    blocker = detection.get("blocker")
    is_blocked = bool(isinstance(blocker, str) and blocker.strip())
    return has_tests, has_wired_caller, is_blocked


def _derive_item_status(
    item: dict[str, Any],
    repo_root: Path,
    projected_status: str | None = None,
) -> tuple[str, bool, bool]:
    """Derive ground-truth item status without trusting hand-typed `status`."""
    raw_det = item.get("detection")
    detection: dict[str, Any] = raw_det if isinstance(raw_det, dict) else {}
    has_tests, has_wired_caller, is_blocked = _check_detection_signals(repo_root, detection)

    if projected_status:
        return projected_status, has_tests, has_wired_caller

    if is_blocked:
        return "BLOCKED", has_tests, has_wired_caller

    raw_acc = item.get("acceptance")
    acceptance: dict[str, Any] = raw_acc if isinstance(raw_acc, dict) else {}
    acc_status = str(acceptance.get("status") or "").strip().lower()
    acc_by = str(acceptance.get("by") or "").strip().lower()
    has_approval_ref = isinstance(acceptance.get("approval_ref"), dict) and bool(acceptance.get("approval_ref"))
    owner_accepted = acc_status == "accepted" and acc_by in ALLOWED_OWNERS and has_approval_ref

    if owner_accepted:
        return "SHIPPED", has_tests, has_wired_caller

    if has_tests and has_wired_caller:
        return "IN-PROGRESS", has_tests, has_wired_caller
    if has_tests or has_wired_caller or detection.get("commit_match"):
        return "IN-PROGRESS", has_tests, has_wired_caller
    if item.get("goal") or item.get("validation_goal"):
        return "DESIGNED", has_tests, has_wired_caller
    return "NOT-STARTED", has_tests, has_wired_caller


def _is_closed_status(pm_status: str) -> bool:
    return pm_status.strip().lower() in _CLOSED_STATUSES_LOWER


def _beads_status(pm_status: str, claimed_by: str | None) -> str:
    if _is_closed_status(pm_status):
        return "closed"
    if pm_status == "BLOCKED":
        return "blocked"
    if pm_status in ("IN-PROGRESS", "BUILT", "UNVERIFIED") or claimed_by:
        return "in_progress"
    return "open"


def _load_claims_file(repo_root: Path) -> dict[str, dict[str, Any]]:
    claims_path = repo_root / ".beads" / "claims.json"
    if not claims_path.is_file():
        return {}
    try:
        raw = json.loads(claims_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            claims = raw.get("claims", raw)
            if isinstance(claims, dict):
                return {str(k): v for k, v in claims.items() if isinstance(v, dict)}
    except (OSError, ValueError):
        pass
    return {}


def _compute_fingerprint(repo_root: Path) -> str:
    plans_dir = repo_root / ".agents" / "plans"
    h = hashlib.sha256()
    if plans_dir.is_dir():
        for tracker in sorted(plans_dir.glob("*/tracker.json")):
            try:
                st = tracker.stat()
                rel = tracker.relative_to(repo_root).as_posix()
                h.update(f"{rel}:{st.st_mtime_ns}:{st.st_size}\n".encode())
            except OSError:
                continue
    for extra in (
        repo_root / ".beads" / "claims.json",
        repo_root / ".beads" / "owner-acceptances.jsonl",
        repo_root / ".agent" / "approvals" / "acceptance" / "LOG.jsonl",
    ):
        try:
            if extra.is_file():
                st = extra.stat()
                rel = extra.relative_to(repo_root).as_posix()
                h.update(f"{rel}:{st.st_mtime_ns}:{st.st_size}\n".encode())
        except OSError:
            continue
    return h.hexdigest()


def _init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS plans (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            owner TEXT NOT NULL,
            prd_ref TEXT NOT NULL,
            goal TEXT NOT NULL,
            total INTEGER NOT NULL,
            shipped INTEGER NOT NULL,
            rollup_pct REAL NOT NULL,
            tracker_path TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS issues (
            beads_id TEXT PRIMARY KEY,
            plan_id TEXT NOT NULL,
            item_id TEXT NOT NULL,
            title TEXT NOT NULL,
            status TEXT NOT NULL,
            beads_status TEXT NOT NULL,
            priority INTEGER NOT NULL,
            priority_lane TEXT NOT NULL,
            phase TEXT NOT NULL,
            kind TEXT NOT NULL,
            goal TEXT NOT NULL,
            deps_json TEXT NOT NULL,
            acceptance_status TEXT NOT NULL,
            acceptance_by TEXT NOT NULL,
            acceptance_date TEXT NOT NULL,
            acceptance_note TEXT NOT NULL,
            claimed_by TEXT NOT NULL,
            claimed_at TEXT NOT NULL,
            tests_json TEXT NOT NULL,
            has_tests INTEGER NOT NULL,
            has_wired_caller INTEGER NOT NULL,
            is_ready INTEGER NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_issues_plan_item ON issues(plan_id, item_id);
        CREATE INDEX IF NOT EXISTS idx_issues_ready ON issues(is_ready, priority, plan_id, item_id);
        CREATE INDEX IF NOT EXISTS idx_issues_status ON issues(status);
        """
    )


def _open_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    _init_db(conn)
    return conn


def _project_from_aq_pm_tracker(repo_root: Path) -> dict[tuple[str, str], str]:
    """Optional ground-truth status map from `scripts/ai/aq-pm-tracker --all-json`."""
    cli = repo_root / "scripts" / "ai" / "aq-pm-tracker"
    if not cli.is_file():
        return {}
    try:
        proc = subprocess.run(
            [sys.executable, str(cli), "--all-json"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
            env={**os.environ, "AQ_PM_ALLOW_CACHE": "1"},
        )
        if proc.returncode != 0:
            return {}
        data = json.loads(proc.stdout)
        return _extract_projected_statuses(data)
    except Exception:
        return {}


def _extract_projected_statuses(projected_data: dict[str, Any] | None) -> dict[tuple[str, str], str]:
    out: dict[tuple[str, str], str] = {}
    if not isinstance(projected_data, dict):
        return out
    for plan in projected_data.get("plans") or []:
        if not isinstance(plan, dict):
            continue
        pid = str(plan.get("id") or "")
        for item in plan.get("items") or []:
            if not isinstance(item, dict):
                continue
            iid = str(item.get("id") or "")
            st = str(item.get("status") or "")
            if pid and iid and st:
                out[(pid, iid)] = st
    return out


def _load_cached_projected_statuses(db_path: Path) -> dict[tuple[str, str], str]:
    """Reuse previously synced `aq-pm-tracker` projected statuses across mtime rebuilds."""
    if not db_path.is_file():
        return {}
    conn = _open_db(db_path)
    try:
        row = conn.execute("SELECT value FROM meta WHERE key = 'projected_statuses_json'").fetchone()
        if not row:
            return {}
        raw = json.loads(row["value"])
        if not isinstance(raw, dict):
            return {}
        out: dict[tuple[str, str], str] = {}
        for k, v in raw.items():
            if isinstance(k, str) and ":" in k and isinstance(v, str) and v:
                pid, iid = k.split(":", 1)
                out[(pid, iid)] = v
        return out
    except Exception:
        return {}
    finally:
        conn.close()


def _is_dep_satisfied(dep_row: dict[str, Any] | None) -> bool:
    if dep_row is None:
        return False
    status = str(dep_row["status"])
    return bool(_is_closed_status(status) or (status == "IN-PROGRESS" and dep_row["has_tests"]))


def _safe_phase_order(raw_order: Any, default: int) -> int:
    try:
        return int(raw_order)
    except (TypeError, ValueError):
        return default


def sync(
    repo_root: Path | str | None = None,
    cache_db_path: Path | str | None = None,
    *,
    write_jsonl: bool = True,
    use_pm_tracker: bool = False,
    projected_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Sync `.agents/plans/*/tracker.json` into `.beads/issues.jsonl` + SQLite read index."""
    root = resolve_repo_root(repo_root)
    db_path = Path(cache_db_path) if cache_db_path is not None else default_cache_db_path(root)
    plans_dir = root / ".agents" / "plans"
    claims = _load_claims_file(root)
    fingerprint = _compute_fingerprint(root)
    now = _utc_now()

    projected_map = _extract_projected_statuses(projected_data)
    if use_pm_tracker and not projected_map:
        projected_map = _project_from_aq_pm_tracker(root)
    if not projected_map:
        projected_map = _load_cached_projected_statuses(db_path)

    plan_rows: list[tuple[Any, ...]] = []
    issue_records: list[dict[str, Any]] = []
    jsonl_lines: list[str] = []

    if plans_dir.is_dir():
        for tracker_path in sorted(plans_dir.glob("*/tracker.json")):
            plan_dir_name = tracker_path.parent.name
            try:
                manifest = json.loads(tracker_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(manifest, dict):
                continue

            raw_plan_meta = manifest.get("plan")
            plan_meta: dict[str, Any] = raw_plan_meta if isinstance(raw_plan_meta, dict) else {}
            plan_id = str(plan_meta.get("id") or plan_dir_name)
            plan_title = str(plan_meta.get("title") or plan_id)
            plan_owner = str(plan_meta.get("owner") or "hyperd")
            plan_prd_ref = str(plan_meta.get("prd_ref") or "")
            plan_goal = str(plan_meta.get("goal") or "")

            phase_orders: dict[str, int] = {}
            for idx, ph in enumerate(manifest.get("phases") or []):
                if isinstance(ph, dict) and ph.get("id"):
                    phase_orders[str(ph["id"])] = _safe_phase_order(ph.get("order"), idx + 1)

            raw_items_val = manifest.get("items")
            raw_items: list[Any] = raw_items_val if isinstance(raw_items_val, list) else []
            plan_items_by_id: dict[str, dict[str, Any]] = {}

            for item in raw_items:
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                item_id = str(item["id"])
                beads_id = f"{plan_id}:{item_id}"
                phase = str(item.get("phase") or "")
                phase_order = phase_orders.get(phase, 2)
                status, has_tests, has_wired_caller = _derive_item_status(
                    item, root, projected_status=projected_map.get((plan_id, item_id))
                )
                raw_acc = item.get("acceptance")
                acc: dict[str, Any] = raw_acc if isinstance(raw_acc, dict) else {}
                claim: dict[str, Any] = claims.get(beads_id) or {}
                claimed_by = str(claim.get("lane") or "")
                claimed_at = str(claim.get("claimed_at") or "")
                deps = [str(d) for d in (item.get("deps") or []) if isinstance(d, str) and d.strip()]
                raw_det = item.get("detection")
                detection: dict[str, Any] = raw_det if isinstance(raw_det, dict) else {}
                tests = [str(t) for t in (detection.get("tests") or []) if isinstance(t, str) and t.strip()]

                rec = {
                    "beads_id": beads_id,
                    "plan_id": plan_id,
                    "item_id": item_id,
                    "title": str(item.get("name") or item_id),
                    "status": status,
                    "beads_status": _beads_status(status, claimed_by or None),
                    "priority": _parse_priority(item, phase_order=phase_order),
                    "priority_lane": str(item.get("priority_lane") or ""),
                    "phase": phase,
                    "kind": str(item.get("kind") or "task"),
                    "goal": str(item.get("goal") or ""),
                    "deps": deps,
                    "acceptance_status": str(acc.get("status") or "pending"),
                    "acceptance_by": str(acc.get("by") or ""),
                    "acceptance_date": str(acc.get("date") or ""),
                    "acceptance_note": str(acc.get("note") or ""),
                    "claimed_by": claimed_by,
                    "claimed_at": claimed_at,
                    "tests": tests,
                    "has_tests": has_tests,
                    "has_wired_caller": has_wired_caller,
                    "updated_at": now,
                }
                plan_items_by_id[item_id] = rec

            # Second pass: compute Beads `ready` flag per item in this plan
            shipped_count = 0
            for rec in plan_items_by_id.values():
                if _is_closed_status(rec["status"]):
                    shipped_count += 1
                is_open_unblocked = (not _is_closed_status(rec["status"])) and rec["status"] != "BLOCKED"
                deps_ok = all(_is_dep_satisfied(plan_items_by_id.get(dep_id)) for dep_id in rec["deps"])
                rec["is_ready"] = bool(is_open_unblocked and deps_ok)
                issue_records.append(rec)

                beads_obj = {
                    "id": rec["beads_id"],
                    "plan_id": rec["plan_id"],
                    "item_id": rec["item_id"],
                    "title": rec["title"],
                    "description": rec["goal"],
                    "status": rec["beads_status"],
                    "pm_status": rec["status"],
                    "priority": rec["priority"],
                    "priority_lane": rec["priority_lane"],
                    "issue_type": rec["kind"],
                    "phase": rec["phase"],
                    "assignee": rec["claimed_by"] or None,
                    "dependencies": [
                        {"depends_on_id": f"{rec['plan_id']}:{dep_id}", "type": "blocks"}
                        for dep_id in rec["deps"]
                    ],
                    "ready": rec["is_ready"],
                    "has_tests": rec["has_tests"],
                    "acceptance": {
                        "status": rec["acceptance_status"],
                        "by": rec["acceptance_by"] or None,
                        "date": rec["acceptance_date"] or None,
                        "note": rec["acceptance_note"] or None,
                    },
                    "updated_at": rec["updated_at"],
                }
                jsonl_lines.append(json.dumps(beads_obj, separators=(",", ":"), ensure_ascii=False))

            total_items = len(plan_items_by_id)
            rollup_pct = round((shipped_count / total_items) * 100.0, 1) if total_items else 0.0
            plan_rows.append(
                (
                    plan_id,
                    plan_title,
                    plan_owner,
                    plan_prd_ref,
                    plan_goal,
                    total_items,
                    shipped_count,
                    rollup_pct,
                    tracker_path.relative_to(root).as_posix(),
                )
            )

    if write_jsonl:
        jsonl_path = root / ".beads" / "issues.jsonl"
        content = ("\n".join(jsonl_lines) + "\n") if jsonl_lines else ""
        _atomic_write_text(jsonl_path, content)

    serialized_projected = json.dumps(
        {f"{pid}:{iid}": st for (pid, iid), st in projected_map.items()},
        separators=(",", ":"),
    )

    conn = _open_db(db_path)
    try:
        with conn:
            conn.execute("DELETE FROM plans")
            conn.execute("DELETE FROM issues")
            conn.executemany(
                """
                INSERT INTO plans (id, title, owner, prd_ref, goal, total, shipped, rollup_pct, tracker_path)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                plan_rows,
            )
            conn.executemany(
                """
                INSERT INTO issues (
                    beads_id, plan_id, item_id, title, status, beads_status,
                    priority, priority_lane, phase, kind, goal, deps_json,
                    acceptance_status, acceptance_by, acceptance_date, acceptance_note,
                    claimed_by, claimed_at, tests_json, has_tests, has_wired_caller,
                    is_ready, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        r["beads_id"],
                        r["plan_id"],
                        r["item_id"],
                        r["title"],
                        r["status"],
                        r["beads_status"],
                        r["priority"],
                        r["priority_lane"],
                        r["phase"],
                        r["kind"],
                        r["goal"],
                        json.dumps(r["deps"]),
                        r["acceptance_status"],
                        r["acceptance_by"],
                        r["acceptance_date"],
                        r["acceptance_note"],
                        r["claimed_by"],
                        r["claimed_at"],
                        json.dumps(r["tests"]),
                        1 if r["has_tests"] else 0,
                        1 if r["has_wired_caller"] else 0,
                        1 if r["is_ready"] else 0,
                        r["updated_at"],
                    )
                    for r in issue_records
                ],
            )
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('fingerprint', ?)", (fingerprint,))
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('synced_at', ?)", (now,))
            conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('projected_statuses_json', ?)",
                (serialized_projected,),
            )
    finally:
        conn.close()

    ready_count = sum(1 for r in issue_records if r["is_ready"])
    return {
        "plans": len(plan_rows),
        "issues": len(issue_records),
        "ready_count": ready_count,
        "claims_count": len(claims),
        "fingerprint": fingerprint,
        "synced_at": now,
        "db_path": str(db_path),
        "jsonl_written": write_jsonl,
    }


def ensure_index(
    repo_root: Path | str | None = None,
    cache_db_path: Path | str | None = None,
    *,
    write_jsonl: bool = False,
) -> Path:
    """Ensure SQLite read cache exists and matches current tracker.json mtimes."""
    root = resolve_repo_root(repo_root)
    db_path = Path(cache_db_path) if cache_db_path is not None else default_cache_db_path(root)
    fingerprint = _compute_fingerprint(root)
    if db_path.is_file():
        conn = _open_db(db_path)
        try:
            row = conn.execute("SELECT value FROM meta WHERE key = 'fingerprint'").fetchone()
            if row and row["value"] == fingerprint:
                return db_path
        finally:
            conn.close()
    sync(root, db_path, write_jsonl=write_jsonl)
    return db_path


def get_claims(repo_root: Path | str | None = None) -> dict[str, dict[str, Any]]:
    """Return active lane claims from `.beads/claims.json`."""
    return _load_claims_file(resolve_repo_root(repo_root))


def get_ready_queue(
    lane: str | None = None,
    repo_root: Path | str | None = None,
    cache_db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Beads `bd ready` semantics — return unblocked tasks with satisfied deps."""
    norm_lane: str | None = None
    if lane is not None and lane.strip():
        norm_lane = lane.strip().lower()
        if norm_lane not in ALLOWED_LANES:
            raise ValueError(f"unsupported lane: {lane!r}")

    db_path = ensure_index(repo_root, cache_db_path, write_jsonl=False)
    conn = _open_db(db_path)
    try:
        rows = conn.execute(
            """
            SELECT beads_id, plan_id, item_id, title, status, beads_status,
                   priority, priority_lane, phase, kind, goal, deps_json,
                   acceptance_status, claimed_by, claimed_at, has_tests
            FROM issues
            WHERE is_ready = 1
            ORDER BY priority ASC, plan_id ASC, item_id ASC
            """
        ).fetchall()
    finally:
        conn.close()

    results: list[dict[str, Any]] = []
    for row in rows:
        claimed_by = row["claimed_by"]
        if norm_lane is not None and claimed_by and claimed_by != norm_lane:
            continue
        results.append(
            {
                "beads_id": row["beads_id"],
                "plan_id": row["plan_id"],
                "item_id": row["item_id"],
                "name": row["title"],
                "status": row["status"],
                "beads_status": row["beads_status"],
                "priority": row["priority"],
                "priority_lane": row["priority_lane"],
                "phase": row["phase"],
                "kind": row["kind"],
                "goal": row["goal"],
                "deps": json.loads(row["deps_json"]),
                "acceptance_status": row["acceptance_status"],
                "claimed_by": claimed_by or None,
                "claimed_at": row["claimed_at"] or None,
                "has_tests": bool(row["has_tests"]),
            }
        )
    return results


def get_status(
    repo_root: Path | str | None = None,
    cache_db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Return fast `<5ms` summary status from the SQLite read cache."""
    root = resolve_repo_root(repo_root)
    db_path = ensure_index(root, cache_db_path, write_jsonl=False)
    conn = _open_db(db_path)
    try:
        meta = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta").fetchall()}
        plan_count = conn.execute("SELECT COUNT(*) FROM plans").fetchone()[0]
        total_issues = conn.execute("SELECT COUNT(*) FROM issues").fetchone()[0]
        ready_count = conn.execute("SELECT COUNT(*) FROM issues WHERE is_ready = 1").fetchone()[0]
        status_rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM issues GROUP BY status ORDER BY status"
        ).fetchall()
        by_status = {r["status"]: r["cnt"] for r in status_rows}
        claimed_count = conn.execute("SELECT COUNT(*) FROM issues WHERE claimed_by != ''").fetchone()[0]
    finally:
        conn.close()

    return {
        "plans": plan_count,
        "issues": total_issues,
        "ready_count": ready_count,
        "claimed_count": claimed_count,
        "by_status": by_status,
        "synced_at": meta.get("synced_at", ""),
        "db_path": str(db_path),
    }


def _locate_tracker(root: Path, plan_id: str) -> Path:
    _validate_id(plan_id, "plan_id")
    plans_root = root / ".agents" / "plans"
    tracker_path = _assert_contained(plans_root, plans_root / plan_id / "tracker.json", "tracker_path")
    if not tracker_path.is_file():
        raise FileNotFoundError(f"tracker.json not found for plan {plan_id!r}")
    return tracker_path


def claim_task(
    plan_id: str,
    item_id: str,
    lane: str,
    repo_root: Path | str | None = None,
    cache_db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Record a lane claim in `.beads/claims.json` atomically under flock."""
    _validate_id(plan_id, "plan_id")
    _validate_id(item_id, "item_id")
    norm_lane = str(lane or "").strip().lower()
    if norm_lane not in ALLOWED_LANES:
        raise ValueError(f"invalid lane {lane!r}; allowed: {sorted(ALLOWED_LANES)}")

    root = resolve_repo_root(repo_root)
    tracker_path = _locate_tracker(root, plan_id)
    manifest = json.loads(tracker_path.read_text(encoding="utf-8"))
    items = manifest.get("items") if isinstance(manifest.get("items"), list) else []
    if not any(isinstance(it, dict) and str(it.get("id")) == item_id for it in items):
        raise KeyError(f"item {item_id!r} not found in plan {plan_id!r}")

    beads_id = f"{plan_id}:{item_id}"
    record = {
        "beads_id": beads_id,
        "plan_id": plan_id,
        "item_id": item_id,
        "lane": norm_lane,
        "claimed_at": _utc_now(),
    }
    with _file_lock(root / ".beads" / ".claims.lock"):
        claims = _load_claims_file(root)
        claims[beads_id] = record
        _atomic_write_json(root / ".beads" / "claims.json", {"version": 1, "claims": claims})

    if cache_db_path is not None or default_cache_db_path(root).is_file():
        ensure_index(root, cache_db_path, write_jsonl=False)
    return record


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def canonical_owner_acceptance_payload(plan_id: str, item_id: str, tracker_sha256: str) -> bytes:
    """Return canonical JSON bytes binding an owner signature to (plan_id, item_id, tracker_sha256)."""
    body = {
        "schema_version": 1,
        "plan_id": plan_id,
        "item_id": item_id,
        "tracker_sha256": tracker_sha256,
    }
    return (json.dumps(body, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _verify_acceptance_payload_binding(
    payload_path: Path,
    *,
    plan_id: str,
    item_id: str,
    tracker_sha256: str,
) -> None:
    """Fail-closed check ensuring a signed payload is bound to the exact plan, item, and tracker hash."""
    try:
        raw = payload_path.read_text(encoding="utf-8")
        parsed = json.loads(raw)
    except (OSError, ValueError) as exc:
        raise PermissionError(
            f"signed owner acceptance payload must be canonical JSON binding plan_id/item_id/tracker_sha256: {exc}"
        ) from exc
    if not isinstance(parsed, dict):
        raise PermissionError("signed owner acceptance payload must be a JSON object")
    if str(parsed.get("plan_id") or "") != plan_id:
        raise PermissionError(
            f"owner signature replay rejected: payload plan_id={parsed.get('plan_id')!r} != {plan_id!r}"
        )
    if str(parsed.get("item_id") or "") != item_id:
        raise PermissionError(
            f"owner signature replay rejected: payload item_id={parsed.get('item_id')!r} != {item_id!r}"
        )
    if str(parsed.get("tracker_sha256") or "") != tracker_sha256:
        raise PermissionError(
            f"owner signature replay rejected: payload tracker_sha256 mismatch for {plan_id}:{item_id}"
        )


def verify_owner_signature(
    payload_file: Path | str,
    sig_file: Path | str,
    *,
    allowed_signers: Path | str | None = None,
    namespace: str = "ouros-owner-approval",
    identity: str | None = None,
) -> dict[str, Any]:
    """Fail-closed OpenSSH FIDO2/Ed25519 owner signature verification (`ssh-keygen -Y`)."""
    if not shutil.which("ssh-keygen"):
        raise PermissionError("ssh-keygen not found on PATH; cannot verify owner signature")
    payload_path = Path(payload_file).expanduser().resolve()
    sig_path = Path(sig_file).expanduser().resolve()
    if allowed_signers is not None:
        signers_path = Path(allowed_signers).expanduser().resolve()
    else:
        env_signers = os.environ.get("OUROS_ALLOWED_SIGNERS", "").strip()
        if env_signers:
            signers_path = Path(env_signers).expanduser().resolve()
        else:
            xdg_cfg = os.environ.get("XDG_CONFIG_HOME", "").strip()
            base = Path(xdg_cfg).expanduser() if xdg_cfg else (Path.home() / ".config")
            signers_path = (base / "ouros" / "allowed_signers").resolve()

    if not payload_path.is_file() or payload_path.stat().st_size == 0:
        raise ValueError(f"signed payload file missing or empty: {payload_path}")
    if not sig_path.is_file() or sig_path.stat().st_size == 0:
        raise ValueError(f"signature file missing or empty: {sig_path}")
    if not signers_path.is_file():
        raise PermissionError(f"allowed_signers file not found: {signers_path}")
    ns = str(namespace or "").strip()
    if not ns or any(ch.isspace() for ch in ns):
        raise ValueError(f"invalid signing namespace: {namespace!r}")

    find_proc = subprocess.run(
        ["ssh-keygen", "-Y", "find-principals", "-f", str(signers_path), "-s", str(sig_path)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if find_proc.returncode != 0:
        err = find_proc.stderr.strip() or find_proc.stdout.strip() or "signer key not in allowed_signers"
        raise PermissionError(f"untrusted owner signature: {err}")

    matched = [line.strip() for line in find_proc.stdout.splitlines() if line.strip()]
    if not matched:
        raise PermissionError("no matching principal found in allowed_signers")
    if identity:
        if identity not in matched:
            raise PermissionError(f"identity {identity!r} does not match signature principals {matched}")
        principal = identity
    else:
        principal = matched[0]

    with payload_path.open("rb") as payload_fh:
        verify_proc = subprocess.run(
            [
                "ssh-keygen",
                "-Y",
                "verify",
                "-f",
                str(signers_path),
                "-I",
                principal,
                "-n",
                ns,
                "-s",
                str(sig_path),
            ],
            stdin=payload_fh,
            capture_output=True,
            timeout=30,
            check=False,
        )
    if verify_proc.returncode != 0:
        err_text = (verify_proc.stderr or verify_proc.stdout or b"").decode("utf-8", "replace").strip()
        raise PermissionError(f"owner signature verification failed: {err_text or f'rc={verify_proc.returncode}'}")

    key_type = "unknown"
    fido2_types = {"sk-ssh-ed25519@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com"}
    for raw in signers_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 3:
            continue
        principals = [p.strip() for p in parts[0].split(",") if p.strip()]
        if principal not in principals:
            continue
        for tok in parts[1:]:
            if tok.startswith(("sk-ssh-", "sk-ecdsa-", "ssh-", "ecdsa-sha2-")):
                key_type = tok
                break
        if key_type != "unknown":
            break

    return {
        "verified": True,
        "principal": principal,
        "namespace": ns,
        "payload_sha256": _sha256_file(payload_path),
        "sig_sha256": _sha256_file(sig_path),
        "signer_key_type": key_type,
        "hardware_fido2": key_type in fido2_types,
    }


def record_owner_acceptance(
    plan_id: str,
    item_id: str,
    owner: str = "hyperd",
    note: str = "",
    *,
    door: str = "terminal",
    sig_file: Path | str | None = None,
    payload_file: Path | str | None = None,
    allowed_signers: Path | str | None = None,
    sig_namespace: str = "ouros-owner-approval",
    repo_root: Path | str | None = None,
    cache_db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Record an owner acceptance proposal in `.beads/owner-acceptances.jsonl`.

    Rejects non-owner actors (`PermissionError`), validates IDs with canonical
    path containment (`os.path.commonpath`), refuses to overwrite an already
    approved item (`approval_ref` present), and keeps tracked `tracker.json`
    untouched so `aq-pm-tracker <plan> --check` stays green while awaiting
    `aq-approve` + `aq-pm-tracker --record-acceptance`.
    """
    norm_owner = str(owner or "").strip().lower()
    if norm_owner not in ALLOWED_OWNERS:
        raise PermissionError(
            f"owner acceptance is strictly restricted to owner accounts ({sorted(ALLOWED_OWNERS)}); "
            f"actor {owner!r} is not permitted to sign acceptance"
        )
    norm_door = str(door or "terminal").strip().lower()
    if norm_door not in ALLOWED_DOORS:
        raise ValueError(f"invalid door {door!r}; allowed: {sorted(ALLOWED_DOORS)}")

    _validate_id(plan_id, "plan_id")
    _validate_id(item_id, "item_id")

    root = resolve_repo_root(repo_root)
    tracker_path = _locate_tracker(root, plan_id)
    today = date.today().isoformat()
    clean_note = str(note or "").strip() or "Owner acceptance proposed via aq-dev-tracker"

    manifest = json.loads(tracker_path.read_text(encoding="utf-8"))
    items = manifest.get("items")
    if not isinstance(items, list):
        raise ValueError(f"malformed tracker.json for plan {plan_id!r}")

    target_item: dict[str, Any] | None = None
    for it in items:
        if isinstance(it, dict) and str(it.get("id")) == item_id:
            target_item = it
            break
    if target_item is None:
        raise KeyError(f"item {item_id!r} not found in plan {plan_id!r}")

    existing_acc = target_item.get("acceptance")
    if isinstance(existing_acc, dict) and existing_acc.get("approval_ref"):
        raise ValueError(f"item {plan_id}:{item_id} already has a verified approval_ref")

    tracker_sha256 = hashlib.sha256(tracker_path.read_bytes()).hexdigest()
    sig_meta: dict[str, Any] | None = None
    if sig_file is not None:
        if payload_file is None:
            raise PermissionError(
                "payload_file is required when sig_file is provided so signatures are bound to (plan_id, item_id, tracker_sha256)"
            )
        sig_payload = Path(payload_file).expanduser().resolve()
        _verify_acceptance_payload_binding(
            sig_payload,
            plan_id=plan_id,
            item_id=item_id,
            tracker_sha256=tracker_sha256,
        )
        sig_meta = verify_owner_signature(
            sig_payload,
            sig_file,
            allowed_signers=allowed_signers,
            namespace=sig_namespace,
        )

    acceptance_proposal: dict[str, Any] = {
        "status": "proposed",
        "by": norm_owner,
        "date": today,
        "note": clean_note,
    }
    if sig_meta is not None:
        acceptance_proposal["sig_sha256"] = sig_meta["sig_sha256"]
        acceptance_proposal["signer_key_type"] = sig_meta["signer_key_type"]
        acceptance_proposal["signer_principal"] = sig_meta["principal"]
        acceptance_proposal["hardware_fido2"] = sig_meta["hardware_fido2"]
        acceptance_proposal["sig_namespace"] = sig_meta["namespace"]

    audit_entry: dict[str, Any] = {
        "timestamp": _utc_now(),
        "plan_id": plan_id,
        "item_id": item_id,
        "by": norm_owner,
        "door": norm_door,
        "date": today,
        "note": clean_note,
        "approval_status": "proposed_pending_aq_approve",
        "tracker_sha256": tracker_sha256,
    }
    if sig_meta is not None:
        audit_entry["sig_sha256"] = sig_meta["sig_sha256"]
        audit_entry["signer_key_type"] = sig_meta["signer_key_type"]
        audit_entry["signer_principal"] = sig_meta["principal"]
        audit_entry["hardware_fido2"] = sig_meta["hardware_fido2"]
        audit_entry["sig_namespace"] = sig_meta["namespace"]
    audit_path = root / ".beads" / "owner-acceptances.jsonl"
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock(root / ".beads" / ".owner-acceptances.lock"), audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(audit_entry, separators=(",", ":"), ensure_ascii=False) + "\n")

    if cache_db_path is not None or default_cache_db_path(root).is_file():
        ensure_index(root, cache_db_path, write_jsonl=False)

    return {
        "plan_id": plan_id,
        "item_id": item_id,
        "acceptance": acceptance_proposal,
        "approval_status": "proposed_pending_aq_approve",
        "next_step": f"aq-pm-tracker --request-acceptance .agents/plans/{plan_id} {item_id}",
        "audit_path": str(audit_path),
        "tracker_sha256": tracker_sha256,
    }


def archive_plan(
    plan_id: str,
    reason: str = "",
    *,
    force_deferred: bool = False,
    repo_root: Path | str | None = None,
    cache_db_path: Path | str | None = None,
) -> dict[str, Any]:
    """OpenSpec lifecycle: move `.agents/plans/<plan_id>` -> `.agents/archive/<YYYYMMDD>-<plan_id>`."""
    _validate_id(plan_id, "plan_id")
    root = resolve_repo_root(repo_root)
    plans_root = root / ".agents" / "plans"
    archive_root = root / ".agents" / "archive"

    src_dir = _assert_contained(plans_root, plans_root / plan_id, "plan_dir")
    if not src_dir.is_dir():
        raise FileNotFoundError(f"plan directory not found: {plan_id!r}")

    tracker_path = src_dir / "tracker.json"
    if tracker_path.is_file():
        manifest = json.loads(tracker_path.read_text(encoding="utf-8"))
        items = manifest.get("items") if isinstance(manifest.get("items"), list) else []
        incomplete: list[str] = []
        for it in items:
            if not isinstance(it, dict) or not it.get("id"):
                continue
            raw_acc = it.get("acceptance")
            acc: dict[str, Any] = raw_acc if isinstance(raw_acc, dict) else {}
            has_ref = isinstance(acc.get("approval_ref"), dict) and bool(acc.get("approval_ref"))
            accepted = (
                str(acc.get("status") or "").strip().lower() == "accepted"
                and str(acc.get("by") or "").strip().lower() in ALLOWED_OWNERS
                and has_ref
            )
            if not accepted:
                incomplete.append(str(it["id"]))
        if incomplete:
            if not force_deferred:
                raise ValueError(
                    f"plan {plan_id!r} has unaccepted items ({', '.join(incomplete)}); "
                    "pass --force-deferred --reason '...' to archive anyway"
                )
            if not str(reason or "").strip():
                raise ValueError("reason is required when archiving with --force-deferred")

    archive_root.mkdir(parents=True, exist_ok=True)
    stamp = date.today().strftime("%Y%m%d")
    dest_name = f"{stamp}-{plan_id}"
    dest_dir = _assert_contained(archive_root, archive_root / dest_name, "archive_dir")
    suffix = 2
    while dest_dir.exists():
        dest_dir = _assert_contained(archive_root, archive_root / f"{dest_name}-{suffix}", "archive_dir")
        suffix += 1

    # Rule 12: never delete — archive via shutil.move
    shutil.move(str(src_dir), str(dest_dir))

    audit_entry = {
        "timestamp": _utc_now(),
        "plan_id": plan_id,
        "source": src_dir.relative_to(root).as_posix(),
        "destination": dest_dir.relative_to(root).as_posix(),
        "force_deferred": force_deferred,
        "reason": str(reason or "").strip(),
    }
    audit_path = root / ".beads" / "archive-log.jsonl"
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    with audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(audit_entry, separators=(",", ":"), ensure_ascii=False) + "\n")

    if cache_db_path is not None or default_cache_db_path(root).is_file():
        ensure_index(root, cache_db_path, write_jsonl=False)

    return audit_entry
