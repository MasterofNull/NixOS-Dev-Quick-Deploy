#!/usr/bin/env python3
"""Regression tests for the skill-creator viewer and HTML half of the Codex exhaustive audit.

Covers eval-viewer/generate_review.py, eval-viewer/viewer.html, assets/eval_review.html and
scripts/generate_report.py. JS behavior runs under node with a tiny DOM shim when node is on PATH
(otherwise those checks are reported as SKIP and need manual verification, see the evidence doc).

Set SKILL_CREATOR_ROOT to a tree holding an older copy of the skill (for example from
`git archive d1a5474d3 .agent/skills/skill-creator`) to prove each test fails before the fix.
Each check is wrapped so an exception is a FAIL, not an abort. No test relies on sleep timing.
"""

import http.client
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable
from functools import partial
from http.server import HTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SKILL = Path(os.environ.get("SKILL_CREATOR_ROOT") or ROOT / ".agent" / "skills" / "skill-creator")
FAILS: list[str] = []
NODE = shutil.which("node")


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


def load(name: str, rel: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, SKILL / rel)
    assert spec and spec.loader
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


gr = load("gr_under_test", "eval-viewer/generate_review.py")
rep = load("rep_under_test", "scripts/generate_report.py")


def mkrun(ws: Path, rel: str, files: dict[str, str] | None = None, meta: dict | None = None) -> Path:
    d = ws / rel
    (d / "outputs").mkdir(parents=True)
    for n, c in (files or {"a.txt": "hello"}).items():
        (d / "outputs" / n).write_text(c)
    if meta is not None:
        (d / "eval_metadata.json").write_text(json.dumps(meta))
    return d


class Srv:
    """Review server on an ephemeral port, served from a thread."""

    def __init__(self, ws: Path):
        self.ws = ws
        handler = partial(gr.ReviewHandler, ws, "s", ws / "feedback.json", {}, None)
        self.httpd = HTTPServer(("127.0.0.1", 0), handler)
        self.port = self.httpd.server_port
        self.t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.t.start()

    def __enter__(self) -> "Srv":
        return self

    def __exit__(self, *a: object) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.t.join(5)

    def req(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None) -> tuple[int, dict]:
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse()
        raw = r.read()
        c.close()
        try:
            return r.status, json.loads(raw)
        except ValueError:
            return r.status, {"_raw": raw.decode("utf-8", "replace")}

    def post(self, obj: object) -> tuple[int, dict]:
        return self.req("POST", "/api/feedback", json.dumps(obj).encode(), {"Content-Type": "application/json"})

    def raw_post(self, content_length: str | None, body: bytes = b"", half_close: bool = False) -> int:
        s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        lines = ["POST /api/feedback HTTP/1.1", f"Host: 127.0.0.1:{self.port}", "Content-Type: application/json"]
        if content_length is not None:
            lines.append(f"Content-Length: {content_length}")
        s.sendall(("\r\n".join(lines) + "\r\n\r\n").encode() + body)
        if half_close:
            s.shutdown(socket.SHUT_WR)
        data = b""
        while b"\r\n" not in data:
            chunk = s.recv(4096)
            if not chunk:
                break
            data += chunk
        s.close()
        return int(data.split()[1])


GOOD_FB = {"reviews": [{"run_id": "r1", "feedback": "ok", "timestamp": "t"}], "status": "in_progress", "base_revision": 0}

# ---------------------------------------------------------------------------
# generate_review.py: discovery and reads
# ---------------------------------------------------------------------------


def t_discovery_no_symlink_dirs() -> bool:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        ws, outside = base / "ws", base / "outside"
        mkrun(ws, "real")
        mkrun(outside, "evil", {"secret.txt": "TOPSECRET"})
        (ws / "linked").symlink_to(outside, target_is_directory=True)
        (ws / "loop").symlink_to(ws, target_is_directory=True)
        runs = gr.find_runs(ws)
        blob = json.dumps(runs)
        return [r["id"] for r in runs] == ["real"] and "TOPSECRET" not in blob


def t_outputs_symlink_dir_skipped() -> bool:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        ws, outside = base / "ws", base / "outside"
        (outside / "o").mkdir(parents=True)
        (outside / "o" / "secret.txt").write_text("TOPSECRET")
        (ws / "run").mkdir(parents=True)
        (ws / "run" / "outputs").symlink_to(outside / "o", target_is_directory=True)
        return "TOPSECRET" not in json.dumps(gr.find_runs(ws))


