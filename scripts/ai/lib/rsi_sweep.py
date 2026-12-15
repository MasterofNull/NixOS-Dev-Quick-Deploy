"""Observation-only RSI sweep: ingest persistent signals into the incident ledger.

Every adapter returns (state, findings, detail).  state is "ok", "findings" or
"unknown"; a missing/stale/unreadable source is "unknown" and is never reported
as healthy.  Findings go through rsi_lifecycle.failure so identity/dedupe is
shared with every other entrypoint.  The sweep never starts a repair, a unit or
a model call.
"""
from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from delegation_dir import resolve_delegation_dir

_REPO = Path(__file__).resolve().parents[3]
AGENT = "rsi-steward"
QA_PROGRESS = Path(os.getenv("AQ_QA_PROGRESS_JSONL") or _REPO / ".agent" / "qa" / "latest-progress.jsonl")
QA_MAX_AGE_S = int(os.getenv("RSI_SWEEP_QA_MAX_AGE_S", str(6 * 3600)))
CODE_SCANNING_REFRESH_S = int(os.getenv("RSI_SWEEP_CODE_SCANNING_REFRESH_S", "3600"))
CODE_SCANNING_MAX_AGE_S = int(os.getenv("RSI_SWEEP_CODE_SCANNING_MAX_AGE_S", str(48 * 3600)))
_TAIL_BYTES = 1 << 20


_LANDING_FAILURE_KINDS = (
    "tier0_failed", "review_exhausted", "review_negative", "ci_checks_failed", "ci_checks_timeout",
)
_LANDING_CI_KINDS = ("ci_checks_failed", "ci_checks_timeout")
_LANDING_TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_LANDING_ASCII = re.compile(r"[ -~]{1,255}")
_LANDING_HEAD = re.compile(r"[0-9a-f]{40}")


def _landing_branch_valid(branch):
    # Mirror check-ref-format --branch for literal names, without interpreting @{-n}.
    return (
        isinstance(branch, str)
        and _LANDING_ASCII.fullmatch(branch)
        and branch != "HEAD"
        and not branch.startswith("-")
        and not branch.endswith(".")
        and not re.search(r"[ ~^:?*\[\\]|\.\.|@\{", branch)
        and all(part and not part.startswith(".") and not part.endswith(".lock") for part in branch.split("/"))
    )


def _reject_json_constant(value):
    raise ValueError(value)


def _landing_failure_row(line):
    try:
        row = json.loads(line.decode("utf-8"), parse_constant=_reject_json_constant)
        if not isinstance(row, dict) or type(row.get("schema")) is not int or row["schema"] != 1:
            return None
        kind, head, at, pr = (row[key] for key in ("kind", "head_sha", "at", "pr"))
        if kind not in _LANDING_FAILURE_KINDS or not _LANDING_HEAD.fullmatch(head):
            return None
        if not _LANDING_TIMESTAMP.fullmatch(at):
            return None
        timestamp = datetime.fromisoformat(at[:-1]).replace(tzinfo=timezone.utc).timestamp()
        branch = None
        if pr is None:
            branch = row.get("branch")
            if not _landing_branch_valid(branch):
                return None
        elif type(pr) is not int or not 1 <= pr <= 2**31 - 1:
            return None
        checks = {None}
        if kind in _LANDING_CI_KINDS:
            raw_checks = row.get("checks")
            if not isinstance(raw_checks, list) or not raw_checks:
                return None
            checks = set()
            for check in raw_checks:
                name = check.get("name") if isinstance(check, dict) else None
                if not isinstance(name, str) or not _LANDING_ASCII.fullmatch(name) or name.strip() != name:
                    return None
                checks.add(name)
        return kind, head, at, timestamp, pr, branch, checks
    except (KeyError, TypeError, ValueError, RecursionError):
        return None


def observe_landing_failures(now):
    summary = {
        "status": "absent",
        "coverage": {
            "bytes_read": 0, "tail_limited": False, "leading_fragment": False,
            "trailing_fragment": False, "short_read": False,
        },
        "invalid_rows": 0, "stale_rows": 0, "future_rows": 0,
        "per_kind": dict.fromkeys(_LANDING_FAILURE_KINDS, 0),
        "groups": [], "omitted_groups": 0,
    }
    try:
        path = resolve_delegation_dir(_REPO / "scripts" / "ai") / "outputs" / "aq-land" / "failure-events.jsonl"
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except FileNotFoundError:
        return summary
    except (OSError, ValueError, SystemExit):
        summary["status"] = "unreadable"
        return summary

    try:
        snapshot = os.fstat(fd)
        if not stat.S_ISREG(snapshot.st_mode):
            summary["status"] = "unreadable"
            return summary
        if snapshot.st_size == 0:
            summary["status"] = "empty"
            return summary
        size = min(snapshot.st_size, _TAIL_BYTES)
        offset = snapshot.st_size - size
        data = os.pread(fd, size, offset)
    except OSError:
        summary["status"] = "unreadable"
        return summary
    finally:
        os.close(fd)

    summary["status"] = "read"
    coverage = summary["coverage"]
    coverage.update(
        bytes_read=len(data), tail_limited=offset > 0,
        leading_fragment=bool(offset and data and not data.startswith(b"\n")),
        trailing_fragment=bool(data and not data.endswith(b"\n")), short_read=len(data) < size,
    )
    rows = data.split(b"\n")
    # Remove the last fragment (or empty suffix) and the prefix up to the boundary LF.
    complete_rows = rows[1:-1] if offset else rows[:-1]
    groups = {}
    for line in complete_rows:
        row = _landing_failure_row(line)
        if row is None:
            summary["invalid_rows"] += 1
            continue
        kind, head, at, timestamp, pr, branch, checks = row
        if timestamp < now - 24 * 3600:
            summary["stale_rows"] += 1
            continue
        if timestamp > now:
            summary["future_rows"] += 1
            continue
        summary["per_kind"][kind] += 1
        for check in checks:
            key = (kind, head, pr, branch, check)
            count, latest_ts, latest_at = groups.get(key, (0, timestamp, at))
            if timestamp > latest_ts:
                latest_ts, latest_at = timestamp, at
            groups[key] = count + 1, latest_ts, latest_at

    ordered = sorted(groups, key=lambda key: (
        -groups[key][0], -groups[key][1], key[0], key[1], key[2] or 0, key[3] or "", key[4] or "",
    ))
    for key in ordered[:25]:
        kind, head, pr, branch, check = key
        count, _, latest_at = groups[key]
        summary["groups"].append(
            {"kind": kind, "head_sha": head, "pr": pr, "branch": branch, "check": check,
             "count": count, "latest_at": latest_at}
        )
    summary["omitted_groups"] = max(0, len(groups) - 25)
    return summary


