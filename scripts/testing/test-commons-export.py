#!/usr/bin/env python3
"""Verify the defensive commons CLI through its public command line."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


CLI = Path(__file__).resolve().parents[1] / "ai" / "aq-commons-export"
ARTIFACT = "config/semgrep/aq-os-taint.yaml"


class CommonsExportTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "repo"
        self.output = self.root / "out"
        self.fixture = self.source / ARTIFACT
        self.fixture.parent.mkdir(parents=True)
        self.fixture.write_bytes(b"rules: []\n")

    def run_export(self, *args):
        return subprocess.run(
            [
                sys.executable, str(CLI),
                "--repo-root", str(self.source),
                "--out-dir", str(self.output), "--json", *args,
            ],
            capture_output=True,
            text=True,
        )

    def test_export_and_hash(self):
        result = self.run_export()
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        manifest = json.loads((self.output / "MANIFEST.json").read_text())
        self.assertEqual(json.loads(result.stdout), manifest)
        self.assertEqual(manifest["license"], "MIT")
        self.assertEqual(manifest["reciprocity"], "propose-not-push")
        exported = (self.output / ARTIFACT).read_bytes()
        self.assertEqual(exported, self.fixture.read_bytes())
        self.assertEqual(
            manifest["artifacts"], {ARTIFACT: hashlib.sha256(exported).hexdigest()}
        )

    def test_dry_run(self):
        result = self.run_export("--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        self.assertIn(ARTIFACT, json.loads(result.stdout)["artifacts"])
        self.assertFalse(self.output.exists())

    def test_secret_rejected_before_output(self):
        fixture = self.source / "config/artex-defensive-intake.yaml"
        token = "ghp_" + "x" * 36
        fixture.write_text(f"token: {token}\n")
        for args in ((), ("--dry-run",)):
            with self.subTest(args=args):
                result = self.run_export(*args)
                self.assertEqual(result.returncode, 2)
                self.assertIn("sensitive content", json.loads(result.stdout)["error"])
                self.assertNotIn(token, result.stdout + result.stderr)
                self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
