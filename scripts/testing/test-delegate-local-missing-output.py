#!/usr/bin/env python3
"""A local run is never recorded done without a non-empty output log.

Regression: LOCAL-DIRECT-DONE-WITHOUT-OUTPUT-LOG. Shell cases run the real delegate-to-local
against a temp tree whose dispatch.py/local_preflight.py are stubs; the registry cases drive
the real dispatch_task() with a stubbed runner.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LIB = REPO / "scripts" / "ai" / "lib"

STUB_DISPATCH = '''#!/usr/bin/env python3
import os, sys
a = sys.argv
if a[1] != "delegate":
    sys.exit(0)
out = a[a.index("--output") + 1]
mode = os.environ.get("STUB_OUT", "none")
if mode == "text":
    open(out, "w").write("stub answer\\n")
elif mode == "empty":
    open(out, "w").write("")
sys.exit(0)
'''

_STUBBED = ("dispatch.py", "dispatch_measured.py", "local_preflight.py")


def _tree(tmp: Path) -> Path:
    ai = tmp / "scripts" / "ai"
    lib = ai / "lib"
    lib.mkdir(parents=True)
    shutil.copy2(REPO / "scripts" / "ai" / "delegate-to-local", ai / "delegate-to-local")
    for f in LIB.iterdir():
        if f.is_file() and f.name not in _STUBBED:
            (lib / f.name).symlink_to(f)
    (lib / "dispatch.py").write_text(STUB_DISPATCH)
    (lib / "local_preflight.py").write_text("import sys\nsys.exit(0)\n")
    return ai / "delegate-to-local"


def _run(stub_out: str):
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        cli = _tree(tmp)
        deleg = tmp / ".agents" / "delegation"
        env = dict(os.environ, AQ_DELEGATION_DIR=str(deleg), STUB_OUT=stub_out,
                   AQ_NO_CONSULT="1", AQ_LOCAL_POWER_GATE="0", AQ_CONTEXT_PACKET="0")
        r = subprocess.run([str(cli), "--prompt", "hello", "--mode", "hybrid", "--wait",
                            "--no-consult", "--ignore-power-gate"],
                           capture_output=True, text=True, env=env, timeout=120, cwd=tmp)
        handoff = "".join(p.read_text() for p in tmp.rglob("HANDOFF.md"))
        return r, handoff


def test_missing_output_fails_exit_6():
    r, handoff = _run("none")
    assert r.returncode == 6, r
    assert "output log missing" in r.stderr, r.stderr
    assert "[done]" not in handoff, handoff


def test_empty_output_fails_exit_6():
    r, _ = _run("empty")
    assert r.returncode == 6 and "output log empty" in r.stderr, r


def test_normal_output_succeeds():
    r, _ = _run("text")
    assert r.returncode == 0, r
    assert "stub answer" in r.stdout, r


def _measured_result(writes: bool):
    sys.path.insert(0, str(LIB))
    import dispatch_measured as M  # type: ignore
    from task_registry import TaskRegistry  # type: ignore

    with tempfile.TemporaryDirectory() as d:
        ddir = Path(d) / ".agents" / "delegation"
        out = ddir / "outputs" / "t1.log"
        out.parent.mkdir(parents=True)
        reg = TaskRegistry(ddir)
        reg.append(task_id="t1", description="p", output_file=str(out), mode="direct", role="auto", pid=os.getpid())
        reg.update_status("t1", "done")  # what dispatch.py records on a runner "success"

        def fake_main():
            if writes:
                out.write_text("answer")
            return 0

        M.D.main = fake_main
        M.de.load_assembled_prompt = lambda *a, **k: "prompt"
        sys.argv = ["x", "--task-id", "t1", "--output", str(out), "--delegation-dir", str(ddir),
                    "--assembled-file", "a.json"]
        rc = M.main()
        return rc, (reg.get("t1") or {}).get("status")


def test_measured_launcher_fails_without_output():
    assert _measured_result(False) == (6, "failed")


def test_measured_launcher_done_with_output():
    assert _measured_result(True) == (0, "done")


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as e:  # noqa: BLE001
                fails += 1
                print(f"FAIL {name}: {e!r}")
    sys.exit(1 if fails else 0)
