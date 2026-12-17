#!/usr/bin/env python3
# Verify cooldown, failure isolation, and help-center reuse without live RSI writes.
import http.server
import os
import runpy
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

AI = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI))
from lib.rsi_auto_emit import emit_rsi_incident


class AutoEmitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(
            os.environ,
            A2A_EVENT_LOG=str(self.tmp / "a2a-events.jsonl"),
            RSI_BACKLOG_FILE=str(self.tmp / "issues-backlog.md"),
            RSI_WORKAROUNDS_FILE=str(self.tmp / "WORKAROUND-REGISTER.md"),
        ))

    def test_emit_and_deduplicate(self):
        with patch.dict(os.environ, AQ_RSI_AUTO_EMIT="1"):
            root = self.tmp
            stub = root / "aq-rsi"
            stub.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" >> \"$0.calls\"\n")
            stub.chmod(0o700)
            self.assertTrue(emit_rsi_incident("producer", "subject", "first", state_dir=root, rsi_bin=stub)["ok"])
            self.assertTrue(emit_rsi_incident("producer", "subject", "second", state_dir=root, rsi_bin=stub)["deduped"])
            self.assertEqual((root / "aq-rsi.calls").read_text().splitlines(),
                             ["report", "--agent", "auto", "--subject", "subject",
                              "--producer", "producer", "--severity", "medium", "--", "first"])
            with patch.dict(os.environ, AQ_RSI_AUTO_EMIT="0"):
                self.assertEqual(emit_rsi_incident("producer", "other", "disabled", state_dir=root,
                                                   rsi_bin=stub),
                                 {"ok": False, "skipped": "disabled"})

    def test_failed_report_is_retryable(self):
        with patch.dict(os.environ, AQ_RSI_AUTO_EMIT="1"):
            root = self.tmp
            stub = root / "aq-rsi"
            for code in (None, 1, 0):
                if code is not None:
                    stub.write_text(f"#!/bin/sh\nexit {code}\n")
                    stub.chmod(0o700)
                result = emit_rsi_incident("p", "s", "e", state_dir=root, rsi_bin=stub)
                self.assertEqual(result["ok"], code == 0)

    def test_real_cli_with_leading_dash_and_corrupt_state(self):
        with patch.dict(os.environ, {
            "RSI_RUNTIME_DIR": str(self.tmp), "AQ_RSI_AUTO_EMIT": "1",
            "AQ_RSI_DEDUP_DIR": "", "AQ_DELEGATION_DIR": "",
        }):
            state = self.tmp / "rsi-auto-emit-dedup.json"
            state.write_text("{")
            result = emit_rsi_incident("producer", "subject", "-flag failure")
            self.assertTrue(result["ok"], result)
            self.assertIn("-flag failure", (self.tmp / "issues-backlog.md").read_text())
            self.assertTrue(emit_rsi_incident("producer", "subject", "-flag failure")["deduped"])
            self.assertNotEqual(state.read_text(), "{")

    def test_land_failure_emission_and_suppression(self):
        land = runpy.run_path(str(AI / "aq-land"))["Land"]
        instance = SimpleNamespace(branch="feature", cp={}, a=SimpleNamespace(author_lane="test"),
                                   append_journal=Mock())
        with patch.dict(os.environ, {"AQ_RSI_AUTO_EMIT": "1", "AQ_LAND_TEST_MODE": "",
                                     "AQ_LAND_STATE_ROOT": "", "STUB_DIR": ""}), patch(
            "rsi_auto_emit.emit_rsi_incident", return_value={"ok": True}
        ) as emit:
            land.record_failure(instance, "checks", "failed", detail="check failed")
            emit.assert_called_once_with("scripts/ai/aq-land", "feature/checks/failed",
                                         "check failed", path="")
            with patch.dict(os.environ, AQ_LAND_TEST_MODE="1"):
                land.record_failure(instance, "checks", "failed")
            emit.assert_called_once()

    def test_help_center_identity(self):
        help_center = runpy.run_path(str(AI / "aq-help-center"))

        class Unrelated(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"Another application")

        for handler, expected in ((help_center["HelpHandler"], 0), (Unrelated, 1)):
            with self.subTest(handler=handler), http.server.HTTPServer(
                ("127.0.0.1", 0), handler
            ) as server, patch("lib.rsi_auto_emit.emit_rsi_incident", return_value={"ok": True}) as emit:
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.assertEqual(help_center["run_server"](server.server_port, False), expected)
                    if expected:
                        emit.assert_called_once()
                    else:
                        emit.assert_not_called()
                finally:
                    server.shutdown()
                    thread.join()


if __name__ == "__main__":
    unittest.main()