def t_contained_metadata_reads() -> bool:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        ws = base / "ws"
        d = mkrun(ws, "run")
        (base / "meta.json").write_text(json.dumps({"prompt": "SECRETPROMPT", "eval_id": 1}))
        (base / "grade.json").write_text(json.dumps({"summary": {"passed": 99}, "note": "SECRETGRADE"}))
        (base / "tr.md").write_text("## Eval Prompt\n\nSECRETTRANSCRIPT\n")
        (d / "eval_metadata.json").symlink_to(base / "meta.json")
        (d / "grading.json").symlink_to(base / "grade.json")
        (d / "transcript.md").symlink_to(base / "tr.md")
        blob = json.dumps(gr.find_runs(ws))
        return not any(s in blob for s in ("SECRETPROMPT", "SECRETGRADE", "SECRETTRANSCRIPT"))


def t_sort_missing_eval_id() -> bool:
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        mkrun(ws, "a", meta={"prompt": "p", "eval_id": 3})
        mkrun(ws, "b")
        mkrun(ws, "c", meta={"prompt": "p", "eval_id": 1})
        ids = [r["id"] for r in gr.find_runs(ws)]
        return ids == ["c", "a", "b"]


def t_run_ids_injective() -> bool:
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        mkrun(ws, "a/b-c")
        mkrun(ws, "a-b/c")
        ids = [r["id"] for r in gr.find_runs(ws)]
        return len(ids) == 2 and len(set(ids)) == 2


def t_budgets() -> bool:
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        d = mkrun(ws, "run", {"small.txt": "x"})
        with open(d / "outputs" / "big.txt", "wb") as f:
            f.truncate(5 << 20)
        with open(d / "outputs" / "big.png", "wb") as f:
            f.truncate(5 << 20)
        run = gr.find_runs(ws)[0]
        by = {o["name"]: o for o in run["outputs"]}
        return (
            len(by["big.txt"]["content"]) < (1 << 20)
            and by["big.png"]["type"] == "omitted"
            and "data_uri" not in by["big.png"]
            and by["small.txt"]["content"] == "x"
            and len(json.dumps(run)) < (3 << 20)
        )


# ---------------------------------------------------------------------------
# generate_review.py: feedback server
# ---------------------------------------------------------------------------


def t_feedback_symlink_not_followed() -> bool:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        ws = base / "ws"
        mkrun(ws, "run")
        victim = base / "victim.txt"
        victim.write_text("PRECIOUS")
        (ws / "feedback.json").symlink_to(victim)
        with Srv(ws) as s:
            st, body = s.req("GET", "/api/feedback")
            leak = "PRECIOUS" in json.dumps(body)
            s.post(GOOD_FB)
        return victim.read_text() == "PRECIOUS" and not leak and not (ws / "feedback.json").is_symlink()


def t_feedback_atomic_replace() -> bool:
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        mkrun(ws, "run")
        with Srv(ws) as s:
            s.post(GOOD_FB)
            ino1 = os.stat(ws / "feedback.json").st_ino
            st, body = s.post({**GOOD_FB, "base_revision": 1})
            ino2 = os.stat(ws / "feedback.json").st_ino
            leftovers = [p.name for p in ws.iterdir() if p.name.startswith(".feedback.")]
            mode = os.stat(ws / "feedback.json").st_mode & 0o777
        return st == 200 and ino1 != ino2 and not leftovers and mode & 0o077 == 0


def t_content_length_validation() -> bool:
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        mkrun(ws, "run")
        with Srv(ws) as s:
            codes = {
                "abc": s.raw_post("abc"),
                "negative": s.raw_post("-5"),
                "huge": s.raw_post(str(1 << 40)),
                "missing": s.raw_post(None),
                "short": s.raw_post("100", b"{}", half_close=True),
            }
            alive = s.req("GET", "/api/feedback")[0] == 200
        return codes == {"abc": 400, "negative": 400, "huge": 413, "missing": 411, "short": 400} and alive


def t_read_timeout_configured() -> bool:
    t = getattr(gr.ReviewHandler, "timeout", None)
    return isinstance(t, (int, float)) and 0 < t <= 60


