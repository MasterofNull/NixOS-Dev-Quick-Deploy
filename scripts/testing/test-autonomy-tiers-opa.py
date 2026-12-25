#!/usr/bin/env python3
"""Tests for Pillar 13 OPA 4-Tier Autonomy Policy & aq-autonomy Kill Switch."""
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

REPO = Path(__file__).resolve().parents[2]
POLICY = REPO / "config" / "opa" / "autonomy-tiers.rego"
CLI = REPO / "scripts" / "ai" / "aq-autonomy"


def opa_eval(policy_input: dict[str, Any]) -> dict[str, Any]:
    proc = subprocess.run(
        [
            "opa",
            "eval",
            "--format=json",
            "--stdin-input",
            "-d",
            str(POLICY),
            "data.aqos.autonomy.decision",
        ],
        input=json.dumps(policy_input),
        capture_output=True,
        text=True,
        check=True,
    )
    parsed = json.loads(proc.stdout)
    return parsed["result"][0]["expressions"][0]["value"]


def run_cli(args: list[str], state_file: Path, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["AQ_AUTONOMY_STATE_FILE"] = str(state_file)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


class AutonomyTiersOPATests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not shutil.which("opa"):
            raise unittest.SkipTest("opa binary not installed in PATH")
        assert POLICY.is_file(), f"Missing policy file: {POLICY}"
        assert CLI.is_file(), f"Missing CLI script: {CLI}"

    def test_tier0_auto_heal_allowed_in_tier0_only(self) -> None:
        decision = opa_eval(
            {
                "action": "restart_wedged_service",
                "paths": [],
                "actor": "agent",
                "current_mode": "tier0-only",
                "daily_prs": 0,
                "rollbacks_24h": 0,
            }
        )
        self.assertTrue(decision["allow"])
        self.assertEqual(decision["tier"], 0)
        self.assertEqual(decision["tier_name"], "auto_heal")
        self.assertEqual(decision["reason"], "allowed")

    def test_tier1_auto_pr_classification_and_mode_cap(self) -> None:
        allowed = opa_eval(
            {
                "action": "bug_fix",
                "paths": ["scripts/testing/test-foo.py", "docs/README.md"],
                "actor": "agent",
                "current_mode": "tier1",
                "daily_prs": 2,
                "rollbacks_24h": 0,
            }
        )
        self.assertTrue(allowed["allow"])
        self.assertEqual(allowed["tier"], 1)
        self.assertEqual(allowed["tier_name"], "auto_pr")

        capped = opa_eval(
            {
                "action": "bug_fix",
                "paths": ["scripts/testing/test-foo.py"],
                "actor": "agent",
                "current_mode": "tier0-only",
                "daily_prs": 0,
                "rollbacks_24h": 0,
            }
        )
        self.assertFalse(capped["allow"])
        self.assertEqual(capped["tier"], 1)
        self.assertEqual(capped["reason"], "mode_cap_exceeded")

    def test_tier2_auto_switch_classification(self) -> None:
        decision = opa_eval(
            {
                "action": "aq_model_adopt",
                "paths": ["config/model-registry.json"],
                "actor": "agent",
                "current_mode": "tier2",
                "daily_prs": 0,
                "rollbacks_24h": 0,
            }
        )
        self.assertTrue(decision["allow"])
        self.assertEqual(decision["tier"], 2)
        self.assertEqual(decision["tier_name"], "auto_switch")

    def test_tier3_forced_for_protected_paths_and_actions(self) -> None:
        protected_paths = [
            "config/opa/other-policy.rego",
            "nix/modules/hardware/disk-layout.nix",
            "nix/modules/security/lanzaboote.nix",
            "nix/hosts/hyperd/luks-root.nix",
            "secrets/sops-keys.yaml",
            "nix/modules/network/firewall.nix",
            "nix/modules/security/apparmor-profiles.nix",
            "ai-stack/mcp-servers/auth/middleware.py",
            "nix/hosts/hyperd/boot.kernelPackages.nix",
        ]
        for path in protected_paths:
            with self.subTest(path=path):
                decision = opa_eval(
                    {
                        "action": "bug_fix",
                        "paths": ["docs/README.md", path],
                        "actor": "agent",
                        "current_mode": "full",
                        "daily_prs": 0,
                        "rollbacks_24h": 0,
                    }
                )
                self.assertFalse(decision["allow"])
                self.assertEqual(decision["tier"], 3)
                self.assertEqual(decision["tier_name"], "owner_gate")
                self.assertEqual(decision["reason"], "owner_gate_required")

        for act in ("delete_user_data", "spend_cap_change", "self_modify_policy", "unknown_risky_op"):
            with self.subTest(action=act):
                decision = opa_eval(
                    {
                        "action": act,
                        "paths": [],
                        "actor": "agent",
                        "current_mode": "full",
                        "daily_prs": 0,
                        "rollbacks_24h": 0,
                    }
                )
                self.assertFalse(decision["allow"])
                self.assertEqual(decision["tier"], 3)
                self.assertEqual(decision["tier_name"], "owner_gate")

    def test_circuit_breaker_immutable_autonomy_policy(self) -> None:
        decision = opa_eval(
            {
                "action": "bug_fix",
                "paths": ["config/opa/autonomy-tiers.rego"],
                "actor": "agent",
                "current_mode": "full",
                "daily_prs": 0,
                "rollbacks_24h": 0,
            }
        )
        self.assertFalse(decision["allow"])
        self.assertEqual(decision["tier"], 3)
        self.assertEqual(decision["reason"], "immutable_autonomy_policy")
        self.assertIn("immutable_autonomy_policy", decision["deny_reasons"])

    def test_circuit_breaker_paused_denies_all_autonomous_tiers(self) -> None:
        for act, expected_tier in (
            ("restart_service", 0),
            ("bug_fix", 1),
            ("comin_switch", 2),
        ):
            with self.subTest(action=act):
                decision = opa_eval(
                    {
                        "action": act,
                        "paths": [],
                        "actor": "agent",
                        "current_mode": "paused",
                        "daily_prs": 0,
                        "rollbacks_24h": 0,
                    }
                )
                self.assertFalse(decision["allow"])
                self.assertEqual(decision["tier"], expected_tier)
                self.assertEqual(decision["reason"], "autonomy_paused")

    def test_circuit_breaker_daily_pr_cap_and_rollback_latch(self) -> None:
        pr_capped = opa_eval(
            {
                "action": "auto_pr",
                "paths": ["scripts/ai/foo.py"],
                "actor": "agent",
                "current_mode": "full",
                "daily_prs": 5,
                "rollbacks_24h": 0,
            }
        )
        self.assertFalse(pr_capped["allow"])
        self.assertEqual(pr_capped["tier"], 1)
        self.assertEqual(pr_capped["reason"], "daily_pr_cap_reached")

        rollback_latched = opa_eval(
            {
                "action": "comin_switch",
                "paths": [],
                "actor": "agent",
                "current_mode": "full",
                "daily_prs": 0,
                "rollbacks_24h": 1,
            }
        )
        self.assertFalse(rollback_latched["allow"])
        self.assertEqual(rollback_latched["tier"], 2)
        self.assertEqual(rollback_latched["reason"], "rollback_circuit_breaker_latched")

    def test_cli_state_persistence_pause_resume_and_classify(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            state_file = Path(td) / "autonomy-state.json"

            # Initial status defaults to tier0-only
            r_status = run_cli(["status", "--json"], state_file)
            self.assertEqual(r_status.returncode, 0, r_status.stderr)
            st0 = json.loads(r_status.stdout)
            self.assertEqual(st0["mode"], "tier0-only")
            self.assertTrue(st0["opa_available"])

            # Set to tier2
            r_set = run_cli(["set", "tier2", "--json"], state_file)
            self.assertEqual(r_set.returncode, 0, r_set.stderr)
            self.assertEqual(json.loads(r_set.stdout)["mode"], "tier2")

            # Classify tier2 allowed
            r_cls_ok = run_cli(
                ["classify", "--action", "aq_model_adopt", "--path", "config/models.json", "--json"],
                state_file,
            )
            self.assertEqual(r_cls_ok.returncode, 0, r_cls_ok.stderr)
            d_ok = json.loads(r_cls_ok.stdout)
            self.assertTrue(d_ok["allow"])
            self.assertEqual(d_ok["tier"], 2)
            self.assertEqual(d_ok["evaluator"], "opa")

            # Pause engages kill switch and persists
            r_pause = run_cli(["pause", "--reason", "incident-drill", "--json"], state_file)
            self.assertEqual(r_pause.returncode, 0, r_pause.stderr)
            st_paused = json.loads(r_pause.stdout)
            self.assertEqual(st_paused["mode"], "paused")
            self.assertEqual(st_paused["previous_mode"], "tier2")

            # Classify under paused mode denies tier 0
            r_cls_paused = run_cli(["classify", "--action", "restart_service", "--json"], state_file)
            self.assertEqual(r_cls_paused.returncode, 0, r_cls_paused.stderr)
            d_paused = json.loads(r_cls_paused.stdout)
            self.assertFalse(d_paused["allow"])
            self.assertEqual(d_paused["reason"], "autonomy_paused")

            # Resume restores tier2
            r_resume = run_cli(["resume", "--json"], state_file)
            self.assertEqual(r_resume.returncode, 0, r_resume.stderr)
            self.assertEqual(json.loads(r_resume.stdout)["mode"], "tier2")

            # Immutable policy denial via CLI
            r_immut = run_cli(
                [
                    "classify",
                    "--action",
                    "bug_fix",
                    "--path",
                    "config/opa/autonomy-tiers.rego",
                    "--enforce",
                    "--json",
                ],
                state_file,
            )
            self.assertEqual(r_immut.returncode, 2)
            d_immut = json.loads(r_immut.stdout)
            self.assertFalse(d_immut["allow"])
            self.assertEqual(d_immut["reason"], "immutable_autonomy_policy")

            # Fail-closed when OPA binary is unavailable
            r_no_opa = run_cli(
                ["classify", "--action", "restart_service", "--json"],
                state_file,
                extra_env={"AQ_OPA_BIN": "/nonexistent/opa-binary"},
            )
            self.assertEqual(r_no_opa.returncode, 0, r_no_opa.stderr)
            d_no_opa = json.loads(r_no_opa.stdout)
            self.assertFalse(d_no_opa["allow"])
            self.assertEqual(d_no_opa["tier"], 3)
            self.assertEqual(d_no_opa["reason"], "opa_unavailable_fail_closed")

    def test_path_alias_traversal_and_non_array_paths_denied(self) -> None:
        for bad_path in (
            "config//opa/autonomy-tiers.rego",
            "config/./opa/autonomy-tiers.rego",
            "config/x/../opa/autonomy-tiers.rego",
            "../config/opa/autonomy-tiers.rego",
            "config\\opa\\autonomy-tiers.rego",
            ".",
        ):
            decision = opa_eval(
                {
                    "action": "docs_update",
                    "paths": [bad_path],
                    "actor": "agent",
                    "current_mode": "full",
                    "daily_prs": 0,
                    "rollbacks_24h": 0,
                }
            )
            self.assertFalse(decision["allow"], f"Expected deny for path alias {bad_path!r}: {decision}")
            self.assertEqual(decision["tier"], 3)
            self.assertIn("invalid_or_unsafe_path", decision["deny_reasons"])

        non_array = opa_eval(
            {
                "action": "docs_update",
                "paths": "config/opa/autonomy-tiers.rego",
                "actor": "agent",
                "current_mode": "full",
                "daily_prs": 0,
                "rollbacks_24h": 0,
            }
        )
        self.assertFalse(non_array["allow"])
        self.assertEqual(non_array["tier"], 3)
        self.assertIn("invalid_or_unsafe_path", non_array["deny_reasons"])

        for protected in ("scripts/ai/aq-autonomy", "nix/modules/core/secrets.nix"):
            decision = opa_eval(
                {
                    "action": "docs_update",
                    "paths": [protected],
                    "actor": "agent",
                    "current_mode": "full",
                    "daily_prs": 0,
                    "rollbacks_24h": 0,
                }
            )
            self.assertFalse(decision["allow"], f"Expected deny for {protected!r}: {decision}")
            self.assertEqual(decision["tier"], 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
