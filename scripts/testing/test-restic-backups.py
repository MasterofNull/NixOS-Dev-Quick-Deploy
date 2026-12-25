#!/usr/bin/env python3
"""Contract and evaluation tests for declarative encrypted Restic backups (Wave F1)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = REPO_ROOT / "nix/modules/services/restic-backups.nix"
SERVICES_DEFAULT_PATH = REPO_ROOT / "nix/modules/services/default.nix"
BRANDING_PATH = REPO_ROOT / "nix/modules/core/ouros-branding.nix"
CLI_PATH = REPO_ROOT / "scripts/deploy/aq-backup-verify"
TOUCHED_NIX_FILES = [
    MODULE_PATH,
    SERVICES_DEFAULT_PATH,
    BRANDING_PATH,
]


def _nix_eval_json(expr: str) -> object:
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


class TestResticBackups(unittest.TestCase):
    def test_module_and_cli_wired(self) -> None:
        self.assertTrue(MODULE_PATH.is_file(), f"Missing {MODULE_PATH}")
        self.assertTrue(CLI_PATH.is_file(), f"Missing {CLI_PATH}")
        self.assertTrue(os.access(CLI_PATH, os.X_OK), f"{CLI_PATH} must be executable")

        services_default = SERVICES_DEFAULT_PATH.read_text(encoding="utf-8")
        self.assertIn("./restic-backups.nix", services_default)

        branding = BRANDING_PATH.read_text(encoding="utf-8")
        self.assertIn("scripts/deploy/aq-backup-verify", branding)
        self.assertIn('$out/bin/aq-backup-verify', branding)

        cli_text = CLI_PATH.read_text(encoding="utf-8")
        self.assertIn("# aq-usage-hook", cli_text)

    def test_cli_status_json(self) -> None:
        proc = subprocess.run(
            ["python3", str(CLI_PATH), "status", "--json", "--repo-path", str(REPO_ROOT)],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"stderr={proc.stderr}")
        payload = json.loads(proc.stdout)
        self.assertEqual(payload.get("schema_version"), 1)
        self.assertIn("configured", payload)
        self.assertIn("timer", payload)
        self.assertEqual(payload["timer"]["unit"], "restic-backups-ouros-state.timer")
        self.assertIn("state_dirs", payload)
        paths = [entry["path"] for entry in payload["state_dirs"]]
        self.assertIn("/var/lib/ai-stack", paths)
        self.assertIn("/var/lib/nixos-system-dashboard", paths)
        self.assertIn(str(REPO_ROOT / ".beads"), paths)
        if not payload["configured"]:
            self.assertIn("mySystem.backups.restic", payload["setup_snippet"])
            self.assertTrue(payload["next_steps"])

    def test_nix_eval_default_disabled_and_enabled_extend_modules(self) -> None:
        if shutil.which("nix") is None:
            if os.environ.get("REQUIRE_NIX_EVAL") == "1":
                self.fail("nix binary not found")
            self.skipTest("nix not available in PATH")

        flake_path = json.dumps(str(REPO_ROOT))
        default_expr = (
            f"let f = builtins.getFlake {flake_path}; "
            "cfg = f.nixosConfigurations.hyperd-ai-dev.config; in {"
            " enable = cfg.mySystem.backups.restic.enable;"
            " hasBackup = builtins.hasAttr \"ouros-state\" cfg.services.restic.backups;"
            " }"
        )
        try:
            default_res = _nix_eval_json(default_expr)
        except RuntimeError as exc:
            if os.environ.get("REQUIRE_NIX_EVAL") == "1":
                self.fail(f"nix eval failed: {exc}")
            self.skipTest(f"nix eval unavailable: {exc}")

        assert isinstance(default_res, dict)
        self.assertFalse(default_res["enable"])
        self.assertFalse(default_res["hasBackup"])

        enabled_expr = (
            f"let f = builtins.getFlake {flake_path}; "
            "ext = f.nixosConfigurations.hyperd-ai-dev.extendModules { "
            "  modules = [{ mySystem.backups.restic = { "
            "    enable = true; "
            "    repository = \"/tmp/test-restic\"; "
            "  }; }]; "
            "}; "
            "b = ext.config.services.restic.backups.ouros-state; in {"
            " repository = b.repository;"
            " passwordFile = b.passwordFile;"
            " initialize = b.initialize;"
            " paths = b.paths;"
            " pruneOpts = b.pruneOpts;"
            " onCalendar = b.timerConfig.OnCalendar;"
            " hasPrepare = (builtins.stringLength b.backupPrepareCommand) > 0;"
            " }"
        )
        enabled_res = _nix_eval_json(enabled_expr)
        assert isinstance(enabled_res, dict)
        self.assertEqual(enabled_res["repository"], "/tmp/test-restic")  # noqa: S108
        self.assertEqual(enabled_res["passwordFile"], "/run/secrets/restic_backup_password")
        self.assertTrue(enabled_res["initialize"])
        self.assertIn("/var/lib/ai-stack", enabled_res["paths"])
        self.assertIn("/var/lib/nixos-system-dashboard", enabled_res["paths"])
        self.assertTrue(
            any(str(p).endswith("/.beads") for p in enabled_res["paths"]),
            f"Expected .beads in paths: {enabled_res['paths']}",
        )
        self.assertEqual(
            enabled_res["pruneOpts"],
            ["--keep-daily 7", "--keep-weekly 4", "--keep-monthly 6"],
        )
        self.assertEqual(enabled_res["onCalendar"], "daily")
        self.assertTrue(enabled_res["hasPrepare"])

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
    unittest.main()