def t_feedback_schema_validation() -> bool:
    bad = [
        {"reviews": [1], "status": "in_progress", "base_revision": 0},
        {"reviews": [{"run_id": "a", "feedback": 5}], "status": "in_progress", "base_revision": 0},
        {"reviews": [{"run_id": "a", "feedback": "x"}, {"run_id": "a", "feedback": "y"}], "status": "in_progress", "base_revision": 0},
        {"reviews": [], "status": "bogus", "base_revision": 0},
        {"reviews": [], "status": "complete", "base_revision": 0, "extra": 1},
        {"reviews": "nope", "status": "complete", "base_revision": 0},
        {"reviews": [], "status": "complete", "base_revision": -1},
        {"reviews": [], "status": "complete", "base_revision": "0"},
    ]
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        mkrun(ws, "run")
        with Srv(ws) as s:
            codes = [s.post(b)[0] for b in bad]
            exists = (ws / "feedback.json").exists()
            ok = s.post(GOOD_FB)[0]
            legacy = s.post({"reviews": []})[0]
        return all(c == 400 for c in codes) and not exists and ok == 200 and legacy == 200


def t_malformed_legacy_reported() -> bool:
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        mkrun(ws, "run")
        (ws / "feedback.json").write_text(json.dumps({"reviews": [1, {"run_id": None}]}))
        with Srv(ws) as s:
            st, body = s.req("GET", "/api/feedback")
            st2, _ = s.post({**GOOD_FB, "base_revision": 0})
        return st == 200 and "malformed" in str(body.get("warning", "")) and body.get("reviews") == [] and st2 == 200


def t_stale_revision_rejected() -> bool:
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        mkrun(ws, "run")
        with Srv(ws) as s:
            first = s.post(GOOD_FB)
            stale = s.post({**GOOD_FB, "reviews": [{"run_id": "r1", "feedback": "late", "timestamp": "t"}]})
            data = json.loads((ws / "feedback.json").read_text())
        return first == (200, {"ok": True, "revision": 1}) and stale[0] == 409 and data["reviews"][0]["feedback"] == "ok"


def t_host_and_origin_checks_kept() -> bool:
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        mkrun(ws, "run")
        with Srv(ws) as s:
            g = s.req("GET", "/", headers={"Host": "evil.example"})[0]
            p = s.req("POST", "/api/feedback", json.dumps(GOOD_FB).encode(),
                      {"Content-Type": "application/json", "Origin": "http://evil.example"})[0]
            c = s.req("POST", "/api/feedback", json.dumps(GOOD_FB).encode(), {"Content-Type": "text/plain"})[0]
        return (g, p, c) == (403, 403, 415)


# ---------------------------------------------------------------------------
# generate_report.py
# ---------------------------------------------------------------------------


def _report(**over: Any) -> dict:
    h1 = {"iteration": 1, "description": "d1", "train_results": [
        {"query": "q1", "should_trigger": True, "triggers": 1, "runs": 1, "pass": True},
        {"query": "q2", "should_trigger": True, "triggers": 1, "runs": 1, "pass": True}],
        "test_results": [], "train_passed": 2, "test_passed": None}
    h2 = {"iteration": 2, "description": "d2", "train_results": [
        {"query": "q1", "should_trigger": True, "triggers": 0, "runs": 1, "pass": False}],
        "train_incomplete": 1, "test_results": [], "train_passed": 0, "test_passed": None}
    d = {"history": [h1, h2], "original_description": "o", "best_description": "b", "best_score": "2/2"}
    d.update(over)
    return d


def t_report_escapes_strings() -> bool:
    evil = '</script><img src=x onerror=alert(1)>"\''
    h = rep.generate_html(_report(original_description=evil, best_description=evil, best_score=evil), skill_name=evil)
    h2 = rep.generate_html(_report(history=[{"iteration": evil, "description": evil, "train_results": [
        {"query": evil, "should_trigger": True, "triggers": 1, "runs": 1, "pass": True}]}]), skill_name="s")
    return all("<img" not in x and "</script>" not in x and "onerror=alert(1)>" not in x for x in (h, h2))


def t_report_rejects_non_numeric() -> bool:
    for bad in ('<img src=x onerror=1>', -1, 1.5, True, None):
        d = _report()
        d["history"][0]["train_results"][0]["triggers"] = bad
        try:
            rep.generate_html(d)
        except ValueError:
            continue
        return False
    try:
        rep.generate_html(_report(iterations_run="<b>1</b>"))
    except ValueError:
        return True
    return False


def t_report_incomplete_and_basis() -> bool:
    h = rep.generate_html(_report(selection_basis="validation", best_validation_score="3/4"))
    return "n/a<span" in h and "incomplete" in h and "3/4" in h and "validation" in h and "(test)" not in h


# ---------------------------------------------------------------------------
# assets/eval_review.html and its renderer
# ---------------------------------------------------------------------------

EVIL = "</script><img src=x onerror=alert(1)><!--"


