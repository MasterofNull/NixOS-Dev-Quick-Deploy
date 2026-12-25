#!/usr/bin/env python3
"""Tests for scripts/testing/aq-dr-drill (Wave G3 DR & Chaos Resilience Drill).

Covers:
  1. --offline --skip-nix-eval --json with a complete synthetic fixture (all non-skipped PASS, exit 0)
  2. Failure detection when critical state paths are missing (state_backup_inventory FAIL, exit 1)
  3. Live aq-dr-drill --skip-nix-eval --json on the running NixOS AI stack host (skipped on bare CI)
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DR_DRILL = ROOT / "scripts" / "testing" / "aq-dr-drill"
COORDINATOR_CFG = ROOT / "config" / "model-coordinator.json"


def _run_drill(args: list[str]) -> tuple[int, dict[str, Any]]:
    proc = subprocess.run(
        [sys.executable, str(DR_DRILL), *args],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    try:
        payload = json.loads(proc.stdout)
    except ValueError as exc:
        raise AssertionError(
            f"aq-dr-drill did not emit valid JSON (rc={proc.returncode}): stdout={proc.stdout!r} stderr={proc.stderr!r}"
        ) from exc
    return proc.returncode, payload


def _build_fixture(base: Path) -> tuple[Path, Path, Path, Path]:
    repo = base / "repo"
    (repo / ".beads").mkdir(parents=True)
    (repo / ".beads" / "issues.jsonl").write_text('{"id":"demo-1","status":"open"}\n', encoding="utf-8")
    (repo / "config").mkdir(parents=True)
    shutil.copy2(COORDINATOR_CFG, repo / "config" / "model-coordinator.json")
    (repo / "flake.nix").write_text("# stub aqos-install-vm-luks\n", encoding="utf-8")

    ai_stack = base / "ai-stack"
    ai_stack.mkdir()
    (ai_stack / "model-profile.json").write_text("{}\n", encoding="utf-8")

    profiles = base / "profiles"
    profiles.mkdir()
    (profiles / "system-101-link").mkdir()
    (profiles / "system-102-link").mkdir()

    unit_file = base / "ouros-boot-verify.service"
    unit_file.write_text("[Unit]\nDescription=stub\n", encoding="utf-8")
    return repo, ai_stack, profiles, unit_file


class DrDrillTests(unittest.TestCase):
    def test_offline_skip_nix_eval_json(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aq-dr-drill-ok-") as tmp:
            repo, ai_stack, profiles, unit_file = _build_fixture(Path(tmp))
            rc, report = _run_drill(
                [
                    "--offline",
                    "--skip-nix-eval",
                    "--json",
                    "--repo-root",
                    str(repo),
                    "--ai-stack-dir",
                    str(ai_stack),
                    "--profiles-dir",
                    str(profiles),
                    "--boot-verify-unit",
                    str(unit_file),
                ]
            )
            self.assertEqual(rc, 0, msg=json.dumps(report, indent=2))
            self.assertTrue(report["ok"])
            by_name = {c["name"]: c for c in report["checks"]}
            self.assertEqual(
                set(by_name.keys()),
                {
                    "bare_metal_vm_eval",
                    "boot_rollback_readiness",
                    "state_backup_inventory",
                    "circuit_breaker_and_health",
                    "rule18_lane_failover_sim",
                },
            )
            self.assertEqual(by_name["bare_metal_vm_eval"]["status"], "SKIP")
            self.assertEqual(by_name["boot_rollback_readiness"]["status"], "PASS")
            self.assertEqual(by_name["state_backup_inventory"]["status"], "PASS")
            self.assertEqual(by_name["circuit_breaker_and_health"]["status"], "SKIP")
            self.assertEqual(by_name["rule18_lane_failover_sim"]["status"], "PASS")
            self.assertIn("local_floor(local/", by_name["rule18_lane_failover_sim"]["detail"])
            for chk in report["checks"]:
                self.assertIsInstance(chk["duration_ms"], int)
                self.assertIsInstance(chk["detail"], str)
                self.assertTrue(chk["detail"])

    def test_missing_state_fails(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aq-dr-drill-fail-") as tmp:
            repo, ai_stack, profiles, unit_file = _build_fixture(Path(tmp))
            # Remove .beads/issues.jsonl and empty /var/lib/ai-stack fixture
            (repo / ".beads" / "issues.jsonl").unlink()
            (ai_stack / "model-profile.json").unlink()
            rc, report = _run_drill(
                [
                    "--offline",
                    "--skip-nix-eval",
                    "--json",
                    "--repo-root",
                    str(repo),
                    "--ai-stack-dir",
                    str(ai_stack),
                    "--profiles-dir",
                    str(profiles),
                    "--boot-verify-unit",
                    str(unit_file),
                ]
            )
            self.assertEqual(rc, 1, msg=json.dumps(report, indent=2))
            self.assertFalse(report["ok"])
            by_name = {c["name"]: c for c in report["checks"]}
            self.assertEqual(by_name["state_backup_inventory"]["status"], "FAIL")
            self.assertIn("issues.jsonl", by_name["state_backup_inventory"]["detail"])
            self.assertIn("empty", by_name["state_backup_inventory"]["detail"])

    def test_live_host_skip_nix_eval_json(self) -> None:
        if not Path("/var/lib/ai-stack").is_dir() or not Path("/nix/var/nix/profiles").is_dir():
            self.skipTest("live NixOS AI stack host paths not present (CI container)")
        rc, report = _run_drill(["--skip-nix-eval", "--json"])
        self.assertEqual(rc, 0, msg=json.dumps(report, indent=2))
        self.assertTrue(report["ok"])
        by_name = {c["name"]: c for c in report["checks"]}
        self.assertEqual(by_name["bare_metal_vm_eval"]["status"], "SKIP")
        self.assertIn(by_name["boot_rollback_readiness"]["status"], {"PASS", "WARN"})
        self.assertEqual(by_name["state_backup_inventory"]["status"], "PASS")
        self.assertEqual(by_name["circuit_breaker_and_health"]["status"], "PASS")
        self.assertEqual(by_name["rule18_lane_failover_sim"]["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
