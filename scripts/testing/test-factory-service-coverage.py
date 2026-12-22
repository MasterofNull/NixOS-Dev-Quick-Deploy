#!/usr/bin/env python3
"""Test Factory service coverage against synthetic integration commands."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / "ai/aq-factory-qa"
ARTIFACTS = (
    "factory/factory.yaml",
    "config/.ratchet-baseline.json",
    "config/semgrep/aq-os-taint.yaml",
    "config/promptfoo/aq-eval.yaml",
    ".github/renovate.json",
    "specs/tla/AQHaltAndLease.tla",
    "config/artex-defensive-intake.yaml",
    "nix/iso/aqos-cosmic-iso.nix",
    "scripts/deploy/aq-deploy",
)


class TestFactoryServiceCoverage(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.write("scripts/ai/aq-arena-eval", 'print(\'{"recall": 1.0, "precision": 1.0}\')')
        self.write("scripts/ai/aq-proof-check", """
import sys
assert sys.argv[1:] == ["--inventory"]
print('{"z3": true, "tlc": false}')
""")
        self.write("scripts/governance/check-ratchet-baseline.py", """
from pathlib import Path
import sys
assert sys.argv[1:] == ["--calibrate", "tests/calibration/poisoned-prs.json"]
assert Path(sys.argv[2]).read_text() == "[]"
""")
        self.write("tests/calibration/poisoned-prs.json", "[]")

    def write(self, relative, content):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def check_report(self, missing=None):
        for path in ARTIFACTS:
            if path != missing:
                self.write(path, "")
        process = subprocess.run(
            [sys.executable, str(CLI), "--repo-root", str(self.root), "--json"],
            capture_output=True, text=True, check=False,
        )
        failed = int(missing is not None)
        self.assertEqual(process.returncode, failed, process.stderr)
        result = json.loads(process.stdout)
        self.assertEqual(set(result), {"verdict", "checks", "passed_count", "failed_count"})
        self.assertEqual(result["verdict"], "FAIL" if failed else "PASS")
        self.assertEqual(result["passed_count"], 12 - failed)
        self.assertEqual(result["failed_count"], failed)
        checks = result["checks"]
        self.assertEqual(len(checks), 12)
        self.assertTrue(all(type(check["passed"]) is bool for check in checks))
        self.assertEqual([check["name"] for check in checks if not check["passed"]],
                         [missing] if missing else [])
        self.assertEqual(checks[10]["detail"], {"z3": True, "tlc": False})

    def test_pass(self):
        self.check_report()

    def test_missing_artifact(self):
        self.check_report(missing="factory/factory.yaml")


if __name__ == "__main__":
    unittest.main()
