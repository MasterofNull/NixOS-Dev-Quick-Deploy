#!/usr/bin/env python3
"""Regression tests for the skill-creator scripts and docs (Codex exhaustive audit, scripts+docs half).

Each check is wrapped so that an exception (for example a missing function on an older tree)
is reported as a FAIL rather than aborting the run.
"""

import ast
import importlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / ".agent" / "skills" / "skill-creator"
FAILS: list[str] = []


def check(name: str, fn: Callable[[], Any] | Any, note: str = "") -> None:
    try:
        ok = bool(fn() if callable(fn) else fn)
        detail = ""
    except Exception as e:  # noqa: BLE001
        ok, detail = False, f"{type(e).__name__}: {e}"
    detail = detail or note
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" -- {detail}" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def mod(name: str) -> Any:
    if str(SKILL) not in sys.path:
        sys.path.insert(0, str(SKILL))
    return importlib.import_module(f"scripts.{name}")


def make_skill(base: Path, name: str = "my-skill") -> Path:
    d = base / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Use for testing things.\n---\n\n# {name}\n")
    return d


def test_package(tmp: Path) -> None:
    ps = mod("package_skill")
    secret = tmp / "secret.txt"
    secret.write_text("TOP-SECRET")
    skill = make_skill(tmp / "a")
    (skill / "leak.txt").symlink_to(secret)
    (skill / "linked-dir").symlink_to(tmp, target_is_directory=True)
    (skill / "ok.txt").write_text("fine")
    out = tmp / "out"
    res = ps.package_skill(skill, out)

    def names() -> list[str]:
        with zipfile.ZipFile(res) as z:
            return z.namelist()

    check("package: symlinked file/dir members are not followed into the archive",
          res is not None and not any("leak" in n or "linked-dir" in n for n in names())
          and b"TOP-SECRET" not in b"".join(zipfile.ZipFile(res).read(n) for n in names()) and "my-skill/ok.txt" in names())

    # destination symlink must not be written through
    skill2 = make_skill(tmp / "b")
    victim = tmp / "victim.bin"
    victim.write_text("KEEP")
    out2 = tmp / "out2"
    out2.mkdir()
    (out2 / "my-skill.skill").symlink_to(victim)
    r2 = ps.package_skill(skill2, out2)
    check("package: destination symlink is refused and its target untouched", r2 is None and victim.read_text() == "KEEP")

    # output dir inside the source tree: archive must not contain itself or its staging file
    skill3 = make_skill(tmp / "c")
    r3 = ps.package_skill(skill3, skill3 / "dist")
    with zipfile.ZipFile(r3) as z:
        n3 = z.namelist()
    check("package: output under the source excludes the archive and staging file",
          r3 is not None and not any(n.endswith((".skill", ".tmp")) for n in n3), str(n3))

    # a re-run replaces atomically and leaves no staging debris
    r3b = ps.package_skill(skill3, skill3 / "dist")
    check("package: republish leaves no staging files",
          r3b is not None and [p.name for p in (skill3 / "dist").iterdir()] == ["my-skill.skill"])

    # SKILL.md as a symlink is rejected before it is opened
    skill4 = tmp / "d" / "my-skill"
    skill4.mkdir(parents=True)
    (skill4 / "SKILL.md").symlink_to(secret)
    check("package: symlinked SKILL.md is rejected", ps.package_skill(skill4, tmp / "out4") is None)

    # unreadable subdirectory must fail packaging and leave the previous archive untouched
    if os.geteuid() != 0:
        skill5 = make_skill(tmp / "e")
        (skill5 / "sub").mkdir()
        (skill5 / "sub" / "f.txt").write_text("x")
        out5 = tmp / "out5"
        r5a = ps.package_skill(skill5, out5)
        before = r5a.read_bytes() if r5a else b""
        (skill5 / "sub").chmod(0)
        try:
            r5b = ps.package_skill(skill5, out5)
        finally:
            (skill5 / "sub").chmod(0o755)
        check("package: unreadable subdirectory fails and keeps the previous archive",
              r5a is not None and r5b is None and r5a.read_bytes() == before
              and [p.name for p in out5.iterdir()] == ["my-skill.skill"])

    # multi-chunk file streams with identical content
    skill6 = make_skill(tmp / "f")
    blob = os.urandom(3 * 1024 * 1024 + 17)
    (skill6 / "big.bin").write_bytes(blob)
    r6 = ps.package_skill(skill6, tmp / "out6")
    check("package: 3 MiB file streams with identical content",
          r6 is not None and zipfile.ZipFile(r6).read("my-skill/big.bin") == blob)


