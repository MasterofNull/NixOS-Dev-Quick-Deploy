#!/usr/bin/env python3
"""Unit tests for Moonshot Wave 3.1 Positive Momentum & Golden Patterns API + UI wiring."""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[2]
BACKEND = str(REPO / "dashboard" / "backend")
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

from api.routes import momentum as momentum_mod


def _make_client() -> TestClient:
    app = FastAPI()
    app.include_router(momentum_mod.router, prefix="/api")
    return TestClient(app)


class TestMomentumApi(unittest.TestCase):
    def setUp(self) -> None:
        self._orig_env = {
            key: os.environ.get(key)
            for key in ("AQ_MOMENTUM_REPO_ROOT", "AQ_BANDIT_STATE_PATH", "AQ_LSM_PATH")
        }
        momentum_mod._invalidate_momentum_cache()

    def tearDown(self) -> None:
        for key, val in self._orig_env.items():
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val
        momentum_mod._invalidate_momentum_cache()

    def test_live_endpoint_returns_valid_schema_and_caches(self) -> None:
        os.environ["AQ_MOMENTUM_REPO_ROOT"] = str(REPO)
        client = _make_client()

        first = client.get("/api/momentum/golden")
        self.assertEqual(first.status_code, 200)
        body = first.json()

        self.assertEqual(body["schema_version"], "momentum.golden.v1")
        self.assertIsInstance(body["momentum_score"], int)
        self.assertGreaterEqual(body["momentum_score"], 0)
        self.assertLessEqual(body["momentum_score"], 100)
        self.assertIsInstance(body["recent_7d_wins"], int)
        self.assertGreaterEqual(body["recent_7d_wins"], 0)

        gps = body["golden_patterns"]
        self.assertEqual(len(gps), 6)
        self.assertEqual([g["id"] for g in gps], [f"GP-0{i}" for i in range(1, 7)])
        for gp in gps:
            for key in ("id", "title", "measured_win", "status"):
                self.assertIn(key, gp)
                self.assertTrue(str(gp[key]).strip())

        inf = body["inference_wins"]
        for key in ("decode_tok_s", "prefill_tok_s", "mtp_acceptance_pct", "vmswap_gib"):
            self.assertIn(key, inf)
            if inf[key] is not None:
                self.assertIsInstance(inf[key], (int, float))
        self.assertIn("source", inf)
        self.assertIn(inf["source"], ("live_benchmark", "registry_baseline", "unavailable"))

        lsm = body["containment_tier"]
        for key in ("tier", "landlock", "apparmor", "bpf", "active_lsms"):
            self.assertIn(key, lsm)

        second = client.get("/api/momentum/golden")
        self.assertEqual(second.status_code, 200)
        cached_body = second.json()
        self.assertTrue(cached_body["cached"])
        self.assertLess(cached_body["latency_ms"], 50.0)

    def test_populated_bandit_and_lsm_full_containment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bandit = root / "bandit-state.json"
            bandit.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "updated_at": "2026-12-25T00:00:00Z",
                        "task_classes": {
                            "code": {
                                "local-qwen": {"pulls": 8, "is_local": True},
                                "remote-claude": {"pulls": 2, "is_local": False},
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )
            lsm = root / "lsm"
            lsm.write_text("lockdown,capability,landlock,yama,apparmor,bpf,ima\n", encoding="utf-8")

            os.environ["AQ_MOMENTUM_REPO_ROOT"] = str(root)
            os.environ["AQ_BANDIT_STATE_PATH"] = str(bandit)
            os.environ["AQ_LSM_PATH"] = str(lsm)

            res = _make_client().get("/api/momentum/golden")
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertEqual(body["bandit_local_share_pct"], 80.0)
            self.assertEqual(body["containment_tier"]["tier"], "full")
            self.assertTrue(body["containment_tier"]["landlock"])
            self.assertTrue(body["containment_tier"]["apparmor"])
            self.assertTrue(body["containment_tier"]["bpf"])
            self.assertEqual(body["recent_7d_wins"], 0)

    def test_missing_files_graceful_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            os.environ["AQ_MOMENTUM_REPO_ROOT"] = str(root)
            os.environ["AQ_BANDIT_STATE_PATH"] = str(root / "missing-bandit.json")
            os.environ["AQ_LSM_PATH"] = str(root / "missing-lsm")

            res = _make_client().get("/api/momentum/golden")
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertIsNone(body["bandit_local_share_pct"])
            self.assertEqual(body["containment_tier"]["tier"], "unknown")
            self.assertEqual(body["recent_7d_wins"], 0)
            self.assertGreaterEqual(body["momentum_score"], 0)
            self.assertLessEqual(body["momentum_score"], 100)

    def test_dashboard_ui_and_main_router_wired(self) -> None:
        main_py = (REPO / "dashboard" / "backend" / "api" / "main.py").read_text(encoding="utf-8")
        self.assertIn("from .routes import momentum as momentum_mod", main_py)
        self.assertIn("app.include_router(momentum_mod.router", main_py)

        html = (REPO / "dashboard.html").read_text(encoding="utf-8")
        js = (REPO / "assets" / "dashboard.js").read_text(encoding="utf-8")
        self.assertIn('id="section-positive-momentum"', html)
        self.assertIn('id="momentumGoldenGrid"', html)
        self.assertIn("/api/momentum/golden", js)
        self.assertIn("window.loadPositiveMomentum = loadPositiveMomentum", js)

        # Ensure loadPositiveMomentum uses safe DOM construction (no .innerHTML)
        m = re.search(r"async function loadPositiveMomentum\(\)\s*\{[\s\S]*?\n\}", js)
        assert m is not None, "loadPositiveMomentum function not found in assets/dashboard.js"
        self.assertNotIn(".innerHTML", m.group(0))


if __name__ == "__main__":
    unittest.main()
