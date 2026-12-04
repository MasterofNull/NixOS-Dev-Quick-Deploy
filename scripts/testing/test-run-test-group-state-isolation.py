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


def run_group(tests: dict[str, str], env_extra: dict[str, str] | None = None, timeout: float | None = None,
              shallow: bool = False, copy: tuple[str, ...] = (), test_timeouts: dict | None = None):
    with tempfile.TemporaryDirectory(prefix="aq-rtg-iso-") as d:
        full = Path(d) / "full"
        repo = Path(d) / "work" if shallow else Path(d)
        if shallow:
            # CI checks out with fetch-depth 1: the group's REPO is itself a shallow clone.
            full.mkdir()
        for rel in ("scripts/testing/run-test-group.py", "scripts/governance/lib/clean_git_env.py"):
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(SRC / rel, repo / rel)
        (repo / "config").mkdir(exist_ok=True)
        for rel in copy:
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(SRC / rel, repo / rel)
        for name, body in tests.items():
            if name not in copy:
                (repo / name).write_text(body)
        manifest: dict[str, object] = {"checks": [{"id": "g", "tests": list(tests)}]}
        if test_timeouts is not None:
            manifest["test_timeouts"] = test_timeouts
        (repo / "config/ci-checks.json").write_text(json.dumps(manifest))
        ident = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        subprocess.run([*ident, "commit", "-qm", "b"], cwd=repo, check=True)
        if shallow:
            subprocess.run([*ident, "commit", "-q", "--allow-empty", "-m", "b2"], cwd=repo, check=True)
            shutil.move(str(repo), str(full / "src"))
            subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{full / 'src'}", str(repo)], check=True)
            assert subprocess.run(["git", "rev-parse", "--is-shallow-repository"], cwd=repo, capture_output=True,
                                  text=True).stdout.strip() == "true"
        env = dict(os.environ)
        env.pop("AQ_TEST_GROUP_TIMEOUT", None)
        env.update(env_extra or {})
        r = subprocess.run([sys.executable, str(repo / "scripts/testing/run-test-group.py"), "g"],
                           cwd=repo, capture_output=True, text=True, env=env, timeout=timeout)
        return r


MUTATE = "open('.agent-state.txt', 'w').write('x')\n"
CLEAN = "import os, pathlib\npathlib.Path(os.environ['RSI_RUNTIME_DIR']).mkdir(parents=True, exist_ok=True)\n"

slow = "import time; time.sleep(2)"
timed = run_group({"slow.py": slow, "limited.py": slow}, {"AQ_TEST_GROUP_TIMEOUT": "1"},
                  test_timeouts={"slow.py": {"timeout_s": 10, "reason": "Exercises timeout selection"}})
assert timed.returncode == 1 and "1/2 passed" in timed.stdout, (timed.stdout, timed.stderr)
assert "FAIL limited.py rc=124" in timed.stderr and "timeout after 1s" in timed.stderr, timed.stderr
assert "slow.py timeout=10s wall=" in timed.stdout, timed.stdout

default = run_group({"clean.py": CLEAN})
assert default.returncode == 0 and "clean.py timeout=120s wall=" in default.stdout, default.stdout

for override, field in [({"timeout_s": 10}, "reason"), ({"timeout_s": 601, "reason": "too long"}, "600")]:
    invalid = run_group({"clean.py": CLEAN}, test_timeouts={"clean.py": override})
    assert invalid.returncode == 2 and field in invalid.stderr, (invalid.stdout, invalid.stderr)

bad = run_group({"t_mutate.py": MUTATE})
assert bad.returncode == 1, bad
assert ".agent-state.txt" in bad.stderr, bad.stderr

good = run_group({"t_clean.py": CLEAN})
assert good.returncode == 0, good.stderr

# A test that builds its own git repos must pass even when the group's checkout is shallow (CI fetch-depth 1).
shal = run_group({"scripts/testing/test-check-mergeable.sh": ""}, shallow=True,
                 copy=("scripts/testing/test-check-mergeable.sh", "scripts/governance/check-mergeable.sh"))
assert shal.returncode == 0 and "1/1 passed" in shal.stdout, (shal.stdout, shal.stderr)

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
# (c) A timed-out file whose grandchild escaped into its own session and still holds stdout/stderr: the group must
# still finish within a bound, keep the output captured so far, and report rc=124.
with tempfile.TemporaryDirectory(prefix="aq-rtg-pid2-") as pd:
    pidfile = Path(pd) / "gc.pid"
    ESCAPEE = ("import subprocess, sys, time\n"
               f"c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], start_new_session=True)\n"
               f"open({str(pidfile)!r}, 'w').write(str(c.pid))\n"
               "print('PARTIAL-MARK', flush=True)\n"
               "time.sleep(600)\n")
    t0 = time.monotonic()
    try:
        esc = run_group({"t_esc.py": ESCAPEE, "t_ok.py": CLEAN}, {"AQ_TEST_GROUP_TIMEOUT": "2"}, timeout=30)
    except subprocess.TimeoutExpired:
        esc = None
    finally:
        if pidfile.exists():
            try:
                os.kill(int(pidfile.read_text()), 9)
            except ProcessLookupError:
                pass
    assert esc is not None, "group hung on a setsid grandchild holding the pipes"
    assert time.monotonic() - t0 < 25, time.monotonic() - t0
    assert "FAIL t_esc.py rc=124" in esc.stderr and "1/2 passed" in esc.stdout and "Traceback" not in esc.stderr, (esc.stdout, esc.stderr)
    assert "PARTIAL-MARK" in esc.stderr, esc.stderr

# (d) _rmtree: a FileNotFoundError from an inner entry (child unlinking mid-walk) is retried until the dir is gone.
import importlib.util
spec = importlib.util.spec_from_file_location("rtg", SRC / "scripts/testing/run-test-group.py")
assert spec is not None and spec.loader is not None
rtg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rtg)
with tempfile.TemporaryDirectory(prefix="aq-rtg-rm-") as td:
    victim = Path(td) / "v"
    (victim / "sub").mkdir(parents=True)
    (victim / "sub" / "f").write_text("x")
    real, calls = shutil.rmtree, [0]

    def racing(path, *a, **k):
        calls[0] += 1
        if calls[0] == 1:
            raise FileNotFoundError(2, "No such file", str(victim / "sub" / "gone"))
        return real(path, *a, **k)
    rtg.shutil.rmtree = racing
    try:
        rtg._rmtree(str(victim))
    finally:
        rtg.shutil.rmtree = real
    assert not victim.exists() and calls[0] == 2, (victim.exists(), calls[0])
print("PASS test-run-test-group-state-isolation")
