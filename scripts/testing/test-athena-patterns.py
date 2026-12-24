#!/usr/bin/env python3
"""Unified verification suite for Athena patterns (A1 source trust, A2 topic drift, A3 dual budget)."""
from __future__ import annotations

import subprocess
import sys
import unittest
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


if __name__ == "__main__":
    unittest.main()
