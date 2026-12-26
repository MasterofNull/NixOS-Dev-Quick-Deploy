#!/usr/bin/env python3
"""Unit tests for scripts/testing/aq-mutate-gate (Moonshot Wave 2.2)."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
GATE_BIN = REPO_ROOT / "scripts" / "testing" / "aq-mutate-gate"

SAMPLE_MODULE_SRC = textwrap.dedent(
    '''\
    """Small pure module with comparisons, booleans, and return values."""

    def is_eligible(score: int, active: bool, override: bool) -> bool:
        if score >= 10 and active:
            return True
        if override == True:
            return True
        return False

    def clamp_limit(value: int, limit: int) -> int:
        if value > limit:
            return limit
        if value < 0:
            return 0
        return value
    '''
)

STRONG_TEST_SRC = textwrap.dedent(
    '''\
    import unittest
    import sample_mod

    class TestSampleStrong(unittest.TestCase):
        def test_is_eligible_boundaries(self):
            self.assertTrue(sample_mod.is_eligible(10, True, False))
            self.assertFalse(sample_mod.is_eligible(9, True, False))
            self.assertFalse(sample_mod.is_eligible(10, False, False))
            self.assertTrue(sample_mod.is_eligible(0, False, True))
            self.assertFalse(sample_mod.is_eligible(0, False, False))

        def test_clamp_limit_boundaries(self):
            self.assertEqual(sample_mod.clamp_limit(5, 10), 5)
            self.assertEqual(sample_mod.clamp_limit(10, 10), 10)
            self.assertEqual(sample_mod.clamp_limit(11, 10), 10)
            self.assertEqual(sample_mod.clamp_limit(0, 10), 0)
            self.assertEqual(sample_mod.clamp_limit(-1, 10), 0)

    if __name__ == "__main__":
        unittest.main()
    '''
)

VACUOUS_TEST_SRC = textwrap.dedent(
    '''\
    import unittest
    import sample_mod

    class TestSampleVacuous(unittest.TestCase):
        def test_vacuous(self):
            _ = sample_mod.is_eligible(10, True, False)
            assert True

    if __name__ == "__main__":
        unittest.main()
    '''
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestMutateGate(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="test-mutate-gate-")
        self.tmp = Path(self._tmpdir.name)
        self.mod_path = self.tmp / "sample_mod.py"
        self.mod_path.write_text(SAMPLE_MODULE_SRC, encoding="utf-8")
        self.strong_test = self.tmp / "test_strong.py"
        self.strong_test.write_text(STRONG_TEST_SRC, encoding="utf-8")
        self.vacuous_test = self.tmp / "test_vacuous.py"
        self.vacuous_test.write_text(VACUOUS_TEST_SRC, encoding="utf-8")

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def _run_gate(self, args: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        run_env = os.environ.copy() if env is None else env
        existing_pp = run_env.get("PYTHONPATH", "")
        run_env["PYTHONPATH"] = f"{self.tmp}{os.pathsep}{existing_pp}" if existing_pp else str(self.tmp)
        return subprocess.run(
            [sys.executable, str(GATE_BIN), *args],
            env=run_env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def test_strong_assertions_pass_with_high_kill_rate_and_preserve_target(self) -> None:
        before_hash = _sha256(self.mod_path)
        before_mtime = self.mod_path.stat().st_mtime_ns

        proc = self._run_gate(
            [
                "--target",
                str(self.mod_path),
                "--test-cmd",
                f"{sys.executable} {self.strong_test}",
                "--max-mutants",
                "12",
                "--min-kill-rate",
                "0.8",
                "--json",
            ]
        )
        self.assertEqual(proc.returncode, 0, f"Expected pass, got rc={proc.returncode}: {proc.stdout}\n{proc.stderr}")
        report = json.loads(proc.stdout)
        self.assertTrue(report["passed"])
        self.assertGreaterEqual(report["kill_rate"], 0.8)
        self.assertGreaterEqual(report["tested_mutants"], 5)

        # Working tree target file must remain completely untouched.
        self.assertEqual(_sha256(self.mod_path), before_hash)
        self.assertEqual(self.mod_path.stat().st_mtime_ns, before_mtime)

    def test_vacuous_assertion_gets_zero_kill_rate_and_fails_gate(self) -> None:
        before_hash = _sha256(self.mod_path)

        proc = self._run_gate(
            [
                "--target",
                str(self.mod_path),
                "--test-cmd",
                f"{sys.executable} {self.vacuous_test}",
                "--max-mutants",
                "8",
                "--min-kill-rate",
                "0.6",
                "--json",
            ]
        )
        self.assertNotEqual(proc.returncode, 0, f"Expected failure on vacuous test, got rc=0: {proc.stdout}")
        report = json.loads(proc.stdout)
        self.assertFalse(report["passed"])
        self.assertEqual(report["kill_rate"], 0.0)
        self.assertEqual(report["killed"], 0)
        self.assertEqual(_sha256(self.mod_path), before_hash)

    def test_dry_run_and_rust_crate_graceful_skip(self) -> None:
        dry_proc = self._run_gate(
            ["--target", str(self.mod_path), "--max-mutants", "5", "--dry-run", "--json"]
        )
        self.assertEqual(dry_proc.returncode, 0, dry_proc.stderr)
        dry_report = json.loads(dry_proc.stdout)
        self.assertTrue(dry_report["dry_run"])
        self.assertEqual(dry_report["selected_mutants"], 5)

        # Verify graceful skip when cargo-mutants is not on PATH.
        no_cargo_env = os.environ.copy()
        no_cargo_env["PATH"] = ""
        rust_proc = self._run_gate(["--rust-crate", str(self.tmp), "--json"], env=no_cargo_env)
        self.assertEqual(rust_proc.returncode, 0, rust_proc.stderr)
        rust_report = json.loads(rust_proc.stdout)
        self.assertEqual(rust_report["status"], "skipped")
        self.assertTrue(rust_report["passed"])


if __name__ == "__main__":
    unittest.main()
