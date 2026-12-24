#!/usr/bin/env python3
"""Unit tests for greenlight-gating-20261119 (g0 freshness, g3 land modes, g4 CI parity)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "ai" / "lib"))

import greenlight  # noqa: E402


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
        env=greenlight.clean_git_env(),
    ).stdout.strip()


class TestGreenlightGating(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "repo"
        self.state_dir = Path(self._tmp.name) / "state"
        self.root.mkdir()
        _git(self.root, "init", "-b", "main")
        _git(self.root, "config", "user.name", "tester")
        _git(self.root, "config", "user.email", "tester@localhost")
        (self.root / "README.md").write_text("hello\n", encoding="utf-8")
        _git(self.root, "add", "README.md")
        _git(self.root, "commit", "-m", "init")
        _git(self.root, "branch", "feat/demo")
        _git(self.root, "checkout", "feat/demo")
        (self.root / "README.md").write_text("hello world\n", encoding="utf-8")
        _git(self.root, "add", "README.md")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_ci_parity_env_and_timeout_resolution(self) -> None:
        env = greenlight.ci_parity_env()
        self.assertEqual(env.get("CI"), "true")
        self.assertEqual(env.get("AQ_CI_PARITY"), "1")
        self.assertEqual(greenlight.resolve_gate_timeout(45), 45)
        self.assertGreaterEqual(greenlight.resolve_gate_timeout(None), 1)

    def test_greenlight_ci_parity_runs_nix_flake_check_gate_and_enforces_timeout(self) -> None:
        rec = greenlight.run(
            self.root,
            base_ref="main",
            state_dir=str(self.state_dir),
            ci_parity=True,
            gate_timeout=30,
            overrides={
                "tier0_pre_commit": "python3 -c 'import os, sys; sys.exit(0 if os.environ.get(\"CI\") == \"true\" else 2)'",
                "ci_test_coverage": "true",
                "nix_flake_check": "echo flake-ok",
            },
        )
        self.assertTrue(rec["passed"])
        self.assertIn("nix_flake_check", rec["gate_list"])
        self.assertEqual(rec["results"]["nix_flake_check"]["status"], "PASS")
        self.assertIn("flake-ok", rec["results"]["nix_flake_check"]["detail"])

        # Verify timeout handling produces exit_code 124 (load-tolerant gate timeout).
        timed = greenlight.run(
            self.root,
            base_ref="main",
            state_dir=str(self.state_dir),
            ci_parity=True,
            gate_timeout=1,
            overrides={
                "tier0_pre_commit": "true",
                "ci_test_coverage": "true",
                "nix_flake_check": "sleep 3",
            },
        )
        self.assertFalse(timed["passed"])
        self.assertEqual(timed["results"]["nix_flake_check"]["exit_code"], 124)

    def test_aq_land_flood_mode_requires_reason_and_exposes_auto_merge(self) -> None:
        aq_land = REPO / "scripts" / "ai" / "aq-land"
        # --mode flood without --flood-reason must fail closed via argparse error (exit 2).
        proc = subprocess.run(
            [sys.executable, str(aq_land), "--mode", "flood"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--flood-reason", proc.stderr)

        # --help must expose --mode, --flood-reason, --auto-merge, and --max-updates (g0).
        help_proc = subprocess.run(
            [sys.executable, str(aq_land), "--help"],
            capture_output=True,
            text=True,
            check=True,
        )
        for flag in ("--mode", "--flood-reason", "--auto-merge", "--max-updates"):
            self.assertIn(flag, help_proc.stdout)

    def test_aq_greenlight_cli_supports_ci_parity_flags(self) -> None:
        aq_gl = REPO / "scripts" / "ai" / "aq-greenlight"
        help_proc = subprocess.run(
            [sys.executable, str(aq_gl), "--help"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("--ci-parity", help_proc.stdout)
        self.assertIn("--gate-timeout", help_proc.stdout)


if __name__ == "__main__":
    unittest.main()
