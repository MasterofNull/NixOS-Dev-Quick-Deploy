#!/usr/bin/env python3
"""Regression tests for the PR #972 exhaustive-review findings (High 1, Medium 2-7)."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SKILLS = REPO / ".agent" / "skills"
PACKAGE_SKILL = SKILLS / "skill-creator" / "scripts" / "package_skill.py"
SYNC_DOCS_PY = SKILLS / "project-import" / "scripts" / "sync_docs.py"
MCP_DIRECTORY = SKILLS / "mcp-server" / "scripts" / "mcp_directory.py"
GENERATE_REVIEW = SKILLS / "skill-creator" / "eval-viewer" / "generate_review.py"
SYNC_SH = Path(os.environ.get("PR972_SYNC_SH", str(REPO / "scripts" / "data" / "sync-docs-to-ai.sh")))
PROJECT_INIT_MD = REPO / ".claude" / "commands" / "project-init.md"
COLLAB_ROUND = REPO / "scripts" / "ai" / "aq-collab-round"
BASE_NIX = REPO / "nix" / "home" / "base.nix"


def load(path: Path, name: str):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


class PackageSkillByPath(unittest.TestCase):
    """High 1: `aqd skill package` runs package_skill.py by path; it must not need the scripts package."""

    def _make_skill(self, root: Path) -> Path:
        skill = root / "demo-skill"
        skill.mkdir()
        (skill / "SKILL.md").write_text("---\nname: demo-skill\ndescription: Demo skill for packaging tests.\n---\n\n# Demo\n")
        return skill

    def _run(self, cwd: Path, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(PACKAGE_SKILL), *args], cwd=cwd, capture_output=True, text=True, timeout=60)

    def test_package_by_path_from_repo_root(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            out = tmp / "out"
            out.mkdir()
            proc = self._run(REPO, str(self._make_skill(tmp)), str(out))
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertTrue((out / "demo-skill.skill").is_file())

    def test_package_by_path_from_tmp_cwd(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            out = tmp / "out"
            out.mkdir()
            proc = self._run(tmp, str(self._make_skill(tmp)), str(out))
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertTrue((out / "demo-skill.skill").is_file())

    def test_help_works(self):
        proc = self._run(REPO, "--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("usage", proc.stdout.lower())


class SyncDocsEndpoint(unittest.TestCase):
    """Medium 2/3: AIDB_BASE_URL is honoured and the sync script resolves from any cwd."""

    def test_script_honours_caller_base_url_from_other_cwd(self):
        env = {**os.environ, "AIDB_BASE_URL": "http://127.0.0.1:9/caller"}
        with tempfile.TemporaryDirectory() as raw:
            proc = subprocess.run(["bash", str(SYNC_SH), "--help"], cwd=raw, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Usage", proc.stdout)

    def test_script_default_docs_dir_is_repo_docs_not_cwd(self):
        with tempfile.TemporaryDirectory() as raw:
            proc = subprocess.run(["bash", str(SYNC_SH), "--help"], cwd=raw, capture_output=True, text=True, timeout=60)
        self.assertIn(f"default: {REPO}/docs", proc.stdout)

    def test_dry_run_runs_script_and_passes_base_url(self):
        mod = load(SYNC_DOCS_PY, "sync_docs_mod")
        seen = {}

        def fake_run(cmd, **kwargs):
            seen["cmd"] = cmd
            seen["env"] = kwargs.get("env", {})
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with mock.patch.object(mod.subprocess, "run", fake_run):
            rc = mod.main(["--dry-run", "--base-url", "http://127.0.0.1:9/x"])
        self.assertEqual(rc, 0)
        self.assertEqual(seen["env"].get("AIDB_BASE_URL"), "http://127.0.0.1:9/x")
        self.assertEqual(seen["cmd"][-1], "--help")

    def test_dry_run_fails_when_script_broken(self):
        mod = load(SYNC_DOCS_PY, "sync_docs_mod2")

        def fake_run(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 2, "", "boom")

        with mock.patch.object(mod.subprocess, "run", fake_run):
            self.assertEqual(mod.main(["--dry-run"]), 1)


class McpDirectoryFallback(unittest.TestCase):
    """Medium 4: a malformed remote catalog falls back instead of crashing or returning junk."""

    def _fetch(self, payload: str):
        mod = load(MCP_DIRECTORY, "mcp_directory_mod")

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                return payload.encode()

        with mock.patch.object(mod.urllib.request, "urlopen", lambda *a, **k: Resp()):
            return mod.fetch_remote_catalog()

    def test_non_list_rejected(self):
        self.assertIsNone(self._fetch(json.dumps({"servers": "nope"})))
        self.assertIsNone(self._fetch(json.dumps(42)))

    def test_empty_list_rejected(self):
        self.assertIsNone(self._fetch(json.dumps({"servers": []})))

    def test_non_dict_entries_rejected(self):
        self.assertIsNone(self._fetch(json.dumps(["a", "b"])))

    def test_valid_list_accepted(self):
        self.assertEqual(self._fetch(json.dumps({"servers": [{"id": "x"}]})), [{"id": "x"}])


class GenerateReviewUrlFlush(unittest.TestCase):
    """Medium 5: the URL banner must reach a redirected log before the server blocks."""

    def test_url_line_appears_in_redirected_log(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            workspace = tmp / "ws"
            run = workspace / "eval-1" / "with_skill" / "outputs"
            run.mkdir(parents=True)
            (workspace / "eval-1" / "with_skill" / "transcript.md").write_text("t")
            log = tmp / "viewer.log"
            env = {**os.environ, "BROWSER": "true", "PYTHONUNBUFFERED": ""}
            env.pop("PYTHONUNBUFFERED")
            with log.open("w") as fh:
                proc = subprocess.Popen(
                    [sys.executable, str(GENERATE_REVIEW), str(workspace), "--port", "0", "--skill-name", "demo"],
                    stdout=fh, stderr=subprocess.STDOUT, env=env, cwd=tmp,
                )
                try:
                    deadline = time.monotonic() + 30
                    found = False
                    while time.monotonic() < deadline and proc.poll() is None:
                        if "URL:" in log.read_text():
                            found = True
                            break
                        time.sleep(0.1)
                    text = log.read_text()
                finally:
                    proc.terminate()
                    proc.wait(timeout=10)
            self.assertTrue(found, f"URL: never appeared in redirected log:\n{text}")


class _Recorder:
    """Loopback HTTP server that records the Authorization header of every request."""

    def __init__(self, post_status: int = 200):
        import http.server
        import threading
        seen: list[str | None] = []
        self.seen = seen

        class Handler(http.server.BaseHTTPRequestHandler):
            def _reply(self):
                seen.append(self.headers.get("Authorization"))
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                body = b'{"status": "ok"}'
                self.send_response(post_status if self.command == "POST" else 200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = _reply
            do_POST = _reply

            def log_message(self, format, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class SyncDocsCredentialBinding(unittest.TestCase):
    """High: the stored AIDB bearer key is bound to the configured AIDB origin and never sent elsewhere."""

    SECRET = "stored-secret-key-value"

    def _run(self, *, base_url: str, aidb_port: str, extra_env: dict[str, str] | None = None, args: tuple[str, ...] = ()):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            docs = tmp / "docs"
            docs.mkdir()
            (docs / "a.md").write_text("# a\n")
            keyfile = tmp / "stored.key"
            keyfile.write_text(self.SECRET)
            env = {**os.environ, "AIDB_BASE_URL": base_url, "AIDB_HOST": "127.0.0.1", "AIDB_PORT": aidb_port,
                   "AIDB_API_KEY_FILE": str(keyfile), "DOCS_DIR": str(docs)}
            env.pop("AIDB_API_KEY", None)
            env.pop("AIDB_API_KEY_OVERRIDE", None)
            env.update(extra_env or {})
            proc = subprocess.run(["bash", str(SYNC_SH), *args], env=env, capture_output=True, text=True, timeout=60)
        self.assertNotIn(self.SECRET, proc.stdout + proc.stderr)
        return proc

    def test_stored_key_not_sent_to_other_origin(self):
        rec = _Recorder()
        try:
            self._run(base_url=f"http://127.0.0.1:{rec.port}", aidb_port="9")
        finally:
            rec.close()
        self.assertTrue(rec.seen, "stub never contacted")
        self.assertTrue(all(h is None for h in rec.seen), rec.seen)

    def test_explicit_override_is_sent_to_other_origin(self):
        rec = _Recorder()
        try:
            self._run(base_url=f"http://127.0.0.1:{rec.port}", aidb_port="9",
                      extra_env={"AIDB_API_KEY_OVERRIDE": "explicit-key"})
        finally:
            rec.close()
        self.assertIn("Bearer explicit-key", [h for h in rec.seen if h])

    def test_explicit_key_file_is_sent_to_other_origin(self):
        rec = _Recorder()
        try:
            with tempfile.TemporaryDirectory() as raw:
                key = Path(raw) / "k"
                key.write_text("file-key")
                self._run(base_url=f"http://127.0.0.1:{rec.port}", aidb_port="9", args=("--api-key-file", str(key)))
        finally:
            rec.close()
        self.assertIn("Bearer file-key", [h for h in rec.seen if h])

    def test_configured_origin_still_gets_stored_key(self):
        rec = _Recorder()
        try:
            self._run(base_url=f"http://127.0.0.1:{rec.port}", aidb_port=str(rec.port))
        finally:
            rec.close()
        self.assertIn(f"Bearer {self.SECRET}", [h for h in rec.seen if h])

    def test_default_port_and_case_normalized_for_origin_compare(self):
        out = subprocess.run(
            ["bash", "-c", 'source <(sed -n "/^_origin()/,/^}/p" "$1"); _origin "HTTP://Example.COM/x"; echo; _origin "http://example.com:80"',
             "_", str(SYNC_SH)], capture_output=True, text=True, timeout=30).stdout.split()
        self.assertEqual(out[0], out[1])


class ReportCaseIdentity(unittest.TestCase):
    """Medium: report rows join on case identity and columns span every iteration."""

    @classmethod
    def setUpClass(cls):
        root = Path(os.environ.get("PR972_SKILL_CREATOR_DIR", str(SKILLS / "skill-creator")))
        cls.module = load(root / "scripts" / "generate_report.py", "generate_report_mod")

    @staticmethod
    def _res(case_id, query, ok, trig=1, runs=1, should=True):
        return {"id": case_id, "query": query, "should_trigger": should, "pass": ok, "triggers": trig, "runs": runs}

    def _history(self):
        a = self._res("c1", "same text", True)
        b = self._res("c2", "same text", False, trig=0, should=True)
        late = self._res("c3", "late case", True)
        it1 = {"iteration": 1, "description": "d1", "train_results": [a], "train_passed": 1, "train_incomplete": 1,
               "train_incomplete_cases": [{"id": "c2", "query": "same text", "should_trigger": True}]}
        it2 = {"iteration": 2, "description": "d2", "train_results": [a, b, late], "train_passed": 2,
               "train_incomplete": 0, "train_incomplete_cases": []}
        return {"history": [it1, it2], "iterations_run": 2}

    def test_duplicate_query_text_does_not_overwrite_other_case(self):
        html_out = self.module.generate_html(self._history())
        # iteration 2 renders c1 as pass and c2 as fail even though both share the query text
        row2 = html_out.split("<td>2</td>")[1]
        self.assertEqual(row2.count('result pass'), 2)  # c1 and c3
        self.assertEqual(row2.count('result fail'), 1)  # c2

    def test_columns_are_union_across_iterations_and_incomplete_rendered(self):
        html_out = self.module.generate_html(self._history())
        self.assertEqual(html_out.count("<th class=\"positive-col\">"), 3)  # c1, c2, c3
        row1 = html_out.split("<td>1</td>")[1].split("</tr>")[0]
        self.assertIn("incomplete", row1)
        self.assertIn("not run", row1)


class SyncDocsFailureStatus(unittest.TestCase):
    """Medium: failed uploads must make the sync exit nonzero and be counted."""

    def _sync(self, post_status: int):
        rec = _Recorder(post_status=post_status)
        try:
            with tempfile.TemporaryDirectory() as raw:
                docs = Path(raw) / "docs"
                docs.mkdir()
                (docs / "a.md").write_text("# a\n")
                env = {**os.environ, "AIDB_BASE_URL": f"http://127.0.0.1:{rec.port}", "AIDB_HOST": "127.0.0.1",
                       "AIDB_PORT": str(rec.port), "DOCS_DIR": str(docs), "AIDB_API_KEY_FILE": str(Path(raw) / "none")}
                env.pop("AIDB_API_KEY", None)
                return subprocess.run(["bash", str(SYNC_SH)], env=env, capture_output=True, text=True, timeout=60)
        finally:
            rec.close()

    def test_failed_upload_exits_nonzero_and_counts(self):
        proc = self._sync(500)
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("1 failed", proc.stdout + proc.stderr)

    def test_successful_upload_exits_zero(self):
        proc = self._sync(200)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("0 failed", proc.stdout + proc.stderr)

    def test_sync_docs_py_forwards_script_status(self):
        mod = load(SYNC_DOCS_PY, "sync_docs_mod3")
        with mock.patch.object(mod.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "")):
            self.assertEqual(mod.main([]), 1)


class FeedbackLockRace(unittest.TestCase):
    """Medium: two viewers on one workspace must not both pass the revision check (lost update)."""

    def test_racing_posts_on_same_revision_one_wins_one_conflicts(self):
        import http.client
        import threading
        from functools import partial
        from http.server import HTTPServer

        root = Path(os.environ.get("PR972_SKILL_CREATOR_DIR", str(SKILLS / "skill-creator")))
        mod = load(root / "eval-viewer" / "generate_review.py", "generate_review_race_mod")
        original = mod.write_feedback_atomic
        # Gate: the first writer parks here until the second has also reached the write (old code), or
        # the bounded wait breaks because the second is blocked on the workspace lock (fixed code).
        gate = threading.Barrier(2)

        def gated_write(path, data):
            try:
                gate.wait(timeout=1.5)
            except threading.BrokenBarrierError:
                pass
            original(path, data)

        vars(mod)["write_feedback_atomic"] = gated_write
        with tempfile.TemporaryDirectory() as raw:
            ws = Path(raw)
            fp = ws / "feedback.json"
            servers = [HTTPServer(("127.0.0.1", 0), partial(mod.ReviewHandler, ws, "demo", fp, {}, None)) for _ in range(2)]
            for srv in servers:
                threading.Thread(target=srv.serve_forever, daemon=True).start()
            statuses: list[int] = []
            lock = threading.Lock()

            def post(srv, tag):
                conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=30)
                body = json.dumps({"reviews": [{"run_id": tag, "feedback": tag}], "base_revision": 0})
                conn.request("POST", "/api/feedback", body, {"Content-Type": "application/json"})
                resp = conn.getresponse()
                resp.read()
                with lock:
                    statuses.append(resp.status)
                conn.close()

            threads = [threading.Thread(target=post, args=(srv, f"r{i}")) for i, srv in enumerate(servers)]
            try:
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(timeout=60)
            finally:
                for srv in servers:
                    srv.shutdown()
                    srv.server_close()
                vars(mod)["write_feedback_atomic"] = original
            final = json.loads(fp.read_text())
        self.assertEqual(sorted(statuses), [200, 409], statuses)
        self.assertEqual(final["revision"], 1)


class DocsLookupShowResolution(unittest.TestCase):
    """Low: --show resolves relative names against the selected docs dir first, then the repo root."""

    def _run(self, name: str, with_custom: bool) -> subprocess.CompletedProcess:
        script = Path(os.environ.get("PR972_DOCS_LOOKUP", str(SKILLS / "aidb-knowledge" / "scripts" / "docs_lookup.py")))
        with tempfile.TemporaryDirectory() as raw:
            repo = Path(raw)
            dest = repo / ".agent" / "skills" / "aidb-knowledge" / "scripts"
            dest.mkdir(parents=True)
            (dest / "docs_lookup.py").write_text(script.read_text())
            (repo / "docs").mkdir()
            (repo / "ROOTFILE.md").write_text("ROOT-COPY\n")
            custom = repo / "custom"
            custom.mkdir()
            if with_custom:
                (custom / name).write_text("CUSTOM-COPY\n")
            return subprocess.run([sys.executable, str(dest / "docs_lookup.py"), "--docs", str(custom), "--show", name],
                                  capture_output=True, text=True, timeout=60)

    def test_docs_dir_wins_over_repo_root(self):
        proc = self._run("ROOTFILE.md", with_custom=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("CUSTOM-COPY", proc.stdout)
        self.assertNotIn("ROOT-COPY", proc.stdout)

    def test_repo_root_fallback_when_not_in_docs_dir(self):
        proc = self._run("ROOTFILE.md", with_custom=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("ROOT-COPY", proc.stdout)


class ProjectInitCommand(unittest.TestCase):
    """Medium 6: the slash command uses the flags aqd actually accepts."""

    def test_flags_match_aqd(self):
        text = PROJECT_INIT_MD.read_text()
        line = next(l for l in text.splitlines() if "aqd workflows project-init" in l)
        self.assertNotIn("--objective", line)
        self.assertIn("--name", line)
        self.assertIn("--goal", line)

    def test_aqd_rejects_objective(self):
        with tempfile.TemporaryDirectory() as raw:
            proc = subprocess.run(
                [str(REPO / "scripts" / "ai" / "aqd"), "workflows", "project-init", "--target", raw, "--objective", "x"],
                capture_output=True, text=True, timeout=60,
            )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("unknown_option", proc.stdout + proc.stderr)


class CollabRoundDelegationDir(unittest.TestCase):
    """Medium 7: prompts and registry live under the shared (main-worktree) delegation dir."""

    def test_delegation_dir_resolves_to_main_worktree(self):
        mod = load(COLLAB_ROUND, "aq_collab_round_mod")
        common = subprocess.run(
            ["git", "-C", str(REPO), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        with mock.patch.dict(os.environ):
            os.environ.pop("AQ_DELEGATION_DIR", None)
            self.assertEqual(mod._resolve_delegation_dir(), Path(common).parent / ".agents" / "delegation")

    def test_explicit_override_wins(self):
        mod = load(COLLAB_ROUND, "aq_collab_round_mod2")
        with mock.patch.dict(os.environ, {"AQ_DELEGATION_DIR": "/var/tmp/x-deleg"}):
            self.assertEqual(mod._resolve_delegation_dir(), Path("/var/tmp/x-deleg"))

    def test_prompt_files_written_under_delegation_dir(self):
        mod = load(COLLAB_ROUND, "aq_collab_round_mod3")
        with tempfile.TemporaryDirectory() as raw:
            deleg = Path(raw) / "deleg"
            rd = Path(raw) / "plans" / "r1"
            rd.mkdir(parents=True)
            vars(mod)["DELEGATION_DIR"] = deleg
            pf = mod._write_prompt(rd, "r1", "task", "")
            self.assertTrue(str(pf).startswith(str(deleg)))
            for lane in ("local", "gemini", "codex"):
                self.assertTrue((deleg / "collab-rounds" / "r1" / f".round-prompt-{lane}.txt").is_file())
            self.assertTrue((rd / ".round-prompt.txt").is_file())


class BaseNixActivation(unittest.TestCase):
    """Low: base.nix activation hardening (legacy cleanup, file-based JSON, warn-not-abort)."""

    def setUp(self):
        self.text = BASE_NIX.read_text()

    def test_no_single_quoted_json_interpolation_into_jq(self):
        self.assertNotIn("--argjson servers '${builtins.toJSON mcpClaude}'", self.text)
        self.assertNotIn("mcp_managed='${builtins.toJSON", self.text)

    def test_legacy_cleanup_present_and_works(self):
        self.assertEqual(self.text.count("def legacy_mcp"), 2)
        filt = (
            'def legacy_mcp: with_entries(select(((.value.command // "") == "npx" or '
            '((.value.command // "") == "nix" and ((.value.args // []) | index("github:utensils/mcp-nixos"))) or '
            '(((.value.env // {}).GITHUB_PERSONAL_ACCESS_TOKEN // "") == "set-me")) | not)); '
            ".mcpServers = (((.mcpServers // {}) | legacy_mcp) + $m[0].mcpServers)"
        )
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            (tmp / "in.json").write_text(json.dumps({"mcpServers": {
                "a": {"command": "npx"},
                "b": {"command": "nix", "args": ["run", "github:utensils/mcp-nixos"]},
                "c": {"command": "x", "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "set-me"}},
                "keep": {"command": "foo"}}, "other": 1}))
            (tmp / "m.json").write_text(json.dumps({"mcpServers": {"new": {"command": "n"}}}))
            proc = subprocess.run(["jq", "-c", "--slurpfile", "m", str(tmp / "m.json"), filt, str(tmp / "in.json")],
                                  capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(sorted(out["mcpServers"]), ["keep", "new"])
        self.assertEqual(out["other"], 1)

    def test_hook_merge_failure_warns_not_exits(self):
        start = self.text.index("home.activation.reconcileAgentHooks")
        block = self.text[start:self.text.index("home.activation.linkSharedAgentSkills")]
        self.assertNotRegex(block, r"failed to register[^\n]*\n\s*exit 1")
        self.assertIn("warning: failed to register Codex hooks", block)
        self.assertIn("warning: failed to register Gemini hooks", block)


class EvalAccountingHonest(unittest.TestCase):
    """AP-10: eval accounting must never hide failures (planned denominators, no empty-set pass,
    no zero-run success). run_single_query is stubbed; the real claude CLI is never invoked.
    PR972_SKILL_CREATOR_DIR points the tests at another copy (used to prove they fail on old code)."""

    DRIVER = r"""
