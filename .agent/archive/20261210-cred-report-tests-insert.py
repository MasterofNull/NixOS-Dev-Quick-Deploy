p = "scripts/testing/test-pr972-exhaustive-fixes.py"
s = open(p).read()

block = '''class _Recorder:
    """Loopback HTTP server that records the Authorization header of every request."""

    def __init__(self):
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
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = _reply
            do_POST = _reply

            def log_message(self, *args):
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
            (docs / "a.md").write_text("# a\\n")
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
        self.assertEqual(html_out.count("<th class=\\"positive-col\\">"), 3)  # c1, c2, c3
        row1 = html_out.split("<td>1</td>")[1].split("</tr>")[0]
        self.assertIn("incomplete", row1)
        self.assertIn("not run", row1)


'''
marker = "class ProjectInitCommand"
assert s.count(marker) == 1
s = s.replace(marker, block + marker)
open(p, "w").write(s)
print("ok")
