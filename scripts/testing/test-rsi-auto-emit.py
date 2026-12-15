#!/usr/bin/env python3
# Verify cooldown, failure isolation, and help-center reuse without live RSI writes.
import http.server
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI / "lib"))
from rsi_auto_emit import emit_rsi_incident


class AutoEmitTests(unittest.TestCase):
    def test_emit_and_deduplicate(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, AQ_RSI_AUTO_EMIT="1"):
            root = Path(temp)
            stub = root / "aq-rsi"
            stub.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" >> \"$0.calls\"\n")
            stub.chmod(0o700)
            args = {"state_dir": root, "rsi_bin": stub}
            self.assertTrue(emit_rsi_incident("producer", "subject", "first", **args)["ok"])
            self.assertTrue(emit_rsi_incident("producer", "subject", "second", **args)["deduped"])
            self.assertEqual((root / "aq-rsi.calls").read_text().splitlines(),
                             ["report", "first", "--agent", "auto", "--subject", "subject",
                              "--producer", "producer", "--path", "", "--severity", "medium"])
            with patch.dict(os.environ, AQ_RSI_AUTO_EMIT="0"):
                self.assertEqual(emit_rsi_incident("producer", "other", "disabled", **args),
                                 {"ok": False, "skipped": "disabled"})

    def test_failed_report_is_retryable(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, AQ_RSI_AUTO_EMIT="1"):
            root = Path(temp)
            stub = root / "aq-rsi"
            for code in (None, 1, 0):
                if code is not None:
                    stub.write_text(f"#!/bin/sh\nexit {code}\n")
                    stub.chmod(0o700)
                result = emit_rsi_incident("p", "s", "e", state_dir=root, rsi_bin=stub)
                self.assertEqual(result["ok"], code == 0)

    def test_help_center_already_running(self):
        with http.server.HTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                result = subprocess.run(
                    [sys.executable, AI / "aq-help-center", "--port", str(server.server_port), "--no-open"],
                    env={**os.environ, "AQ_RSI_AUTO_EMIT": "0"}, capture_output=True,
                    timeout=5, text=True, check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("already running", result.stdout)
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main()
