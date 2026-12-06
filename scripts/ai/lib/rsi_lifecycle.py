"""Small, shared RSI lifecycle guard for every agent entrypoint.

The guard is deliberately local and synchronous: a failed hook, blocked write,
or incomplete run must leave durable evidence even when the model loop itself
is unavailable.  It never starts another agent loop, so recording a failure
cannot recurse or amplify token use.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import rsi_paths  # noqa: E402
# Env overrides exist so CLIs and tests can target an isolated ledger; unset = canonical paths.
_RUNTIME = rsi_paths.runtime_dir(_REPO_ROOT)
_BACKLOG = Path(os.environ.get("RSI_BACKLOG_FILE") or _REPO_ROOT / ".agent" / "memory" / "issues-backlog.md")
_WORKAROUNDS = Path(os.environ.get("RSI_WORKAROUNDS_FILE") or _REPO_ROOT / ".agent" / "WORKAROUND-REGISTER.md")

_ARCHIVE_THRESHOLD = 900
_INCIDENT_CAPACITY = 1000


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:72] or "unknown"


def _append(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(text)


def _event(agent: str, event_type: str, payload: dict[str, str], subject: str) -> None:
    try:
        lib = Path(__file__).resolve().parent
        if str(lib) not in sys.path:
            sys.path.insert(0, str(lib))
        import event_log  # type: ignore
        event_log.emit(agent, event_type, payload=payload, subject=subject)
    except Exception as exc:
        # The backlog is the mandatory durable surface; event-bus mirroring is
        # useful telemetry but must not hide the original failure.
        print(f"RSI telemetry unavailable: {type(exc).__name__}", file=sys.stderr)


def check(repo_root: Path = _REPO_ROOT) -> tuple[bool, str]:
    """Verify that operational state has a writable canonical home."""
    runtime = _RUNTIME if repo_root == _REPO_ROOT else repo_root / ".agent" / "collaboration"
    memory = repo_root / ".agent" / "memory"
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        memory.mkdir(parents=True, exist_ok=True)
        for directory in (runtime, memory):
            with tempfile.TemporaryFile(dir=directory) as probe:
                probe.write(b"ok\n")
                probe.flush()
    except OSError as exc:
        return False, f"canonical .agent runtime is not writable: {exc}"
    return True, "canonical .agent runtime writable"


def start(agent: str, subject: str, objective: str = "") -> None:
    ok, detail = check()
    payload = {"objective": objective[:240], "check": detail}
    _event(agent, "rsi.start", payload, subject)
    if not ok:
        failure(agent, subject, "rsi-lifecycle", ".agent/collaboration", "rsi", detail,
                severity="critical", root_fix="restore writable canonical .agent runtime")


def _clean(value: str) -> str:
    value = re.sub(r"(?i)(bearer\s+)[\w.\-/+=]+", r"\1[REDACTED]", str(value))
    value = re.sub(r'''(?i)((?:password|token|api[_-]?key|secret)["']?\s*(?:[=:]\s*|\s+))(?:"[^"]*"|'[^']*'|[^\s,;]+)''',
                   r"\1[REDACTED]", value)
    return value.replace("\n", " ").replace("\r", " ")[:500]


def _save(path: Path, state: dict) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            json.dump(state, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def _read_state(ledger: Path) -> dict:
    try:
        return json.loads(rsi_paths.read_ledger_text(ledger, _REPO_ROOT))
    except FileNotFoundError:
        return {"version": 1, "incidents": {}}


def _resolved_before(incident: dict, now: datetime, older_than_days: int) -> bool:
    try:
        resolved_at = datetime.fromisoformat(incident.get("resolved_at", "").replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return False
    return (resolved_at.tzinfo is not None
            and (now - resolved_at).total_seconds() > older_than_days * 86400)


def _archive(ledger: Path, state: dict, older_than_days: int, *,
             all_resolved: bool = False, dry_run: bool = False, keep_id: str | None = None) -> dict:
    incidents = state["incidents"]
    now = datetime.now(timezone.utc)
    selected = {
        incident_id: incident for incident_id, incident in incidents.items()
        if incident_id != keep_id and incident.get("status") == "resolved"
        and (all_resolved or _resolved_before(incident, now, older_than_days))
    }
    archive_path = None
    if selected:
        archive_dir = ledger.parent / "archive"
        stamp = now.strftime("%Y%m%dT%H%M%S.%fZ")
        archive_path = archive_dir / f"rsi-incidents-{stamp}-{uuid.uuid4().hex}.json"
        if not dry_run:
            archive_dir.mkdir(exist_ok=True)
            _save(archive_path, {"version": state.get("version", 1), "archived_at": now.isoformat(),
                                 "incidents": selected})
            # Make the archive durable before removing rows from the active ledger.
            for directory in (archive_dir, ledger.parent):
                fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            remaining = {key: incident for key, incident in incidents.items() if key not in selected}
            _save(ledger, {**state, "incidents": remaining})
            state["incidents"] = remaining
    return {"archived_count": len(selected),
            "remaining_open_count": sum(incident.get("status") == "open" for incident in incidents.values()),
            "archive_path": str(archive_path) if archive_path else None,
            "dry_run": dry_run}


def archive(older_than_days: int = 7, *, all_resolved: bool = False, dry_run: bool = False) -> dict:
    """Move resolved incidents to a runtime archive, or preview an atomic ledger snapshot."""
    if older_than_days < 0:
        raise ValueError("--older-than-days must be non-negative")
    ledger = _RUNTIME / "rsi-incidents.json"
    if dry_run:
        return _archive(ledger, _read_state(ledger), older_than_days, all_resolved=all_resolved, dry_run=True)
    _RUNTIME.mkdir(parents=True, exist_ok=True)
    with (_RUNTIME / "rsi-incidents.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _archive(ledger, _read_state(ledger), older_than_days, all_resolved=all_resolved)


def _touch_new_marker(incident_id: str, stamp: str) -> None:
    """Dispatch trigger: rewritten only when an incident is newly opened, never on count/last_seen bumps.

    ai-prsi-rsi-dispatch.path watches this file instead of the ledger, which health-spider
    re-observations rewrite every ~25s.
    """
    marker = _RUNTIME / "rsi-incidents.new"
    with tempfile.NamedTemporaryFile(mode="w", dir=_RUNTIME, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            json.dump({"id": incident_id, "ts": stamp}, handle)
            handle.flush()
            os.replace(temporary, marker)
        finally:
            temporary.unlink(missing_ok=True)


def failure(agent: str, subject: str, producer: str, path: str, authority: str,
            os_error: str, *, severity: str = "medium", root_fix: str = "",
            workaround: str = "") -> str:
    """Register one failure; workarounds require an explicit root-fix plan."""
    if workaround and not root_fix:
        raise ValueError("--workaround requires --root-fix")
    if severity not in {"low", "medium", "high", "critical"}:
        raise ValueError("severity must be low, medium, high or critical")
    agent, subject, producer, path, authority, os_error, root_fix, workaround = map(
        _clean, (agent, subject, producer, path, authority, os_error, root_fix, workaround))
    stamp = _now()
    # Subject is a run identifier, not part of the failure identity.
    identity = json.dumps([producer, path, authority, os_error], separators=(",", ":"))
    slug = hashlib.sha256(identity.encode()).hexdigest()[:24]
    line = (
        f"\n[OPEN] rsi-{slug} — {producer} failure in {subject}. "
        f"Root cause evidence: producer={producer}; path={path}; authority={authority}; "
        f"os_error={os_error}. Detected={stamp}.\n"
        f"  Severity: {severity}\n"
        f"  Action: {root_fix or 'investigate producer/path/authority before changing behavior'}\n"
        f"  File: {path}\n"
    )
    _RUNTIME.mkdir(parents=True, exist_ok=True)
    ledger = _RUNTIME / "rsi-incidents.json"
    with (_RUNTIME / "rsi-incidents.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = _read_state(ledger)
        if len(state["incidents"]) >= _ARCHIVE_THRESHOLD:
            _archive(ledger, state, 14, keep_id=slug)
        incidents = state["incidents"]
        previous = incidents.get(slug)
        if previous is None and len(incidents) >= _INCIDENT_CAPACITY:
            raise ValueError(f"RSI incident capacity reached ({_INCIDENT_CAPACITY}); "
                             "archive resolved evidence explicitly")
        incident = dict(previous or {})
        incident.update(id=slug, producer=producer, path=path, authority=authority,
                        error=os_error, root_fix=root_fix, status="open", agent=agent,
                        subject=subject, severity=severity, last_seen=stamp,
                        first_seen=incident.get("first_seen", stamp),
                        count=incident.get("count", 0) + 1)
        incidents[slug] = incident
        _save(ledger, state)
        if previous is None or previous.get("status") != "open":
            _touch_new_marker(slug, stamp)
        if not incident.get("backlog_written") or (previous and previous.get("status") == "resolved"):
            _append(_BACKLOG, line)
            incident["backlog_written"] = True
            _save(ledger, state)
        if workaround and (previous is None or previous.get("workaround") != workaround):
            _append(_WORKAROUNDS, (
            f"\n- {stamp} [{slug}] Workaround used: {workaround}. "
            f"Root fix tracked: {root_fix}. Producer={producer}; path={path}; authority={authority}.\n"
            ))
            incident["workaround"] = workaround
            _save(ledger, state)
    _event(agent, "rsi.failure", {
        "producer": producer, "path": path, "authority": authority,
        "os_error": os_error[:500], "severity": severity,
        "root_fix": root_fix[:500], "workaround": workaround[:500],
    }, subject)
    return slug


def resolve(incident_id: str, root_cause: str, regression: str, validation: str,
            *, only_if_last_seen_before: str = "") -> bool:
    """Resolve one incident. With only_if_last_seen_before, resolve only a still-open incident
    not seen since that timestamp (checked under the ledger lock) and return False otherwise."""
    if not all(value.strip() for value in (root_cause, regression, validation)):
        raise ValueError("resolution requires root cause, regression and validation evidence")
    ledger = _RUNTIME / "rsi-incidents.json"
    with (_RUNTIME / "rsi-incidents.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(rsi_paths.read_ledger_text(ledger, _REPO_ROOT))
        incident = state["incidents"][incident_id]
        if only_if_last_seen_before and (
                incident.get("status") != "open"
                or str(incident.get("last_seen", "")) >= only_if_last_seen_before):
            return False
        incident.update(status="resolved", resolved_at=_now(),
                        resolution=dict(zip(("root_cause", "regression", "validation"),
                                            map(_clean, (root_cause, regression, validation)))))
        _save(ledger, state)
        _close_backlog_line(incident_id, validation)
    return True


AUTO_RESOLVE_PRODUCER_PREFIX = "health-spider:"


def auto_resolve_enabled() -> bool:
    return os.environ.get("RSI_AUTO_RESOLVE", "1").strip().lower() not in {"0", "false", "no", "off"}


def resolve_cleared(producer: str, matches, check_id: str, observed_at: str, by: str) -> list[str]:
    """Close open incidents of a health-check producer whose symptom the same check now reports clear.

    Callers must invoke this only after the check ran and passed; `observed_at` is when that run
    started, so an incident seen at or after it (still failing, or re-raised) stays open.
    `matches(incident) -> bool` narrows which of the producer's incidents this check covers.
    Kill switch: RSI_AUTO_RESOLVE=0. Scoped to health-spider producers (transient probe symptoms).
    """
    if not producer.startswith(AUTO_RESOLVE_PRODUCER_PREFIX):
        raise ValueError(f"auto-resolve is limited to {AUTO_RESOLVE_PRODUCER_PREFIX}* producers")
    if not auto_resolve_enabled():
        return []
    try:
        state = json.loads(rsi_paths.read_ledger_text(_RUNTIME / "rsi-incidents.json", _REPO_ROOT))
        candidates = [dict(i) for i in state["incidents"].values()
                      if isinstance(i, dict) and i.get("status") == "open" and i.get("producer") == producer]
    except (OSError, ValueError, KeyError):
        return []
    done: list[str] = []
    for incident in candidates:
        try:
            if not matches(incident):
                continue
            if resolve(incident["id"],
                       f"transient symptom no longer present ({producer})",
                       "recurrence of the symptom re-opens this incident via failure()",
                       f"symptom cleared: {check_id} passed at {observed_at}; auto-resolved by {by}",
                       only_if_last_seen_before=observed_at):
                done.append(incident["id"])
        except (OSError, ValueError, KeyError):
            continue
    return done


def _close_backlog_line(incident_id: str, evidence: str = "") -> None:
    """Append a `[DONE]` closure line for an open `rsi-<id>` backlog entry (no-op if absent/closed).

    Append-only on purpose: the sweep unit can write the backlog file but not its directory
    (no temp+rename), and the nrs checkout preflight tolerates only pure appends to this file.
    """
    try:
        text = _BACKLOG.read_text(encoding="utf-8")
    except OSError:
        return
    if f"[OPEN] rsi-{incident_id} " not in text:
        return
    if re.search(rf"^\[DONE(?: [0-9-]+)?\] rsi-{re.escape(incident_id)} ", text, re.MULTILINE):
        return
    evidence = _clean(evidence)[:160]
    line = (f"[DONE] rsi-{incident_id} — resolved {_now()[:10]}: {evidence} — ledger status=resolved\n")
    prefix = "" if text.endswith("\n") else "\n"
    with _BACKLOG.open("a", encoding="utf-8") as handle:
        handle.write(prefix + line)


def annotate(incident_id: str, note: str) -> None:
    """Attach a bounded operator/steward note without changing incident status."""
    if not note.strip():
        raise ValueError("note must not be empty")
    ledger = _RUNTIME / "rsi-incidents.json"
    with (_RUNTIME / "rsi-incidents.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(rsi_paths.read_ledger_text(ledger, _REPO_ROOT))
        state["incidents"][incident_id]["note"] = _clean(note)
        _save(ledger, state)


def complete(agent: str, subject: str, evidence: str = "") -> None:
    _event(agent, "rsi.complete", {"evidence": evidence[:500]}, subject)


def main() -> int:
    parser = argparse.ArgumentParser(description="Record durable RSI lifecycle evidence")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("check")
    p = sub.add_parser("start")
    p.add_argument("--agent", required=True); p.add_argument("--subject", required=True)
    p.add_argument("--objective", default="")
    p = sub.add_parser("failure")
    for name in ("agent", "subject", "producer", "path", "authority", "os-error"):
        p.add_argument("--" + name, required=True)
    p.add_argument("--severity", default="medium"); p.add_argument("--root-fix", default="")
    p.add_argument("--workaround", default="")
    p = sub.add_parser("complete")
    p.add_argument("--agent", required=True); p.add_argument("--subject", required=True)
    p.add_argument("--evidence", default="")
    p = sub.add_parser("resolve")
    for name in ("id", "root-cause", "regression", "validation"):
        p.add_argument("--" + name, required=True)
    args = parser.parse_args()
    if args.command == "check":
        ok, detail = check(); print(detail); return 0 if ok else 1
    if args.command == "start": start(args.agent, args.subject, args.objective); return 0
    if args.command == "complete": complete(args.agent, args.subject, args.evidence); return 0
    try:
        if args.command == "resolve":
            resolve(args.id, args.root_cause, args.regression, args.validation)
            return 0
        failure(args.agent, args.subject, args.producer, args.path, args.authority,
                args.os_error, severity=args.severity, root_fix=args.root_fix,
                workaround=args.workaround)
    except (ValueError, OSError, KeyError) as exc:
        print(str(exc), file=sys.stderr); return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
