#!/usr/bin/env python3
"""Tests for Wave B2: flake hygiene (nixos-rocm removal) and aq-pkg-upgrade CLI."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "ai" / "aq-pkg-upgrade"
FLAKE_NIX = REPO_ROOT / "flake.nix"
FLAKE_LOCK = REPO_ROOT / "flake.lock"


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )


class FlakeHygieneTests(unittest.TestCase):
    def test_nixos_rocm_removed_from_flake_nix(self) -> None:
        text = FLAKE_NIX.read_text(encoding="utf-8")
        self.assertNotIn("nixos-rocm", text, "Dead nixos-rocm input must not remain in flake.nix")

    def test_nixos_rocm_removed_from_flake_lock(self) -> None:
        lock_data: dict[str, Any] = json.loads(FLAKE_LOCK.read_text(encoding="utf-8"))
        nodes = lock_data.get("nodes", {})
        root_inputs = nodes.get("root", {}).get("inputs", {})
        self.assertNotIn("nixos-rocm", root_inputs)
        self.assertNotIn("nixos-rocm", nodes)

    def test_script_executable_and_has_usage_hook(self) -> None:
        mode = SCRIPT.stat().st_mode
        self.assertTrue(bool(mode & stat.S_IXUSR), "aq-pkg-upgrade must be executable (0755)")
        head = SCRIPT.read_text(encoding="utf-8")[:800]
        self.assertIn("# aq-usage-hook", head)


class PkgUpgradeAuditTests(unittest.TestCase):
    def test_audit_live_flake_lock_json(self) -> None:
        res = _run_cli("audit", "--json", "--repo-root", str(REPO_ROOT))
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        payload: dict[str, Any] = json.loads(res.stdout)
        self.assertEqual(payload["schema_version"], "1.0")
        self.assertIn("soak_gate", payload)
        self.assertEqual(payload["soak_gate"]["min_age_hours"], 48)
        self.assertIn("duplicate_nixpkgs", payload)
        self.assertGreaterEqual(payload["duplicate_nixpkgs"]["total_nodes"], 1)
        input_names = {entry["name"] for entry in payload["inputs"]}
        self.assertNotIn("nixos-rocm", input_names)
        self.assertIn("nixpkgs", input_names)

    def test_audit_flags_stale_and_duplicate_nixpkgs_and_soak_violation(self) -> None:
        now = 1_800_000_000
        synthetic_lock: dict[str, Any] = {
            "version": 7,
            "root": "root",
            "nodes": {
                "root": {
                    "inputs": {
                        "nixpkgs": "nixpkgs",
                        "old-input": "old-input",
                        "fresh-input": "fresh-input",
                        "helper": "helper",
                    }
                },
                "nixpkgs": {
                    "locked": {
                        "type": "github",
                        "owner": "NixOS",
                        "repo": "nixpkgs",
                        "rev": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                        "lastModified": now - 10 * 86400,
                    }
                },
                "nixpkgs_2": {
                    "locked": {
                        "type": "github",
                        "owner": "NixOS",
                        "repo": "nixpkgs",
                        "rev": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                        "lastModified": now - 20 * 86400,
                    }
                },
                "helper": {
                    "inputs": {"nixpkgs": "nixpkgs_2"},
                    "locked": {
                        "type": "github",
                        "owner": "example",
                        "repo": "helper",
                        "rev": "cccccccccccccccccccccccccccccccccccccccc",
                        "lastModified": now - 5 * 86400,
                    },
                },
                "old-input": {
                    "locked": {
                        "type": "github",
                        "owner": "example",
                        "repo": "old",
                        "rev": "dddddddddddddddddddddddddddddddddddddddd",
                        "lastModified": now - 120 * 86400,
                    }
                },
                "fresh-input": {
                    "locked": {
                        "type": "github",
                        "owner": "example",
                        "repo": "fresh",
                        "rev": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
                        "lastModified": now - 12 * 3600,
                    }
                },
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "flake.lock"
            lock_path.write_text(json.dumps(synthetic_lock), encoding="utf-8")
            res = _run_cli(
                "audit",
                "--json",
                "--strict",
                "--flake-lock",
                str(lock_path),
                "--now-epoch",
                str(now),
            )
            self.assertEqual(res.returncode, 1, "strict audit must fail on <48h soak violation")
            payload: dict[str, Any] = json.loads(res.stdout)
            self.assertFalse(payload["soak_gate"]["passed"])
            violation_names = {v["name"] for v in payload["soak_gate"]["violations"]}
            self.assertEqual(violation_names, {"fresh-input"})
            stale_names = {s["name"] for s in payload["stale_inputs"]}
            self.assertEqual(stale_names, {"old-input"})
            self.assertEqual(payload["duplicate_nixpkgs"]["count"], 1)
            self.assertEqual(payload["duplicate_nixpkgs"]["total_nodes"], 2)


class PkgUpgradePlanTests(unittest.TestCase):
    def test_plan_dry_run_json_for_llama_litellm_nixpkgs(self) -> None:
        res = _run_cli(
            "plan",
            "--inputs",
            "llama-cpp,litellm,nixpkgs",
            "--dry-run",
            "--json",
            "--repo-root",
            str(REPO_ROOT),
        )
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        plan: dict[str, Any] = json.loads(res.stdout)
        self.assertEqual(plan["mode"], "dry_run")
        self.assertFalse(plan["mutated"])
        self.assertTrue(plan["soak_gate_passed"])
        self.assertEqual(plan["min_age_hours"], 48)

        by_input = {item["input"]: item for item in plan["items"]}
        self.assertEqual(set(by_input.keys()), {"llama-cpp", "litellm", "nixpkgs"})
        self.assertIn("nix flake lock --update-input nixpkgs", by_input["nixpkgs"]["update_command"])
        self.assertEqual(
            by_input["nixpkgs"]["release_notes_url"],
            "https://github.com/NixOS/nixpkgs/releases",
        )
        self.assertEqual(
            by_input["llama-cpp"]["release_notes_url"],
            "https://github.com/ggml-org/llama.cpp/releases",
        )
        self.assertEqual(
            by_input["litellm"]["release_notes_url"],
            "https://github.com/BerriAI/litellm/releases",
        )
        verify_cmds = " ".join(plan["verification_commands"])
        self.assertIn("nix flake check", verify_cmds)
        self.assertIn("aq-model-bench", verify_cmds)
        self.assertIn("ouros-vet", verify_cmds)

    def test_plan_enforces_48h_soak_gate_rejects_too_fresh_candidate(self) -> None:
        res = _run_cli(
            "plan",
            "--inputs",
            "nixpkgs",
            "--dry-run",
            "--json",
            "--candidate-age-hours",
            "12",
            "--repo-root",
            str(REPO_ROOT),
        )
        self.assertEqual(res.returncode, 1, "Candidate <48h old must be blocked by soak gate")
        plan: dict[str, Any] = json.loads(res.stdout)
        self.assertFalse(plan["soak_gate_passed"])
        self.assertEqual(plan["blocked_inputs"], ["nixpkgs"])
        self.assertEqual(plan["items"][0]["soak_gate"]["status"], "blocked_too_fresh")
        self.assertFalse(plan["items"][0]["recommended"])

    def test_plan_rejects_min_age_below_48h(self) -> None:
        res = _run_cli(
            "plan",
            "--inputs",
            "nixpkgs",
            "--dry-run",
            "--min-age-hours",
            "12",
            "--repo-root",
            str(REPO_ROOT),
        )
        self.assertEqual(res.returncode, 2)
        self.assertIn("48", res.stderr)


if __name__ == "__main__":
    os.environ.setdefault("AI_STRICT_ENV", "false")
    unittest.main(verbosity=2)
