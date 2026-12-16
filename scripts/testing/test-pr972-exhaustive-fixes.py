#!/usr/bin/env python3
"""Regression tests for the PR #972 exhaustive-review findings (High 1, Medium 2-7)."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout, suppress
from pathlib import Path
from typing import ClassVar
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SKILLS = REPO / ".agent" / "skills"
PACKAGE_SKILL = Path(os.environ.get("PR972_PACKAGE_SKILL", str(SKILLS / "skill-creator" / "scripts" / "package_skill.py")))
AQ_TRADING = Path(os.environ.get("PR972_AQ_TRADING", str(REPO / "scripts" / "ai" / "aq-trading")))
ORIGIN_LIB = REPO / "scripts" / "ai" / "lib" / "origin-bind.sh"
SYNC_DOCS_PY = SKILLS / "project-import" / "scripts" / "sync_docs.py"
MCP_DIRECTORY = SKILLS / "mcp-server" / "scripts" / "mcp_directory.py"
GENERATE_REVIEW = SKILLS / "skill-creator" / "eval-viewer" / "generate_review.py"
SYNC_SH = Path(os.environ.get("PR972_SYNC_SH", str(REPO / "scripts" / "data" / "sync-docs-to-ai.sh")))
PROJECT_INIT_MD = REPO / ".claude" / "commands" / "project-init.md"
COLLAB_ROUND = REPO / "scripts" / "ai" / "aq-collab-round"
BASE_NIX = Path(os.environ.get("PR972_BASE_NIX", str(REPO / "nix" / "home" / "base.nix")))
LEGACY_MCP_JQ = Path(os.environ.get("PR972_LEGACY_MCP_JQ", str(REPO / "nix" / "home" / "legacy-mcp.jq")))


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
        return subprocess.run([sys.executable, str(PACKAGE_SKILL), *args], cwd=cwd, capture_output=True, text=True, timeout=60, check=False)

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
            proc = subprocess.run(["bash", str(SYNC_SH), "--help"], cwd=raw, env=env, capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Usage", proc.stdout)

    def test_script_default_docs_dir_is_repo_docs_not_cwd(self):
        with tempfile.TemporaryDirectory() as raw:
            proc = subprocess.run(["bash", str(SYNC_SH), "--help"], cwd=raw, capture_output=True, text=True, timeout=60, check=False)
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

        with mock.patch.object(mod.urllib.request, "urlopen", side_effect=lambda *a, **k: io.BytesIO(payload.encode())):
            return mod.fetch_remote_catalog()

    def test_non_list_rejected(self):
        self.assertIsNone(self._fetch(json.dumps({"servers": "nope"})))
        self.assertIsNone(self._fetch(json.dumps(42)))

    def test_empty_list_rejected(self):
        self.assertIsNone(self._fetch(json.dumps({"servers": []})))

    def test_non_dict_entries_rejected(self):
        self.assertIsNone(self._fetch(json.dumps(["a", "b"])))

    def test_valid_list_accepted(self):
        entry = {"name": "nix-test"}
        self.assertEqual(self._fetch(json.dumps({"servers": [entry]})), [entry])

    def test_refresh_query_skips_bad_entries_and_falls_back(self):
        mod = load(MCP_DIRECTORY, "mcp_directory_mod")
        invalid = [{"name": 123}, {"name": "nix-invalid", "description": {"x": 1}}]
        valid = {"name": "nix-remote", "description": "remote match"}
        for catalogs, expected, request_count in (
            ([[*invalid, valid]], "* nix-remote", 1),
            ([invalid, [valid]], "* nix-remote", 2),
            ([invalid, invalid], "* nixpkgs-mcp", 2),
        ):
            with self.subTest(catalogs=catalogs):
                responses = [io.BytesIO(json.dumps(catalog).encode()) for catalog in catalogs]
                output = io.StringIO()
                with mock.patch.object(mod.urllib.request, "urlopen", side_effect=responses) as urlopen, redirect_stdout(output):
                    self.assertEqual(mod.main(["--refresh", "--query", "nix"]), 0)
                self.assertEqual(urlopen.call_count, request_count)
                self.assertIn(expected, output.getvalue())
                self.assertNotIn("nix-invalid", output.getvalue())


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

    def __init__(self, post_status: int = 200, location: str | None = None, get_status: int = 200):
        import http.server
        import threading
        seen: list[str | None] = []
        self.seen = seen
        self.api_keys: list[str | None] = []
        self.methods: list[str] = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _reply(self):
                seen.append(self.headers.get("Authorization"))
                outer.api_keys.append(self.headers.get("X-API-Key"))
                outer.methods.append(self.command)
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                body = b'{"status": "ok"}'
                self.send_response(post_status if self.command == "POST" else get_status)
                self.send_header("Content-Type", "application/json")
                if location and self.command == "POST":
                    self.send_header("Location", location)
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

    FIXTURE_TOKEN = "fixture-not-a-credential"  # noqa: S105

    def _run(self, *, base_url: str, aidb_port: str, extra_env: dict[str, str] | None = None, args: tuple[str, ...] = ()):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            docs = tmp / "docs"
            docs.mkdir()
            (docs / "a.md").write_text("# a\n")
            keyfile = tmp / "stored.key"
            keyfile.write_text(self.FIXTURE_TOKEN)
            env = {**os.environ, "AIDB_BASE_URL": base_url, "AIDB_HOST": "127.0.0.1", "AIDB_PORT": aidb_port,
                   "AIDB_API_KEY_FILE": str(keyfile), "DOCS_DIR": str(docs)}
            env.pop("AIDB_API_KEY", None)
            env.pop("AIDB_API_KEY_OVERRIDE", None)
            env.update(extra_env or {})
            proc = subprocess.run(["bash", str(SYNC_SH), *args], env=env, capture_output=True, text=True, timeout=60, check=False)
        self.assertNotIn(self.FIXTURE_TOKEN, proc.stdout + proc.stderr)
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
        self.assertIn(f"Bearer {self.FIXTURE_TOKEN}", [h for h in rec.seen if h])

    def test_default_port_and_case_normalized_for_origin_compare(self):
        out = subprocess.run(
            ["bash", "-c", 'source "$1"; _origin "HTTP://Example.COM/x"; echo; _origin "http://example.com:80"',
             "_", str(ORIGIN_LIB)], capture_output=True, text=True, timeout=30, check=False).stdout.split()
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
                return subprocess.run(["bash", str(SYNC_SH)], env=env, capture_output=True, text=True, timeout=60, check=False)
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


class SyncDocsHealthAndListing(unittest.TestCase):
    """Medium/Low: a 3xx health answer is not healthy; a failed docs listing fails the sync with a diagnostic."""

    def _run(self, docs_setup, get_status=200):
        rec = _Recorder(get_status=get_status)
        try:
            with tempfile.TemporaryDirectory() as raw:
                docs = Path(raw) / "docs"
                docs.mkdir()
                (docs / "a.md").write_text("# a\n")
                undo = docs_setup(docs)
                try:
                    env = {**os.environ, "AIDB_BASE_URL": f"http://127.0.0.1:{rec.port}", "AIDB_HOST": "127.0.0.1",
                           "AIDB_PORT": str(rec.port), "DOCS_DIR": str(docs), "AIDB_API_KEY_FILE": str(Path(raw) / "none")}
                    env.pop("AIDB_API_KEY", None)
                    return subprocess.run(["bash", str(SYNC_SH)], env=env, capture_output=True, text=True, timeout=60, check=False)
                finally:
                    if undo:
                        undo()
        finally:
            rec.close()

    def test_redirect_health_answer_is_not_healthy(self):
        proc = self._run(lambda docs: None, get_status=302)
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("Unable to reach", proc.stdout + proc.stderr)

    def test_2xx_health_still_syncs(self):
        proc = self._run(lambda docs: None)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_unreadable_subdirectory_fails_the_sync_with_a_diagnostic(self):
        def setup(docs):
            sub = docs / "locked"
            sub.mkdir()
            (sub / "b.md").write_text("# b\n")
            sub.chmod(0)
            return lambda: sub.chmod(0o700)

        if os.geteuid() == 0:
            self.skipTest("root ignores directory permissions")
        proc = self._run(setup)
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("Listing", proc.stdout + proc.stderr)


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
            with suppress(threading.BrokenBarrierError):
                gate.wait(timeout=1.5)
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
                                  capture_output=True, text=True, timeout=60, check=False)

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
                check=False,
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
        with mock.patch.dict(os.environ, {"AQ_DELEGATION_DIR": "/var/tmp/x-deleg"}):  # noqa: S108
            self.assertEqual(mod._resolve_delegation_dir(), Path("/var/tmp/x-deleg"))  # noqa: S108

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

    @staticmethod
    def _jq(program: str, doc: dict, **slurp) -> dict:
        legacy = LEGACY_MCP_JQ.read_text()
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            (tmp / "in.json").write_text(json.dumps(doc))
            args = ["jq", "-c"]
            for name, value in slurp.items():
                (tmp / f"{name}.json").write_text(json.dumps(value))
                args += ["--slurpfile", name, str(tmp / f"{name}.json")]
            proc = subprocess.run([*args, legacy + "\n" + program, str(tmp / "in.json")],
                                  capture_output=True, text=True, timeout=30, check=False)
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)

    LEGACY: ClassVar[dict[str, dict]] = {
        "mcp-nixos": {"command": "nix", "args": ["run", "github:utensils/mcp-nixos"]},
        "filesystem": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "/repo"]},
        "git": {"command": "npx", "args": ["-y", "@cyanheads/git-mcp-server"]},
        "fetch": {"command": "npx", "args": ["-y", "mcp-server-fetch-typescript"]},
        "memory": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-memory"]},
        "postgres": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-postgres", "postgresql://mcp@127.0.0.1:5432/mcp"]},
        "github": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-github"], "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "set-me"}},
    }
    USER: ClassVar[dict[str, dict]] = {
        "my-npx-tool": {"command": "npx", "args": ["-y", "@me/my-tool"]},
        "filesystem-docs": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "/docs"]},
        "context7": {"command": "npx", "args": ["-y", "@upstash/context7-mcp"]},
        "plain": {"command": "/usr/bin/my-server"},
        "remote": {"type": "http", "url": "https://example.invalid/mcp"},
        "nix-user": {"command": "nix", "args": ["run", "github:me/other"]},
    }

    def test_only_exact_legacy_entries_are_dropped_and_user_servers_survive(self):
        doc = {"mcpServers": {**self.LEGACY, **self.USER}, "other": 1}
        out = self._jq(".mcpServers |= drop_legacy_mcp", doc)
        self.assertEqual(sorted(out["mcpServers"]), sorted(self.USER))
        self.assertEqual(out["other"], 1)

    def test_each_legacy_entry_is_matched_individually(self):
        for name, entry in self.LEGACY.items():
            out = self._jq(".mcpServers |= drop_legacy_mcp", {"mcpServers": {name: entry, "my-npx-tool": self.USER["my-npx-tool"]}})
            self.assertEqual(sorted(out["mcpServers"]), ["my-npx-tool"], name)

    def test_placeholder_token_is_scoped_to_the_github_id_and_a_real_token_is_kept(self):
        doc = {"mcpServers": {"github": {"command": "x", "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "set-me"}},
                              "gh2": {"command": "x", "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "set-me"}},
                              "gh3": {"command": "x", "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "from-sops"}}}}
        out = self._jq(".mcpServers |= drop_legacy_mcp", doc)
        self.assertEqual(sorted(out["mcpServers"]), ["gh2", "gh3"])

    def test_custom_server_reusing_a_legacy_id_with_another_package_is_kept(self):
        custom = {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "/work"]}
        out = self._jq(".mcpServers |= drop_legacy_mcp", {"mcpServers": {"mcp-nixos": custom}})
        self.assertEqual(out["mcpServers"], {"mcp-nixos": custom})

    def test_each_legacy_id_with_a_foreign_legacy_package_is_kept(self):
        for name in self.LEGACY:
            for other, entry in self.LEGACY.items():
                if other == name or entry["command"] != "npx":
                    continue
                out = self._jq(".mcpServers |= drop_legacy_mcp", {"mcpServers": {name: {k: v for k, v in entry.items() if k != "env"}}})
                self.assertEqual(sorted(out["mcpServers"]), [name], f"{name} with {other} package")

    def test_malformed_entries_do_not_abort_the_filter(self):
        doc = {"mcpServers": {"s": "string", "n": None, "a": {"command": "npx", "args": "not-a-list"}, "e": {"env": []}}}
        out = self._jq(".mcpServers |= drop_legacy_mcp", doc)
        self.assertEqual(sorted(out["mcpServers"]), ["a", "e", "n", "s"])

    def test_migration_replaces_only_legacy_entries_and_adds_managed_ones(self):
        managed = {"mcpServers": {"hybrid-coordinator": {"command": "py"}}}
        doc = {"mcpServers": {**self.LEGACY, **self.USER}, "model": "x"}
        out = self._jq(".mcpServers = ((.mcpServers | drop_legacy_mcp) + $mcp[0].mcpServers)", doc, mcp=managed)
        self.assertEqual(sorted(out["mcpServers"]), sorted([*self.USER, "hybrid-coordinator"]))
        self.assertEqual(out["model"], "x")
        self.assertTrue(self._jq(".mcpServers | any_legacy_mcp", doc))
        self.assertFalse(self._jq(".mcpServers | any_legacy_mcp", {"mcpServers": self.USER}))

    def test_base_nix_uses_the_shared_exact_filter_everywhere(self):
        self.assertEqual(self.text.count("${legacyMcpJq}"), 4, "createMcpConfig, reconcile and the two seed expressions")
        self.assertNotIn('(.value.command // "") == "npx"', self.text)
        self.assertNotIn("def legacy_mcp:", self.text)
        seed = self.text[self.text.index("home.activation.seedClaudeSettings"):]
        seed = seed[:seed.index("home.activation.configureGpt4AllModelAccess")]
        self.assertIn("drop_legacy_mcp", seed)
        self.assertNotIn(".mcpServers = $mcp[0].mcpServers", seed.split("elif ${pkgs.jq}/bin/jq -e '\n        ${legacyMcpJq}")[-1])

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
                              capture_output=True, text=True, timeout=120, check=False)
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
                                  cwd=self.root, capture_output=True, text=True, timeout=60, check=False)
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


class PackageSkillArchiveFidelity(unittest.TestCase):
    """Codex round 2: unreadable files fail loudly, pre-1980 mtimes package, the archive honours the umask."""

    def _skill(self, root: Path) -> Path:
        skill = root / "demo-skill"
        skill.mkdir()
        (skill / "SKILL.md").write_text("---\nname: demo-skill\ndescription: Demo skill for packaging tests.\n---\n\n# Demo\n")
        return skill

    def _package(self, skill: Path, out: Path, umask: int | None = None):
        def preexec():
            if umask is not None:
                os.umask(umask)
        return subprocess.run([sys.executable, str(PACKAGE_SKILL), str(skill), str(out)], capture_output=True, text=True,
                              timeout=60, preexec_fn=preexec, check=False)

    @unittest.skipIf(os.geteuid() == 0, "root reads mode-000 files")
    def test_unreadable_file_fails_and_names_the_path(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            skill = self._skill(tmp)
            secret = skill / "notes.txt"
            secret.write_text("x")
            secret.chmod(0)
            out = tmp / "out"
            out.mkdir()
            try:
                proc = self._package(skill, out)
            finally:
                secret.chmod(0o600)
            self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("notes.txt", proc.stdout + proc.stderr)
            self.assertFalse((out / "demo-skill.skill").exists())

    def test_symlinked_file_is_still_an_intentional_skip(self):
        import zipfile
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            skill = self._skill(tmp)
            (skill / "link.txt").symlink_to(tmp / "elsewhere")
            out = tmp / "out"
            out.mkdir()
            proc = self._package(skill, out)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            names = zipfile.ZipFile(out / "demo-skill.skill").namelist()
            self.assertNotIn("demo-skill/link.txt", names)

    def test_pre_1980_mtime_is_clamped_not_fatal(self):
        import zipfile
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            skill = self._skill(tmp)
            os.utime(skill / "SKILL.md", (1, 1))
            out = tmp / "out"
            out.mkdir()
            proc = self._package(skill, out)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            info = zipfile.ZipFile(out / "demo-skill.skill").getinfo("demo-skill/SKILL.md")
            self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))

    def test_archive_mode_respects_restrictive_umask(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            skill = self._skill(tmp)
            out = tmp / "out"
            out.mkdir()
            proc = self._package(skill, out, umask=0o077)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual((out / "demo-skill.skill").stat().st_mode & 0o777, 0o600)

    def test_archive_mode_follows_permissive_umask(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            skill = self._skill(tmp)
            out = tmp / "out"
            out.mkdir()
            proc = self._package(skill, out, umask=0o002)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual((out / "demo-skill.skill").stat().st_mode & 0o777, 0o664)


class AqTradingCredentialBinding(unittest.TestCase):
    """Codex round 2: the stored coordinator key is bound to its configured origin; --tools only reads the catalog."""

    FIXTURE_TOKEN = "fixture-not-a-credential-coord"  # noqa: S105

    def _run(self, rec, *, url: bool, extra_env: dict[str, str] | None = None):
        with tempfile.TemporaryDirectory() as raw:
            env = {k: v for k, v in os.environ.items() if not k.startswith("HYBRID_")}
            env.update({"HYBRID_API_KEY": self.FIXTURE_TOKEN, "HYBRID_API_KEY_FILE": str(Path(raw) / "none"),
                        "HYBRID_HOST": "127.0.0.1"})
            if url:
                env["HYBRID_COORDINATOR_URL"] = f"http://127.0.0.1:{rec.port}"
                env["HYBRID_PORT"] = "9"
            else:
                env["HYBRID_PORT"] = str(rec.port)
            env.update(extra_env or {})
            proc = subprocess.run(["bash", str(AQ_TRADING), "--tools"], env=env, capture_output=True, text=True, timeout=60, check=False)
        self.assertNotIn(self.FIXTURE_TOKEN, proc.stdout + proc.stderr)
        return proc

    def test_stored_key_not_sent_to_overridden_origin(self):
        rec = _Recorder()
        try:
            self._run(rec, url=True)
        finally:
            rec.close()
        self.assertTrue(rec.api_keys, "stub never contacted")
        self.assertTrue(all(k is None for k in rec.api_keys), rec.api_keys)

    def test_explicit_override_key_is_sent_to_overridden_origin(self):
        rec = _Recorder()
        try:
            self._run(rec, url=True, extra_env={"HYBRID_API_KEY_OVERRIDE": "explicit-key"})
        finally:
            rec.close()
        self.assertTrue(rec.api_keys)
        self.assertEqual(set(rec.api_keys), {"explicit-key"})

    def test_configured_origin_still_gets_stored_key(self):
        rec = _Recorder()
        try:
            self._run(rec, url=False)
        finally:
            rec.close()
        self.assertTrue(rec.api_keys)
        self.assertEqual(set(rec.api_keys), {self.FIXTURE_TOKEN})


class SyncDocsTransport(unittest.TestCase):
    """Codex round 2: large documents, token-free argv, and 2xx-only success."""

    FIXTURE_TOKEN = "fixture-argv-canary"  # noqa: S105

    def _sync(self, files: dict[str, str], *, post_status: int = 200, stub_curl: bool = False,
              stub_body: str | None = None, home: Path | None = None, location: str | None = None):
        rec = _Recorder(post_status=post_status, location=location)
        argv_text = ""
        try:
            with tempfile.TemporaryDirectory() as raw:
                tmp = Path(raw)
                docs = tmp / "docs"
                docs.mkdir()
                for name, text in files.items():
                    (docs / name).write_text(text, encoding="utf-8")
                key = tmp / "key"
                key.write_text(self.FIXTURE_TOKEN)
                env = {**os.environ, "AIDB_BASE_URL": f"http://127.0.0.1:{rec.port}", "AIDB_HOST": "127.0.0.1",
                       "AIDB_PORT": str(rec.port), "DOCS_DIR": str(docs), "AIDB_API_KEY_FILE": str(key)}
                env.pop("AIDB_API_KEY", None)
                argv_log = tmp / "argv.log"
                if stub_curl:
                    real = subprocess.run(["bash", "-c", "command -v curl"], capture_output=True, text=True, check=False).stdout.strip()
                    bindir = tmp / "bin"
                    bindir.mkdir()
                    stub = bindir / "curl"
                    tail = stub_body if stub_body is not None else f'exec "{real}" "$@"'
                    stub.write_text(f'#!/usr/bin/env bash\nprintf \'%s\\n\' "$@" "---" >> "{argv_log}"\n{tail}\n')
                    stub.chmod(0o755)
                    env["PATH"] = f"{bindir}:{env['PATH']}"
                if home is not None:
                    env["HOME"] = str(home)
                proc = subprocess.run(["bash", str(SYNC_SH)], env=env, capture_output=True, text=True, timeout=120, check=False)
                if argv_log.exists():
                    argv_text = argv_log.read_text()
        finally:
            rec.close()
        return proc, rec, argv_text

    def test_document_over_argument_limit_is_uploaded(self):
        # 51,200 three-byte characters: valid for AIDB (character limit) but ~150 KB, above the per-argument limit.
        proc, rec, _ = self._sync({"big.md": "€" * 51200})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("Imported big.md", proc.stdout)
        self.assertEqual(rec.methods.count("POST"), 1)

    def test_document_over_aidb_character_limit_is_skipped_and_counted(self):
        proc, rec, _ = self._sync({"huge.md": "a" * 51201, "ok.md": "# ok\n"})
        out = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 0, out)
        self.assertIn("too large", out)
        self.assertIn("1 skipped (too large)", out)
        self.assertEqual(rec.methods.count("POST"), 1, "only the in-limit document may be uploaded")

    def test_bearer_token_never_appears_in_curl_argv(self):
        proc, rec, argv = self._sync({"a.md": "# a\n"}, stub_curl=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(argv, "stub curl never ran")
        self.assertNotIn(self.FIXTURE_TOKEN, argv)
        self.assertIn(f"Bearer {self.FIXTURE_TOKEN}", [h for h in rec.seen if h], "the credential must still reach the origin")

    def test_redirect_with_nonempty_body_is_a_failure(self):
        proc, _rec, _ = self._sync({"a.md": "# a\n"}, post_status=302)
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("1 failed", proc.stdout + proc.stderr)

    def test_2xx_without_a_body_counts_as_imported(self):
        proc, _, _ = self._sync({"a.md": "# a\n"}, post_status=204)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("0 failed", proc.stdout + proc.stderr)

    def test_every_curl_call_ignores_user_curlrc(self):
        # ~/.curlrc can enable redirects; --disable must be curl's first argument on every call.
        _, _, argv = self._sync({"a.md": "# a\n"}, stub_curl=True)
        calls = [c.strip().splitlines() for c in argv.split("---") if c.strip()]
        self.assertGreaterEqual(len(calls), 2, "expected the health probe and one upload")
        for call in calls:
            self.assertEqual(call[0], "--disable", call)

    def test_curlrc_location_does_not_follow_redirect(self):
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            (home / ".curlrc").write_text("location\n")
            other = _Recorder()
            try:
                proc, _rec, _ = self._sync({"a.md": "# a\n"}, post_status=307, home=home,
                                          location=f"http://127.0.0.1:{other.port}/steal")
            finally:
                other.close()
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(other.methods, [], "the redirect target must receive nothing")

    def test_transfer_error_after_2xx_status_is_a_failure(self):
        # The stub reports HTTP 200 but exits 18 (partial transfer), like a connection dropped mid-body.
        body = 'case " $* " in *" -X POST "*) printf 200; exit 18 ;; *) printf 200; exit 0 ;; esac'
        proc, _, _ = self._sync({"a.md": "# a\n"}, stub_curl=True, stub_body=body)
        out = proc.stdout + proc.stderr
        self.assertNotEqual(proc.returncode, 0, out)
        self.assertIn("1 failed", out)


class AqTradingCurlConfig(unittest.TestCase):
    def test_aq_trading_curl_calls_start_with_disable(self):
        import re
        text = AQ_TRADING.read_text()
        calls = re.findall(r"(?m)^[^#\n]*\bcurl\s+(\S+)", text)
        self.assertTrue(calls, "no curl call found")
        for first in calls:
            self.assertEqual(first, "--disable", calls)


if __name__ == "__main__":
    unittest.main()
