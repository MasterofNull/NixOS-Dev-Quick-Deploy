#!/usr/bin/env python3
"""Unit and wiring tests for the Online Contextual-Bandit Model Router."""

from __future__ import annotations

import asyncio
import json
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

os.environ.setdefault("AI_STRICT_ENV", "false")

REPO_ROOT = Path(__file__).resolve().parents[2]
HYBRID_DIR = REPO_ROOT / "ai-stack" / "mcp-servers" / "hybrid-coordinator"
MCP_SERVERS_DIR = REPO_ROOT / "ai-stack" / "mcp-servers"
for _path in (str(HYBRID_DIR), str(MCP_SERVERS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import contextual_bandit as cb
from middleware import auth as auth_mw


class _FakeRouter:
    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], Any] = {}

    def add_get(self, path: str, handler: Any) -> None:
        self.routes[("GET", path)] = handler

    def add_post(self, path: str, handler: Any) -> None:
        self.routes[("POST", path)] = handler


class _FakeApp:
    def __init__(self) -> None:
        self.router = _FakeRouter()


class _FakeRequest:
    def __init__(
        self,
        *,
        body: Any = None,
        query: dict[str, str] | None = None,
        invalid_json: bool = False,
    ) -> None:
        self._body = body
        self.query = query or {}
        self._invalid_json = invalid_json

    async def json(self) -> Any:
        if self._invalid_json:
            raise ValueError("malformed json")
        return self._body


class ContextualBanditRouterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="bandit-router-test-")
        self.state_path = Path(self._tmpdir.name) / "routing" / "bandit-state.json"
        self.router = cb.ContextualBanditRouter(state_path=self.state_path)

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_exploration_phase_covers_all_arms_min_pulls(self) -> None:
        candidates = ["local/qwen3.6-35b", "claude-sonnet", "gemini-2.5-pro"]
        seen_counts: dict[str, int] = dict.fromkeys(candidates, 0)

        for _ in range(6):
            chosen = self.router.select_arm("code_edit", candidates, exploration_c=1.0, min_pulls=2)
            seen_counts[chosen] += 1
            self.router.record_outcome("code_edit", chosen, passed=True, latency_ms=500.0, cost_usd=0.0)

        self.assertEqual(seen_counts, {"local/qwen3.6-35b": 2, "claude-sonnet": 2, "gemini-2.5-pro": 2})

    def test_rule18_filters_unavailable_and_cooled_down_models(self) -> None:
        candidates = [
            {"model_id": "claude-sonnet", "available": False},
            {"model_id": "gemini-2.5-pro", "cooled_down": True},
            {"model_id": "local/qwen3.6-35b", "available": True},
        ]
        chosen = self.router.select_arm("review", candidates, min_pulls=1)
        self.assertEqual(chosen, "local/qwen3.6-35b")

        chosen_kw = self.router.select_arm(
            "review",
            ["claude-sonnet", "local/qwen3.6-35b"],
            unavailable_models={"claude-sonnet"},
            min_pulls=1,
        )
        self.assertEqual(chosen_kw, "local/qwen3.6-35b")

        with self.assertRaises(ValueError):
            self.router.select_arm(
                "review",
                ["claude-sonnet"],
                unavailable_models={"claude-sonnet"},
            )

    def test_exploitation_converges_to_higher_pass_rate_local_model(self) -> None:
        candidates = ["claude-sonnet", "local/qwen3.6-35b"]
        for _ in range(6):
            self.router.record_outcome(
                "bounded_fix", "local/qwen3.6-35b", passed=True, latency_ms=1200.0, cost_usd=0.0
            )
        for idx in range(6):
            self.router.record_outcome(
                "bounded_fix",
                "claude-sonnet",
                passed=(idx < 2),
                latency_ms=2500.0,
                cost_usd=0.04,
            )

        selected = [
            self.router.select_arm("bounded_fix", candidates, exploration_c=0.5, min_pulls=2)
            for _ in range(5)
        ]
        self.assertTrue(all(m == "local/qwen3.6-35b" for m in selected), selected)

        summary = self.router.summary()
        tc = summary["task_classes"]["bounded_fix"]
        self.assertEqual(tc["recommended_model"], "local/qwen3.6-35b")
        self.assertGreater(tc["confidence"], 0.5)
        self.assertEqual(tc["local_share_pct"], 50.0)
        self.assertEqual(len(tc["arms"]), 2)

    def test_cost_and_latency_weighting(self) -> None:
        fast_free = cb.compute_reward(passed=True, latency_ms=400.0, cost_usd=0.0)
        slow_free = cb.compute_reward(passed=True, latency_ms=9000.0, cost_usd=0.0)
        fast_paid = cb.compute_reward(passed=True, latency_ms=400.0, cost_usd=0.08)
        failed = cb.compute_reward(passed=False, latency_ms=10.0, cost_usd=0.0)

        self.assertGreater(fast_free, slow_free)
        self.assertGreater(fast_free, fast_paid)
        self.assertEqual(failed, 0.0)

        for _ in range(4):
            self.router.record_outcome(
                "qa_check", "local/qwen3.6-35b", passed=True, latency_ms=600.0, cost_usd=0.0
            )
            self.router.record_outcome(
                "qa_check", "gpt-4o", passed=True, latency_ms=6000.0, cost_usd=0.08
            )

        chosen = self.router.select_arm("qa_check", ["gpt-4o", "local/qwen3.6-35b"], exploration_c=0.5)
        self.assertEqual(chosen, "local/qwen3.6-35b")

    def test_atomic_persistence_across_reload(self) -> None:
        self.router.record_outcome(
            "synthesis", "local/qwen3.6-35b", passed=True, latency_ms=1000.0, cost_usd=0.0
        )
        self.router.record_outcome(
            "synthesis", "local/qwen3.6-35b", passed=False, latency_ms=2000.0, cost_usd=0.0
        )
        self.assertTrue(self.state_path.exists())
        leftover_tmps = list(self.state_path.parent.glob("*.tmp"))
        self.assertEqual(leftover_tmps, [])

        reloaded = cb.ContextualBanditRouter(state_path=self.state_path)
        arm = reloaded.get_arm("synthesis", "local/qwen3.6-35b")
        self.assertEqual(arm.pulls, 2)
        self.assertEqual(arm.successes, 1)
        self.assertAlmostEqual(arm.avg_latency_ms, 1500.0, places=3)
        self.assertTrue(arm.last_updated)
        self.assertEqual(reloaded.summary()["task_classes"]["synthesis"]["total_pulls"], 2)

    def test_thompson_sampling_mode(self) -> None:
        for _ in range(10):
            self.router.record_outcome(
                "triage", "local/qwen3.6-35b", passed=True, latency_ms=500.0, cost_usd=0.0
            )
            self.router.record_outcome(
                "triage", "claude-haiku", passed=False, latency_ms=500.0, cost_usd=0.01
            )
        rng = random.Random(42)  # noqa: S311
        picks = [
            self.router.select_arm(
                "triage",
                ["claude-haiku", "local/qwen3.6-35b"],
                strategy="thompson",
                rng=rng,
            )
            for _ in range(20)
        ]
        self.assertGreaterEqual(picks.count("local/qwen3.6-35b"), 17)

    def test_http_route_wiring_and_auth_protection(self) -> None:
        # 1. Verify hybrid-coordinator wires contextual_bandit via llm_router_handlers
        server_src = (HYBRID_DIR / "http_server_impl.py").read_text(encoding="utf-8")
        router_handlers_src = (HYBRID_DIR / "knowledge" / "llm_router_handlers.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("llm_router_handlers.register_routes(http_app)", server_src)
        self.assertIn("contextual_bandit.register_routes(http_app)", router_handlers_src)

        # 2. Verify loopback/API-key auth contract via middleware/auth.py
        for path in ("/api/routing/bandit", "/api/routing/bandit/outcome"):
            ctx_local, status_local = auth_mw.resolve_auth_context(
                path, "127.0.0.1", {}, "secret-test-key"
            )
            self.assertEqual(status_local, 0)
            self.assertEqual(ctx_local["mode"], "loopback-agent")

            _, status_remote_unauth = auth_mw.resolve_auth_context(
                path, "10.0.0.5", {}, "secret-test-key"
            )
            self.assertEqual(status_remote_unauth, 401)

            ctx_remote_ok, status_remote_ok = auth_mw.resolve_auth_context(
                path, "10.0.0.5", {"X-API-Key": "secret-test-key"}, "secret-test-key"
            )
            self.assertEqual(status_remote_ok, 0)
            self.assertEqual(ctx_remote_ok["mode"], "api-key")

        # 3. Exercise registered route handlers directly when aiohttp is available
        try:
            import aiohttp  # noqa: F401
        except ImportError:
            return

        app = _FakeApp()
        handle_get, handle_post = cb.register_routes(app, bandit=self.router)
        self.assertIn(("GET", "/api/routing/bandit"), app.router.routes)
        self.assertIn(("POST", "/api/routing/bandit/outcome"), app.router.routes)

        async def _exercise_handlers() -> None:
            bad_resp = await handle_post(_FakeRequest(body={"task_class": "x"}))
            self.assertEqual(bad_resp.status, 400)

            ok_resp = await handle_post(
                _FakeRequest(
                    body={
                        "task_class": "code_edit",
                        "model_id": "local/qwen3.6-35b",
                        "passed": True,
                        "latency_ms": 850.0,
                        "cost_usd": 0.0,
                    }
                )
            )
            self.assertEqual(ok_resp.status, 200)
            ok_data = json.loads(ok_resp.text)
            self.assertEqual(ok_data["status"], "recorded")
            self.assertEqual(ok_data["arm"]["pulls"], 1)

            get_resp = await handle_get(_FakeRequest())
            self.assertEqual(get_resp.status, 200)
            summary_data = json.loads(get_resp.text)
            self.assertEqual(
                summary_data["task_classes"]["code_edit"]["recommended_model"],
                "local/qwen3.6-35b",
            )

        asyncio.run(_exercise_handlers())


if __name__ == "__main__":
    unittest.main()