def t_eval_review_renderer_script_safe() -> bool:
    page = gr.render_eval_review(
        [{"query": EVIL, "should_trigger": True}], "<b>n</b>" + EVIL, "d" + EVIL, "run-ID_12345678"
    )
    tmpl = (SKILL / "assets" / "eval_review.html").read_text()
    return (
        page.count("</script>") == tmpl.count("</script>")
        and "<img src=x" not in page
        and "<!--" not in page
        and "run-ID_12345678" in page
        and "__EVAL_DATA_PLACEHOLDER__" not in page
    )


def t_eval_review_renderer_validates() -> bool:
    for args in (
        ("nope", "n", "d", "run-id-12345"),
        ([{"query": 1, "should_trigger": True}], "n", "d", "run-id-12345"),
        ([{"query": "q", "should_trigger": "yes"}], "n", "d", "run-id-12345"),
        ([], "n", "d", "short"),
        ([], "n", "d", "bad id with spaces!"),
        ([], 5, "d", "run-id-12345"),
    ):
        try:
            gr.render_eval_review(*args)
        except ValueError:
            continue
        return False
    return True


def t_eval_review_template_static() -> bool:
    t = (SKILL / "assets" / "eval_review.html").read_text()
    body = t.split("<body>")[1]
    return (
        "__RUN_ID_PLACEHOLDER__" in t
        and "innerHTML" not in t
        and "onclick=" not in t
        and "onchange=" not in t
        and "__SKILL_NAME_PLACEHOLDER__" not in body.split("<script>")[0]
        and "__SKILL_DESCRIPTION_PLACEHOLDER__" not in body.split("<script>")[0]
    )


# ---------------------------------------------------------------------------
# viewer.html static properties
# ---------------------------------------------------------------------------


def t_viewer_static() -> bool:
    t = (SKILL / "eval-viewer" / "viewer.html").read_text()
    return (
        "innerHTML" not in t
        and "insertAdjacentHTML" not in t
        and "document.write" not in t
        and "sheetjs" not in t.lower()
        and "XLSX." not in t
    )


# ---------------------------------------------------------------------------
# JS behavior under node with a DOM shim
# ---------------------------------------------------------------------------

SHIM = r"""
const fs = require('fs'), vm = require('vm');
const INNER = [], FOCUS = [], POSTS = [];
const esc = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
class TextNode { constructor(t) { this.nodeType = 3; this._t = String(t); this.children = []; }
  get textContent() { return this._t; } }
class El {
  constructor(tag) { this.nodeType = 1; this.tagName = String(tag).toUpperCase(); this.children = []; this._text = '';
    this.style = { cssText: '' }; this.dataset = {}; this.className = ''; this.listeners = {}; this.value = '';
    this.checked = false; this.title = ''; this.href = ''; this.download = ''; this.scrollTop = 0; this.disabled = false;
    const self = this; this.classList = { add() {}, remove() {}, toggle() {}, contains() { return false; } }; }
  appendChild(c) { this.children.push(c); return c; }
  removeChild(c) { this.children = this.children.filter(x => x !== c); return c; }
  append(...cs) { cs.forEach(c => this.appendChild(typeof c === 'string' ? new TextNode(c) : c)); }
  replaceChildren(...cs) { this.children = []; this._text = ''; cs.forEach(c => this.appendChild(c)); }
  set textContent(v) { this.children = []; this._text = String(v); }
  get textContent() { return this._text + this.children.map(c => c.textContent).join(''); }
  set innerHTML(v) { INNER.push(String(v)); this.children = []; this._text = ''; }
  get innerHTML() { return esc(this.textContent); }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  focus() { FOCUS.push(this); }
  click() {}
  all() { return [this, ...this.children.flatMap(c => c.all ? c.all() : [c])]; }
  querySelector(sel) {
    const m = sel.match(/^tr\[data-item-id="(\d+)"\] textarea$/);
    if (m) { const tr = this.all().find(n => n.tagName === 'TR' && n.dataset.itemId === m[1]);
      return tr ? tr.all().find(n => n.tagName === 'TEXTAREA') || null : null; }
    return new El('div');
  }
  querySelectorAll() { return []; }
}
const byId = {};
const document = {
  title: '', body: new El('body'),
  createElement: t => new El(t), createTextNode: t => new TextNode(t),
  getElementById: id => byId[id] || (byId[id] = new El('div')),
  querySelector: () => new El('div'), querySelectorAll: () => [], addEventListener() {},
};
let timers = [];
function mkctx(extra) {
  const ctx = vm.createContext({ document, console, URL: { createObjectURL: b => { ctx.__blob = b; return 'blob:x'; }, revokeObjectURL() {} },
    Blob: class { constructor(parts) { this.text = parts.join(''); } },
    setTimeout: f => { timers.push(f); return timers.length; }, clearTimeout: id => { if (id) timers[id - 1] = null; },
    alert: m => { ctx.__alerts.push(m); }, __alerts: [], atob: s => Buffer.from(s, 'base64').toString('binary'), ...extra });
  return ctx;
}
function loadPage(html, replacements, extra) {
  let s = fs.readFileSync(html, 'utf8');
  s = s.match(/<script>([\s\S]*?)<\/script>/g).pop().replace(/^<script>|<\/script>$/g, '');
  for (const [k, v] of Object.entries(replacements)) s = s.split(k).join(v);
  s = s.replace('init();\n    renderBenchmark();', 'globalThis.__init = init();\n    renderBenchmark();');
  const ctx = mkctx(extra);
  vm.runInContext(s, ctx);
  return ctx;
}
const tick = () => new Promise(r => setImmediate(r));
async function flush() { for (let i = 0; i < 5; i++) await tick(); }
async function runTimers() { const t = timers.filter(Boolean); timers = []; t.forEach(f => f()); await flush(); }
function walk(n, f) { f(n); (n.children || []).forEach(c => walk(c, f)); }
function fakeFetch(handler) {
  return async (url, opts) => {
    const rec = { url, method: (opts && opts.method) || 'GET', body: opts && opts.body ? JSON.parse(opts.body) : null };
    if (rec.method === 'POST') POSTS.push(rec);
    const r = await handler(rec);
    if (r === 'network') throw new TypeError('network');
    return { ok: r.status >= 200 && r.status < 300, status: r.status, json: async () => r.json };
  };
}
const ev = (ctx, code) => vm.runInContext(code, ctx);
module.exports = { ev, INNER, FOCUS, POSTS, byId, document, loadPage, flush, runTimers, walk, fakeFetch, tick };
"""


