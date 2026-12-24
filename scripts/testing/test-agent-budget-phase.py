#!/usr/bin/env python3
"""Tests for Athena A3: dual-threshold loop budget phase helpers."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "ai" / "lib"))

import context_boundary as cb  # noqa: E402


class TestAgentBudgetPhase(unittest.TestCase):
    def test_limits_1_through_40_monotonic(self) -> None:
        cfg = {
            "enabled": True,
            "soft_ratio": 0.80,
            "hard_ratio": 0.95,
            "reserve_calls": 2,
            "reserve_s": 300.0,
            "context_budget": 50_000,
        }
        # L=1 disabled
        self.assertEqual(cb.compute_budget_phase(tool_calls=1, max_tool_calls=1, config=cfg)["phase"], "ok")
        # L=2 jumps directly to hard at call 1
        self.assertEqual(cb.compute_budget_phase(tool_calls=0, max_tool_calls=2, config=cfg)["phase"], "ok")
        self.assertEqual(cb.compute_budget_phase(tool_calls=1, max_tool_calls=2, config=cfg)["phase"], "hard")

        # L=3..40 reach soft then hard before L
        order = {"ok": 0, "soft": 1, "hard": 2}
        for limit in range(3, 41):
            prev = 0
            phases = []
            for calls in range(0, limit):
                p = cb.compute_budget_phase(tool_calls=calls, max_tool_calls=limit, config=cfg)["phase"]
                self.assertGreaterEqual(order[p], prev, f"non-monotonic at L={limit}, calls={calls}")
                prev = order[p]
                phases.append(p)
            self.assertIn("hard", phases, f"hard never reached before L={limit}")

    def test_notice_does_not_mutate_persisted_history(self) -> None:
        orig = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "do task"},
        ]
        snapshot = [dict(m) for m in orig]
        soft_copy = cb.apply_budget_notice(orig, "soft", ["calls"])
        hard_copy = cb.apply_budget_notice(orig, "hard", ["wall", "calls"])

        self.assertEqual(orig, snapshot)
        self.assertIn("[BUDGET WRAP-UP (calls)]", soft_copy[-1]["content"])
        self.assertIn("[BUDGET FINALIZE (calls,wall)]", hard_copy[-1]["content"])
        self.assertIsNot(orig[-1], soft_copy[-1])

    def test_cassette_mode_disables_signal(self) -> None:
        old_c = os.environ.get("AQ_LLM_CASSETTE_MODE")
        old_s = os.environ.get("AQ_AGENT_BUDGET_SIGNAL")
        try:
            os.environ["AQ_LLM_CASSETTE_MODE"] = "replay"
            os.environ["AQ_AGENT_BUDGET_SIGNAL"] = "1"
            cfg = cb.load_budget_config()
            self.assertFalse(cfg["enabled"])
            res = cb.compute_budget_phase(tool_calls=39, max_tool_calls=40, config=cfg)
            self.assertEqual(res["phase"], "ok")
        finally:
            if old_c is None:
                os.environ.pop("AQ_LLM_CASSETTE_MODE", None)
            else:
                os.environ["AQ_LLM_CASSETTE_MODE"] = old_c
            if old_s is None:
                os.environ.pop("AQ_AGENT_BUDGET_SIGNAL", None)
            else:
                os.environ["AQ_AGENT_BUDGET_SIGNAL"] = old_s


if __name__ == "__main__":
    unittest.main()
