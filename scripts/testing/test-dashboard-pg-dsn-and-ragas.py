#!/usr/bin/env python3
"""Regression tests for dashboard PG DSN injection, RAGAS health-spider probe, and BT HID Nix module."""

from __future__ import annotations

import asyncio
import importlib
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
DASHBOARD_BACKEND = REPO_ROOT / "dashboard" / "backend"
AISTACK_PATH = DASHBOARD_BACKEND / "api" / "routes" / "aistack.py"
HEALTH_SPIDER_PATH = REPO_ROOT / "scripts" / "ai" / "aq-health-spider"
BT_HID_MODULE_PATH = REPO_ROOT / "nix" / "modules" / "hardware" / "bluetooth-hid-stability.nix"
HYPERD_HOST_PATH = REPO_ROOT / "nix" / "hosts" / "hyperd" / "default.nix"


def _load_module(name: str, path: Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod


class _FakeHTTPResponse:
    def __init__(self, payload: dict, status: int = 200):
        self._body = json.dumps(payload).encode("utf-8")
        self.status = status

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class TestDashboardPgDsn(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if str(DASHBOARD_BACKEND) not in sys.path:
            sys.path.insert(0, str(DASHBOARD_BACKEND))
        cls.aistack = importlib.import_module("api.routes.aistack")

    def test_inject_password_handles_scheme_colon_and_url_encodes(self) -> None:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as tf:
            tf.write("p@ss:word/1#2\n")
            pw_path = tf.name
        try:
            with mock.patch.dict(os.environ, {"POSTGRES_PASSWORD_FILE": pw_path}, clear=False):
                dsn = "postgresql://aidb@127.0.0.1:5432/aidb"
                result = self.aistack._inject_password_into_dsn(dsn, "aidb")
            self.assertEqual(
                result,
                "postgresql://aidb:p%40ss%3Aword%2F1%232@127.0.0.1:5432/aidb",
            )
        finally:
            os.unlink(pw_path)

    def test_inject_password_preserves_existing_password(self) -> None:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as tf:
            tf.write("new-secret\n")
            pw_path = tf.name
        try:
            with mock.patch.dict(os.environ, {"POSTGRES_PASSWORD_FILE": pw_path}, clear=False):
                dsn = "postgresql://aidb:existing@127.0.0.1:5432/aidb"
                result = self.aistack._inject_password_into_dsn(dsn, "aidb")
            self.assertEqual(result, dsn)
        finally:
            os.unlink(pw_path)

    def test_no_broken_split_at_zero_guard_remains(self) -> None:
        source = AISTACK_PATH.read_text(encoding="utf-8")
        self.assertNotIn('split("@")[0]', source)

    def test_fetch_prsi_stats_uses_ttl_cache(self) -> None:
        self.aistack._PRSI_STATS_CACHE["ts"] = 0.0
        self.aistack._PRSI_STATS_CACHE["result"] = None
        connect_mock = mock.AsyncMock(side_effect=RuntimeError("boom"))
        with mock.patch.object(self.aistack, "_ASYNCPG_AVAILABLE", True), mock.patch.object(
            self.aistack, "asyncpg", create=True
        ) as fake_asyncpg:
            fake_asyncpg.connect = connect_mock
            first = asyncio.run(self.aistack._fetch_prsi_stats())
            second = asyncio.run(self.aistack._fetch_prsi_stats())
        self.assertFalse(first["available"])
        self.assertEqual(first, second)
        self.assertEqual(connect_mock.await_count, 1)


class TestRagasFaithfulnessProbe(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.spider = _load_module("test_aq_health_spider", HEALTH_SPIDER_PATH)

    def test_live_eval_trend_schema_passes(self) -> None:
        payload = {
            "count": 5,
            "ragas_metrics": {
                "faithfulness_avg": 0.6216,
                "faithfulness_enabled": True,
                "faithfulness_sample_count": 67,
                "sample_count": 100,
            },
        }
        with mock.patch.object(
            self.spider.urllib.request, "urlopen", return_value=_FakeHTTPResponse(payload)
        ):
            ok, _ms, reason = self.spider._json_probe(
                "http://127.0.0.1:8889/api/eval/trend",
                semantic_checks=["ragas_faithfulness"],
            )
        self.assertTrue(ok)
        self.assertEqual(reason, "")

    def test_populated_ragas_metrics_not_masked_by_top_level_available_false(self) -> None:
        payload = {
            "available": False,
            "count": 5,
            "ragas_metrics": {
                "faithfulness_avg": 0.6216,
                "faithfulness_enabled": True,
                "faithfulness_sample_count": 67,
                "sample_count": 100,
            },
        }
        with mock.patch.object(
            self.spider.urllib.request, "urlopen", return_value=_FakeHTTPResponse(payload)
        ):
            ok, _ms, reason = self.spider._json_probe(
                "http://127.0.0.1:8889/api/eval/trend",
                semantic_checks=["ragas_faithfulness"],
            )
        self.assertTrue(ok)
        self.assertEqual(reason, "")

    def test_zero_faithfulness_still_fails_truthfully(self) -> None:
        payload = {
            "count": 5,
            "ragas_metrics": {
                "faithfulness_avg": 0.0,
                "faithfulness_enabled": True,
                "faithfulness_sample_count": 67,
                "sample_count": 100,
            },
        }
        with mock.patch.object(
            self.spider.urllib.request, "urlopen", return_value=_FakeHTTPResponse(payload)
        ):
            ok, _ms, reason = self.spider._json_probe(
                "http://127.0.0.1:8889/api/eval/trend",
                semantic_checks=["ragas_faithfulness"],
            )
        self.assertFalse(ok)
        self.assertIn("faithfulness_avg=0.0", reason)

    def test_true_unavailable_fallback_without_metrics_still_fails(self) -> None:
        payload = {"available": False}
        with mock.patch.object(
            self.spider.urllib.request, "urlopen", return_value=_FakeHTTPResponse(payload)
        ):
            ok, _ms, reason = self.spider._json_probe(
                "http://127.0.0.1:8889/api/eval/trend",
                semantic_checks=["ragas_faithfulness"],
            )
        self.assertFalse(ok)
        self.assertEqual(reason, "available=false")


class TestBluetoothHidNixModule(unittest.TestCase):
    def test_nix_parse_and_host_import(self) -> None:
        self.assertTrue(BT_HID_MODULE_PATH.is_file())
        proc = subprocess.run(
            ["nix-instantiate", "--parse", str(BT_HID_MODULE_PATH)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        module_text = BT_HID_MODULE_PATH.read_text(encoding="utf-8")
        self.assertIn("IdleTimeout=0", module_text)
        self.assertIn("UserspaceHID=true", module_text)
        self.assertIn("disableRealtekBtAutosuspend", module_text)
        self.assertIn('config.environment.etc."bluetooth/input.conf".source', module_text)
        self.assertIn('ATTR{idVendor}=="0bda"', module_text)
        self.assertIn('ATTR{idProduct}=="4852"', module_text)
        host_text = HYPERD_HOST_PATH.read_text(encoding="utf-8")
        self.assertIn("../../modules/hardware/bluetooth-hid-stability.nix", host_text)


if __name__ == "__main__":
    unittest.main()
