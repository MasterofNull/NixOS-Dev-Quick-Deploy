#!/usr/bin/env python3
"""Unit tests for scripts/ai/aq-topbar-tray (offline/headless)."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "ai" / "aq-topbar-tray"


def load():
    loader = importlib.machinery.SourceFileLoader("aq_topbar_tray", str(SCRIPT))
    spec = importlib.util.spec_from_loader("aq_topbar_tray", loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class TopBarTrayTests(unittest.TestCase):
    def setUp(self):
        self.m = load()

    def test_status_online_model(self):
        import sys
        import tempfile
        with tempfile.TemporaryDirectory() as td, \
             mock.patch.dict("os.environ", {"ATTENTION_QUEUE_DIR": td}), \
             mock.patch.object(self.m, "_http_json", return_value={"active": {"id": "qwen3.6-35b-mtp"}}):
            sys.modules.pop("attention_queue", None)
            st = self.m.fetch_status()
        self.assertTrue(st["dashboard_up"])
        self.assertEqual(st["active_model"], "qwen3.6-35b-mtp")
        self.assertIn("qwen3.6-35b-mtp", st["label"])

    def test_status_offline(self):
        with mock.patch.object(self.m, "_http_json", return_value=None):
            st = self.m.fetch_status()
        self.assertFalse(st["dashboard_up"])
        self.assertIsNone(st["active_model"])


if __name__ == "__main__":
    unittest.main()
