#!/usr/bin/env python3
"""Run the `tests` list of one config/ci-checks.json check (usage: run-test-group.py <check-id>).

State paths (RSI ledger/backlog, on-call, triage) are pointed at the per-test temp dir, and the group fails,
naming the files, if `git status` (paths + content hashes) differs after the run (P0.6: tests cannot mutate live state).

Each test gets a 120 s default timeout (manifest test_timeouts can override it), repo-locating GIT_* stripped, stdin closed and a private
AQ_DELEGATION_DIR and DASHBOARD_DATA_DIR and no ambient PYTHONPATH/PR-context vars so no test touches the shared delegation ledger. Fails if any test fails.
"""
import hashlib
import json
import os
import errno
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts/governance/lib"))
from clean_git_env import clean_git_env  # noqa: E402

TIMEOUT = int(os.environ.get("AQ_TEST_GROUP_TIMEOUT", "120"))


def _killpg(pgid: int) -> None:
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _rmtree(path: str) -> None:
    """A killed test's children may still be writing for a moment: retry ENOTEMPTY/EBUSY, then warn, never raise."""
    for _ in range(10):
        try:
            shutil.rmtree(path)
            return
        except OSError as e:
            # ENOENT from an inner entry is a dying child unlinking mid-walk: done only when path itself is gone.
            if e.errno == errno.ENOENT and not os.path.lexists(path):
                return
            if e.errno not in (errno.ENOTEMPTY, errno.EBUSY, errno.ENOENT):
                break
            time.sleep(0.2)
    print(f"WARN: could not remove {path}", file=sys.stderr)


def _text(v) -> str:
    return v.decode("utf-8", "replace") if isinstance(v, bytes) else (v or "")


def _drain(proc) -> str:
    """Output captured before a timeout. A grandchild that escaped the process group (setsid) can still hold the
    pipes open, so the drain is bounded: past that the pipes are closed and what was captured is returned."""
    try:
        out, err = proc.communicate(timeout=5)
    except subprocess.TimeoutExpired as e:
        out, err = e.stdout, e.stderr
        proc.kill()
        for f in (proc.stdout, proc.stderr):
            try:
                f.close()
            except OSError:
                pass
    except Exception:  # noqa: BLE001 — undecodable output etc.: the timeout verdict still stands
        return ""
    lines = (_text(out) + _text(err)).strip().splitlines()
    return "\n".join(lines[-8:])


def tree_state() -> dict:
    """{porcelain line: content hash} so a re-edit of an already-dirty file is also seen."""
    out = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain", "--untracked-files=all"],
                         capture_output=True, text=True, env=clean_git_env()).stdout.splitlines()
    state = {}
    for line in out:
        f = REPO / line[3:].split(" -> ")[-1]
        state[line] = hashlib.sha256(f.read_bytes()).hexdigest() if f.is_file() else ""
    return state


def run_one(test: str, timeout: int):
    """Never raises: any runner-level exception becomes this file's FAIL."""
    started = time.monotonic()
    try:
        return _run_one(test, timeout)
    except Exception as e:  # noqa: BLE001
        return test, 1, f"runner error: {type(e).__name__}: {e}"
    finally:
        print(f"{test} timeout={timeout}s wall={time.monotonic() - started:.1f}s", flush=True)