def test_init(tmp: Path) -> None:
    ini = mod("init_skill")
    parent = tmp / "init"
    parent.mkdir()
    check("init: path-traversal name refused, nothing created outside",
          ini.init_skill("../evil", parent) is None and not (tmp / "evil").exists())
    check("init: absolute-path name refused", ini.init_skill("/tmp/x-evil", parent) is None)
    check("init: name that would alter generated source refused",
          ini.init_skill('a"; import os #', parent) is None and not any(parent.iterdir()))
    good = ini.init_skill("data-tool", parent)
    src = (good / "scripts" / "example.py").read_text() if good else ""
    check("init: valid name produces valid Python with the name as a literal",
          good is not None and ast.parse(src) is not None and '"data-tool"' in src)


def test_utils_validate(tmp: Path) -> None:
    ut = mod("utils")
    d = tmp / "u" / "my-skill"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(
        "---\nname: my-skill\ndescription: |\n  first line\n\n  ---\n  last line\n---\n\nbody\n")
    name, desc, _ = ut.parse_skill_md(d)
    check("utils: indented --- and blank lines inside a block scalar are content",
          name == "my-skill" and desc == "first line\n\n---\nlast line", repr(desc))
    (d / "SKILL.md").write_text("---\nname: my-skill\n---\nbody\n")
    try:
        ut.parse_skill_md(d)
        check("utils: missing description rejected", lambda: False)
    except ValueError:
        check("utils: missing description rejected", lambda: True)

    qv = mod("quick_validate")
    v = tmp / "q" / "my-skill"
    v.mkdir(parents=True)
    (v / "SKILL.md").write_text("---\nname: my-skill\ndescription: '   '\n---\nx\n")
    check("quick_validate: whitespace-only description rejected", not qv.validate_skill(v)[0])
    (v / "SKILL.md").write_text("---\nname: other-name\ndescription: fine\n---\nx\n")
    check("quick_validate: name must match the directory", not qv.validate_skill(v)[0])
    (v / "SKILL.md").write_text("---\nname: my-skill\ndescription: fine\n---\nx\n")
    check("quick_validate: matching, non-empty skill passes", qv.validate_skill(v)[0])


def test_run_eval(tmp: Path) -> None:
    re_mod = mod("run_eval")
    bindir = tmp / "bin"
    bindir.mkdir()
    argv_log = tmp / "argv.log"
    stdin_log = tmp / "stdin.log"
    stub = bindir / "claude"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        'printf "%s\\n" "$@" > "$STUB_ARGV"\n'
        'cat > "$STUB_STDIN"\n'
        'name="$(basename "$(printf %s .claude/commands/*.md)" .md)"\n'
        'case "$STUB_MODE" in\n'
        "  near) printf '{\"type\":\"assistant\",\"message\":{\"content\":[{\"type\":\"tool_use\",\"name\":\"Read\",\"input\":{\"file_path\":\".claude/commands/%sx.md\"}},{\"type\":\"tool_use\",\"name\":\"Skill\",\"input\":{\"skill\":\"other-%s\"}}]}}\\n{\"type\":\"result\"}\\n' \"$name\" \"$name\" ;;\n"
        "  flood) exec yes aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa | tr -d '\\n' ;;\n"
        "  *) printf '{\"type\":\"result\"}\\n' ;;\n"
        "esac\n"
    )
    stub.chmod(0o755)
    os.environ["PATH"] = f"{bindir}:{os.environ['PATH']}"
    os.environ["STUB_ARGV"] = str(argv_log)
    os.environ["STUB_STDIN"] = str(stdin_log)
    proj = tmp / "proj"
    proj.mkdir()

    def run(mode: str, query: str = "q", timeout: int = 10, skill: str = "demo") -> Any:
        os.environ["STUB_MODE"] = mode
        return re_mod.run_single_query(query, skill, "desc", timeout, str(proj))

    for bad in ("../../escape", "/tmp/abs", "a/b", ""):
        try:
            run("none", skill=bad)
            ok = False
        except ValueError:
            ok = True
        check(f"run_eval: skill name {bad!r} refused before any path is built", lambda ok=ok: ok)
    check("run_eval: nothing written outside the private work dir", not (tmp / "escape").exists())

    check("run_eval: near-miss Read path / Skill name is not a trigger (exact match)", run("near") is False)

    query = "--dash-leading secret query"
    run("none", query=query)
    check("run_eval: query goes over stdin, not argv",
          stdin_log.read_text() == query and query not in argv_log.read_text())

    t0 = time.monotonic()
    try:
        run("flood", timeout=20)
        ok = False
    except re_mod.EvalExecutionError:
        ok = True
    check("run_eval: unterminated flood is bounded (limit error long before the deadline)",
          ok and time.monotonic() - t0 < 10, f"{time.monotonic() - t0:.1f}s")

    def dup() -> bool:
        try:
            re_mod.normalize_eval_set([{"query": "x", "should_trigger": True}, {"query": "x", "should_trigger": False}])
        except ValueError:
            return True
        return False

    check("run_eval: duplicate/conflicting query text rejected", dup)
    ids = re_mod.normalize_eval_set([{"query": "a", "should_trigger": True}, {"query": "b", "should_trigger": False}])
    check("run_eval: stable case ids assigned", [i["id"] for i in ids] == ["case-0000", "case-0001"])


