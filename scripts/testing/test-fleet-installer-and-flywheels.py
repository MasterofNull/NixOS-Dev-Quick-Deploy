#!/usr/bin/env python3
"""Tests for Wave H2/H3/J2: aq-install-remote, fleet-gitops.nix, and aq-flywheels."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALL_CLI = REPO_ROOT / "scripts" / "deploy" / "aq-install-remote"
FLYWHEELS_CLI = REPO_ROOT / "scripts" / "ai" / "aq-flywheels"
AUTONOMY_CLI = REPO_ROOT / "scripts" / "ai" / "aq-autonomy"
FLEET_MODULE = REPO_ROOT / "nix" / "modules" / "services" / "fleet-gitops.nix"
SERVICES_DEFAULT = REPO_ROOT / "nix" / "modules" / "services" / "default.nix"
BRANDING_MODULE = REPO_ROOT / "nix" / "modules" / "core" / "ouros-branding.nix"
TOUCHED_NIX_FILES = [
    FLEET_MODULE,
    SERVICES_DEFAULT,
    BRANDING_MODULE,
]


def _run_py(
    script: Path,
    args: list[str],
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def _nix_eval_json(expr: str) -> Any:
    proc = subprocess.run(
        ["nix", "eval", "--impure", "--json", "--expr", expr],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip()[-600:] or f"nix eval rc={proc.returncode}")
    return json.loads(proc.stdout)


class TestFleetInstallerAndFlywheels(unittest.TestCase):
    def test_wiring_and_permissions(self) -> None:
        for script in (INSTALL_CLI, FLYWHEELS_CLI):
            self.assertTrue(script.is_file(), f"Missing {script}")
            self.assertTrue(os.access(script, os.X_OK), f"{script} must be executable")
            self.assertIn("# aq-usage-hook", script.read_text(encoding="utf-8"))

        self.assertTrue(FLEET_MODULE.is_file(), f"Missing {FLEET_MODULE}")
        self.assertIn("./fleet-gitops.nix", SERVICES_DEFAULT.read_text(encoding="utf-8"))

        branding_text = BRANDING_MODULE.read_text(encoding="utf-8")
        self.assertIn("scripts/deploy/aq-install-remote", branding_text)
        self.assertIn('$out/bin/aq-install-remote', branding_text)
        self.assertIn("scripts/ai/aq-flywheels", branding_text)
        self.assertIn('$out/bin/aq-flywheels', branding_text)

    def test_install_remote_plan_json_and_safety_gate(self) -> None:
        proc = _run_py(
            INSTALL_CLI,
            [
                "plan",
                "--host",
                "worker-01",
                "--target",
                "root@192.0.2.42",
                "--facter-out",
                "nix/hosts/worker-01/facter.json",
                "--json",
            ],
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["host"], "worker-01")
        self.assertEqual(payload["target"], "root@192.0.2.42")
        self.assertEqual(payload["flake_ref"], ".#worker-01")
        self.assertEqual(payload["facter_out"], "nix/hosts/worker-01/facter.json")
        self.assertTrue(payload["dry_run"])
        self.assertFalse(payload["executed"])
        self.assertFalse(payload["destructive_confirmed"])
        self.assertEqual(len(payload["steps"]), 2)
        self.assertIn("nixos-facter", payload["steps"][0]["command"])
        self.assertEqual(
            payload["steps"][1]["command"],
            "nix run github:nix-community/nixos-anywhere -- --flake .#worker-01 --target-host root@192.0.2.42",
        )

        # --execute without --confirm-wipe must refuse fail-closed.
        refused = _run_py(
            INSTALL_CLI,
            [
                "plan",
                "--host",
                "worker-01",
                "--target",
                "root@192.0.2.42",
                "--execute",
                "--json",
            ],
        )
        self.assertEqual(refused.returncode, 2)
        refused_payload = json.loads(refused.stdout)
        self.assertFalse(refused_payload["executed"])
        self.assertIn("--confirm-wipe", refused_payload["error"])

        # Unsafe shell metacharacters in host or target must be rejected.
        bad_host = _run_py(
            INSTALL_CLI,
            ["plan", "--host", "bad;rm -rf /", "--target", "root@192.0.2.42", "--json"],
        )
        self.assertEqual(bad_host.returncode, 2)

    def test_flywheels_list_json(self) -> None:
        proc = _run_py(FLYWHEELS_CLI, ["list", "--json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["count"], 5)
        by_name = {fw["name"]: fw for fw in payload["flywheels"]}
        self.assertEqual(
            set(by_name.keys()),
            {
                "self-heal",
                "frontier-scout",
                "auto-upgrade",
                "intelligence-flywheel",
                "weekly-resilience-brief",
            },
        )
        self.assertEqual(by_name["self-heal"]["cadence"], "10m")
        self.assertEqual(by_name["self-heal"]["allowed_tiers"], [0, 1])
        self.assertEqual(by_name["frontier-scout"]["cadence"], "daily")
        self.assertEqual(by_name["frontier-scout"]["allowed_tiers"], [1])
        self.assertEqual(by_name["auto-upgrade"]["cadence"], "48h")
        self.assertEqual(by_name["auto-upgrade"]["allowed_tiers"], [1, 2])
        self.assertEqual(by_name["intelligence-flywheel"]["cadence"], "nightly")
        self.assertEqual(by_name["intelligence-flywheel"]["allowed_tiers"], [1])
        self.assertEqual(by_name["weekly-resilience-brief"]["cadence"], "weekly")
        self.assertEqual(by_name["weekly-resilience-brief"]["allowed_tiers"], [0])
        for fw in by_name.values():
            self.assertEqual(fw["priority"], "idle")

    def test_flywheels_status_and_opa_gate_enforcement(self) -> None:
        if not shutil.which("opa"):
            self.skipTest("opa binary not installed in PATH")

        with tempfile.TemporaryDirectory() as td:
            state_file = Path(td) / "autonomy-state.json"
            env = {"AQ_AUTONOMY_STATE_FILE": str(state_file)}

            # 1. Paused mode must block ALL 5 flywheels fail-closed.
            p_pause = _run_py(AUTONOMY_CLI, ["pause", "--reason", "flywheel-test", "--json"], env)
            self.assertEqual(p_pause.returncode, 0, p_pause.stderr)

            p_status_paused = _run_py(FLYWHEELS_CLI, ["status", "--json"], env)
            self.assertEqual(p_status_paused.returncode, 0, p_status_paused.stderr)
            st_paused = json.loads(p_status_paused.stdout)
            self.assertEqual(st_paused["autonomy_mode"], "paused")
            self.assertEqual(st_paused["flywheel_count"], 5)
            self.assertEqual(st_paused["allowed_count"], 0)
            self.assertEqual(st_paused["ready_count"], 0)
            self.assertIn("reachable", st_paused["temporal"])
            self.assertIsInstance(st_paused["temporal"]["reachable"], bool)
            for fw in st_paused["flywheels"]:
                self.assertFalse(fw["allow"], f"Expected paused mode to deny {fw['flywheel']}")
                self.assertEqual(fw["reason"], "autonomy_paused")

            p_gate_paused = _run_py(
                FLYWHEELS_CLI,
                ["check-gate", "self-heal", "--enforce", "--json"],
                env,
            )
            self.assertEqual(p_gate_paused.returncode, 2)
            g_paused = json.loads(p_gate_paused.stdout)
            self.assertFalse(g_paused["allow"])
            self.assertEqual(g_paused["reason"], "autonomy_paused")

            # 2. tier0-only allows Tier 0 flywheels and blocks Tier 1 flywheels.
            p_t0 = _run_py(AUTONOMY_CLI, ["set", "tier0-only", "--json"], env)
            self.assertEqual(p_t0.returncode, 0, p_t0.stderr)

            g_heal = json.loads(
                _run_py(FLYWHEELS_CLI, ["check-gate", "self-heal", "--json"], env).stdout
            )
            self.assertTrue(g_heal["allow"])
            self.assertEqual(g_heal["tier"], 0)

            g_scout = _run_py(
                FLYWHEELS_CLI,
                ["check-gate", "frontier-scout", "--enforce", "--json"],
                env,
            )
            self.assertEqual(g_scout.returncode, 2)
            g_scout_data = json.loads(g_scout.stdout)
            self.assertFalse(g_scout_data["allow"])
            self.assertEqual(g_scout_data["reason"], "mode_cap_exceeded")

            # 3. tier1 allows frontier-scout and auto-upgrade (default Tier 1 action).
            p_t1 = _run_py(AUTONOMY_CLI, ["set", "tier1", "--json"], env)
            self.assertEqual(p_t1.returncode, 0, p_t1.stderr)
            g_scout_t1 = json.loads(
                _run_py(FLYWHEELS_CLI, ["check-gate", "frontier-scout", "--json"], env).stdout
            )
            self.assertTrue(g_scout_t1["allow"])
            self.assertEqual(g_scout_t1["tier"], 1)

            # 4. Missing aq-autonomy CLI must fail closed.
            g_missing = _run_py(
                FLYWHEELS_CLI,
                ["check-gate", "self-heal", "--enforce", "--json"],
                {**env, "AQ_AUTONOMY_BIN": "/nonexistent/aq-autonomy"},
            )
            self.assertEqual(g_missing.returncode, 2)
            g_missing_data = json.loads(g_missing.stdout)
            self.assertFalse(g_missing_data["allow"])
            self.assertEqual(g_missing_data["reason"], "autonomy_cli_missing_fail_closed")

    def test_nix_eval_fleet_gitops_extend_modules(self) -> None:
        if shutil.which("nix") is None:
            if os.environ.get("REQUIRE_NIX_EVAL") == "1":
                self.fail("nix binary not found")
            self.skipTest("nix not available in PATH")

        flake_path = json.dumps(str(REPO_ROOT))
        default_expr = (
            f"let f = builtins.getFlake {flake_path}; "
            "cfg = f.nixosConfigurations.hyperd-ai-dev.config; in {"
            " atticEnable = cfg.mySystem.fleet.atticCache.enable;"
            " cominEnable = cfg.mySystem.fleet.cominGitOps.enable;"
            ' hasGitopsFile = builtins.hasAttr "ouros/fleet-gitops.json" cfg.environment.etc;'
            " }"
        )
        try:
            default_res = _nix_eval_json(default_expr)
        except RuntimeError as exc:
            if os.environ.get("REQUIRE_NIX_EVAL") == "1":
                self.fail(f"nix eval failed: {exc}")
            self.skipTest(f"nix eval unavailable: {exc}")

        self.assertFalse(default_res["atticEnable"])
        self.assertFalse(default_res["cominEnable"])
        self.assertFalse(default_res["hasGitopsFile"])

        enabled_expr = (
            f"let f = builtins.getFlake {flake_path}; "
            "ext = f.nixosConfigurations.hyperd-ai-dev.extendModules { "
            "  modules = [{ "
            "    mySystem.fleet.atticCache = { "
            "      enable = true; "
            '      endpoint = "https://cache.example.internal/"; '
            '      cacheName = "ouros"; '
            '      publicKey = "ouros:TESTKEY1234567890="; '
            "    }; "
            "    mySystem.fleet.cominGitOps = { "
            "      enable = true; "
            '      repoUrl = "https://github.com/example/ouros-fleet.git"; '
            '      branch = "main"; '
            "      pollInterval = 180; "
            "    }; "
            "  }]; "
            "}; "
            "c = ext.config; in {"
            ' extraSubstituters = c.nix.settings."extra-substituters";'
            ' extraTrustedKeys = c.nix.settings."extra-trusted-public-keys";'
            ' gitopsText = c.environment.etc."ouros/fleet-gitops.json".text;'
            " }"
        )
        enabled_res = _nix_eval_json(enabled_expr)
        self.assertIn("https://cache.example.internal/ouros", enabled_res["extraSubstituters"])
        self.assertIn("ouros:TESTKEY1234567890=", enabled_res["extraTrustedKeys"])

        policy = json.loads(enabled_res["gitopsText"])
        self.assertEqual(policy["schema_version"], 1)
        self.assertTrue(policy["enabled"])
        self.assertEqual(policy["engine"], "comin")
        self.assertEqual(policy["repo_url"], "https://github.com/example/ouros-fleet.git")
        self.assertEqual(policy["branch"], "main")
        self.assertEqual(policy["poll_interval"], 180)
        self.assertEqual(policy["rollback_guard"]["binary"], "ouros-boot-verify")
        self.assertEqual(policy["rollback_guard"]["unit"], "ouros-boot-verify.service")
        self.assertTrue(policy["attic_cache"]["enabled"])

    def test_alejandra_check(self) -> None:
        alejandra = shutil.which("alejandra")
        if alejandra is None:
            if os.environ.get("REQUIRE_ALEJANDRA") == "1":
                self.fail("alejandra binary not found")
            self.skipTest("alejandra not available in PATH")

        proc = subprocess.run(
            [alejandra, "--check", *(str(p) for p in TOUCHED_NIX_FILES)],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"alejandra --check failed:\n{proc.stdout}\n{proc.stderr}",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
