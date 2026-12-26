#!/usr/bin/env python3
"""Tests for scripts/ai/aq-race and scripts/ai/lib/speculative_race.py.

Covers:
  1. Deterministic scoring & fail-closed disqualification on test failure,
     zero tests verified, or `semgrep_high > 0`.
  2. End-to-end `--dry-run --json` 3-candidate race with real temporary git
     worktrees & real verification commands where candidate #2 (clean surgical
     fix) beats failing candidate #1 and bloated candidate #3, without
     mutating the base repository checkout.
  3. `aq-race list --json` receipt listing.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
AQ_RACE = ROOT / "scripts" / "ai" / "aq-race"
LIB_DIR = ROOT / "scripts" / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import speculative_race


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )


def _init_sample_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@ouros.local")
    _git(repo, "config", "user.name", "Ouros Test")
    (repo / "calc.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a - b  # bug\n",
        encoding="utf-8",
    )
    (repo / "test_calc.py").write_text(
        "import unittest\n"
        "from calc import add\n\n"
        "class TestCalc(unittest.TestCase):\n"
        "    def test_add_positive(self) -> None:\n"
        "        self.assertEqual(add(2, 3), 5)\n\n"
        "    def test_add_zero(self) -> None:\n"
        "        self.assertEqual(add(7, 0), 7)\n\n"
        "if __name__ == '__main__':\n"
        "    unittest.main()\n",
        encoding="utf-8",
    )
    _git(repo, "add", "calc.py", "test_calc.py")
    _git(repo, "commit", "-m", "initial buggy calc")


def _run_cli(args: list[str], env_extra: dict[str, str] | None = None) -> tuple[int, dict[str, Any]]:
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    proc = subprocess.run(
        [sys.executable, str(AQ_RACE), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    try:
        payload = json.loads(proc.stdout)
    except ValueError as exc:
        raise AssertionError(
            f"aq-race did not emit valid JSON (rc={proc.returncode}): "
            f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
        ) from exc
    return proc.returncode, payload


class SpeculativeRaceScoringTests(unittest.TestCase):
    def test_deterministic_scoring_prefers_smaller_diff_and_faster_time(self) -> None:
        clean = speculative_race.score_candidate(
            tests_passed=5,
            tests_total=5,
            semgrep_high=0,
            diff_lines=4,
            duration_s=1.2,
        )
        clean_repeat = speculative_race.score_candidate(
            tests_passed=5,
            tests_total=5,
            semgrep_high=0,
            diff_lines=4,
            duration_s=1.2,
        )
        bloated = speculative_race.score_candidate(
            tests_passed=5,
            tests_total=5,
            semgrep_high=0,
            diff_lines=120,
            duration_s=1.2,
        )
        self.assertEqual(clean, clean_repeat)
        self.assertTrue(clean.eligible)
        self.assertTrue(bloated.eligible)
        self.assertGreater(clean.score, bloated.score)

    def test_fail_closed_disqualification_on_test_failure(self) -> None:
        failed = speculative_race.score_candidate(
            tests_passed=4,
            tests_total=5,
            semgrep_high=0,
            diff_lines=2,
            duration_s=0.5,
        )
        self.assertFalse(failed.eligible)
        self.assertEqual(failed.score, 0.0)
        self.assertIn("tests_failed", failed.disqualification_reasons)

        zero_tests = speculative_race.score_candidate(
            tests_passed=0,
            tests_total=0,
            semgrep_high=0,
            diff_lines=2,
            duration_s=0.5,
        )
        self.assertFalse(zero_tests.eligible)
        self.assertEqual(zero_tests.score, 0.0)
        self.assertIn("no_tests_verified", zero_tests.disqualification_reasons)

    def test_fail_closed_disqualification_on_semgrep_high(self) -> None:
        insecure = speculative_race.score_candidate(
            tests_passed=5,
            tests_total=5,
            semgrep_high=1,
            diff_lines=2,
            duration_s=0.2,
        )
        self.assertFalse(insecure.eligible)
        self.assertEqual(insecure.score, 0.0)
        self.assertIn("semgrep_high_findings", insecure.disqualification_reasons)


class SpeculativeRaceEndToEndTests(unittest.TestCase):
    def test_dry_run_three_candidate_race_with_real_worktrees(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aq-race-e2e-") as tmp:
            base = Path(tmp)
            repo = base / "repo"
            race_dir = base / "races"
            _init_sample_repo(repo)
            original_calc = (repo / "calc.py").read_text(encoding="utf-8")

            # Candidate #1 (claude): leaves bug broken -> fails tests -> disqualified
            cand1_cmd = (
                "python3 -c \"from pathlib import Path; "
                "Path('calc.py').write_text('def add(a: int, b: int) -> int:\\n    return a * b\\n')\""
            )
            # Candidate #2 (gemini): clean surgical 1-line fix -> wins!
            cand2_cmd = (
                "python3 -c \"from pathlib import Path; "
                "Path('calc.py').write_text('def add(a: int, b: int) -> int:\\n    return a + b\\n')\""
            )
            # Candidate #3 (local-qwen): passes tests but adds 80 lines of bloat -> loses to #2
            cand3_cmd = (
                "python3 -c \"from pathlib import Path; "
                "bloat = ''.join(f'# bloat line {i}\\n' for i in range(80)); "
                "Path('calc.py').write_text(bloat + 'def add(a: int, b: int) -> int:\\n    return a + b\\n')\""
            )

            candidates_file = base / "candidates.json"
            candidates_file.write_text(
                json.dumps(
                    [
                        {"lane": "claude", "model": "sonnet", "command_or_patch": cand1_cmd},
                        {"lane": "gemini", "model": "pro", "command_or_patch": cand2_cmd},
                        {"lane": "local-qwen", "model": "qwen3.6", "command_or_patch": cand3_cmd},
                    ]
                ),
                encoding="utf-8",
            )

            rc, report = _run_cli(
                [
                    "--race-dir",
                    str(race_dir),
                    "run",
                    "--task",
                    "Fix add() in calc.py",
                    "--lanes",
                    "claude,gemini,local-qwen",
                    "--verify-cmd",
                    f"{sys.executable} -m unittest test_calc.py",
                    "--repo-root",
                    str(repo),
                    "--candidates-file",
                    str(candidates_file),
                    "--dry-run",
                    "--json",
                ]
            )
            self.assertEqual(rc, 0, msg=json.dumps(report, indent=2))
            self.assertEqual(report["mode"], "dry-run")

            # Candidate #2 (gemini) beats failing #1 (claude) and bloated #3 (local-qwen)
            winner = report["winner"]
            self.assertIsNotNone(winner)
            self.assertEqual(winner["lane"], "gemini")
            self.assertEqual(winner["rank"], 1)
            self.assertTrue(winner["score"]["eligible"])

            by_lane = {c["lane"]: c for c in report["candidates"]}
            self.assertFalse(by_lane["claude"]["score"]["eligible"])
            self.assertEqual(by_lane["claude"]["score"]["score"], 0.0)
            self.assertEqual(by_lane["claude"]["rank"], 3)

            self.assertTrue(by_lane["local-qwen"]["score"]["eligible"])
            self.assertEqual(by_lane["local-qwen"]["rank"], 2)
            self.assertGreater(
                by_lane["gemini"]["score"]["score"],
                by_lane["local-qwen"]["score"]["score"],
            )
            self.assertLess(
                by_lane["gemini"]["diff_stats"]["total_lines"],
                by_lane["local-qwen"]["diff_stats"]["total_lines"],
            )

            # Main repo was NEVER mutated
            self.assertEqual((repo / "calc.py").read_text(encoding="utf-8"), original_calc)
            status = _git(repo, "status", "--porcelain").stdout.strip()
            self.assertEqual(status, "")

            # Receipt file written & visible via `aq-race list --json`
            receipt_path = Path(report["receipt_path"])
            self.assertTrue(receipt_path.is_file())

            list_rc, list_out = _run_cli(["--race-dir", str(race_dir), "list", "--json"])
            self.assertEqual(list_rc, 0)
            self.assertEqual(list_out["count"], 1)
            self.assertEqual(list_out["races"][0]["race_id"], report["race_id"])
            self.assertEqual(list_out["races"][0]["winner_lane"], "gemini")

    def test_semgrep_nonzero_exit_with_empty_results_fails_closed(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory(prefix="aq-race-semgrep-") as tmp:
            repo = Path(tmp) / "repo"
            _init_sample_repo(repo)
            (repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            fake_proc = subprocess.CompletedProcess(
                args=["semgrep"],
                returncode=7,
                stdout='{"results": [], "errors": [{"message": "config missing"}]}',
                stderr="invalid config",
            )
            real_run = subprocess.run

            def _side_effect(cmd, *args, **kwargs):
                if cmd and cmd[0] == "/usr/bin/semgrep":
                    return fake_proc
                return real_run(cmd, *args, **kwargs)

            with (
                mock.patch("speculative_race.shutil.which", return_value="/usr/bin/semgrep"),
                mock.patch("speculative_race.subprocess.run", side_effect=_side_effect),
            ):
                checked, high, err = speculative_race.run_semgrep_high_check(repo)
            self.assertTrue(checked)
            self.assertEqual(high, 1)
            self.assertIn("invalid config", err)


if __name__ == "__main__":
    unittest.main()
