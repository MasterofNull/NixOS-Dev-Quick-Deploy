#!/usr/bin/env python3
"""Unit test suite for Moonshot Wave 2.1: Golden Pattern Engine & Positive-Trajectory Flywheel.

Runnable offline with zero external dependencies:
  python3 -m unittest scripts/testing/test-golden-patterns.py -v
"""

from __future__ import annotations

import json
import py_compile
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_DOC = REPO_ROOT / ".agent" / "GOLDEN-PATTERNS.md"
WIN_HARVEST = REPO_ROOT / "scripts" / "ai" / "aq-win-harvest"
SCAFFOLD = REPO_ROOT / "scripts" / "ai" / "aq-scaffold"


def _run_py(script: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=str(cwd or REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )


class TestGoldenPatternsCatalog(unittest.TestCase):
    def test_catalog_contains_all_six_golden_patterns(self) -> None:
        self.assertTrue(GOLDEN_DOC.is_file(), f"Missing {GOLDEN_DOC}")
        text = GOLDEN_DOC.read_text(encoding="utf-8")
        for gp_id in ("GP-01", "GP-02", "GP-03", "GP-04", "GP-05", "GP-06"):
            self.assertIn(gp_id, text, f"{gp_id} missing from GOLDEN-PATTERNS.md")

        # Verify key verified metrics & anchors are documented
        self.assertIn("2.22x", text)
        self.assertIn("4.10x", text)
        self.assertIn("MemorySwapMax=0", text)
        self.assertIn("147x", text)
        self.assertIn("22/22", text)
        self.assertIn("config/opa/autonomy-tiers.rego", text)
        self.assertIn("aq-win-harvest", text)
        self.assertIn("aq-scaffold", text)


class TestAqWinHarvest(unittest.TestCase):
    def test_dry_run_json_against_repo(self) -> None:
        proc = _run_py(WIN_HARVEST, "--repo", str(REPO_ROOT), "--limit", "10", "--dry-run", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)

        self.assertTrue(data["dry_run"])
        self.assertGreater(data["harvested_count"], 0)
        self.assertIsInstance(data["exemplars"], list)
        self.assertGreater(len(data["exemplars"]), 0)

        # Verify AWM/GEPA exemplar schema
        required_keys = {
            "win_id",
            "timestamp",
            "pattern_id",
            "scope",
            "summary",
            "measured_delta",
            "reusable_rule",
            "source_ref",
        }
        first = data["exemplars"][0]
        self.assertTrue(required_keys.issubset(first.keys()), f"Missing keys in {first}")

        # Verify Positive Momentum Metrics schema
        metrics = data["metrics"]
        for key in (
            "total_exemplars",
            "recent_7d_wins",
            "golden_pattern_coverage",
            "top_scopes",
            "momentum_score",
        ):
            self.assertIn(key, metrics)
        self.assertGreaterEqual(metrics["momentum_score"], 0.0)
        self.assertLessEqual(metrics["momentum_score"], 100.0)

    def test_deduplication_and_benchmark_harvest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_repo = Path(tmp)
            # Initialize a tiny isolated git repo with 2 commits
            subprocess.run(["git", "init"], cwd=tmp_repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_repo, check=True)
            subprocess.run(["git", "config", "user.name", "Test Agent"], cwd=tmp_repo, check=True)

            (tmp_repo / "cache.py").write_text("# cache\n", encoding="utf-8")
            subprocess.run(["git", "add", "cache.py"], cwd=tmp_repo, check=True)
            subprocess.run(
                ["git", "commit", "-m", "perf(dashboard): mtime cache gives 147x speedup (11.2s -> 76ms)"],
                cwd=tmp_repo,
                check=True,
                capture_output=True,
            )

            # Add a synthetic .reports/*.json benchmark
            reports_dir = tmp_repo / ".reports"
            reports_dir.mkdir()
            (reports_dir / "moe-bench.json").write_text(
                json.dumps(
                    {
                        "benchmark": "local-inference",
                        "status": "pass",
                        "summary": "MoE+MTP offload achieved 2.22x decode speedup",
                        "speedup": "2.22x",
                    }
                ),
                encoding="utf-8",
            )

            out_jsonl = tmp_repo / ".agent" / "memory" / "golden-exemplars.jsonl"

            # First run writes both git win and benchmark win
            first_run = _run_py(
                WIN_HARVEST,
                "--repo",
                str(tmp_repo),
                "--output",
                str(out_jsonl),
                "--json",
            )
            self.assertEqual(first_run.returncode, 0, first_run.stderr)
            d1 = json.loads(first_run.stdout)
            self.assertEqual(d1["metrics"]["total_exemplars"], 2)
            self.assertEqual(d1["new_count"], 2)
            self.assertTrue(out_jsonl.is_file())

            # Second run must deduplicate cleanly by win_id (0 new)
            second_run = _run_py(
                WIN_HARVEST,
                "--repo",
                str(tmp_repo),
                "--output",
                str(out_jsonl),
                "--json",
            )
            self.assertEqual(second_run.returncode, 0, second_run.stderr)
            d2 = json.loads(second_run.stdout)
            self.assertEqual(d2["metrics"]["total_exemplars"], 2)
            self.assertEqual(d2["new_count"], 0)

            # Verify GP-01 and GP-02 were both classified
            covered = set(d2["metrics"]["golden_pattern_coverage"]["covered"])
            self.assertIn("GP-01", covered)
            self.assertIn("GP-02", covered)


class TestAqScaffold(unittest.TestCase):
    def test_scaffold_nix_service(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_py(SCAFFOLD, "--kind", "nix-service", "--name", "golden-worker", "--out", tmp, "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertEqual(len(report["files"]), 1)

            nix_file = Path(report["files"][0])
            self.assertTrue(nix_file.is_file())
            content = nix_file.read_text(encoding="utf-8")
            self.assertIn("mkEnableOption", content)
            self.assertIn("commonServiceConfig", content)
            self.assertIn("MemorySwapMax = 0;", content)
            self.assertIn("ManagedOOMPreference", content)
            self.assertIn("options.nix", content)

    def test_scaffold_api_route_compiles_and_has_invariants(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_py(SCAFFOLD, "--kind", "api-route", "--name", "momentum-stats", "--out", tmp, "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertEqual(len(report["files"]), 1)

            py_file = Path(report["files"][0])
            self.assertTrue(py_file.is_file())
            py_compile.compile(str(py_file), doraise=True)

            content = py_file.read_text(encoding="utf-8")
            self.assertIn("BaseModel", content)
            self.assertIn("asyncio.to_thread", content)
            self.assertIn("_compute_fingerprint", content)
            self.assertIn("wiring_contract", content)

    def test_scaffold_qa_check_compiles_and_passes_generated_unit_test(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_py(SCAFFOLD, "--kind", "qa-check", "--name", "golden-health", "--out", tmp, "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertEqual(len(report["files"]), 2)

            for fpath in report["files"]:
                self.assertTrue(Path(fpath).is_file())
                py_compile.compile(fpath, doraise=True)

            check_file = Path(tmp) / "check_golden_health.py"
            check_text = check_file.read_text(encoding="utf-8")
            self.assertIn("/api/golden-health/status", check_text)
            self.assertNotIn('"/health"', check_text)

            # Also run the generated unit test stub itself!
            test_proc = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", tmp, "-p", "test_*.py"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(test_proc.returncode, 0, test_proc.stdout + test_proc.stderr)

    def test_scaffold_dry_run_and_path_traversal_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dry = _run_py(
                SCAFFOLD, "--kind", "api-route", "--name", "dry-check", "--out", tmp, "--dry-run", "--json"
            )
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertEqual(list(Path(tmp).iterdir()), [])

            # GP-04 fail-closed: path traversal name must be rejected
            bad = _run_py(SCAFFOLD, "--kind", "nix-service", "--name", "../escape", "--out", tmp)
            self.assertNotEqual(bad.returncode, 0)


if __name__ == "__main__":
    unittest.main()
