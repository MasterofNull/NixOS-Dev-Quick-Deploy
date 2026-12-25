#!/usr/bin/env python3
"""Unit tests for control-plane-consolidation-20261122 (LiteLLM per-model availability + locks)."""
from __future__ import annotations

import http.server
import json
import socketserver
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import ClassVar

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "ai" / "lib"))

import dispatch
import model_availability as ma


class _MockLiteLLMHandler(http.server.BaseHTTPRequestHandler):
    health_payload: ClassVar[dict] = {}
    models_payload: ClassVar[dict] = {}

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
            with self.assertRaises(ma.LockBusyError), ma.acquire_land_queue_lock(
                "lane-2", state_dir=self.state_dir
            ):
                pass

    def test_aq_land_live_queue_and_branch_locks_acquire_and_fail_closed(self) -> None:
        """Rule 23: exercise real scripts/ai/aq-land lock helpers (S1b + S7)."""
        import importlib.machinery
        import importlib.util

        aq_land_path = REPO / "scripts" / "ai" / "aq-land"
        loader = importlib.machinery.SourceFileLoader("aq_land_mod", str(aq_land_path))
        spec = importlib.util.spec_from_loader("aq_land_mod", loader)
        assert spec is not None and spec.loader is not None
        aq_land = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(aq_land)

        lock = aq_land._acquire_land_queue_lock("series", "codex", state_dir=self.state_dir)
        self.assertIsNotNone(lock)
        try:
            with self.assertRaises(aq_land.Stop) as ctx:
                aq_land._acquire_land_queue_lock("series", "gemini", state_dir=self.state_dir)
            self.assertEqual(ctx.exception.stage, "queue_lock")
            self.assertEqual(ctx.exception.kind, "queue_lock_busy")
        finally:
            lock.release()

        # Re-acquires cleanly after release.
        lock2 = aq_land._acquire_land_queue_lock("series", "gemini", state_dir=self.state_dir)
        self.assertIsNotNone(lock2)
        lock2.release()

        # Branch mutation lock (S7) also acquires and blocks concurrent writer.
        cm = aq_land._acquire_branch_mutation_lock("feat/demo", "codex", state_dir=self.state_dir)
        try:
            with self.assertRaises(aq_land.Stop) as ctx:
                aq_land._acquire_branch_mutation_lock("feat/demo", "gemini", state_dir=self.state_dir)
            self.assertEqual(ctx.exception.stage, "branch_lock")
            self.assertEqual(ctx.exception.kind, "branch_lock_busy")
        finally:
            cm.__exit__(None, None, None)

    def test_dispatch_task_wires_live_route_plan_and_denies_forbidden(self) -> None:
        """Rule 23: exercise live dispatch_task() S3/S4 route-policy admission."""
        import os
        import types
        from unittest import mock

        out_file = self.state_dir / "dispatch-out.txt"
        statuses: list[str] = []
        completions: list[str] = []

        class _FakeRegistry:
            delegation_dir = self.state_dir

            def append(self, **_kw: object) -> None:
                return None

            def record_dispatch(self, **_kw: object) -> None:
                return None

            def update_status(self, _tid: str, st: str) -> None:
                statuses.append(st)

            def record_completion(self, _tid: str, st: str) -> None:
                completions.append(st)

            def update_model(self, _tid: str, _m: object) -> None:
                return None

        cfg = types.SimpleNamespace(
            mode="direct",
            role="implementer",
            task_type="code",
            llama_url="http://127.0.0.1:8080",
            ralph_url="http://127.0.0.1:8004",
            hybrid_url="http://127.0.0.1:8003",
        )
        env_patch = {
            "AQ_DISPATCH_CANDIDATES": "claude-opus",
            "AQ_DISPATCH_FORBIDDEN_MODELS": "claude-opus",
            "AQ_DISPATCH_PROBE_REMOTE": "0",
        }
        with mock.patch.dict(os.environ, env_patch, clear=False), mock.patch.object(
            dispatch, "_wait_for_service", return_value=True
        ):
            ok = dispatch.dispatch_task(
                cfg,  # type: ignore[arg-type]
                "test prompt",
                "task-route-deny",
                out_file,
                _FakeRegistry(),  # type: ignore[arg-type]
                self.state_dir,
            )
        self.assertFalse(ok)
        self.assertIn("dispatch route denied", out_file.read_text(encoding="utf-8"))
        self.assertEqual(statuses, ["failed"])
        self.assertEqual(completions, ["failed"])


if __name__ == "__main__":
    unittest.main()