class Findings(list):
    """Findings list that may carry `cleared(incident) -> evidence|None`.

    Set only when the source positively observed its subjects (state ok/findings); the sweep
    resolves an open incident only if `cleared` returns evidence.  Absent = never resolves.
    """
    cleared = None


def _with_cleared(findings, cleared):
    out = Findings(findings)
    out.cleared = cleared
    return out


def _iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def _unit_key(name: str) -> str:
    # Instance suffixes/hashes vary per run; identity is the unit template.
    return re.sub(r"@.*(?=\.)", "@*", name)


def adapter_failed_units(runner=None):
    run = runner or (lambda: subprocess.run(
        ["systemctl", "--failed", "--no-legend", "--plain", "--no-pager"],
        capture_output=True, text=True, timeout=15))
    try:
        r = run()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "unknown", [], f"systemctl unavailable: {exc}"
    if r.returncode != 0:
        return "unknown", [], f"systemctl exit {r.returncode}"
    findings = []
    for line in r.stdout.splitlines():
        parts = line.lstrip("●* \t").split()
        if parts and re.match(r"^[\w@:.\\-]+\.(service|timer|socket|mount|target)$", parts[0]):
            unit = _unit_key(parts[0])
            findings.append(dict(subject=f"failed-unit:{unit}", producer="systemd:failed-unit",
                                 path=unit, authority="systemd", os_error=f"unit {unit} in failed state",
                                 severity="medium", root_fix=f"journalctl -u {unit}; fix producer, then systemctl reset-failed"))
    live = {f["path"] for f in findings}

    def cleared(inc):
        if inc.get("producer") != "systemd:failed-unit" or inc.get("path") in live:
            return None
        return f"unit {inc.get('path')} no longer in systemctl --failed ({_iso(time.time())})"
    return ("findings" if findings else "ok"), _with_cleared(findings, cleared), f"{len(findings)} failed unit(s)"


DELEGATION_REGISTRY = Path(os.getenv("RSI_SWEEP_DELEGATION_REGISTRY") or _REPO / ".agents" / "delegation" / "registry.jsonl")
DELEGATION_WINDOW_S = int(os.getenv("RSI_SWEEP_DELEGATION_WINDOW_S", str(7 * 86400)))
ERROR_UNITS = os.getenv("RSI_SWEEP_ERROR_UNITS", "ai-hybrid-coordinator ai-aidb ai-switchboard command-center-dashboard-api").split()
ERROR_WINDOW_S = int(os.getenv("RSI_SWEEP_ERROR_WINDOW_S", "3600"))
ERROR_MIN_COUNT = int(os.getenv("RSI_SWEEP_ERROR_MIN_COUNT", "5"))
DELEGATION_LOG_ROOT = Path(os.getenv("DELEGATION_LOG_ROOT") or _REPO)
_LOG_MARKER_CLASSES = {"blocked", "quota", "skill-load-error"}
_LOG_TAIL_BYTES = 4096
_JOURNAL_MAX_BYTES = 4 << 20
_BAD_STATUSES = {"failed", "timeout", "orphaned", "stale", "failed_orphaned_no_output"}
_SKILL_RE = re.compile(r"failed to load skill\s+(\S+)", re.I)


def _parse_iso(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()


def _log_tail(output_file):
    """Return the log tail, or None when the file is missing/unreadable (distinct from an empty log)."""
    p = Path(output_file)
    if not p.is_absolute():
        p = DELEGATION_LOG_ROOT / p
    try:
        with p.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - _LOG_TAIL_BYTES))
            return fh.read().decode("utf-8", "replace")
    except OSError:
        return None


def _classify_delegation(rec, tail):
    """Return (class, detail) or None.  Log markers outrank the bare status."""
    status = str(rec.get("status") or "")
    if status == "cancelled":
        return None
    m = _SKILL_RE.search(tail)
    if m:
        return "skill-load-error", m.group(1).rstrip(".,;:'\")")
    if "usage limit" in tail.lower():
        return "quota", ""
    if status == "done":
        if any(ln.startswith("Blocked:") or "BLOCKED" in ln for ln in tail.splitlines()):
            return "blocked", ""
        return None
    if status in _BAD_STATUSES:
        return status, ""
    return None


def adapter_delegation_outcomes(registry=None, window_s=None, now=None):
    """Group recent delegation failures by (lane, class[, skill path]), not by run."""
    registry = Path(registry or DELEGATION_REGISTRY)
    window = DELEGATION_WINDOW_S if window_s is None else window_s
    now = now if now is not None else time.time()
    try:
        lines = registry.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return "unknown", [], f"delegation registry unavailable: {exc}"
    groups: dict[tuple, dict] = {}
    seen = 0
    unreadable: dict[str, int] = {}
    for line in lines:
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(rec, dict):
            continue
        ts = _parse_iso(rec.get("created"))
        if ts is None or now - ts > window:
            continue
        seen += 1
        tail = _log_tail(rec["output_file"]) if rec.get("output_file") else ""
        if tail is None:
            lane_u = str(rec.get("agent") or "unknown").strip().lower()
            unreadable[lane_u] = unreadable.get(lane_u, 0) + 1
            tail = ""
        cls = _classify_delegation(rec, tail)
        if not cls:
            continue
        lane = str(rec.get("agent") or "unknown").strip().lower()
        g = groups.setdefault((lane, cls[0], cls[1]), {"count": 0, "latest": 0, "id": ""})
        g["count"] += 1
        if ts >= g["latest"]:
            g["latest"], g["id"] = ts, str(rec.get("id") or "")
    findings = []
    for (lane, cls, extra), g in sorted(groups.items()):
        label = f"{cls}:{extra}" if extra else cls
        severity = "medium" if cls in ("quota", "skill-load-error") or g["count"] >= 3 else "low"
        findings.append(dict(
            subject=f"delegation:{lane}:{label}", producer=f"delegation:{lane}",
            path=extra or ".agents/delegation/registry.jsonl", authority=lane,
            # Identity is lane+class(+skill path); counts/run ids live in root_fix (refreshed each sighting).
            os_error=f"{lane} delegation class {label}", severity=severity,
            root_fix=f"{g['count']} run(s) in window; latest example .agents/delegation/outputs/{g['id']}.log; fix producer for class {cls}"))
    live = {f["subject"] for f in findings}

    def cleared(inc):
        if not str(inc.get("producer", "")).startswith("delegation:") or inc.get("subject") in live:
            return None
        parts = str(inc.get("subject", "")).split(":", 2)
        # Log-marker classes cannot be proven absent when any of the lane's in-window logs was unreadable.
        if len(parts) == 3 and parts[2].split(":")[0] in _LOG_MARKER_CLASSES and unreadable.get(parts[1]):
            return None
        return (f"delegation class {inc.get('subject')} had zero occurrences in the last {window}s "
                f"({seen} run(s) read from registry, {_iso(now)})")
    return ("findings" if findings else "ok"), _with_cleared(findings, cleared), f"{len(findings)} class(es) across {seen} recent run(s); {sum(unreadable.values())} unreadable log(s)"


