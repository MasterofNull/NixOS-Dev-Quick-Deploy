#!/usr/bin/env python3
"""run-test-group.py fails (naming the files) when a test mutates the checkout, and passes a clean one."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SRC = Path(__file__).resolve().parents[2]


def run_group(tests: dict[str, str], env_extra: dict[str, str] | None = None):
    with tempfile.TemporaryDirectory(prefix="aq-rtg-iso-") as d:
        repo = Path(d)
        for rel in ("scripts/testing/run-test-group.py", "scripts/governance/lib/clean_git_env.py"):
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(SRC / rel, repo / rel)
        (repo / "config").mkdir()
        for name, body in tests.items():
            (repo / name).write_text(body)
        (repo / "config/ci-checks.json").write_text(json.dumps({"checks": [{"id": "g", "tests": list(tests)}]}))
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "b"], cwd=repo, check=True)
        r = subprocess.run([sys.executable, str(repo / "scripts/testing/run-test-group.py"), "g"],
                           cwd=repo, capture_output=True, text=True, env={**os.environ, **(env_extra or {})})
        return r


MUTATE = "open('.agent-state.txt', 'w').write('x')\n"
CLEAN = "import os, pathlib\npathlib.Path(os.environ['RSI_RUNTIME_DIR']).mkdir(parents=True, exist_ok=True)\n"

bad = run_group({"t_mutate.py": MUTATE})
assert bad.returncode == 1, bad
assert ".agent-state.txt" in bad.stderr, bad.stderr

good = run_group({"t_clean.py": CLEAN})
assert good.returncode == 0, good.stderr

# A per-case FAIL line printed above the last 8 lines must still reach the CI log.
EARLY_FAIL = "print('FAIL t_early: boom')\nfor i in range(12): print(f'PASS t_{i}')\nraise SystemExit(1)\n"
early = run_group({"t_early.py": EARLY_FAIL})
assert early.returncode == 1 and "FAIL t_early: boom" in early.stderr and "PASS t_11" in early.stderr, early.stderr

# (a) A timed-out file whose forked child keeps writing into its tmp dir: group completes, FAIL rc=124, others
# still report, no traceback, and the child is gone.
with tempfile.TemporaryDirectory(prefix="aq-rtg-pid-") as pd:
    pidfile = Path(pd) / "child.pid"
    CHILD = ("import os, time\n"
             "while True:\n"
             "    open(os.path.join(os.environ['TMPDIR'], 'x%d' % time.monotonic_ns()), 'w').close()\n"
             "    time.sleep(0.001)\n")
    HANG = ("import subprocess, sys, time\n"
            f"c = subprocess.Popen([sys.executable, '-c', {CHILD!r}])\n"
            f"open({str(pidfile)!r}, 'w').write(str(c.pid))\n"
            "time.sleep(600)\n")
    hung = run_group({"t_hang.py": HANG, "t_ok.py": CLEAN}, {"AQ_TEST_GROUP_TIMEOUT": "3"})
    assert hung.returncode == 1, hung
    assert "Traceback" not in hung.stderr, hung.stderr
    assert "FAIL t_hang.py rc=124" in hung.stderr and "1/2 passed" in hung.stdout, (hung.stdout, hung.stderr)
    time.sleep(0.5)
    try:
        os.kill(int(pidfile.read_text()), 0)
        raise AssertionError("child of timed-out test survived")
    except ProcessLookupError:
        pass

# (b) A runner-level exception (undecodable output) is that file's FAIL and does not crash the group.
BADOUT = "import sys\nsys.stdout.buffer.write(b'\\xff\\xfe\\n')\n"
exc = run_group({"t_bad.py": BADOUT, "t_ok.py": CLEAN})
assert exc.returncode == 1 and "Traceback" not in exc.stderr, exc.stderr
assert "FAIL t_bad.py rc=1" in exc.stderr and "runner error" in exc.stderr and "1/2 passed" in exc.stdout, (exc.stdout, exc.stderr)
print("PASS test-run-test-group-state-isolation")