import json, sys
from concurrent.futures import ThreadPoolExecutor
mode = sys.argv[1]
import scripts.run_eval as re_mod
re_mod.ProcessPoolExecutor = ThreadPoolExecutor

def stub(query, *a, **k):
    if query == "q0":
        return True
    raise RuntimeError("worker error")

re_mod.run_single_query = stub
out = {}
if mode == "summary":
    cases = [{"query": f"q{i}", "should_trigger": True} for i in range(10)]
    r = re_mod.run_eval(cases, "s", "d", 2, 5, __import__("pathlib").Path("."), runs_per_query=1)
    out = r["summary"]
elif mode == "zero_runs":
    cases = [{"query": "q0", "should_trigger": True}]
    try:
        r = re_mod.run_eval(cases, "s", "d", 1, 5, __import__("pathlib").Path("."), runs_per_query=0)
        out = {"raised": False, "summary": r["summary"]}
    except ValueError as e:
        out = {"raised": True}
elif mode == "empty_eval":
    try:
        r = re_mod.run_eval([], "s", "d", 1, 5, __import__("pathlib").Path("."), runs_per_query=1)
        out = {"raised": False, "summary": r["summary"]}
    except ValueError:
        out = {"raised": True}
elif mode == "loop_empty":
    import scripts.run_loop as rl
    scored = []
    def fake_run_eval(**kw):
        scored.append(1)
        return {"results": [], "incomplete": [], "summary": {}}
    rl.run_eval = fake_run_eval
    rl.improve_description = lambda **kw: "x"
    try:
        r = rl.run_loop([], __import__("pathlib").Path(sys.argv[2]), None, 1, 5, 1, 1, 0.5, 0.0, "m", False)
        out = {"raised": False, "exit_reason": r["exit_reason"], "scored": bool(scored)}
    except ValueError:
        out = {"raised": True, "scored": bool(scored)}
