#!/usr/bin/env python3
"""aq-qa check 0.10.72: factory CI runners (aq.factory.runner).

Single implementation shared by harness_qa phase 0 (canonical) and the bash _aq-qa-bash
fallback (which calls this file's CLI), so the two paths cannot diverge.

Expected runners come from the declarative list the Nix module writes to
/etc/aq-factory/runner-instances (one instance name per line). Zero configured = disabled (SKIP);
a configured instance whose unit is missing, inactive, or not connected is a FAIL.

"Connected" is read from the unit journal ("Listening for Jobs" after the last registration
error), so no GitHub token or API call is needed. If the journal is unreadable or inconclusive
the result is SKIP prefixed "WARN unverified" (never PASS).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys

CHECK_ID = "0.10.72"
DEFAULT_INSTANCES_FILE = "/etc/aq-factory/runner-instances"
NAME_RE = re.compile(r"[a-z][a-z0-9-]{0,24}")
# Sandbox SKIP is reserved for explicit permission errors; bus/transport failures are real discovery failures.
DENIED_RE = re.compile(
    r"\bEACCES\b|\bEPERM\b|permission denied|access denied|operation not permitted|"
    r"interactive authentication required", re.I)
# The runner writes whole-message status records, optionally prefixed with "YYYY-MM-DD HH:MM:SSZ: ".
# Only a complete record counts as connected, and any row containing a failure marker is never connected
# (so "Failed to connect; retrying before Listening for Jobs" is down, not up).
CONNECTED_RE = re.compile(
    r"^(?:\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}Z?: )?(?:Listening for Jobs|Runner reconnected)\.?\s*$", re.I)
# Failure markers count only at the start of the status record (same optional timestamp prefix), never
# inside free text such as a job name ("Running job: Unauthorized-access-audit").
DISCONNECTED_RE = re.compile(
    r"^(?:\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}Z?: )?(?:Runner connect error|Failed to connect|"
    r"Runner registration (?:failed|has been deleted)|Http response code: (?:401|403|404)|Unauthorized|"
    r"Session .*conflict)",
    re.I,
)

# (status, id, description, reason)
Result = tuple[str, str, str, str]


def _run(argv: list[str]) -> tuple[int, str]:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, f"{type(exc).__name__}: {exc}"
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def _denied(rc: int, out: str, unit: str) -> bool:
    # Only a failed command's diagnostics can be a sandbox denial; successful output (unit listings)
    # may legitimately contain "eperm" in an instance name, which is also stripped from failures.
    return rc != 0 and bool(DENIED_RE.search(out.replace(unit, "")))


def read_instances(path: str) -> tuple[list[str] | None, str]:
    """Return (names, error). names is None when the file does not exist."""
    try:
        with open(path, encoding="utf-8") as fh:
            lines = [line.strip() for line in fh if line.strip()]
    except FileNotFoundError:
        return None, ""
    except OSError as exc:
        return [], f"cannot read {path}: {exc}"
    bad = [n for n in lines if not NAME_RE.fullmatch(n)]
    if bad:
        return [], f"invalid instance name(s) in {path}: {', '.join(bad)[:120]}"
    return lines, ""


def evaluate(instances_file: str | None = None, systemctl: str | None = None,
             journalctl: str | None = None) -> list[Result]:
    instances_file = instances_file or os.environ.get("AQ_FACTORY_RUNNER_INSTANCES_FILE", DEFAULT_INSTANCES_FILE)
    systemctl = systemctl or os.environ.get("AQ_FACTORY_SYSTEMCTL", "systemctl")
    journalctl = journalctl or os.environ.get("AQ_FACTORY_JOURNALCTL", "journalctl")
    desc = "factory CI runner"
    names, err = read_instances(instances_file)
    if err:
        return [("FAIL", CHECK_ID, desc, err)]
    if not names:
        return [("SKIP", CHECK_ID, desc, "aq.factory.runner disabled on this host (no configured instances)")]

    results: list[Result] = []
    for name in names:
        unit = f"github-runner-{name}.service"
        rid = f"{CHECK_ID}:{name}"

        rc, out = _run([systemctl, "list-unit-files", unit, "--no-legend"])
        if _denied(rc, out, unit):
            results.append(("SKIP", rid, f"{desc} unit {unit} installed", "systemd probe denied in current sandbox"))
            continue
        listed = rc == 0 and any(row.split()[:1] == [unit] for row in out.splitlines())
        if not listed:
            if rc in (0, 1) and unit not in out:
                reason = f"configured instance has no installed unit (rebuild pending?): {out[:160]}"
            else:
                reason = f"unit discovery failed rc={rc}: {out[:160]}"
            results.append(("FAIL", rid, f"{desc} unit {unit} installed", reason))
            continue

        rc, out = _run([systemctl, "is-active", unit])
        if _denied(rc, out, unit):
            results.append(("SKIP", rid, f"{desc} unit {unit} active", "systemd probe denied in current sandbox"))
            continue
        if rc != 0 or out.strip() != "active":
            results.append(("FAIL", rid, f"{desc} unit {unit} active", f"inactive: {out[:160] or 'rc=' + str(rc)}"))
            continue
        results.append(("PASS", rid, f"{desc} unit {unit} active", ""))

        cid = f"{rid}:connected"
        cdesc = f"{desc} {name} connected to GitHub (journal shows Listening for Jobs)"
        # Scope the journal to the CURRENT invocation: an old "Listening for Jobs" from a previous run
        # must not vouch for a freshly restarted runner.
        rc, inv = _run([systemctl, "show", "-p", "InvocationID", "--value", unit])
        inv = inv.strip()
        if rc != 0 or not re.fullmatch(r"[0-9a-fA-F]{32}|[A-Za-z0-9_-]{1,64}", inv):
            results.append(("SKIP", cid, cdesc, f"WARN unverified: cannot read the active InvocationID (rc={rc}) {inv[:80]}".rstrip()))
            continue
        rc, out = _run([journalctl, f"_SYSTEMD_INVOCATION_ID={inv}", "-n", "300", "--no-pager", "-o", "cat"])
        if rc != 0 or not out:
            results.append(("SKIP", cid, cdesc, f"WARN unverified: journal not readable (rc={rc}) {out[:120]}".rstrip()))
            continue
        # A runner can restart (ephemeral runners do) between the InvocationID lookup and the journal
        # read; a journal fetched for a superseded invocation must never vouch for the live one.
        rc2, inv_after = _run([systemctl, "show", "-p", "InvocationID", "--value", unit])
        if rc2 != 0 or inv_after.strip() != inv:
            results.append(("SKIP", cid, cdesc, "WARN unverified: the runner restarted during the probe (InvocationID changed)"))
            continue
        # Events are read in journal order and the last one wins (connect error, then reconnected = up).
        state, line = None, ""
        for row in out.splitlines():
            if DISCONNECTED_RE.match(row.strip()):
                state, line = "down", row
            elif CONNECTED_RE.match(row.strip()):
                state, line = "up", row
        if state == "up":
            results.append(("PASS", cid, cdesc, ""))
        elif state == "down":
            results.append(("FAIL", cid, cdesc, f"last runner state: {line.strip()[:160]}"))
        else:
            results.append(("SKIP", cid, cdesc, "WARN unverified: no Listening for Jobs or error line in the recent journal"))
    return results


def main() -> int:
    for status, rid, desc, reason in evaluate():
        print("|".join((status, rid, desc, reason.replace("|", "/").replace("\n", " "))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
