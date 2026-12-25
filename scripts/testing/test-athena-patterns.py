#!/usr/bin/env python3
"""Unified verification suite for Athena patterns (A1 source trust, A2 topic drift, A3 dual budget)."""
from __future__ import annotations

import subprocess
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


class TestAthenaPatterns(unittest.TestCase):
    def _run_suite(self, rel_path: str) -> None:
        res = subprocess.run(
            [sys.executable, str(REPO_ROOT / rel_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, f"{rel_path} failed:\n{res.stdout}\n{res.stderr}")

    def test_a1_source_trust(self) -> None:
        self._run_suite("scripts/testing/test-source-trust.py")

    def test_a2_topic_drift(self) -> None:
        self._run_suite("scripts/testing/test-topic-drift.py")

    def test_a3_dual_budget(self) -> None:
        self._run_suite("scripts/testing/test-agent-budget-phase.py")

    def test_wired_callers_present(self) -> None:
        route_handler = (REPO_ROOT / "ai-stack/mcp-servers/hybrid-coordinator/core/route_handler.py").read_text(encoding="utf-8")
        http_impl = (REPO_ROOT / "ai-stack/mcp-servers/hybrid-coordinator/http_server_impl.py").read_text(encoding="utf-8")
        agent_exec = (REPO_ROOT / "ai-stack/local-agents/agent_executor.py").read_text(encoding="utf-8")
        self.assertIn("source_trust", route_handler)
        self.assertIn("topic_drift", http_impl)
        self.assertIn("budget_phase", agent_exec)

    def test_a4_metrics_and_budget_phase_live_wiring(self) -> None:
        metrics_py = (REPO_ROOT / "ai-stack/mcp-servers/hybrid-coordinator/core/metrics.py").read_text(encoding="utf-8")
        http_impl = (REPO_ROOT / "ai-stack/mcp-servers/hybrid-coordinator/http_server_impl.py").read_text(encoding="utf-8")
        agent_exec = (REPO_ROOT / "ai-stack/local-agents/agent_executor.py").read_text(encoding="utf-8")

        self.assertIn("TOPIC_DRIFT_EVENTS", metrics_py)
        self.assertIn("hybrid_topic_drift_events_total", metrics_py)
        self.assertIn("hybrid_source_trust_results_total", metrics_py)
        self.assertIn("TOPIC_DRIFT_EVENTS", http_impl)
        self.assertIn("agent_budget_phase", agent_exec)
        self.assertIn("compute_budget_phase", agent_exec)

        # When hybrid-coordinator is live on loopback, assert the Prometheus metrics are exported.
        try:
            with urllib.request.urlopen("http://127.0.0.1:8003/metrics", timeout=1.5) as resp:
                if resp.status == 200:
                    body = resp.read().decode("utf-8", errors="replace")
                    self.assertIn("hybrid_topic_drift_events_total", body)
                    self.assertIn("hybrid_source_trust_results_total", body)
        except (OSError, urllib.error.URLError):
            pass


if __name__ == "__main__":
    unittest.main()
