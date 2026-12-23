#!/usr/bin/env python3
"""Exercise the Section 7 model promotion thresholds and CLI exit codes."""
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "ai" / "aq-model-ab-bench"
evaluate = runpy.run_path(str(CLI))["evaluate"]
PASSING = {
    "free_ram_gib": 3.0,
    "swap_rate_mib_per_min": 50.0,
    "baseline_tokps": 12.0,
    "candidate_tokps": 12.0,
    "dashboard_metrics_p95_s": 2.0,
}


class ModelABBenchTests(unittest.TestCase):
    def test_thresholds_are_inclusive(self):
        self.assertEqual(evaluate(PASSING), {
            "verdict": "PASS", "failed_gates": [], "metrics": PASSING,
        })

    def test_each_gate_fails_independently(self):
        for gate, value in {
            "free_ram_gib": 2.99,
            "swap_rate_mib_per_min": 50.01,
            "candidate_tokps": 11.99,
            "dashboard_metrics_p95_s": 2.01,
        }.items():
            with self.subTest(gate=gate):
                result = evaluate({**PASSING, gate: value})
                self.assertEqual(result["verdict"], "FAIL")
                self.assertEqual(result["failed_gates"], [gate])

    def test_invalid_metrics_fail_closed(self):
        for invalid in (None, True, "3.0", float("nan"), float("inf")):
            with self.subTest(invalid=invalid):
                result = evaluate({**PASSING, "free_ram_gib": invalid})
                self.assertEqual(result["failed_gates"], ["free_ram_gib"])
                self.assertIsNone(result["metrics"]["free_ram_gib"])

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory) / "metrics.json"
            for ram, code, verdict in ((3.0, 0, "PASS"), (2.99, 1, "FAIL")):
                with self.subTest(verdict=verdict):
                    fixture.write_text(json.dumps({**PASSING, "free_ram_gib": ram}))
                    result = subprocess.run(
                        [sys.executable, str(CLI), "--evaluate-json", str(fixture)],
                        capture_output=True, text=True, check=False,
                    )
                    self.assertEqual(result.returncode, code, result.stderr)
                    self.assertEqual(json.loads(result.stdout)["verdict"], verdict)


if __name__ == "__main__":
    unittest.main()