_SIG_SUBS = [
    (re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:[.,]\d+)?(?:Z|[+-]\d\d:?\d\d)?"), ""),
    (re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F-]{4,}\b"), "<id>"),
    (re.compile(r"\b0x[0-9a-fA-F]+\b|\b(?=[0-9a-fA-F]*\d)(?=[0-9a-fA-F]*[a-fA-F])[0-9a-fA-F]{6,}\b"), "<hex>"),
    (re.compile(r"(?i)\b(request[_ -]?id|req[_ -]?id|trace[_ -]?id)\b[=:\s]*\S+"), r"\1=<id>"),
    (re.compile(r"\d+"), "<n>"),
]


def _error_signature(line):
    """Return a normalised signature for an error line, or None if it is not an error."""
    msg = None
    try:
        rec = json.loads(line)
    except json.JSONDecodeError:
        rec = None
    if isinstance(rec, dict):
        if str(rec.get("level", "")).lower() == "error":
            msg = str(rec.get("event") or rec.get("message") or rec.get("msg") or line)
    if msg is None:
        if not any(k in line for k in ("Traceback", "Permission denied", "EACCES")):
            return None
        msg = line
    for rx, repl in _SIG_SUBS:
        msg = rx.sub(repl, msg)
    return re.sub(r"\s+", " ", msg).strip()[:160] or None


def adapter_service_error_rate(runner=None, units=None, window_s=None, min_count=None):
    """Recurring error signatures in services that stay 'active' (journal, bounded)."""
    units = ERROR_UNITS if units is None else units
    window = ERROR_WINDOW_S if window_s is None else window_s
    threshold = ERROR_MIN_COUNT if min_count is None else min_count

    def default(unit):
        return subprocess.run(["journalctl", "-u", unit, "--since", f"-{window}s", "-o", "cat", "--no-pager"],
                              capture_output=True, text=True, timeout=30)
    run = runner or default
    findings, readable = [], 0
    for unit in units:
        try:
            r = run(unit)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return "unknown", [], f"journalctl unavailable: {exc}"
        if r.returncode != 0:
            return "unknown", [], f"journalctl exit {r.returncode} for {unit}"
        readable += 1
        counts: dict[str, list] = {}
        for line in (r.stdout or "")[-_JOURNAL_MAX_BYTES:].splitlines():
            sig = _error_signature(line.strip())
            if sig:
                entry = counts.setdefault(sig, [0, line.strip()])
                entry[0] += 1
        for sig, (n, example) in sorted(counts.items()):
            if n >= threshold:
                findings.append(dict(
                    subject=f"service-error:{unit}:{sig[:60]}", producer=f"journal:{unit}", path=unit,
                    authority="journald", os_error=f"recurring error in {unit}: {sig}",
                    severity="medium",
                    root_fix=f"{n} occurrence(s) in last {window}s; example: {example[:200]}; journalctl -u {unit}; fix producer"))
    live = {f["subject"] for f in findings}
    read_units = set(units)

    def cleared(inc):
        if (not str(inc.get("producer", "")).startswith("journal:") or inc.get("path") not in read_units
                or inc.get("subject") in live):
            return None
        return (f"journal of {inc.get('path')} read OK; signature below {threshold} occurrence(s) "
                f"in last {window}s ({_iso(time.time())})")
    return ("findings" if findings else "ok"), _with_cleared(findings, cleared), f"{len(findings)} recurring signature(s) in {readable} unit(s)"


def _default_alerts_path() -> Path:
    base = os.environ.get("AI_SECURITY_AUDIT_DIR") or str(Path.home() / ".local" / "share" / "nixos-ai-stack" / "security")
    return Path(base) / "github-code-scanning-alerts.json"


def _refresh_alerts_export(path, fetch=None):
    """Rewrite the export from GitHub (all states) atomically; AlertSourceError propagates."""
    intake = _load_intake()
    alerts = (fetch or (lambda: intake._fetch_alerts_from_github(state="")))()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(alerts), encoding="utf-8")
    os.replace(tmp, path)


