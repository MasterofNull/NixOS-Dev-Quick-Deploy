#!/usr/bin/env python3
"""run-test-group.py fails (naming the files) when a test mutates the checkout, and passes a clean one."""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[2]


def run_group(tests: dict[str, str], timeout: int = 120):
    with tempfile.TemporaryDirectory(prefix="aq-rtg-iso-") as d:
        repo = Path(d)
        for rel in ("scripts/testing/run-test-group.py", "scripts/governance/lib/clean_git_env.py"):
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(SRC / rel, repo / rel)
        runner = repo / "scripts/testing/run-test-group.py"
        runner.write_text(runner.read_text().replace("TIMEOUT = 120", f"TIMEOUT = {timeout}", 1))
        (repo / "config").mkdir()
        for name, body in tests.items():
            (repo / name).write_text(body)
        (repo / "config/ci-checks.json").write_text(json.dumps({"checks": [{"id": "g", "tests": list(tests)}]}))
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "b"], cwd=repo, check=True)
        r = subprocess.run([sys.executable, str(repo / "scripts/testing/run-test-group.py"), "g"],
                           cwd=repo, capture_output=True, text=True)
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

# A passing file at >=75% of the per-file limit warns; a fast one and a timed-out one do not get the slow-file warning.
SLEEP = "import time\ntime.sleep({n})\n"
slow = run_group({"t_slow.py": SLEEP.format(n=3)}, timeout=4)
assert slow.returncode == 0 and "slow test file" in slow.stderr and "t_slow.py" in slow.stderr, slow.stderr
fast = run_group({"t_fast.py": SLEEP.format(n=0)}, timeout=4)
assert fast.returncode == 0 and "slow test file" not in fast.stderr and "slowest t_fast.py" in fast.stdout, fast
hung = run_group({"t_hung.py": SLEEP.format(n=30)}, timeout=2)
assert hung.returncode == 1 and "timeout after 2s" in hung.stderr and "slow test file" not in hung.stderr, hung.stderr
print("PASS test-run-test-group-state-isolation")
