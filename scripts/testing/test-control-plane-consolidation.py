#!/usr/bin/env python3
"""Unit tests for control-plane-consolidation-20261122 (LiteLLM per-model availability + locks)."""
from __future__ import annotations

import http.server
import json
import socketserver
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "ai" / "lib"))

import dispatch  # noqa: E402
import model_availability as ma  # noqa: E402


class _MockLiteLLMHandler(http.server.BaseHTTPRequestHandler):
    health_payload: dict = {}
    models_payload: dict = {}

    def do_GET(self) -> None:  # noqa: N802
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

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class TestControlPlaneConsolidation(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.state_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _start_mock_litellm(self, health: dict, models: dict) -> tuple[socketserver.TCPServer, str]:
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

    def test_per_model_availability_admits_healthy_sibling_on_same_lane(self) -> None:
        """Rule 18: unhealthy or cooled-down claude-opus must not block claude-sonnet."""
        server, url = self._start_mock_litellm(
            health={
                "healthy_endpoints": [{"model": "claude-sonnet"}, {"model": "qwen-local"}],
                "unhealthy_endpoints": [{"model": "claude-opus"}],
            },
            models={
                "data": [{"id": "claude-opus"}, {"id": "claude-sonnet"}, {"id": "qwen-local"}]
            },
        )
        try:
            router = ma.ModelAvailabilityRouter(litellm_url=url, state_dir=self.state_dir)
            opus = router.check_model_available("claude-opus")
            sonnet = router.check_model_available("claude-sonnet")
            self.assertFalse(opus.available)
            self.assertEqual(opus.source, "litellm-health")
            self.assertTrue(sonnet.available)

            selected, checks = router.select_available_model(["claude-opus", "claude-sonnet", "qwen-local"])
            self.assertEqual(selected, "claude-sonnet")
            self.assertEqual(len(checks), 2)
        finally:
            server.shutdown()
            server.server_close()

    def test_local_cooldown_is_strictly_per_model(self) -> None:
        router = ma.ModelAvailabilityRouter(
            litellm_url="http://127.0.0.1:9", state_dir=self.state_dir
        )
        now = 1_700_000_000.0
        router.record_cooldown("claude-opus", "429 quota", ttl_seconds=120, now_ts=now)

        opus = router.check_model_available("claude-opus", now_ts=now + 10, probe_remote=False)
        sonnet = router.check_model_available("claude-sonnet", now_ts=now + 10, probe_remote=False)
        self.assertFalse(opus.available)
        self.assertEqual(opus.source, "cooldown-ledger")
        self.assertTrue(sonnet.available)

        # After TTL expires, claude-opus becomes available again.
        opus_later = router.check_model_available("claude-opus", now_ts=now + 125, probe_remote=False)
        self.assertTrue(opus_later.available)

    def test_resolve_route_plan_denies_forbidden_and_wires_dispatch(self) -> None:
        server, url = self._start_mock_litellm(
            health={"healthy_endpoints": [{"model": "claude-opus"}, {"model": "qwen-local"}]},
            models={"data": [{"id": "claude-opus"}, {"id": "qwen-local"}]},
        )
        try:
            plan = dispatch.resolve_dispatch_route_plan(
                "bounded-edit",
                ["claude-opus", "qwen-local"],
                litellm_url=url,
                forbidden={"claude-opus"},
            )
            self.assertTrue(plan["admitted"])
            self.assertEqual(plan["selected_model"], "qwen-local")
            self.assertEqual(plan["route_owner"], "litellm-router")

            selected, checks = dispatch.select_available_dispatch_model(
                ["claude-opus", "qwen-local"], litellm_url=url, forbidden={"claude-opus"}
            )
            self.assertEqual(selected, "qwen-local")
            self.assertEqual(checks[0]["source"], "route-policy")
        finally:
            server.shutdown()
            server.server_close()

    def test_distributed_lock_blocks_concurrent_writer_and_advances_fence(self) -> None:
        lock1 = ma.DistributedLock("branch:feat/demo", "worker-a", ttl_seconds=30, state_dir=self.state_dir)
        lock2 = ma.DistributedLock("branch:feat/demo", "worker-b", ttl_seconds=30, state_dir=self.state_dir)
        lease1 = lock1.acquire()
        self.assertEqual(lease1["fence_token"], 1)
        with self.assertRaises(ma.LockBusyError):
            lock2.acquire()
        lock1.release()

        lease2 = lock2.acquire()
        self.assertEqual(lease2["fence_token"], 2)
        lock2.release()

    def test_land_queue_singleton_lock_context_manager(self) -> None:
        with ma.acquire_land_queue_lock("lane-1", state_dir=self.state_dir) as lock:
            self.assertGreaterEqual(lock.fence_token, 1)
            with self.assertRaises(ma.LockBusyError):
                with ma.acquire_land_queue_lock("lane-2", state_dir=self.state_dir):
                    pass


if __name__ == "__main__":
    unittest.main()