def adapter_code_scanning(alerts_path=None, max_age_s=None, now=None, fetch=None):
    """Delegate planning to the existing intake (--dry-run); alerts come from its exported file.

    The export is a snapshot: past max age it says nothing about current alerts, so it is unknown.
    The default export is refreshed from GitHub when missing or older than the refresh interval;
    an explicit alerts_path is never refreshed.
    """
    refreshable = alerts_path is None
    alerts_path = alerts_path or _default_alerts_path()
    max_age = CODE_SCANNING_MAX_AGE_S if max_age_s is None else max_age_s
    if refreshable:
        try:
            export_age = (now if now is not None else time.time()) - Path(alerts_path).stat().st_mtime
        except OSError:
            export_age = None
        if export_age is None or export_age > CODE_SCANNING_REFRESH_S:
            try:
                _refresh_alerts_export(alerts_path, fetch)
            except (_load_intake().AlertSourceError, OSError):
                pass  # keep the stale/missing outcome below
            else:
                now = None  # the export is fresh now, whatever clock the caller passed
    try:
        age = (now if now is not None else time.time()) - Path(alerts_path).stat().st_mtime
    except OSError as exc:
        return "unknown", [], f"alerts export unavailable: {exc}"
    if age > max_age:
        return "unknown", [], f"alerts export stale ({int(age // 3600)}h > {max_age // 3600}h); refresh via refresh-hosted-code-scanning.sh"
    script = _REPO / "scripts" / "security" / "rsi-intake-code-scanning.py"
    cmd = [sys.executable, str(script), "--dry-run", "--alerts", str(alerts_path)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "unknown", [], f"intake failed: {exc}"
    if r.returncode != 0:
        return "unknown", [], f"alerts source unavailable: {r.stderr.strip()[:200]}"
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    try:
        planned = json.loads(lines[0]) if len(lines) > 1 else []
    except json.JSONDecodeError:
        return "unknown", [], "intake output not JSON"
    findings = [dict(subject=p["subject"], producer=f"github-code-scanning:{p['category']}",
                     path=p["manifest"], authority="trivy", os_error=p["os_error"],
                     severity=p["severity"], root_fix=p["root_fix"]) for p in planned]
    plan = {}

    def cleared(inc):
        if not plan:
            intake = _load_intake()
            try:
                plan["by_id"] = dict(plan_reconcile(intake._load_alerts(str(alerts_path)), _open_incidents(), intake))
            except intake.AlertSourceError:
                plan["by_id"] = {}
        ev = plan["by_id"].get(inc.get("id"))
        if ev is None:
            return None
        return f"code-scanning alerts closed upstream ({ev['alerts']} alerts, states {ev['states']}, analysis {ev['analysis']})"
    return ("findings" if findings else "ok"), _with_cleared(findings, cleared), f"{len(findings)} alert group(s)"


def adapter_qa_phase0(progress=None, max_age_s=None, now=None, health_monitor_json=None):
    """Read the latest aq-qa machine output; fallback to health-monitor JSON if stale or missing.

    Primary source: progress JSONL (aq-qa interactive output).
    Fallback: health-monitor JSON when progress is missing/stale.
    """
    progress = Path(progress or QA_PROGRESS)
    health_monitor_path = Path(health_monitor_json or (os.getenv("RSI_SWEEP_HEALTH_MONITOR_JSON") or
                                                       _REPO / ".agents" / "health-monitor" / "latest.json"))
    max_age = QA_MAX_AGE_S if max_age_s is None else max_age_s
    now = now if now is not None else time.time()

    progress_age = None
    progress_failed = False

    # Try primary source: progress JSONL
    try:
        progress_age = now - progress.stat().st_mtime
        if progress_age <= max_age:
            with progress.open("rb") as fh:
                fh.seek(0, os.SEEK_END)
                size = fh.tell()
                fh.seek(max(0, size - _TAIL_BYTES))
                data = fh.read().decode("utf-8", "replace")
            last: dict[str, dict] = {}
            for line in data.splitlines():
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue  # first line of a tail window may be cut
                if isinstance(rec, dict) and str(rec.get("check_id", "")).startswith("0."):
                    last[str(rec["check_id"])] = rec
            if last:
                findings = []
                for cid, rec in sorted(last.items()):
                    if rec.get("state") == "fail":
                        desc = str(rec.get("description") or "")[:120]
                        findings.append(dict(subject=f"aq-qa:{cid}", producer="aq-qa:phase0", path=f"aq-qa check {cid}",
                                             authority="aq-qa", os_error=f"phase-0 check {cid} failing: {desc}",
                                             severity="medium", root_fix=f"run aq-qa 0 --machine and fix check {cid} at its producer"))
                stamp = _iso(now - progress_age)

                def cleared(inc, last=last, stamp=stamp):
                    cid = str(inc.get("path", "")).removeprefix("aq-qa check ")
                    if inc.get("producer") != "aq-qa:phase0" or last.get(cid, {}).get("state") not in ("pass", "skip"):
                        return None
                    return f"phase-0 check {cid} passing in aq-qa progress run {stamp}"
                if findings:
                    return "findings", _with_cleared(findings, cleared), f"{len(findings)} failing phase-0 check(s) in {len(last)} seen (source: aq-qa progress)"
                unfinished = sorted(c for c, r in last.items() if r.get("state") not in ("pass", "skip"))
                if unfinished:
                    # No failure seen, but the run never reached a verdict for these checks: not evidence of health.
                    return "unknown", [], f"aq-qa run incomplete or unrecognised state for {len(unfinished)} check(s), e.g. {unfinished[0]}"
                return "ok", _with_cleared([], cleared), f"all {len(last)} phase-0 checks pass/skip (source: aq-qa progress)"
            # progress JSONL is fresh but has no phase-0 records; don't fall back
            return "unknown", [], "no phase-0 records in aq-qa output (empty, truncated or other phase)"
    except OSError:
        progress_failed = True

    # Fallback: health-monitor JSON (only if progress is stale or failed)
    try:
        monitor_age = now - health_monitor_path.stat().st_mtime
        if monitor_age <= max_age:
            monitor_data = json.loads(health_monitor_path.read_text())

            # Parse health-monitor JSON for phase "0"
            if not isinstance(monitor_data, dict):
                return "unknown", [], "health-monitor JSON malformed: not a dict"
            phase_results = monitor_data.get("phase_results", [])
            phase0 = next((p for p in phase_results if str(p.get("phase")) == "0"), None)
            if phase0 is None:
                return "unknown", [], "health-monitor JSON: no phase-0 entry found"

            findings = []
            for failure in phase0.get("failures", []):
                fid = str(failure.get("id") or "")
                label = str(failure.get("label") or "")[:120]
                if fid:
                    findings.append(dict(subject=f"aq-qa:{fid}", producer="aq-qa:phase0", path=f"aq-qa check {fid}",
                                         authority="aq-qa", os_error=f"phase-0 check {fid} failing: {label}",
                                         severity="medium", root_fix=f"run aq-qa 0 --machine and fix check {fid} at its producer"))

            returncode = phase0.get("returncode")
            total = phase0.get("total", 0)
            degraded = phase0.get("degraded", 0)
            status = str(phase0.get("status") or "")
            degraded_confidence = bool(phase0.get("degraded_confidence"))
            incomplete = (
                (isinstance(degraded, int) and not isinstance(degraded, bool) and degraded > 0)
                or status == "degraded"
                or degraded_confidence
            )
            failing = {str(fl.get("id") or "") for fl in phase0.get("failures", [])}
            stamp = _iso(now - monitor_age)

            def cleared(inc):
                if incomplete:
                    return None
                cid = str(inc.get("path", "")).removeprefix("aq-qa check ")
                if inc.get("producer") != "aq-qa:phase0" or cid in failing:
                    return None
                if returncode == 0 or (isinstance(total, int) and total > 0):
                    return f"phase-0 check {cid} passing in health-monitor JSON run {stamp}"
                return None

            if findings:
                return "findings", _with_cleared(findings, cleared), f"{len(findings)} failing phase-0 check(s) from health-monitor (source: health-monitor JSON)"

            if incomplete:
                return "unknown", [], f"health-monitor phase-0 incomplete (status={status or 'unknown'}, degraded={degraded}); cannot confirm recovery"

            if returncode == 0:
                return "ok", _with_cleared([], cleared), f"all {total} phase-0 checks pass/skip (source: health-monitor JSON)"

            return "unknown", [], f"health-monitor phase-0 returned {returncode} with no failures detail"
    except (OSError, json.JSONDecodeError):
        pass  # monitor unavailable or stale

    # Both sources failed or unavailable
    if progress_failed:
        return "unknown", [], "aq-qa output unavailable"
    if progress_age is not None and progress_age > max_age:
        return "unknown", [], f"aq-qa output stale ({int(progress_age)}s > {max_age}s)"
    return "unknown", [], "aq-qa output unavailable"


def adapter_payload_audit(runner=None):
    def default():
        return subprocess.run([sys.executable, str(_REPO / "scripts" / "ai" / "aq-payload-audit"), "--json"],
                              capture_output=True, text=True, timeout=60)
    try:
        r = (runner or default)()
        out = json.loads(r.stdout)
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        return "unknown", [], f"payload audit unavailable: {exc}"
    findings = []
    for f in out.get("findings", []):
        if f.get("severity") == "high":
            findings.append(dict(subject=f"payload-audit:{f.get('lane')}:{f.get('check_id')}",
                                 producer="aq-payload-audit", path=str(f.get("evidence_path") or "payload"),
                                 authority=str(f.get("lane") or "payload"),
                                 # Identity must be stable across sweeps: measurements vary every run, so they
                                 # live in root_fix (updated on each sighting), never in os_error.
                                 os_error=f"payload audit check {f.get('check_id')} high on lane {f.get('lane')}",
                                 severity="high",
                                 root_fix=f"{f.get('suggested_fix') or 'reduce payload'} (latest: measured {f.get('measured')} vs {f.get('threshold')})"))
    return ("findings" if findings else "ok"), findings, f"{len(findings)} high finding(s)"


# Timer-written reports only (latest + dated subdir); committed one-off reports in the parent dir are never a baseline.
CAPABILITY_REPORT_DIR = Path(os.getenv("RSI_SWEEP_CAPABILITY_REPORT_DIR") or _REPO / ".agents" / "reports" / "capability-audit")
CAPABILITY_MAX_AGE_S = int(os.getenv("RSI_SWEEP_CAPABILITY_MAX_AGE_S", str(2 * 86400)))
_CAP_RANK = {"ACTIVE": 0, "UNUSED-AVAILABLE": 1}  # any other class ranks worse (2)
_CAP_THRESHOLDS = (("UNDISCOVERABLE", 10), ("STALE-CLAIM", 0), ("BROKEN", 0))


def _cap_rank(cls):
    return _CAP_RANK.get(cls, 2)


def _cap_load(path):
    d = json.loads(Path(path).read_text())
    if not isinstance(d, dict) or "capabilities" not in d:
        raise ValueError("not a capability-audit report")
    return d


def adapter_capability_audit(report_dir=None, max_age_s=None, now=None):
    """Capability-class regressions between the latest and previous dated audit report."""
    rdir = Path(report_dir or CAPABILITY_REPORT_DIR)
    max_age = CAPABILITY_MAX_AGE_S if max_age_s is None else max_age_s
    now = time.time() if now is None else now
    latest_p = rdir / "latest.json"
    try:
        age = now - latest_p.stat().st_mtime
        latest = _cap_load(latest_p)
    except (OSError, ValueError) as exc:
        return "unknown", [], f"capability report unavailable: {exc}"
    if age > max_age:
        return "unknown", [], f"capability report stale ({int(age)}s > {max_age}s)"
    classes = {c["key"]: c.get("class") for c in latest.get("capabilities", []) if isinstance(c, dict) and "key" in c}
    totals = (latest.get("totals") or {}).get("by_class") or {}
    stamp = str(latest.get("generated_at") or "")
    previous = None
    for p in sorted(rdir.glob("20*.json"), reverse=True):
        try:
            d = _cap_load(p)
        except (OSError, ValueError):
            continue
        if str(d.get("generated_at") or "") < stamp:
            previous = d
            break
    # A different audit method makes class deltas meaningless; compare thresholds only.
    comparable = previous is not None and previous.get("audit_version") == latest.get("audit_version")
    findings = []
    if comparable:
        for c in previous.get("capabilities", []):
            key, old, new = c.get("key"), c.get("class"), classes.get(c.get("key"))
            if not key or new is None or new == old:
                continue
            worse = (old == "ACTIVE" or (old == "UNUSED-AVAILABLE" and _cap_rank(new) == 2) or new == "BROKEN")
            if not worse or _cap_rank(new) <= _cap_rank(old):
                continue
            findings.append(dict(
                subject=f"capability-audit:{key}", producer="capability-audit", path=key, authority="capability-audit",
                os_error=f"capability {key} regressed from {old}",
                severity="low" if new == "UNUSED-AVAILABLE" else "medium",
                root_fix=f"class {old} -> {new} (report {stamp}); run aq-capability-audit --json and inspect "
                         f"the capability evidence; restore wiring/discovery/usage"))
    for cls, limit in _CAP_THRESHOLDS:
        n = int(totals.get(cls, 0) or 0)
        if n > limit:
            findings.append(dict(
                subject=f"capability-audit:threshold:{cls}", producer="capability-audit", path=f"threshold:{cls}",
                authority="capability-audit", os_error=f"{cls} capabilities exceed {limit}",
                severity="medium",
                root_fix=f"{n} capabilities classed {cls} (limit {limit}, report {stamp}); see aq-capability-audit next_action"))

    def cleared(inc):
        if inc.get("producer") != "capability-audit":
            return None
        path = str(inc.get("path", ""))
        if path.startswith("threshold:"):
            cls = path.split(":", 1)[1]
            limit = dict(_CAP_THRESHOLDS).get(cls)
            n = int(totals.get(cls, 0) or 0)
            return f"{cls} count {n} <= {limit} in report {stamp}" if limit is not None and n <= limit else None
        m = re.match(r"^capability .* regressed from (\S+)$", str(inc.get("error", "")))
        now_cls = classes.get(path)
        if not m or now_cls is None or _cap_rank(now_cls) > _cap_rank(m.group(1)):
            return None
        return f"capability {path} restored to {now_cls} in report {stamp}"
    return ("findings" if findings else "ok"), _with_cleared(findings, cleared), \
        f"{len(findings)} regression/threshold finding(s); {len(classes)} capabilities, previous={'yes' if comparable else ('version-mismatch' if previous else 'none')}"


def adapter_osi_layers(probe_url=None, runner=None, timeout=5):
    """Inspect OSI 7-layer health state; findings emitted for failing layers.

    Layers:
      1: Hardware / GPU / APU / thermals
      2: Host OS / Kernel / systemd / AppArmor / bwrap
      3: Network / Sockets / Ports / Connectivity
      4: Transport / Coordination / routing
      5: State / Persistence / DB
      6: Cognitive / Inference / LLM slots
      7: Application / UX / Dashboard
    """
    url = probe_url or os.getenv(
        "RSI_SWEEP_OSI_HEALTH_URL",
        f"{os.getenv('DASHBOARD_URL', 'http://127.0.0.1:' + os.getenv('DASHBOARD_PORT', '8889')).rstrip('/')}/api/health/layered",
    )
    if runner is not None:
        try:
            res = runner()
            data = res if isinstance(res, dict) else json.loads(res)
        except Exception as exc:
            return "unknown", [], f"runner error: {exc}"
    else:
        import urllib.request
        try:
            proxy_handler = urllib.request.ProxyHandler({})
            opener = urllib.request.build_opener(proxy_handler)
            req = urllib.request.Request(url, headers={"User-Agent": "rsi-sweep-osi/1.0"})
            with opener.open(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            return "unknown", [], f"OSI layered endpoint unreachable: {exc}"

    if not isinstance(data, dict):
        return "unknown", [], "OSI layered health malformed: not a dict"

    if data.get("pending") is True:
        return "ok", [], "OSI layered checks pending"

    layers = data.get("layers")
    if not isinstance(layers, dict) or not layers:
        return "unknown", [], "OSI layered health response missing 'layers' object"

    findings = []
    failing_layer_ids = set()

    for layer_key, layer_val in sorted(layers.items(), key=lambda x: str(x[0])):
        if not isinstance(layer_val, dict):
            continue
        status = str(layer_val.get("status") or "").lower()
        if status in {"fail", "failed", "degraded", "down", "error", "unhealthy"}:
            failing_layer_ids.add(str(layer_key))
            layer_name = str(layer_val.get("name") or layer_key)
            reason = str(layer_val.get("reason") or layer_val.get("error") or status)
            findings.append(dict(
                subject=f"osi:layer:{layer_key}",
                producer="osi-layered:probe",
                path=f"osi:layer:{layer_key}",
                authority="osi-layers",
                os_error=f"OSI layer {layer_key} ({layer_name}) failed: {reason}",
                severity="high" if status in {"fail", "failed", "down"} else "medium",
                root_fix=f"Diagnose and recover OSI layer {layer_key} ({layer_name}) components",
            ))

    def cleared(inc):
        if inc.get("producer") != "osi-layered:probe":
            return None
        target_path = str(inc.get("path") or "")
        layer_match = re.search(r"osi:layer:(\w+)", target_path)
        if layer_match and layer_match.group(1) not in failing_layer_ids:
            return f"OSI layer {layer_match.group(1)} recovered ({_iso(time.time())})"
        if not failing_layer_ids:
            return f"All OSI layers recovered ({_iso(time.time())})"
        return None

    if findings:
        return "findings", _with_cleared(findings, cleared), f"{len(findings)} failing OSI layer(s)"
    return "ok", _with_cleared([], cleared), "all OSI layers healthy"


def adapter_attention_queue(attention_file=None):
    """Ingest unresolved high/critical alerts from ATTENTION.json into RSI ledger."""
    queue_path = Path(attention_file or (os.getenv("ATTENTION_QUEUE_FILE") or _REPO / ".agents" / "attention" / "ATTENTION.json"))
    if not queue_path.exists():
        return "ok", [], "attention queue empty/absent"
    try:
        data = json.loads(queue_path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        return "unknown", [], f"unreadable attention queue: {exc}"

    alerts = data.get("alerts") if isinstance(data, dict) else []
    if not isinstance(alerts, list):
        return "unknown", [], "attention queue malformed"

    findings = []
    active_alert_ids = set()

    for alert in alerts:
        if not isinstance(alert, dict):
            continue
        status = alert.get("status")
        severity = str(alert.get("severity") or "").lower()
        if status in {"pending", "triaged"} and severity in {"high", "critical"}:
            aid = str(alert.get("id") or "")
            if not aid:
                continue
            active_alert_ids.add(aid)
            src = str(alert.get("source") or "attention-queue")
            title = str(alert.get("title") or "unspecified alert")
            detail = str(alert.get("detail") or "")[:200]
            action = str(alert.get("proposed_action") or "Review and resolve attention queue alert")
            findings.append(dict(
                subject=f"attention:{aid}",
                producer=f"attention-queue:{src}",
                path=f"attention:{aid}",
                authority="attention-queue",
                os_error=f"[{src}] {title}: {detail}",
                severity="critical" if severity == "critical" else "high",
                root_fix=action,
            ))

    def cleared(inc):
        if not str(inc.get("producer", "")).startswith("attention-queue:"):
            return None
        target_path = str(inc.get("path") or "")
        aid = target_path.removeprefix("attention:")
        if aid and aid not in active_alert_ids:
            return f"attention alert {aid} resolved in attention queue ({_iso(time.time())})"
        return None

    if findings:
        return "findings", _with_cleared(findings, cleared), f"{len(findings)} unresolved high/critical attention alert(s)"
    return "ok", _with_cleared([], cleared), "no unresolved high/critical attention alerts"


CONTEXT_USAGE_WINDOW_S = int(os.getenv("RSI_SWEEP_CONTEXT_WINDOW_S", str(2 * 86400)))
CONTEXT_USAGE_BUDGET = int(os.getenv("RSI_SWEEP_CONTEXT_BUDGET", "50000"))
CONTEXT_USAGE_MIN_REQUESTS = int(os.getenv("RSI_SWEEP_CONTEXT_MIN_REQUESTS", "25"))
_CONTEXT_TAIL_BYTES = 8 << 20


def _claude_project_dirs(projects_root=None):
    root = Path(projects_root or Path.home() / ".claude" / "projects")
    slug = str(_REPO).replace("/", "-")
    return sorted(p for p in root.glob(slug + "*") if p.is_dir())


def adapter_context_usage(projects_root=None, window_s=None, now=None, budget=None, min_requests=None):
    """Flag recent Claude transcripts (subagents included) whose median input growth over their first request exceeds the budget."""
    import statistics
    from importlib.machinery import SourceFileLoader
    import importlib.util
    now = time.time() if now is None else now
    window_s = CONTEXT_USAGE_WINDOW_S if window_s is None else window_s
    budget = CONTEXT_USAGE_BUDGET if budget is None else budget
    min_requests = CONTEXT_USAGE_MIN_REQUESTS if min_requests is None else min_requests
    try:
        loader = SourceFileLoader("aq_session_compact", str(_REPO / "scripts" / "ai" / "aq-session-compact"))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        assert spec is not None
        compact = importlib.util.module_from_spec(spec)
        loader.exec_module(compact)
        files = [f for d in _claude_project_dirs(projects_root) for f in d.rglob("*.jsonl")
                 if not f.is_symlink() and now - f.stat().st_mtime <= window_s]
    except Exception as exc:
        return "unknown", [], f"transcripts unreadable: {type(exc).__name__}"
    findings, unreadable, live = [], 0, set()
    for f in files:
        series = compact.claude_usage_series(f, _CONTEXT_TAIL_BYTES)
        if series is None:
            unreadable += 1
            continue
        if len(series) <= min_requests:
            continue
        # growth over the stream's own first request: the fixed ~55k prompt/tools baseline is not waste
        median = int(statistics.median(x - series[0] for x in series))
        if median > budget:
            subject = f"context-usage:{f.stem}"
            live.add(subject)
            findings.append(dict(subject=subject, producer="claude:context-usage", path=subject, authority="claude-transcript",
                                 os_error=f"median input growth {median // 1000}k tokens/request over first request, {len(series)} requests, exceeds {budget // 1000}k budget (Rule 22)",
                                 severity="medium", root_fix="compact at the budget (/compact) or hand off; the usage-guard hook warns, the agent must act"))
    if unreadable and not findings:
        return "unknown", [], f"{unreadable} of {len(files)} transcript(s) unreadable"

    def cleared(inc):
        if inc.get("producer") != "claude:context-usage" or inc.get("path") in live:
            return None
        return f"{inc.get('path')} no longer over budget or outside the {window_s // 3600}h window ({_iso(time.time())})"
    detail = f"{len(findings)} over-budget stream(s) of {len(files)} recent transcript(s)"
    return ("findings" if findings else "ok"), _with_cleared(findings, cleared), detail


_INTAKE = None


def _load_intake():
    global _INTAKE  # one module instance, so AlertSourceError identity holds across callers
    if _INTAKE is not None:
        return _INTAKE
    import importlib.util
    from importlib.machinery import SourceFileLoader
    path = _REPO / "scripts" / "security" / "rsi-intake-code-scanning.py"
    loader = SourceFileLoader("rsi_intake_code_scanning", str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    _INTAKE = module
    return module


def _alert_key(alert, intake):
    recent = alert.get("most_recent_instance") or {}
    parsed = intake._parse_alert_message((recent.get("message") or {}).get("text", ""))
    category = recent.get("category") or "unknown"
    return (f"github-code-scanning:{category}", parsed.get("package", "unknown"), parsed.get("installed", "unknown"))


def plan_reconcile(alerts, incidents, intake=None):
    """Return [(incident_id, evidence)] for open code-scanning incidents with positive closure proof.

    Positive proof = at least one alert for the incident's (category, package, installed) exists in
    the API data and every such alert is fixed/dismissed.  No matching alerts = no evidence = open.
    """
    intake = intake or _load_intake()
    by_key: dict[tuple, list] = {}
    for alert in alerts:
        if isinstance(alert, dict):
            by_key.setdefault(_alert_key(alert, intake), []).append(alert)
    plan = []
    for iid, inc in sorted(incidents.items()):
        if not isinstance(inc, dict) or inc.get("status") != "open":
            continue
        if not str(inc.get("producer", "")).startswith("github-code-scanning:"):
            continue
        error = str(inc.get("error", ""))
        m = re.match(r"^(\S+) (\S+) vulnerable", error)
        if not m:
            continue
        matched = by_key.get((inc["producer"], m.group(1), m.group(2)), [])
        if not matched or any(a.get("state") not in ("fixed", "dismissed") for a in matched):
            continue
        stamps = sorted(str(a.get("fixed_at") or a.get("dismissed_at") or "") for a in matched)
        commit = ((matched[0].get("most_recent_instance") or {}).get("commit_sha") or "")[:12]
        plan.append((iid, {"alerts": len(matched), "analysis": commit or (stamps[-1][:10] if stamps and stamps[-1] else "unknown"),
                           "states": sorted({a["state"] for a in matched})}))
    return plan


def reconcile(alerts=None, dry_run=False, as_json=False) -> int:
    """Resolve code-scanning incidents whose alerts are all closed upstream; unknown source = no change."""
    os.environ.pop("REDIS_URL", None)
    import rsi_lifecycle
    intake = _load_intake()
    if alerts is None:
        try:
            alerts = intake._fetch_alerts_from_github(state="")
        except intake.AlertSourceError as exc:
            print(json.dumps({"state": "unknown", "error": str(exc)}) if as_json else f"UNKNOWN: {exc}")
            return 2
    ledger = rsi_lifecycle._RUNTIME / "rsi-incidents.json"
    try:
        incidents = json.loads(rsi_lifecycle.rsi_paths.read_ledger_text(ledger)).get("incidents", {})
    except (OSError, json.JSONDecodeError) as exc:
        print(f"UNKNOWN: incident ledger unreadable: {exc}", file=sys.stderr)
        return 2
    plan = plan_reconcile(alerts, incidents, intake)
    resolved = []
    for iid, ev in plan:
        if not dry_run:
            rsi_lifecycle.resolve(
                iid,
                f"upstream fix verified: code-scanning alerts closed ({ev['alerts']} alerts, analysis {ev['analysis']})",
                "trivy rescan", "alert state fixed")
        resolved.append({"id": iid, **ev})
    summary = {"dry_run": dry_run, "resolved": resolved, "alerts_seen": len(alerts)}
    print(json.dumps(summary, sort_keys=True) if as_json else
          f"reconcile: {len(resolved)} incident(s) {'would resolve' if dry_run else 'resolved'} from {len(alerts)} alerts")
    return 0


def _open_incidents():
    import rsi_lifecycle
    try:
        incidents = json.loads(rsi_lifecycle.rsi_paths.read_ledger_text(rsi_lifecycle._RUNTIME / "rsi-incidents.json")).get("incidents", {})
    except (OSError, json.JSONDecodeError):
        return {}
    return {k: v for k, v in incidents.items() if isinstance(v, dict)}


def run(dry_run=False, as_json=False, adapters=None) -> int:
    started_at = time.time()
    os.environ.pop("REDIS_URL", None)
    import rsi_lifecycle
    adapters = adapters or {
        "failed-units": adapter_failed_units, "code-scanning": adapter_code_scanning,
        "aq-qa-phase0": adapter_qa_phase0, "payload-audit": adapter_payload_audit,
        "delegation-outcomes": adapter_delegation_outcomes, "service-error-rate": adapter_service_error_rate,
        "capability-audit": adapter_capability_audit,
        "osi-layers": adapter_osi_layers, "attention-queue": adapter_attention_queue,
        "context-usage": adapter_context_usage}
    report = {}
    recorded = 0
    resolved = []
    resolve_errors = []
    open_incidents = _open_incidents()
    for name, fn in adapters.items():
        try:
            state, findings, detail = fn()
        except Exception as exc:  # an adapter bug must read as unknown, never healthy
            state, findings, detail = "unknown", [], f"adapter error: {type(exc).__name__}: {exc}"
        ids = []
        for f in findings:
            if dry_run:
                continue
            try:
                ids.append(rsi_lifecycle.failure(AGENT, f["subject"], f["producer"], f["path"], f["authority"],
                                                 f["os_error"], severity=f["severity"], root_fix=f["root_fix"]))
            except Exception as exc:  # one failed record must not abort the other sources
                resolve_errors.append({"id": f.get("subject", ""), "source": name,
                                       "error": f"record: {type(exc).__name__}: {exc}"})
        recorded += len(ids)
        cleared = getattr(findings, "cleared", None)
        if state in ("ok", "findings") and cleared:
            live = {rsi_lifecycle._clean(f["producer"]) + "\0" + rsi_lifecycle._clean(f["path"]) + "\0" +
                    rsi_lifecycle._clean(f["authority"]) + "\0" + rsi_lifecycle._clean(f["os_error"]) for f in findings}
            for iid, inc in sorted(open_incidents.items()):
                if inc.get("status") != "open" or iid in {r["id"] for r in resolved}:
                    continue
                if "\0".join(str(inc.get(k, "")) for k in ("producer", "path", "authority", "error")) in live:
                    continue
                evidence = cleared(inc)
                if not evidence:
                    continue
                if not dry_run:
                    try:
                        rsi_lifecycle.resolve(iid, f"condition cleared on re-observation: {evidence}",
                                              f"rsi-sweep {name} adapter", evidence)
                    except Exception as exc:  # isolate: keep sweeping remaining incidents/sources
                        resolve_errors.append({"id": iid, "source": name,
                                               "error": f"{type(exc).__name__}: {exc}"})
                        continue
                resolved.append({"id": iid, "source": name, "evidence": evidence})
        report[name] = {"state": state, "findings": len(findings), "detail": detail}
    summary = {"dry_run": dry_run, "recorded": recorded, "resolved": resolved, "resolve_errors": resolve_errors, "sources": report,
               "unknown": sorted(k for k, v in report.items() if v["state"] == "unknown"),
               "healthy_sources": sorted(k for k, v in report.items() if v["state"] == "ok")}
    # Healthy only when every source positively reported ok; unknown and findings both deny it.
    summary["healthy"] = bool(report) and len(summary["healthy_sources"]) == len(report)
    summary["observations"] = {"landing_failures": observe_landing_failures(started_at)}
    if as_json:
        print(json.dumps(summary, sort_keys=True))
    else:
        for name, v in report.items():
            print(f"{name}: {v['state']} ({v['detail']})")
        for r in resolved:
            print(f"resolved {r['id']} ({r['source']}): {r['evidence']}")
        print(f"recorded={recorded} resolved={len(resolved)} dry_run={dry_run} healthy={summary['healthy']} unknown={summary['unknown']}")
        for e in resolve_errors:
            print(f"resolve-error {e['id']} ({e['source']}): {e['error']}")
    # Non-zero so the unit shows the failure even though the sweep ran to completion.
    return 1 if resolve_errors else 0