def node_run(scenario: str, extra_files: dict[str, str] | None = None) -> Any:
    assert NODE, "node not available"
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        (tdp / "shim.js").write_text(SHIM)
        (tdp / "scenario.js").write_text(
            "const S = require('./shim.js');\nconst { ev, INNER, FOCUS, POSTS, byId, loadPage, flush, runTimers, walk, fakeFetch } = S;\n"
            "const VIEWER = process.env.VIEWER_HTML, EVALREV = process.env.EVAL_HTML;\n"
            "(async () => {\n" + scenario + "\n})().then(r => { console.log('RESULT ' + JSON.stringify(r)); }, e => { console.log('RESULT ' + JSON.stringify({ error: String(e && e.stack || e) })); });\n"
        )
        env = {**os.environ,
               "VIEWER_HTML": str(SKILL / "eval-viewer" / "viewer.html"),
               "EVAL_HTML": str(SKILL / "assets" / "eval_review.html")}
        for k, v in (extra_files or {}).items():
            (tdp / k).write_text(v)
        p = subprocess.run([NODE, str(tdp / "scenario.js")], capture_output=True, text=True, timeout=60, env=env, cwd=td)
        line = [ln for ln in p.stdout.splitlines() if ln.startswith("RESULT ")]
        if not line:
            raise RuntimeError(f"no result: {p.stdout[-300:]} {p.stderr[-300:]}")
        res = json.loads(line[-1][7:])
        if isinstance(res, dict) and "error" in res:
            raise RuntimeError(res["error"][:400])
        return res


VIEWER_BASE = """
function embedded(extra) { return Object.assign({ skill_name: 's', runs: [{ id: 'r1', prompt: 'p', outputs: [], grading: null }, { id: 'r2', prompt: 'p', outputs: [], grading: null }],
  previous_feedback: {}, previous_outputs: {} }, extra || {}); }
function page(emb, handler) {
  const f = fakeFetch(handler || (async () => ({ status: 404, json: {} })));
  return loadPage(VIEWER, { '/*__EMBEDDED_DATA__*/': 'const EMBEDDED_DATA = ' + JSON.stringify(emb) + ';' }, { fetch: f });
}
"""


