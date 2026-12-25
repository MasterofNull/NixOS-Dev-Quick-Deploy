#!/usr/bin/env python3
"""Unit tests for Wave C1/C2: /api/pm/progress mtime+HEAD cache & Rule 18 per-model availability."""
from __future__ import annotations

import asyncio
import http.server
import importlib.util
import json
import os
import socketserver
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any, ClassVar
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "ai" / "lib"))

import model_availability as ma  # type: ignore[import-not-found]

PM_ROUTE_PATH = REPO / "dashboard" / "backend" / "api" / "routes" / "pm.py"


def _load_pm_module() -> Any:
    spec = importlib.util.spec_from_file_location("pm_route_wavec12_test", PM_ROUTE_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _MockLiteLLMHandler(http.server.BaseHTTPRequestHandler):
    health_payload: ClassVar[dict[str, Any]] = {}
    models_payload: ClassVar[dict[str, Any]] = {}

    def do_GET(self) -> None:
        if self.path == "/health":
            body = json.dumps(self.health_payload).encode("utf-8")
        elif self.path == "/models":
            body = json.dumps(self.models_payload).encode("utf-8")
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


class TestPmProgressMtimeCache(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="wavec12-pm-cache-")
        self.root = Path(self._tmp.name)

        # Create minimal .git/HEAD + ref
        refs_dir = self.root / ".git" / "refs" / "heads"
        refs_dir.mkdir(parents=True, exist_ok=True)
        (self.root / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (refs_dir / "main").write_text("1111111111111111111111111111111111111111\n", encoding="utf-8")

        # Create two tracker.json files
        plan_a = self.root / ".agents" / "plans" / "alpha"
        plan_b = self.root / ".agents" / "plans" / "beta"
        plan_a.mkdir(parents=True, exist_ok=True)
        plan_b.mkdir(parents=True, exist_ok=True)
        self.tracker_a = plan_a / "tracker.json"
        self.tracker_b = plan_b / "tracker.json"
        self.tracker_a.write_text(json.dumps({"id": "alpha", "items": []}), encoding="utf-8")
        self.tracker_b.write_text(json.dumps({"id": "beta", "items": []}), encoding="utf-8")

        # Stub aq-pm-tracker CLI file so existence check passes
        cli_dir = self.root / "scripts" / "ai"
        cli_dir.mkdir(parents=True, exist_ok=True)
        (cli_dir / "aq-pm-tracker").write_text("#!/usr/bin/env python3\nprint('{}')\n", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _prepare_pm(self) -> tuple[Any, dict[str, int]]:
        pm = _load_pm_module()
        pm._REPO_ROOT = self.root
        pm._TRACKER_CLI = self.root / "scripts" / "ai" / "aq-pm-tracker"
        pm._DEV_TRACKER_STATE["mod"] = None
        pm._invalidate_progress_cache()

        call_count = {"n": 0}
        payload = json.dumps(
            {
                "generated_at": "2026-12-25T00:00:00Z",
                "source_health": "complete",
                "program_rollup_pct": 80,
                "plans": [],
            }
        ).encode("utf-8")

        class _FakeProc:
            returncode = 0

            async def communicate(self) -> tuple[bytes, bytes]:
                return payload, b""

        async def _fake_exec(*_a: object, **_k: object) -> _FakeProc:
            call_count["n"] += 1
            return _FakeProc()

        orig_exec = pm.asyncio.create_subprocess_exec
        pm.asyncio.create_subprocess_exec = _fake_exec
        self.addCleanup(setattr, pm.asyncio, "create_subprocess_exec", orig_exec)
        return pm, call_count

    def test_cache_stays_warm_past_15s_and_invalidates_on_tracker_mtime_or_head(self) -> None:
        pm, call_count = self._prepare_pm()
        fake_now = [1000.0]

        with mock.patch.object(pm.time, "monotonic", side_effect=lambda: fake_now[0]):
            # 1st call -> cold miss
            r1 = asyncio.run(pm.get_pm_progress())
            self.assertFalse(r1["dev_tracker"]["cache_hit"])
            self.assertEqual(call_count["n"], 1)

            # 120s later (well past old 15s TTL, within 300s) with unchanged files -> warm cache hit!
            fake_now[0] = 1120.0
            r2 = asyncio.run(pm.get_pm_progress())
            self.assertTrue(r2["dev_tracker"]["cache_hit"])
            self.assertEqual(call_count["n"], 1)

            # Bump tracker.json mtime -> immediate invalidation even 1s later!
            fake_now[0] = 1121.0
            st = self.tracker_b.stat()
            os.utime(self.tracker_b, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
            r3 = asyncio.run(pm.get_pm_progress())
            self.assertFalse(r3["dev_tracker"]["cache_hit"])
            self.assertEqual(call_count["n"], 2)

            # Subsequent call stays warm again
            fake_now[0] = 1200.0
            r4 = asyncio.run(pm.get_pm_progress())
            self.assertTrue(r4["dev_tracker"]["cache_hit"])
            self.assertEqual(call_count["n"], 2)

            # Change .git/HEAD ref SHA -> immediate invalidation!
            fake_now[0] = 1201.0
            (self.root / ".git" / "refs" / "heads" / "main").write_text(
                "2222222222222222222222222222222222222222\n", encoding="utf-8"
            )
            r5 = asyncio.run(pm.get_pm_progress())
            self.assertFalse(r5["dev_tracker"]["cache_hit"])
            self.assertEqual(call_count["n"], 3)

            # Past 300s ceiling -> expires even if fingerprint is unchanged
            fake_now[0] = 1502.0
            r6 = asyncio.run(pm.get_pm_progress())
            self.assertFalse(r6["dev_tracker"]["cache_hit"])
            self.assertEqual(call_count["n"], 4)

            # Explicit _invalidate_progress_cache() clears cache immediately
            fake_now[0] = 1503.0
            pm._invalidate_progress_cache()
            r7 = asyncio.run(pm.get_pm_progress())
            self.assertFalse(r7["dev_tracker"]["cache_hit"])
            self.assertEqual(call_count["n"], 5)

    def test_fingerprint_tuple_shape_and_speed(self) -> None:
        pm = _load_pm_module()
        fp = pm._compute_progress_fingerprint(self.root)
        self.assertEqual(fp[0], "1111111111111111111111111111111111111111")
        self.assertGreater(fp[1], 0)
        self.assertEqual(fp[2], 2)


class TestPerModelProviderAvailability(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="wavec12-model-avail-")
        self.state_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _start_mock_litellm(
        self, health: dict[str, Any], models: dict[str, Any]
    ) -> tuple[socketserver.TCPServer, str]:
        handler = type(
            "BoundMockLiteLLMHandler",
            (_MockLiteLLMHandler,),
            {"health_payload": health, "models_payload": models},
        )
        server = socketserver.TCPServer(("127.0.0.1", 0), handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, f"http://127.0.0.1:{port}"

    def test_provider_model_exhaustion_keeps_sibling_models_available(self) -> None:
        """Rule 18: openai/gpt-5.3-codex exhausted NEVER marks openai/gpt-5.2-codex unavailable."""
        router = ma.ModelAvailabilityRouter(
            litellm_url="http://127.0.0.1:9", state_dir=self.state_dir
        )
        now = 1_750_000_000.0
        router.record_quota_exhausted(
            "openai/gpt-5.3-codex", "429 quota exhausted", ttl_seconds=600, now_ts=now
        )

        exhausted = router.check_model_available(
            "openai/gpt-5.3-codex", now_ts=now + 5, probe_remote=False
        )
        exhausted_split = router.check_model_available(
            "gpt-5.3-codex", provider="openai", now_ts=now + 5, probe_remote=False
        )
        sibling = router.check_model_available(
            "openai/gpt-5.2-codex", now_ts=now + 5, probe_remote=False
        )
        sibling_split = router.check_model_available(
            "gpt-5.2-codex", provider="openai", now_ts=now + 5, probe_remote=False
        )

        self.assertFalse(exhausted.available)
        self.assertEqual(exhausted.provider, "openai")
        self.assertEqual(exhausted.canonical_key, "openai/gpt-5.3-codex")
        self.assertFalse(exhausted_split.available)
        self.assertTrue(sibling.available)
        self.assertEqual(sibling.provider, "openai")
        self.assertEqual(sibling.canonical_key, "openai/gpt-5.2-codex")
        self.assertTrue(sibling_split.available)

        selected, checks = router.select_available_model(
            ["openai/gpt-5.3-codex", "openai/gpt-5.2-codex", "openai/gpt-4.1"],
            now_ts=now + 5,
            probe_remote=False,
        )
        self.assertEqual(selected, "openai/gpt-5.2-codex")
        self.assertEqual(len(checks), 2)
        self.assertFalse(checks[0].available)
        self.assertTrue(checks[1].available)

        active = router.active_cooldowns(provider="openai", now_ts=now + 5)
        self.assertEqual(list(active.keys()), ["openai/gpt-5.3-codex"])
        self.assertEqual(active["openai/gpt-5.3-codex"]["kind"], "quota")

        # Clearing by (provider, model_id) restores availability immediately.
        router.clear_cooldown("gpt-5.3-codex", provider="openai")
        restored = router.check_model_available(
            "openai/gpt-5.3-codex", now_ts=now + 10, probe_remote=False
        )
        self.assertTrue(restored.available)

    def test_litellm_health_isolation_within_same_provider(self) -> None:
        server, url = self._start_mock_litellm(
            health={
                "healthy_endpoints": [{"model": "openai/gpt-5.2-codex"}],
                "unhealthy_endpoints": [{"model": "openai/gpt-5.3-codex"}],
            },
            models={
                "data": [
                    {"id": "openai/gpt-5.3-codex"},
                    {"id": "openai/gpt-5.2-codex"},
                ]
            },
        )
        try:
            router = ma.ModelAvailabilityRouter(litellm_url=url, state_dir=self.state_dir)
            selected, checks = router.select_available_model(
                [("openai", "gpt-5.3-codex"), ("openai", "gpt-5.2-codex")]
            )
            self.assertEqual(selected, "openai/gpt-5.2-codex")
            self.assertFalse(checks[0].available)
            self.assertTrue(checks[1].available)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