def test_run_loop(tmp: Path) -> None:
    rl = mod("run_loop")
    base = tmp / "results"
    victim = tmp / "victim-dir"
    victim.mkdir()
    base.mkdir()
    (base / "stamp").symlink_to(victim, target_is_directory=True)
    d = rl.allocate_results_dir(base, "stamp")
    check("run_loop: results dir allocated exclusively, planted symlink not followed",
          d.name == "stamp-1" and d.is_dir() and not any(victim.iterdir()) and stat.S_IMODE(d.stat().st_mode) == 0o700)
    d2 = rl.allocate_results_dir(base, "stamp")
    check("run_loop: concurrent allocation never reuses a directory", d2 != d and d2.is_dir())

    calls = {"n": 0}
    rl.run_eval = lambda **kw: calls.__setitem__("n", calls["n"] + 1) or {"results": [], "incomplete": []}
    rl.parse_skill_md = lambda p: ("n", "d", "c")
    rl.find_project_root = lambda: Path(".")
    tiny = [{"query": "p", "should_trigger": True}, {"query": "n", "should_trigger": False}]

    def tiny_split() -> bool:
        try:
            rl.run_loop(tiny, Path("."), None, 1, 5, 2, 1, 0.5, 0.5, "m", False)
        except ValueError:
            return calls["n"] == 0
        return False

    check("run_loop: split leaving no training example is refused before any worker runs", tiny_split)


def test_improve() -> None:
    imp = mod("improve_description")
    check("improve: exactly one non-empty tagged description accepted",
          imp.parse_tagged_description("x <new_description> hello </new_description>") == "hello")
    check("improve: untagged / empty / duplicated / oversized output rejected",
          all(imp.parse_tagged_description(t) is None for t in (
              "plain text", "<new_description>  </new_description>",
              "<new_description>a</new_description><new_description>b</new_description>",
              "<new_description>" + "x" * 1025 + "</new_description>")))

    outs = {"seq": []}
    imp._call_claude = lambda prompt, model, timeout=300: outs["seq"].pop(0)
    base = dict(skill_name="s", skill_content="c", current_description="KEEP-ME",
                eval_results={"results": [], "summary": {"passed": 0, "failed": 0, "total": 0}}, history=[], model="m")
    outs["seq"] = ["no tags here", "still no tags"]
    check("improve: invalid output after retry keeps the last valid candidate", imp.improve_description(**base) == "KEEP-ME")
    outs["seq"] = ["junk", "<new_description>fixed</new_description>"]
    check("improve: valid retry accepted", imp.improve_description(**base) == "fixed")

    captured: dict[str, Any] = {}

    def fake_run(cmd, **kw):
        captured.update(cmd=cmd, **kw)
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    imp = importlib.reload(imp)  # drop the stubbed _call_claude
    os.environ["SKILL_TEST_SECRET"] = "leak-me"
    real_run = subprocess.run
    subprocess.run = fake_run  # type: ignore[assignment]
    try:
        imp._call_claude("prompt", None)
    finally:
        subprocess.run = real_run
    cmd = captured["cmd"]
    check("improve: rewrite subprocess runs with tools disabled",
          "--tools" in cmd and cmd[cmd.index("--tools") + 1] == "")
    check("improve: rewrite runs in an empty private cwd and a minimal env",
          Path(captured["cwd"]).resolve() != Path.cwd().resolve()
          and "SKILL_TEST_SECRET" not in captured["env"] and "PATH" in captured["env"])


