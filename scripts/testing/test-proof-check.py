#!/usr/bin/env python3
"""Exercise the proof checker CLI and its unified-diff rules."""

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / "ai" / "aq-proof-check"


def run(*args, diff=None):
    result = subprocess.run(
        [str(CLI), *args], input=diff, capture_output=True, text=True, timeout=10
    )
    return result.returncode, json.loads(result.stdout)


class ProofCheckTests(unittest.TestCase):
    def test_inventory(self):
        tools = ("z3", "kani", "lean", "lake", "tlc", "cbmc", "dafny", "verus")
        self.assertEqual(
            run("--inventory"), (0, {tool: shutil.which(tool) is not None for tool in tools})
        )

    def test_clean_diff_file(self):
        with tempfile.TemporaryDirectory() as directory:
            diff = Path(directory) / "change.diff"
            diff.write_text("--- a/proof.lean\n+++ b/proof.lean\n@@ -1 +1 @@\n-old\n+by rfl\n")
            self.assertEqual(run("--check-diff", str(diff)), (0, {"verdict": "PASS", "findings": []}))

    def test_weakening_patterns(self):
        for file, snippet, rule in (
            ("proof.lean", "by sorry", "lean-sorry"),
            ("proof.v", "Admitted.", "coq-admit"),
            ("proof.v", "admit.", "coq-admit"),
            ("proof.rs", "kani::assume(x);", "kani-assume"),
            ("proof.rs", "proof { assume(x); }", "proof-assume"),
            ("proof.dfy", "assume x;", "proof-assume"),
            ("proof.lean", "axiom safe : True", "lean-axiom"),
            ("proof.rs", "#[allow(unsafe_code)]", "rust-allow-unsafe-code"),
        ):
            with self.subTest(rule=rule, snippet=snippet):
                diff = f"--- a/{file}\n+++ b/{file}\n@@ -4,0 +5,2 @@\n+\n+{snippet}\n"
                self.assertEqual(run("--check-diff", "-", diff=diff), (1, {
                    "verdict": "FAIL",
                    "findings": [{"file": file, "line": 6, "rule": rule, "snippet": snippet}],
                }))

    def test_removed_sorry(self):
        diff = "--- a/proof.lean\n+++ b/proof.lean\n@@ -1 +1 @@\n-sorry\n+rfl\n"
        self.assertEqual(run("--check-diff", "-", diff=diff), (0, {"verdict": "PASS", "findings": []}))


if __name__ == "__main__":
    unittest.main()
