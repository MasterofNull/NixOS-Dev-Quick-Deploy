#!/usr/bin/env python3
"""run-test-group.py fails (naming the files) when a test mutates the checkout, and passes a clean one."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[2]


def run_group(tests: dict[str, str], timeout: int = 120, slow_fraction: float = 0.75):
    with tempfile.TemporaryDirectory(prefix="aq-rtg-iso-") as d:
        repo = Path(d)
        for rel in ("scripts/testing/run-test-group.py", "scripts/governance/lib/clean_git_env.py"):
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(SRC / rel, repo / rel)
        runner = repo / "scripts/testing/run-test-group.py"
        runner.write_text(runner.read_text().replace("TIMEOUT = 120", f"TIMEOUT = {timeout}", 1)
                           .replace("SLOW_FRACTION = 0.75", f"SLOW_FRACTION = {slow_fraction}", 1))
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
# The slow case uses a 60 s limit and a 0.05 threshold (3 s) with a 4 s sleep: a loaded runner only makes the file
# slower, and the timeout is 56 s away, so neither direction can flip the result.
SLEEP = "import time\ntime.sleep({n})\n"
slow = run_group({"t_slow.py": SLEEP.format(n=4)}, timeout=60, slow_fraction=0.05)
assert slow.returncode == 0 and "::warning title=slow test file::t_slow.py" in slow.stdout, slow.stdout
fast = run_group({"t_fast.py": SLEEP.format(n=0)}, timeout=60, slow_fraction=0.05)
assert fast.returncode == 0 and "slow test file" not in fast.stdout and "::notice title=slowest test file::g: t_fast.py" in fast.stdout, fast.stdout
hung = run_group({"t_hung.py": SLEEP.format(n=30)}, timeout=2)
assert hung.returncode == 1 and "timeout after 2s" in hung.stderr and "slow test file" not in hung.stdout + hung.stderr, hung.stderr

# run-ci-checks.sh drops a passing check's output; the workflow commands must still reach the CI log (stdout).
with tempfile.TemporaryDirectory(prefix="aq-rcc-") as d:
    script = Path(d) / "chk.py"
    script.write_text("print('::warning title=slow test file::x took 99s')\nprint('::notice title=slowest test file::g: x 99s')\n"
                      "print('ordinary noise')\n")
    manifest = Path(d) / "m.json"
    manifest.write_text(json.dumps({"checks": [{"id": "c", "cmd": str(script)}]}))
    rcc = subprocess.run([str(SRC / "scripts/governance/run-ci-checks.sh"), "--all"], cwd=SRC, capture_output=True, text=True,
                         env={**os.environ, "CI_CHECKS_MANIFEST": str(manifest)})
    assert rcc.returncode == 0, rcc
    assert "::warning title=slow test file::x took 99s" in rcc.stdout.splitlines(), rcc.stdout
    assert "::notice title=slowest test file::g: x 99s" in rcc.stdout.splitlines(), rcc.stdout
    assert "ordinary noise" not in rcc.stdout, rcc.stdout
print("PASS test-run-test-group-state-isolation")
