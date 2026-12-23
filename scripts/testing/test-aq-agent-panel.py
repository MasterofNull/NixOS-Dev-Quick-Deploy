#!/usr/bin/env python3
"""Unit tests for scripts/ai/aq-agent-panel (offline/mocked)."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "ai" / "aq-agent-panel"


def load():
    loader = importlib.machinery.SourceFileLoader("aq_agent_panel", str(SCRIPT))
    spec = importlib.util.spec_from_loader("aq_agent_panel", loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.m = load()

    def _offline(self):
        return mock.patch.multiple(
            self.m, _http_json=mock.Mock(return_value=None),
            _run_json=mock.Mock(return_value=None))

    def test_offline_snapshot_schema(self):
        with tempfile.TemporaryDirectory() as d, self._offline(), \
                mock.patch.dict(os.environ, {"AQ_DELEGATION_DIR": d}):
            s = self.m.snapshot()
        self.assertEqual(set(s), {"ts", "lanes", "models", "health", "host"})
        self.assertFalse(s["models"]["reachable"])
        self.assertIsNone(s["models"]["active"])
        self.assertEqual(s["health"]["oracle"], "absent")
        self.assertFalse(s["health"]["dashboard_up"])
        json.dumps(s)
        self.assertIn("dashboard offline", self.m.render(s))

    def test_ledger_lane_counts(self):
        with tempfile.TemporaryDirectory() as d, self._offline(), \
                mock.patch.dict(os.environ, {"AQ_DELEGATION_DIR": d}):
            led = Path(d, "ledger")
            led.mkdir()
            led.joinpath("a.jsonl").write_text(
                json.dumps({"event": "init", "lane": "codex", "status": "running"}) + "\n"
                + json.dumps({"event": "status", "status": "done"}) + "\n")
            lanes = self.m.collect_lanes()["lanes"]
        self.assertEqual(lanes["codex"], {"dispatches": 1, "done": 1})
        self.assertEqual(lanes["claude"], {})

    def test_models_online(self):
        payload = {"/api/models": {"models": [
            {"id": "m1", "state": "active", "quant_tier": "T3", "ram_estimate_gb": 22.5}]},
            "/api/models/active": {"active": {"id": "m1"}}}
        with mock.patch.object(self.m, "_http_json", side_effect=payload.get):
            r = self.m.collect_models()
        self.assertTrue(r["reachable"])
        self.assertEqual(r["active"], "m1")
        self.assertIn("promote/stream", r["actions"]["swap"])

    def test_render_failing_oracle_not_masked(self):
        snap = {
            "ts": "2026-12-23T00:00:00Z",
            "lanes": {"total": 0, "source": "ledger-24h", "lanes": {k: {} for k in ("claude", "codex", "gemini", "local")}},
            "models": {"active": None, "reachable": False, "catalog": [], "actions": {}},
            "health": {"oracle": {"ok": False, "failed": 2, "passed": 7}, "alerts_pending": 0, "dashboard_up": False},
            "host": {"cpu_load1": None, "cpus": 4, "ram": None, "temp_c_max": None, "gpu": None},
        }
        out = self.m.render(snap)
        self.assertIn("Oracle: fail(2 failed)", out)
        self.assertNotIn("Oracle: ok", out)


if __name__ == "__main__":
    unittest.main()
