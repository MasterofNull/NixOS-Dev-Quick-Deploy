#!/usr/bin/env python3
# Verify workflow event routing and enforcement of Grype ignore expirations.
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
GATE = "scripts/governance/tier0.d/check-grype-ignore-expiry.sh"
MAINTENANCE = "scripts/governance/run-ci-checks.sh --all --only grype-ignore-expiry"


def check_workflow(source):
    steps = yaml.safe_load(source)["jobs"]["nix-closure-vuln-scan"]["steps"]
    routes = [(step.get("if"), step["run"]) for step in steps
              if GATE in step.get("run", "") or MAINTENANCE in step.get("run", "")]
    expected = [
        ("github.event_name == 'pull_request'", f"{GATE} --pre-commit"),
        ("github.event_name != 'pull_request'", MAINTENANCE),
    ]
    if sorted(routes, key=str) != sorted(expected, key=str):
        raise AssertionError(f"Expected event-specific Grype gates, found {routes!r}")


class GrypeExpiryTest(unittest.TestCase):
    def test_workflow(self):
        check_workflow((ROOT / ".github/workflows/security.yml").read_text())

    def test_modes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".grype.yaml"
            env = {**os.environ, "GRYPE_IGNORE_FILE": str(path), "GRYPE_IGNORE_TODAY": "2026-12-15"}
            for reason in ("WR-SEC-1 expires=2026-12-14", "WR-SEC-1"):
                path.write_text(f"ignore:\n  - vulnerability: CVE-test\n    reason: {reason}\n")
                for mode in ("--pre-commit", "--maintenance"):
                    with self.subTest(reason=reason, mode=mode):
                        warns = mode == "--pre-commit" and "expires=" in reason
                        result = subprocess.run([ROOT / GATE, mode], env=env, text=True,
                                                capture_output=True, check=False)
                        self.assertEqual(result.returncode, 0 if warns else 1, result.stderr)
                        self.assertIn("WARN:" if warns else "FAIL:", result.stderr)


if __name__ == "__main__":
    unittest.main()
