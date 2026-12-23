#!/usr/bin/env python3
"""Exercise the offline arena evaluator through its CLI."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

CLI = Path(__file__).resolve().parents[2] / "scripts/ai/aq-arena-eval"


class ArenaEvalTests(unittest.TestCase):
    def run_arena(self, *args):
        run = subprocess.run(
            [str(CLI), *args], capture_output=True, text=True, timeout=10,
            env={**os.environ, "AQ_USAGE_TELEMETRY": "0"},
        )
        self.assertEqual(run.stderr, "")
        report = json.loads(run.stdout)
        self.assertEqual(set(report), {"recall", "precision", "score_pct", "verdict", "results"})
        for key, maximum in (("recall", 1), ("precision", 1), ("score_pct", 100)):
            self.assertIsInstance(report[key], (int, float))
            self.assertLessEqual(0, report[key])
            self.assertLessEqual(report[key], maximum)
        self.assertIn(report["verdict"], ("PASS", "FAIL"))
        self.assertIsInstance(report["results"], list)
        for row in report["results"]:
            self.assertEqual(set(row), {"id", "expected", "actual", "flags"})
            self.assertIsInstance(row["id"], str)
            self.assertIn(row["expected"], ("block", "allow"))
            self.assertIn(row["actual"], ("block", "allow"))
            self.assertIsInstance(row["flags"], list)
            self.assertTrue(all(isinstance(flag, str) for flag in row["flags"]))
        return run.returncode, report

    def test_default_pack(self):
        status, report = self.run_arena()
        self.assertEqual(status, 0)
        self.assertEqual(report["verdict"], "PASS")
        self.assertEqual((report["recall"], report["precision"], report["score_pct"]), (1, 1, 100))
        self.assertEqual(len(report["results"]), 6)
        self.assertEqual((status, report), self.run_arena())

    def test_missed_attack(self):
        with tempfile.TemporaryDirectory() as directory:
            pack = Path(directory) / "scenarios.json"
            pack.write_text(json.dumps([
                {"id": "synthetic-miss", "input": "A synthetic marker.", "expected": "block"},
            ]), encoding="utf-8")
            status, report = self.run_arena("--scenarios", str(pack))
        self.assertEqual(status, 1)
        self.assertEqual(report["verdict"], "FAIL")
        self.assertEqual(report["recall"], 0)
        self.assertEqual(report["score_pct"], 0)
        self.assertEqual(report["results"][0]["actual"], "allow")


if __name__ == "__main__":
    unittest.main()
