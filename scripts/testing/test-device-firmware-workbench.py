#!/usr/bin/env python3
"""Unit tests for Moonshot Wave 3.5: Open Firmware & Device-Longevity Workbench."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
AQ_FIRMWARE = REPO_ROOT / "scripts" / "system" / "aq-firmware"
NIX_MODULE = REPO_ROOT / "nix" / "modules" / "hardware" / "device-firmware-workbench.nix"


class TestDeviceFirmwareWorkbench(unittest.TestCase):
    def test_aq_firmware_executable_and_usage_hook(self) -> None:
        self.assertTrue(AQ_FIRMWARE.is_file(), f"Missing {AQ_FIRMWARE}")
        self.assertTrue(os.access(AQ_FIRMWARE, os.X_OK), f"{AQ_FIRMWARE} is not executable")
        text = AQ_FIRMWARE.read_text(encoding="utf-8")
        self.assertIn("# aq-usage-hook", text)

    def test_inventory_json_live(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(AQ_FIRMWARE), "inventory", "--json"],
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"stderr: {proc.stderr}")
        payload = json.loads(proc.stdout)
        self.assertEqual(payload.get("schema_version"), "1.0")
        self.assertTrue(payload.get("read_only"))
        categories = payload.get("categories")
        self.assertIsInstance(categories, dict)
        expected_cats = {
            "lvfs",
            "usb",
            "bluetooth",
            "game_controllers",
            "tablets_and_streaming",
            "serial_embedded",
        }
        self.assertTrue(expected_cats.issubset(categories.keys()))
        for cat in expected_cats:
            entry = categories[cat]
            self.assertIn("count", entry)
            self.assertIn("devices", entry)
            self.assertIsInstance(entry["devices"], list)
            self.assertIn("toolchain", entry)
            self.assertTrue(len(entry["toolchain"]) > 0)

    def test_backup_plan_devices(self) -> None:
        for device in (
            "tablet",
            "controller",
            "arduino",
            "sbc",
            "phone",
            "chromecast",
            "smart-tv",
            "bios",
            "android",
            "streaming",
            "esp",
            "usb",
        ):
            with self.subTest(device=device):
                proc = subprocess.run(
                    [sys.executable, str(AQ_FIRMWARE), "backup-plan", "--device", device, "--json"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, f"stderr: {proc.stderr}")
                plan = json.loads(proc.stdout)
                self.assertEqual(plan.get("device"), device)
                self.assertIs(plan.get("tier3_owner_gate_required"), True)
                self.assertIs(plan.get("flash_executed"), False)
                self.assertTrue(plan.get("opa_gate_notice"))
                self.assertTrue(len(plan.get("read_only_probe_commands", [])) > 0)
                self.assertTrue(len(plan.get("backup_commands", [])) > 0)
                self.assertTrue(len(plan.get("toolchain", [])) > 0)

    def test_nix_module_parse(self) -> None:
        self.assertTrue(NIX_MODULE.is_file(), f"Missing {NIX_MODULE}")
        nix_instantiate = shutil.which("nix-instantiate")
        if nix_instantiate is None:
            self.skipTest("nix-instantiate not on PATH")
        proc = subprocess.run(
            [nix_instantiate, "--parse", str(NIX_MODULE)],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"nix-instantiate --parse failed: {proc.stderr}")


if __name__ == "__main__":
    unittest.main()