def t_js_benchmark_no_markup_injection() -> bool:
    evil = '"><img src=x onerror=alert(1)>'
    bench = {
        "metadata": {"skill_name": evil, "timestamp": evil, "evals_run": [evil], "runs_per_configuration": evil},
        "run_summary": {"with_skill": {"pass_rate": {"mean": 0.5, "stddev": 0.1, "n": 2}},
                        "without_skill": {"pass_rate": {"mean": 0.2, "stddev": 0.1, "n": 2}},
                        "delta": {"pass_rate": evil}},
        "runs": [{"eval_id": 1, "eval_name": evil, "configuration": "with_skill", "run_number": evil,
                  "result": {"pass_rate": evil, "passed": evil, "total": evil, "time_seconds": evil, "errors": evil},
                  "expectations": [{"text": evil, "passed": True, "evidence": evil}]}],
        "notes": [evil],
    }
    res = node_run(VIEWER_BASE + f"""
const ctx = page(embedded({{ benchmark: {json.dumps(bench)} }}));
await ctx.__init; await flush();
const imgs = []; const titles = [];
walk(byId['benchmark-content'], n => {{ if (n.tagName === 'IMG') imgs.push(1); if (n.title) titles.push(n.title); }});
return {{ imgs: imgs.length, inner: INNER.filter(s => s.includes('<img')).length, titles, text: byId['benchmark-content'].textContent }};
""")
    return res["imgs"] == 0 and res["inner"] == 0 and any("onerror" in t for t in res["titles"]) and "n/a" in res["text"]


def t_js_benchmark_null_is_na() -> bool:
    bench = {
        "metadata": {"complete": False, "missing_runs": ["eval-1/with_skill/run-2"], "invalid_runs": ["eval-2/without_skill/run-1"]},
        "run_summary": {"with_skill": {"pass_rate": {"mean": None, "stddev": None, "min": None, "max": None, "n": 0}},
                        "without_skill": {"pass_rate": {"mean": 0.5, "stddev": 0.0, "n": 1}},
                        "delta": {"pass_rate": "n/a"}},
        "runs": [{"eval_id": 1, "configuration": "with_skill", "run_number": 1,
                  "result": {"pass_rate": None, "passed": None, "total": None, "time_seconds": None}}],
    }
    res = node_run(VIEWER_BASE + f"""
const ctx = page(embedded({{ benchmark: {json.dumps(bench)} }}));
await ctx.__init; await flush();
return {{ text: byId['benchmark-content'].textContent }};
""")
    t = res["text"]
    return "NaN" not in t and "undefined" not in t and "0% (0/0)" not in t and "Pass Raten/a" in t and "1 missing" in t and "1 invalid" in t and "INCOMPLETE" in t


def t_js_feedback_loads_with_previous() -> bool:
    res = node_run(VIEWER_BASE + """
const ctx = page(embedded({ previous_feedback: { r1: 'old' }, previous_outputs: { r1: [] } }), async rec =>
  rec.method === 'GET' ? { status: 200, json: { revision: 4, reviews: [{ run_id: 'r1', feedback: 'saved-now', timestamp: 't' }] } } : { status: 200, json: { ok: true, revision: 5 } });
await ctx.__init; await flush();
return { value: byId['feedback'].value };
""")
    return res["value"] == "saved-now"


def t_js_save_failure_not_reported_as_saved() -> bool:
    res = node_run(VIEWER_BASE + """
let mode = 500;
const ctx = page(embedded(), async rec => rec.method === 'GET' ? { status: 200, json: { revision: 0, reviews: [] } }
  : (mode === 500 ? { status: 500, json: { error: 'disk' } } : { status: 200, json: { ok: true, revision: 1 } }));
await ctx.__init; await flush();
byId['feedback'].value = 'my edit';
await ctx.saveCurrentFeedback(); await flush();
const afterFail = byId['feedback-status'].textContent;
const kept = ev(ctx, 'feedbackMap').r1;
mode = 200;
await ctx.saveCurrentFeedback(); await flush();
return { afterFail, kept, afterOk: byId['feedback-status'].textContent, lastPost: POSTS[POSTS.length - 1].body };
""")
    return (res["afterFail"] != "Saved" and "Not saved" in res["afterFail"] and res["kept"] == "my edit"
            and res["afterOk"] == "Saved" and res["lastPost"]["reviews"][0]["feedback"] == "my edit")


