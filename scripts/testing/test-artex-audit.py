#!/usr/bin/env python3
"""Exercise the defensive intake CLI through its public arguments."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts/ai/aq-artex-audit"
POLICY = ROOT / "config/artex-defensive-intake.yaml"


class ArtexAuditTests(unittest.TestCase):
    def audit(self, target=ROOT, scope="internal-repo", policy=POLICY):
        return subprocess.run(
            [sys.executable, str(CLI), "--policy", str(policy), "--target",
             str(target), "--scope", scope, "--dry-run", "--json"],
            capture_output=True, text=True, check=False,
            env={**os.environ, "PATH": ""},
        )

    def test_internal_plan_without_artex(self):
        result = self.audit()
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertEqual(plan["target"], str(ROOT))
        self.assertEqual(plan["scope"], "internal-repo")
        self.assertEqual(plan["mode"], "defensive_only")
        self.assertTrue(plan["dry_run"])
        self.assertFalse(plan["tool_available"])
        self.assertEqual(plan["upstream_reciprocity"]["policy"], "propose-not-push")

    def test_remote_targets(self):
        for target in ("https://example.test/repo", "git@example.test:repo", "//example.test/repo"):
            with self.subTest(target=target):
                result = self.audit(target=target)
                self.assertEqual(result.returncode, 2)
                self.assertIn("expected a local directory path", result.stderr)

    def test_disallowed_scope_and_target(self):
        self.assertEqual(self.audit(scope="live-host").returncode, 2)
        self.assertIn("outside the explicit directory allowlist",
                      self.audit(scope="upstream-sandbox-clone").stderr)
        self.assertIn("outside the explicit directory allowlist",
                      self.audit(target=ROOT / "config").stderr)
        with tempfile.TemporaryDirectory() as directory:
            policy = Path(directory) / "policy.yaml"
            config = yaml.safe_load(POLICY.read_text())
            config["allowed_scopes"] = []
            policy.write_text(yaml.safe_dump(config))
            self.assertIn("scope is disallowed by policy", self.audit(policy=policy).stderr)

    def test_invalid_policy_schema(self):
        invalid_fields = {
            "allow_live_network_targets": 0,
            "require_explicit_target_allowlist": False,
            "min_version": "0.7.0",
            "allowed_scopes": "internal-repo",
            "blocked_actions": [],
            "target_allowlist": {"internal-repo": ["https://example.test/repo"]},
        }
        with tempfile.TemporaryDirectory() as directory:
            policy = Path(directory) / "policy.yaml"
            config = yaml.safe_load(POLICY.read_text())
            for field, value in invalid_fields.items():
                with self.subTest(field=field):
                    policy.write_text(yaml.safe_dump({**config, field: value}))
                    result = self.audit(policy=policy)
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
