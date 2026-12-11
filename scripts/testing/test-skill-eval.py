#!/usr/bin/env python3
"""Regression test for aq-skill-eval (W4-S3)."""
import json
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


class TestSkillEval(unittest.TestCase):
    def test_cli_runs(self):
        cmd = [str(REPO_ROOT / "scripts/ai/aq-skill-eval"), "--json"]
        res = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"Script failed: {res.stderr}")
        data = json.loads(res.stdout)
        self.assertIsInstance(data, list)
        self.assertGreater(len(data), 50)
        self.assertNotIn("auto-generated", {entry["skill"] for entry in data})
        self.assertFalse(any(entry["status"] == "invalid_missing_skill_md" for entry in data))

    def test_prune_candidates_flag(self):
        inventory = subprocess.run(
            [str(REPO_ROOT / "scripts/ai/aq-skill-eval"), "--json"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(inventory.returncode, 0, inventory.stderr)
        candidates = [entry for entry in json.loads(inventory.stdout) if entry["zero_delta"]]
        cmd = [str(REPO_ROOT / "scripts/ai/aq-skill-eval"), "--prune-candidates"]
        res = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            res.stdout.splitlines(),
            [
                f"{entry['skill']}: {entry['status']} "
                f"({entry['line_count']} lines, {entry['byte_size']} bytes) -> {entry['recommendation']}"
                for entry in candidates
            ],
        )

    def test_weekly_report_calls_skill_eval(self):
        nix = (REPO_ROOT / "nix/modules/roles/ai-stack.nix").read_text()
        self.assertIn("scripts/ai/aq-skill-eval", nix)


if __name__ == "__main__":
    unittest.main()
