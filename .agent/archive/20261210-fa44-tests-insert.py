p = "scripts/testing/test-pr972-exhaustive-fixes.py"
s = open(p).read()


def rep(a, b):
    global s
    assert s.count(a) == 1, a[:70]
    s = s.replace(a, b)


rep("    def __init__(self):\n        import http.server\n", "    def __init__(self, post_status: int = 200):\n        import http.server\n")
rep('''                body = b'{"status": "ok"}'
                self.send_response(200)''', '''                body = b'{"status": "ok"}'
                self.send_response(post_status if self.command == "POST" else 200)''')

block = '''class SyncDocsFailureStatus(unittest.TestCase):
    """Medium: failed uploads must make the sync exit nonzero and be counted."""

    def _sync(self, post_status: int):
        rec = _Recorder(post_status=post_status)
        try:
            with tempfile.TemporaryDirectory() as raw:
                docs = Path(raw) / "docs"
                docs.mkdir()
                (docs / "a.md").write_text("# a\\n")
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

        mod.write_feedback_atomic = gated_write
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
                mod.write_feedback_atomic = original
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
            (repo / "ROOTFILE.md").write_text("ROOT-COPY\\n")
            custom = repo / "custom"
            custom.mkdir()
            if with_custom:
                (custom / name).write_text("CUSTOM-COPY\\n")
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


'''
marker = "class ProjectInitCommand"
assert s.count(marker) == 1
s = s.replace(marker, block + marker)
open(p, "w").write(s)
print("ok")
