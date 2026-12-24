#!/usr/bin/env python3
"""Regression: aq-qa 0.10.44 must name the failed assertions, not the receipt log tail,
and its remediation-timer caller must have the CLI python packages."""

import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "testing"))

from harness_qa.phases import phase0

RECEIPTS = 'execution-cell-adapter-receipt {"decision": "denied", "reason": "bad-signature"}\n' * 20


class AdapterFailureDetailTest(unittest.TestCase):
    def _description(self, stdout: str, stderr: str) -> str:
        run = subprocess.CompletedProcess([], 1, stdout=stdout, stderr=stderr)
        with mock.patch.object(phase0.subprocess, "run", return_value=run):
            result = phase0._check_execution_cell_adapter_service_coverage(cast(Any, SimpleNamespace(repo_root=ROOT)))
        return result[0].reason

    def test_failed_assertions_win_over_receipt_logs(self) -> None:
        out = self._description("[PASS] a\n[FAIL] full_green_decision — runner-unreachable\n", RECEIPTS)
        self.assertIn("[FAIL] full_green_decision", out)
        self.assertNotIn("execution-cell-adapter-receipt", out)

    def test_crash_without_fail_lines_keeps_stderr(self) -> None:
        out = self._description("", "ModuleNotFoundError: No module named 'cryptography'")
        self.assertIn("cryptography", out)

    def test_remediation_unit_runs_qa_with_cli_python(self) -> None:
        nix = (ROOT / "nix/modules/services/mcp-servers.nix").read_text()
        unit = nix.split("systemd.services.ai-auto-remediate = {", 1)[1].split("serviceConfig", 1)[0]
        self.assertIn("convergePython];", unit)
        self.assertIn("bubblewrap", unit)
        self.assertIn(" git ", unit)


if __name__ == "__main__":
    unittest.main()