def _run_one(test: str, timeout: int):
    interp = "python3" if test.endswith(".py") else "bash"
    d = tempfile.mkdtemp(prefix="aq-test-group-", dir="/tmp")
    try:
        # PYTHONPATH is dropped: operator shells point it at the MAIN checkout, which shadows this tree's modules.
        # CI_CHECKS_* is dropped: ci-merge-parity exports CI_CHECKS_CHANGED_FILES for its own runner, and tests
        # of that runner must not inherit it.
        # GITHUB_{EVENT_NAME,BASE_REF,HEAD_REF}: a PR runner's ambient PR context flips branch-sensitive gates under test.
        # DASHBOARD_DATA_DIR: dashboard modules default to /var/lib/nixos-system-dashboard, which only exists on the host.
        env = {**{k: v for k, v in clean_git_env().items() if k != "PYTHONPATH" and not k.startswith("CI_CHECKS_")
                  and k not in ("GITHUB_EVENT_NAME", "GITHUB_BASE_REF", "GITHUB_HEAD_REF")},
               "TMPDIR": d, "AQ_DELEGATION_DIR": f"{d}/delegation", "DASHBOARD_DATA_DIR": f"{d}/dashboard",
               "RSI_RUNTIME_DIR": f"{d}/rsi", "RSI_BACKLOG_FILE": f"{d}/issues-backlog.md",
               "PRSI_INCIDENTS_FILE": f"{d}/rsi/rsi-incidents.json",
               "AQ_ONCALL_STATE_DIR": f"{d}/oncall", "AQ_TRIAGE_STATE_DIR": f"{d}/triage",
               "PULSE_LOG_PATH": f"{d}/PULSE.log", "RESUME_JSON_PATH": f"{d}/RESUME.json"}
        # rsi_paths.py fails closed on a missing explicitly-set state dir, so the dirs must exist before the test runs.
        for key in ("AQ_DELEGATION_DIR", "RSI_RUNTIME_DIR", "AQ_ONCALL_STATE_DIR", "AQ_TRIAGE_STATE_DIR"):
            Path(env[key]).mkdir(parents=True, exist_ok=True)
        for key in ("RSI_BACKLOG_FILE", "PRSI_INCIDENTS_FILE", "PULSE_LOG_PATH", "RESUME_JSON_PATH"):
            Path(env[key]).parent.mkdir(parents=True, exist_ok=True)
        # Own session/process group: on timeout (and after exit) the whole tree is killed so no child keeps
        # writing into the temp dir that is about to be removed.
        proc = subprocess.Popen([interp, test], cwd=REPO, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _killpg(proc.pid)
            return test, 124, f"timeout after {timeout}s\n{_drain(proc)}"
        finally:
            _killpg(proc.pid)
            if proc.returncode is None:
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        rc = proc.returncode
    finally:
        _rmtree(d)
    # A test that reports per-case results prints its FAIL line wherever the case ran, often above the tail.
    # Both "FAIL ..." and the bracketed "[FAIL] name -- detail" styles are in use.
    lines = (out + err).strip().splitlines()
    fails = [ln for ln in lines[:-8]
             if ln.lstrip().startswith(("FAIL", "[FAIL]", "Traceback", "AssertionError"))][:20]
    return test, rc, "\n".join(fails + lines[-8:])


def main(argv) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    manifest = json.load(open(os.environ.get("CI_CHECKS_MANIFEST", REPO / "config/ci-checks.json")))
    entry = next((c for c in manifest["checks"] if c["id"] == argv[0]), None)
    if entry is None or not entry.get("tests"):
        print(f"FAIL: no check '{argv[0]}' with a tests list", file=sys.stderr)
        return 2
    overrides = manifest.get("test_timeouts", {})
    if not isinstance(overrides, dict):
        print("FAIL: test_timeouts must be an object", file=sys.stderr)
        return 2
    timeouts = {}
    for path, override in overrides.items():
        reason = override.get("reason") if isinstance(override, dict) else None
        if not isinstance(reason, str) or not reason.strip():
            print(f"FAIL: test_timeouts[{path}] requires a nonempty reason", file=sys.stderr)
            return 2
        seconds = override.get("timeout_s")
        if type(seconds) is not int or not 1 <= seconds <= 600:
            print(f"FAIL: test_timeouts[{path}].timeout_s must be an integer from 1 to 600", file=sys.stderr)
            return 2
        timeouts[path] = seconds
    tests = entry["tests"]
    before = tree_state()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(run_one, tests, (timeouts.get(test, TIMEOUT) for test in tests)))
    after = tree_state()
    mutated = sorted({k[3:] for k in before.keys() ^ after.keys()} |
                     {k[3:] for k in before.keys() & after.keys() if before[k] != after[k]})
    if mutated:
        print(f"FAIL {argv[0]}: tests mutated the checkout (state must go to temp dirs): {', '.join(mutated)}",
              file=sys.stderr)
    bad = [r for r in results if r[1] != 0]
    for test, rc, tail in bad:
        print(f"FAIL {test} rc={rc}\n{tail}\n", file=sys.stderr)
    print(f"run-test-group {argv[0]}: {len(results) - len(bad)}/{len(results)} passed")
    return 1 if bad or mutated else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