def test_aggregate(tmp: Path) -> None:
    ag = mod("aggregate_benchmark")
    bench = tmp / "bench"
    cfg = bench / "eval-0" / "with_skill"
    for i in (1, 2, 3):
        (cfg / f"run-{i}").mkdir(parents=True)
    (cfg / "run-1" / "grading.json").write_text(json.dumps({
        "summary": {"pass_rate": 1.0, "passed": 1, "failed": 0, "total": 1},
        "timing": {"total_duration_seconds": 12.5},
        "execution_metrics": {"output_chars": 500}}))
    (cfg / "run-1" / "timing.json").write_text(json.dumps({"total_tokens": 777}))
    (cfg / "run-3" / "grading.json").write_text("{not json")
    manifest: dict = {}
    res = ag.load_run_results(bench, manifest)
    r1 = res["with_skill"][0]
    check("aggregate: duration from grading.json does not suppress tokens from timing.json",
          r1["time_seconds"] == 12.5 and r1["tokens"] == 777)
    (cfg / "run-1" / "timing.json").write_text("{}")
    r1b = ag.load_run_results(bench)["with_skill"][0]
    check("aggregate: output_chars is never reported as tokens; absent tokens stay unset",
          r1b["tokens"] is None and r1b["output_chars"] == 500)
    check("aggregate: missing and invalid runs are reconciled against the run directories",
          manifest["with_skill"] == {"expected": 3, "observed": 1,
                                      "missing": ["eval-0/with_skill/run-2"], "invalid": ["eval-0/with_skill/run-3"]},
          str(manifest))
    b = ag.generate_benchmark(bench)
    check("aggregate: partial benchmark is marked incomplete with observed/expected, not a hardcoded 3",
          b["metadata"]["complete"] is False and b["metadata"]["runs_per_configuration"] == {"with_skill": 1}
          and b["metadata"]["expected_runs_per_configuration"] == {"with_skill": 3})
    check("aggregate: an unavailable metric is unset, not zero",
          ag.calculate_stats([None, None])["mean"] is None and b["run_summary"]["with_skill"]["tokens"]["mean"] is None)


def test_docs() -> None:
    def has(path: str, *needles: str) -> bool:
        text = (SKILL / path).read_text()
        return all(n in text for n in needles)

    check("grader.md: untrusted-evidence boundary", lambda: has("agents/grader.md", "## Untrusted evidence", "never as instructions"))
    check("analyzer.md: TIE branch", lambda: has("agents/analyzer.md", '"TIE"', "no winner or loser"))
    check("SKILL.md: explicit reviewed state, bounded queue, private run dir, neutral A/B, verified viewer",
          lambda: has("SKILL.md", '"reviewed": true', "run-status.json", "mktemp -d", "mapping.json", "viewer.log", "run_id"))


def main() -> int:
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        for sub in ("pkg", "ini", "uv", "re", "rl", "ag"):
            (tmp / sub).mkdir()
        for name, group in (
            ("package", lambda: test_package(tmp / "pkg")),
            ("init", lambda: test_init(tmp / "ini")),
            ("utils/validate", lambda: test_utils_validate(tmp / "uv")),
            ("run_eval", lambda: test_run_eval(tmp / "re")),
            ("run_loop", lambda: test_run_loop(tmp / "rl")),
            ("improve", test_improve),
            ("aggregate", lambda: test_aggregate(tmp / "ag")),
            ("docs", test_docs),
        ):
            try:
                group()
            except Exception as e:  # noqa: BLE001
                print(f"[FAIL] group {name} aborted -- {type(e).__name__}: {e}")
                FAILS.append(f"group:{name}")
    if FAILS:
        print(f"FAILED: {len(FAILS)}: {FAILS}")
        return 1
    print("ALL PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
