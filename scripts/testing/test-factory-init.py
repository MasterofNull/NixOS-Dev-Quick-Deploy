#!/usr/bin/env python3
"""Exercise factory initialization through its command-line interface."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[1] / "ai" / "aq-factory-init"
FILES = {
    ".factory/factory.yaml",
    ".factory/ratchet-baseline.json",
    ".factory/semgrep-taint.yaml",
    ".factory/README.md",
}


class TestFactoryInit(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.target = Path(work.name)

    def run_init(self, *flags):
        result = subprocess.run(
            [sys.executable, str(CLI), "--target", str(self.target), "--json", *flags],
            check=True, capture_output=True, text=True,
        )
        return json.loads(result.stdout)

    def test_stack_detection(self):
        for marker, stack, command in (
            ("Cargo.toml", "rust", "cargo test"),
            ("pyproject.toml", "python", "python3 -m pytest"),
            ("package.json", "typescript", "npm test"),
            ("flake.nix", "nix", "nix flake check"),
        ):
            with self.subTest(stack=stack):
                (self.target / stack).mkdir()
                project = self.target / stack
                (project / marker).touch()
                result = subprocess.run(
                    [sys.executable, str(CLI), "--target", str(project), "--json"],
                    check=True, capture_output=True, text=True,
                )
                self.assertEqual(json.loads(result.stdout)["stack"], stack)
                self.assertIn(command, (project / ".factory/factory.yaml").read_text())

    def test_dry_run(self):
        result = self.run_init("--dry-run")
        self.assertEqual(result["stack"], "generic")
        self.assertTrue(result["dry_run"])
        self.assertEqual(set(result["created"]), FILES)
        self.assertEqual(result["skipped"], [])
        self.assertEqual(list(self.target.iterdir()), [])

    def test_idempotent(self):
        result = self.run_init()
        self.assertFalse(result["dry_run"])
        self.assertEqual(set(result["created"]), FILES)
        for name in FILES:
            (self.target / name).write_text("custom\n")
        result = self.run_init()
        self.assertEqual(result["created"], [])
        self.assertEqual(set(result["skipped"]), FILES)
        for name in FILES:
            self.assertEqual((self.target / name).read_text(), "custom\n")

    def test_force(self):
        self.run_init()
        for name in FILES:
            (self.target / name).write_text("old\n")
        result = self.run_init("--force")
        self.assertEqual(set(result["created"]), FILES)
        self.assertEqual(result["skipped"], [])
        for name in FILES:
            self.assertNotEqual((self.target / name).read_text(), "old\n")
        baseline = json.loads((self.target / ".factory/ratchet-baseline.json").read_text())
        self.assertEqual(baseline["schema_version"], "ratchet.baseline.v1")
        self.assertEqual(set(baseline["metrics"].values()), {0})
        self.assertEqual(len(list((self.target / ".factory").iterdir())), len(FILES))


if __name__ == "__main__":
    unittest.main()