def t_js_submit_requires_ack() -> bool:
    res = node_run(VIEWER_BASE + """
let mode = 'http500';
const ctx = page(embedded(), async rec => rec.method === 'GET' ? { status: 200, json: { revision: 0, reviews: [] } }
  : mode === 'http500' ? { status: 500, json: { error: 'x' } } : mode === 'noack' ? { status: 200, json: {} } : { status: 200, json: { ok: true, revision: 1 } });
const overlay = S.document.getElementById('done-overlay'); let shown = false;
overlay.classList = { add(c) { if (c === 'visible') shown = true; }, remove() { shown = false; }, toggle() {}, contains() { return false; } };
await ctx.__init; await flush();
byId['feedback'].value = 'kept';
ctx.showDoneDialog(); await flush();
const shownAfter500 = shown; const submittedAfter500 = ev(ctx, 'submitted');
mode = 'noack'; ctx.showDoneDialog(); await flush(); const shownNoAck = shown;
mode = 'ok'; ctx.showDoneDialog(); await flush();
return { shownAfter500, submittedAfter500, shownNoAck, shownOk: shown, fb: ev(ctx, 'feedbackMap').r1 };
""")
    return (res["shownAfter500"] is False and res["submittedAfter500"] is False and res["shownNoAck"] is False
            and res["shownOk"] is True and res["fb"] == "kept")


def t_js_no_in_progress_after_complete() -> bool:
    res = node_run(VIEWER_BASE + """
const ctx = page(embedded(), async rec => rec.method === 'GET' ? { status: 200, json: { revision: 0, reviews: [] } }
  : { status: 200, json: { ok: true, revision: POSTS.length } });
await ctx.__init; await flush();
byId['feedback'].value = 'typed';
byId['feedback'].listeners.input.forEach(f => f());   // arms the 800ms autosave
ctx.showDoneDialog(); await flush();
await runTimers();                                     // a pending autosave must have been cancelled
ctx.closeDoneDialog(); await flush();                  // dismissal is UI-only
ctx.navigate(1); await flush();                        // navigation autosave must not downgrade either
await runTimers();
return { statuses: POSTS.map(p => p.body.status), revs: POSTS.map(p => p.body.base_revision) };
""")
    return res["statuses"] == ["complete"] and res["revs"] == [0]


def t_js_revision_advances_and_serializes() -> bool:
    res = node_run(VIEWER_BASE + """
let inflight = 0, maxInflight = 0;
const ctx = page(embedded(), async rec => {
  if (rec.method === 'GET') return { status: 200, json: { revision: 7, reviews: [] } };
  inflight++; maxInflight = Math.max(maxInflight, inflight); await S.tick(); await S.tick(); inflight--;
  return { status: 200, json: { ok: true, revision: rec.body.base_revision + 1 } };
});
await ctx.__init; await flush();
byId['feedback'].value = 'a';
const p1 = ctx.saveCurrentFeedback(); byId['feedback'].value = 'ab'; const p2 = ctx.saveCurrentFeedback();
await Promise.all([p1, p2]); await flush();
return { maxInflight, revs: POSTS.map(p => p.body.base_revision) };
""")
    return res["maxInflight"] == 1 and res["revs"] == [7, 8]


def t_js_grades_dom_only() -> bool:
    evil = '<img src=x onerror=alert(1)>'
    emb = {"runs": [{"id": "r1", "prompt": "p", "outputs": [], "grading": {
        "summary": {"pass_rate": evil, "passed": evil, "failed": 1, "total": 2},
        "expectations": [{"text": evil, "passed": True, "evidence": evil}]}}]}
    res = node_run(VIEWER_BASE + f"""
const ctx = page(embedded({json.dumps(emb)}));
await ctx.__init; await flush();
let imgs = 0; walk(byId['grades-content'], n => {{ if (n.tagName === 'IMG') imgs++; }});
return {{ imgs, inner: INNER.filter(s => s.includes('<img')).length, text: byId['grades-content'].textContent }};
""")
    return res["imgs"] == 0 and res["inner"] == 0 and "n/a" in res["text"]


def t_js_eval_review_focus_and_export() -> bool:
    res = node_run("""
const ctx = loadPage(EVALREV, { '__EVAL_DATA_PLACEHOLDER__': JSON.stringify([{ query: 'neg', should_trigger: false }, { query: 'pos', should_trigger: true }]),
  '__SKILL_NAME_PLACEHOLDER__': JSON.stringify('<b>nm</b>'), '__SKILL_DESCRIPTION_PLACEHOLDER__': JSON.stringify('<i>desc</i>'),
  '__RUN_ID_PLACEHOLDER__': JSON.stringify('run-abc-12345') });
const nameText = byId['skill-name'].textContent, descText = byId['skill-desc'].textContent;
ctx.addRow();
const focused = FOCUS[FOCUS.length - 1];
// find the item that owns the focused textarea
let owner = null; walk(byId['eval-body'], n => { if (n.tagName === 'TR' && n.children[0] && n.children[0].children[0] === focused) owner = n; });
const rows = byId['eval-body'].children.filter(r => r.tagName === 'TR' && r.dataset.itemId);
const lastRowId = rows[rows.length - 1].dataset.itemId;
focused.value = 'new one'; focused.listeners.input.forEach(f => f());
ctx.exportEvalSet();
const exported = JSON.parse(ctx.__blob.text);
return { nameText, descText, ownerId: owner && owner.dataset.itemId, lastRowId, exported, innerHtmlSets: INNER.length };
""")
    return (res["nameText"] == "<b>nm</b>" and res["descText"] == "<i>desc</i>" and res["ownerId"] != res["lastRowId"]
            and res["exported"]["run_id"] == "run-abc-12345"
            and {"query": "new one", "should_trigger": True} in res["exported"]["eval_set"] and res["innerHtmlSets"] == 0)


