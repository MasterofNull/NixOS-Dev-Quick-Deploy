#!/usr/bin/env python3
"""Regression tests for the skill-creator eval viewer and trigger evaluator hardening.

Covers: no port-owner SIGTERM, symlink containment, script-safe embedded JSON,
viewer.html numeric coercion, same-origin/JSON-only feedback POST, run_eval
execution-failure accounting, drained-buffer parsing and full fallback scanning.
"""

import http.client
import importlib.util
import json
import os
import sys
import socket
import subprocess
import tempfile
import time
import threading
from functools import partial
from http.server import HTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / ".agent" / "skills" / "skill-creator"
FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" -- {detail}" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_viewer(tmp: Path) -> None:
    gr = load("sc_generate_review", SKILL / "eval-viewer" / "generate_review.py")
    src = (SKILL / "eval-viewer" / "generate_review.py").read_text()

    # H1: never signal the port owner
    check("no port-kill helper", not hasattr(gr, "_kill_port") and "lsof" not in src and "SIGTERM" not in src)

    # H3: script-safe JSON
    payload = {"x": "</script><script>alert(1)</script><!-- &   "}
    out = gr.script_safe_json(payload)
    check("embedded JSON has no <, >, &, U+2028/9",
          not any(c in out for c in ("<", ">", "&", " ", " ")), out)
    check("embedded JSON round-trips", json.loads(out) == payload)
    html = gr.generate_html([{"id": "r", "prompt": "</script>", "eval_id": 1, "outputs": [], "grading": None}], "s", {}, None)
    data_line = next((ln for ln in html.splitlines() if "const EMBEDDED_DATA" in ln), "")
    check("generated page data line has no raw </script>", bool(data_line) and "</" not in data_line, data_line[:120])

    # H2: symlink containment
    outside = tmp / "secret.txt"
    outside.write_text("TOP-SECRET")
    run = tmp / "ws" / "run-1"
    (run / "outputs").mkdir(parents=True)
    (run / "outputs" / "ok.txt").write_text("fine")
    (run / "outputs" / "leak.txt").symlink_to(outside)
    (run / "eval_metadata.json").write_text(json.dumps({"prompt": "p", "eval_id": 1}))
    built = gr.build_run(tmp / "ws", run)
    names = [o["name"] for o in built["outputs"]]
    check("in-workspace output embedded", "ok.txt" in names, str(names))
    check("symlink escaping outputs/ skipped", "leak.txt" not in names and "TOP-SECRET" not in json.dumps(built), str(names))

    # M4: viewer.html coerces numbers
    vh = (SKILL / "eval-viewer" / "viewer.html").read_text()
    check("viewer.html coerces grading counts", "countOf(summary.passed)" in vh and "(summary.passed || 0)" not in vh)

    # M5: feedback POST same-origin + JSON only
    fb = tmp / "feedback.json"
    handler = partial(gr.ReviewHandler, tmp / "ws", "s", fb, {}, None)
    srv = HTTPServer(("127.0.0.1", 0), handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    body = json.dumps({"reviews": []})

    def post(headers: dict) -> int:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("POST", "/api/feedback", body=body, headers=headers)
        code = c.getresponse().status
        c.close()
        return code

    jh = {"Content-Type": "application/json"}
    check("feedback POST same-origin JSON accepted", post({**jh, "Origin": f"http://127.0.0.1:{port}"}) == 200)
    check("feedback POST without Origin (non-browser) accepted", post(jh) == 200)
    check("feedback POST cross-origin rejected", post({**jh, "Origin": "http://evil.example"}) == 403)
    check("feedback POST other-port origin rejected", post({**jh, "Origin": f"http://127.0.0.1:{port + 1}"}) == 403)
    check("feedback POST non-JSON content type rejected", post({"Content-Type": "text/plain"}) == 415)
    check("feedback POST bad Host rejected", post({**jh, "Host": "evil.example"}) == 403)
    srv.shutdown()


def _serve(tmp: Path, portarg: str):
    env = dict(os.environ, BROWSER="true", PYTHONUNBUFFERED="1")
    proc = subprocess.Popen(
        [sys.executable, "-I", "-u", str(SKILL / "eval-viewer" / "generate_review.py"), str(tmp / "ws"), "--port", portarg],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env,
    )
    port = 0
    assert proc.stdout is not None
    for _ in range(40):
        line = proc.stdout.readline()
        if "URL:" in line:
            port = int(line.rsplit(":", 1)[1])
            break
    return proc, port


def test_serve(tmp: Path) -> None:
    """Real server: --port 0 URL carries the bound port; GET enforces Host (DNS rebinding)."""
    proc, port = _serve(tmp, "0")
    try:
        check("--port 0 prints the actually bound port", port > 0, str(port))
    finally:
        proc.kill()
        proc.wait()
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        free = sk.getsockname()[1]
    proc, port = _serve(tmp, str(free))
    try:
        def get(host: str) -> int:
            c = http.client.HTTPConnection("127.0.0.1", free, timeout=5)
            c.request("GET", "/", headers={"Host": host})
            code = c.getresponse().status
            c.close()
            return code

        check("GET with loopback Host served", get(f"localhost:{free}") == 200)
        check("GET with foreign Host rejected (DNS rebinding)", get("evil.example") == 403)
        check("GET with wrong-port Host rejected", get(f"localhost:{free + 1}") == 403)
    finally:
        proc.kill()
        proc.wait()


def test_run_loop() -> None:
    sys.path.insert(0, str(SKILL))
    rl: Any = importlib.import_module("scripts.run_loop")
    eval_set = [{"query": f"p{i}", "should_trigger": True} for i in range(10)] + [
        {"query": f"n{i}", "should_trigger": False} for i in range(10)]
    train, test = rl.split_eval_set(rl.normalize_eval_set(eval_set), 0.5)
    test_q = [q["id"] for q in test]
    calls = {"n": 0}

    def row(q: dict, ok: bool) -> dict:
        return {"id": q["id"], "query": q["query"], "should_trigger": q["should_trigger"], "trigger_rate": 1.0,
                "triggers": 1, "runs": 1, "pass": ok}

    def fake_run_eval(**kw):
        calls["n"] += 1
        it = calls["n"]
        results, incomplete = [], []
        for q in kw["eval_set"]:
            in_test = q["id"] in test_q
            idx = test_q.index(q["id"]) if in_test else -1
            if not in_test:
                results.append(row(q, it == 2))  # iteration 1: train fails; iteration 2: all pass
            elif it == 1:  # 6 pass, 3 fail, 1 incomplete
                if idx == 0:
                    incomplete.append({"id": q["id"], "query": q["query"], "should_trigger": q["should_trigger"], "status": "error"})
                else:
                    results.append(row(q, idx <= 6))
            else:  # 5 pass, 5 fail, complete
                results.append(row(q, idx < 5))
        return {"results": results, "incomplete": incomplete, "summary": {}}

    rl.run_eval = fake_run_eval
    rl.improve_description = lambda **kw: "improved"
    rl.parse_skill_md = lambda p: ("n", "d", "c")
    rl.find_project_root = lambda: Path(".")
    out = rl.run_loop(eval_set, Path("."), None, 1, 5, 3, 1, 0.5, 0.5, "m", False)
    h1 = out["history"][0]
    check("holdout denominator keeps the planned sample size", h1["test_total"] == 10 and h1["test_incomplete"] == 1,
          f"{h1['test_passed']}/{h1['test_total']} inc={h1.get('test_incomplete')}")
    check("iteration with an incomplete query is not selected as best",
          out["best_description"] == out["history"][1]["description"] and out["best_score"] == "5/10", out["best_score"])


def test_run_eval(tmp: Path) -> None:
    sys.path.insert(0, str(SKILL))
    re_mod = importlib.import_module("scripts.run_eval")

    bindir = tmp / "bin"
    bindir.mkdir()
    stub = bindir / "claude"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        '[ -n "$STUB_PRESLEEP" ] && sleep "$STUB_PRESLEEP"\n'
        'name="$(basename "$(printf %s .claude/commands/*.md)" .md)"\n'
        'case "$STUB_MODE" in\n'
        "  fail) exit 3 ;;\n"
        "  drain) printf '{\"type\":\"assistant\",\"message\":{\"content\":[{\"type\":\"tool_use\",\"name\":\"Read\",\"input\":{\"file_path\":\".claude/commands/%s.md\"}}]}}' \"$name\"; exit 0 ;;\n"
        "  scan) printf '{\"type\":\"assistant\",\"message\":{\"content\":[{\"type\":\"tool_use\",\"name\":\"Bash\",\"input\":{}}]}}\\n'\n"
        "        printf '{\"type\":\"assistant\",\"message\":{\"content\":[{\"type\":\"tool_use\",\"name\":\"Skill\",\"input\":{\"skill\":\"%s\"}}]}}\\n' \"$name\"\n"
        "        printf '{\"type\":\"result\"}\\n' ;;\n"
        "  none) printf '{\"type\":\"result\"}\\n' ;;\n"
        "  streamother) printf '{\"type\":\"stream_event\",\"event\":{\"type\":\"content_block_start\",\"content_block\":{\"type\":\"tool_use\",\"name\":\"Bash\"}}}\\n'\n"
        "        printf '{\"type\":\"assistant\",\"message\":{\"content\":[{\"type\":\"tool_use\",\"name\":\"Skill\",\"input\":{\"skill\":\"%s\"}}]}}\\n' \"$name\"\n"
        "        printf '{\"type\":\"result\"}\\n' ;;\n"
        "  errresult) printf '{\"type\":\"result\",\"subtype\":\"error_during_execution\",\"is_error\":true}\\n' ;;\n"
        "  okexit2) printf '{\"type\":\"result\",\"subtype\":\"success\"}\\n'; exit 2 ;;\n"
        "  hang) exec 1>&-; exec sleep 30 ;;\n"
        "  solo) [ \"$(printf '%s\\n' .claude/commands/*.md | wc -l)\" = 1 ] && printf '{\"type\":\"assistant\",\"message\":{\"content\":[{\"type\":\"tool_use\",\"name\":\"Read\",\"input\":{\"file_path\":\".claude/commands/%s.md\"}}]}}\\n{\"type\":\"result\"}\\n' \"$name\" ;;\n"
        "esac\n"
    )
    stub.chmod(0o755)
    os.environ["PATH"] = f"{bindir}:{os.environ['PATH']}"
    proj = tmp / "proj"
    proj.mkdir()

    def single(mode: str):
        os.environ["STUB_MODE"] = mode
        return re_mod.run_single_query("q", "demo", "desc", 10, str(proj))

    try:
        single("fail")
        check("failed worker raises, not a non-trigger", False, "returned a verdict")
    except re_mod.EvalExecutionError:
        check("failed worker raises, not a non-trigger", True)
    check("output left in pipe after child exit is parsed", single("drain") is True)
    check("fallback keeps scanning past a non-target tool call", single("scan") is True)
    check("clean run without trigger is a real non-trigger", single("none") is False)

    # round-2 findings: every exit path goes through classify_outcome
    check("unrelated stream tool call does not end the scan", single("streamother") is True)

    def raises(mode: str, timeout: int = 10) -> bool:
        os.environ["STUB_MODE"] = mode
        try:
            re_mod.run_single_query("q", "demo", "desc", timeout, str(proj))
        except re_mod.EvalExecutionError:
            return True
        return False

    check("error result is incomplete, not a verdict", raises("errresult"))
    check("non-zero exit after a result is incomplete", raises("okexit2"))
    t0 = time.time()
    hung = raises("hang", timeout=3)
    check("child that closes stdout but keeps running is bounded and incomplete",
          hung and time.time() - t0 < 12, f"hung={hung} elapsed={time.time() - t0:.1f}s")
    # round 3: parallel workers must not see each other's installed copy of the skill
    os.environ["STUB_PRESLEEP"] = "1"
    results: list[object] = []

    def worker() -> None:
        try:
            results.append(single("solo"))
        except Exception as e:  # noqa: BLE001
            results.append(e)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    os.environ["STUB_PRESLEEP"] = ""
    check("parallel workers with a shared project_root each see only their own skill copy",
          results == [True, True], str(results))
    co = getattr(re_mod, "classify_outcome", None)
    check("classify_outcome table", co is not None
          and co(True, False, None, True) == "triggered" and co(False, True, 0, False) == "not_triggered"
          and co(False, True, 1, False) == "incomplete" and co(False, False, 0, False) == "incomplete"
          and co(False, True, 0, True) == "incomplete")

    os.environ["STUB_MODE"] = "fail"
    res = re_mod.run_eval([{"query": "q", "should_trigger": True}], "demo", "desc", 1, 10, proj)
    check("failed worker reported as incomplete, never pass/fail",
          res["results"] == [] and res["summary"]["passed"] == 0 and res["summary"]["failed"] == 0
          and res["summary"]["incomplete"] == 1 and res["incomplete"][0]["status"] == "error", json.dumps(res["summary"]))


def main() -> int:
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        test_viewer(tmp)
        test_serve(tmp)
        test_run_loop()
        test_run_eval(tmp)
    if FAILS:
        print(f"FAILED: {len(FAILS)}: {FAILS}")
        return 1
    print("ALL PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