elif mode == "cli_verbose":
    sys.argv = ["run_eval.py", "--eval-set", sys.argv[2], "--skill-path", sys.argv[3],
                "--runs-per-query", "1", "--num-workers", "2", "--verbose"]
    re_mod.main()
    sys.exit(0)
print(json.dumps(out))
"""

    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ.get("PR972_SKILL_CREATOR_DIR", str(SKILLS / "skill-creator")))

    def _run(self, *args: str, expect_ok: bool = True) -> subprocess.CompletedProcess:
        proc = subprocess.run([sys.executable, "-c", self.DRIVER, *args], cwd=self.root,
                              capture_output=True, text=True, timeout=120)
        if expect_ok:
            self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc

    def _skill(self, tmp: Path) -> Path:
        skill = tmp / "demo"
        skill.mkdir()
        (skill / "SKILL.md").write_text("---\nname: demo\ndescription: Demo skill.\n---\n")
        return skill

    def test_summary_total_is_planned_count_not_completed(self):
        summary = json.loads(self._run("summary").stdout)
        self.assertEqual(summary["total"], 10)
        self.assertEqual(summary["passed"], 1)
        self.assertEqual(summary["incomplete"], 9)
        self.assertEqual(summary["failed"], 0)

    def test_zero_runs_per_query_rejected_at_run_eval(self):
        self.assertTrue(json.loads(self._run("zero_runs").stdout)["raised"])

    def test_zero_runs_per_query_rejected_by_cli(self):
        for script in ("run_eval", "run_loop"):
            proc = subprocess.run([sys.executable, "-m", f"scripts.{script}", "--eval-set", "x.json", "--skill-path", ".",
                                   "--model", "m", "--runs-per-query", "0"],
                                  cwd=self.root, capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 2, f"{script}: {proc.stderr}")

    def test_empty_eval_set_rejected(self):
        self.assertTrue(json.loads(self._run("empty_eval").stdout)["raised"])

    def test_empty_eval_set_with_zero_holdout_never_all_passed(self):
        with tempfile.TemporaryDirectory() as raw:
            result = json.loads(self._run("loop_empty", str(self._skill(Path(raw)))).stdout)
        self.assertTrue(result["raised"], result)
        self.assertFalse(result["scored"])

    def test_cli_verbose_reports_incomplete(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            cases = tmp / "cases.json"
            cases.write_text(json.dumps([{"query": f"q{i}", "should_trigger": True} for i in range(10)]))
            proc = self._run("cli_verbose", str(cases), str(self._skill(tmp)))
        self.assertIn("1/10 passed", proc.stderr)
        self.assertIn("9 incomplete", proc.stderr)


if __name__ == "__main__":
    unittest.main()