def t_js_eval_review_rejects_bad_run_id() -> bool:
    res = node_run("""
const ctx = loadPage(EVALREV, { '__EVAL_DATA_PLACEHOLDER__': '[]', '__SKILL_NAME_PLACEHOLDER__': '"n"', '__SKILL_DESCRIPTION_PLACEHOLDER__': '"d"',
  '__RUN_ID_PLACEHOLDER__': '"bad id!"' });
ctx.exportEvalSet();
return { blob: ctx.__blob === undefined, alerts: ctx.__alerts.length };
""")
    return res["blob"] is True and res["alerts"] == 1


def main() -> None:
    py_checks: list[tuple[str, Callable[[], Any]]] = [
        ("H discovery: symlinked dirs and cycles are not followed", t_discovery_no_symlink_dirs),
        ("H discovery: symlinked outputs dir is skipped", t_outputs_symlink_dir_skipped),
        ("H reads: metadata/transcript/grading symlinks are not read", t_contained_metadata_reads),
        ("H feedback: symlinked feedback.json is neither read nor truncated", t_feedback_symlink_not_followed),
        ("H feedback: write is an atomic private replace", t_feedback_atomic_replace),
        ("H report: every string is escaped", t_report_escapes_strings),
        ("H report: non-numeric counts are rejected", t_report_rejects_non_numeric),
        ("H eval_review: renderer is script-safe", t_eval_review_renderer_script_safe),
        ("H eval_review: renderer validates inputs", t_eval_review_renderer_validates),
        ("H eval_review: template has no raw placeholders in HTML, no innerHTML/inline handlers", t_eval_review_template_static),
        ("M server: Content-Length validated, bad requests get 4xx", t_content_length_validation),
        ("M server: read timeout configured", t_read_timeout_configured),
        ("M discovery: budgets bound file and page size", t_budgets),
        ("M viewer: no spreadsheet parsing and no innerHTML", t_viewer_static),
        ("M sort: missing eval_id tolerated", t_sort_missing_eval_id),
        ("M ids: run IDs are injective", t_run_ids_injective),
        ("M feedback: full schema validated, 4xx on invalid", t_feedback_schema_validation),
        ("M feedback: malformed legacy file reported", t_malformed_legacy_reported),
        ("M feedback: stale revision rejected", t_stale_revision_rejected),
        ("R round-3: Host/Origin/Content-Type checks preserved", t_host_and_origin_checks_kept),
        ("report: incomplete shown as n/a and validation labelled", t_report_incomplete_and_basis),
    ]
    js_checks: list[tuple[str, Callable[[], Any]]] = [
        ("H viewer: benchmark rows built without markup injection", t_js_benchmark_no_markup_injection),
        ("H viewer: grades built without markup injection", t_js_grades_dom_only),
        ("M viewer: null stats render n/a, missing/invalid shown", t_js_benchmark_null_is_na),
        ("M viewer: current feedback loads despite previous workspace", t_js_feedback_loads_with_previous),
        ("M viewer: failed save is not shown as saved and edits are kept", t_js_save_failure_not_reported_as_saved),
        ("M viewer: submit success needs HTTP ok and ack", t_js_submit_requires_ack),
        ("M viewer: no in_progress write after complete", t_js_no_in_progress_after_complete),
        ("M viewer: writes serialized with advancing revision", t_js_revision_advances_and_serializes),
        ("L eval_review: new row focused by id; run_id exported; name via textContent", t_js_eval_review_focus_and_export),
        ("H eval_review: invalid run_id blocks export", t_js_eval_review_rejects_bad_run_id),
    ]
    for name, fn in py_checks:
        check(name, fn)
    for name, fn in js_checks:
        if NODE:
            check(name, fn)
        else:
            print(f"[SKIP] {name} -- node not on PATH; verify manually (see evidence doc)")

    print(f"\n{len(FAILS)} failed" if FAILS else "\nAll viewer checks passed")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
