#!/usr/bin/env python3
"""Unit tests for Moonshot Wave 3.6: Unified System Maintenance Health."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "system" / "aq-maint-brief"
NIX_MODULE_PATH = REPO_ROOT / "nix" / "modules" / "hardware" / "system-maintenance-health.nix"


def _load_maint_brief():
    loader = importlib.machinery.SourceFileLoader("aq_maint_brief", str(SCRIPT_PATH))
    spec = importlib.util.spec_from_loader("aq_maint_brief", loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


maint = _load_maint_brief()


class TestMaintenanceProbe(unittest.TestCase):
    def test_local_script_runs_with_python(self) -> None:
        from harness_qa.phases import phase0

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / SCRIPT_PATH.relative_to(REPO_ROOT)
            script.parent.mkdir(parents=True)
            script.write_text(
                'print(\'{"schema_version":1,"maintenance_score":100,"layers":{},"owner_actions":[]}\')\n'
            )
            module = root / NIX_MODULE_PATH.relative_to(REPO_ROOT)
            module.parent.mkdir(parents=True)
            module.write_text(NIX_MODULE_PATH.read_text())
            label = "ai-maintenance-brief offline JSON and systemd declarations"
            with patch.object(subprocess, "check_output", wraps=subprocess.check_output) as run:
                ctx = cast(phase0.RunContext, SimpleNamespace(repo_root=root))
                results = phase0._check_maintenance_brief(ctx)
            self.assertEqual(run.call_args.args[0], [sys.executable, str(script), "--json", "--offline"])
            self.assertEqual(results, [phase0.passed(4, "87.4.1", label)])


class TestBootGuardClassification(unittest.TestCase):
    def test_boot_free_space_thresholds(self) -> None:
        self.assertEqual(maint.classify_boot_free_mib(512.0), "OK")
        self.assertEqual(maint.classify_boot_free_mib(200.0), "OK")
        self.assertEqual(maint.classify_boot_free_mib(199.9), "WARN")
        self.assertEqual(maint.classify_boot_free_mib(100.0), "WARN")
        self.assertEqual(maint.classify_boot_free_mib(99.9), "CRIT")
        self.assertEqual(maint.classify_boot_free_mib(0.0), "CRIT")
        self.assertEqual(maint.classify_boot_free_mib(None), "UNAVAILABLE")


class TestLvfsAndPowerReadiness(unittest.TestCase):
    def test_parse_fwupdmgr_updates_available(self) -> None:
        sample = json.dumps(
            {
                "Devices": [
                    {
                        "Name": "System Firmware",
                        "DeviceId": "08a40a69b9e3",
                        "Vendor": "Lenovo",
                        "Version": "0.1.34",
                        "Flags": ["internal", "updatable", "needs-reboot"],
                        "Releases": [{"Version": "0.1.35"}],
                    },
                    {
                        "Name": "SK hynix NVMe",
                        "DeviceId": "nvme-9911",
                        "Vendor": "SK hynix",
                        "Version": "41730C10",
                        "Flags": ["internal", "updatable"],
                        "Releases": [{"Version": "41730C20"}],
                    },
                ]
            }
        )
        res = maint.parse_fwupdmgr_updates(sample, returncode=0)
        self.assertEqual(res["status"], "updates_available")
        self.assertEqual(res["available_count"], 2)
        self.assertEqual(res["updates"][0]["target_version"], "0.1.35")
        self.assertTrue(res["updates"][0]["needs_reboot"])
        self.assertEqual(res["updates"][1]["target_version"], "41730C20")
        self.assertEqual(len(res["lvfs_devices"]), 2)

        layers = {
            "firmware": {**res, "power_ready_for_bios_update": True},
            "storage": {"boot_status": "OK", "boot_free_mib": 500.0, "root_free_pct": 40.0, "units": {}},
            "kernel_flake": {"flake_age_days": 5.0},
            "security_backups": {"redteam_drill": {"present": False}, "units": {}},
        }
        score, actions = maint.compute_score_and_actions(layers, offline=True)
        self.assertEqual(score, 90)
        self.assertTrue(
            any(
                "Run sudo fwupdmgr update (2 updates: System Firmware 0.1.35, SK hynix NVMe 41730C20)" in a
                for a in actions
            )
        )

    def test_parse_fwupdmgr_exit_code_2_up_to_date(self) -> None:
        res = maint.parse_fwupdmgr_updates("", returncode=2)
        self.assertEqual(res["status"], "up_to_date")
        self.assertEqual(res["available_count"], 0)
        self.assertEqual(res["updates"], [])
        self.assertIsNone(res["error"])

    def test_power_readiness_ac_online_vs_low_battery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ps = Path(tmp)
            (ps / "AC").mkdir()
            (ps / "BAT0").mkdir()
            (ps / "AC" / "type").write_text("Mains\n", encoding="utf-8")
            (ps / "BAT0" / "type").write_text("Battery\n", encoding="utf-8")

            # AC online, low battery -> ready
            (ps / "AC" / "online").write_text("1\n", encoding="utf-8")
            (ps / "BAT0" / "capacity").write_text("15\n", encoding="utf-8")
            ready = maint.read_power_readiness(ps)
            self.assertTrue(ready["ac_online"])
            self.assertEqual(ready["battery_pct"], 15)
            self.assertTrue(ready["power_ready_for_bios_update"])

            # AC offline, low battery (15%) -> NOT ready
            (ps / "AC" / "online").write_text("0\n", encoding="utf-8")
            not_ready = maint.read_power_readiness(ps)
            self.assertFalse(not_ready["ac_online"])
            self.assertFalse(not_ready["power_ready_for_bios_update"])

            # AC offline, battery >= 30% -> ready
            (ps / "BAT0" / "capacity").write_text("35\n", encoding="utf-8")
            bat_ready = maint.read_power_readiness(ps)
            self.assertFalse(bat_ready["ac_online"])
            self.assertTrue(bat_ready["power_ready_for_bios_update"])


class TestDeviceFleetLedger(unittest.TestCase):
    def test_merge_preserves_unplugged_devices_and_deduplicates(self) -> None:
        existing = {
            "schema_version": 1,
            "updated_at": "2026-12-20T00:00:00Z",
            "devices": {
                "bt:AA:BB:CC:DD:EE:01": {
                    "id": "bt:AA:BB:CC:DD:EE:01",
                    "transport": "bluetooth",
                    "name": "Travel Mouse",
                    "first_seen": "2026-12-01T00:00:00Z",
                    "last_seen": "2026-12-20T00:00:00Z",
                    "currently_connected": True,
                },
                "usb:06cb:00bd": {
                    "id": "usb:06cb:00bd",
                    "transport": "usb",
                    "name": "Synaptics Fingerprint",
                    "first_seen": "2026-12-01T00:00:00Z",
                    "last_seen": "2026-12-20T00:00:00Z",
                    "currently_connected": True,
                },
            },
        }
        observed = [
            *maint.parse_bluetoothctl_devices("Device CA:D8:32:02:83:57 RD 75-1\n"),
            *maint.parse_lsusb_devices(
                "Bus 001 Device 001: ID 1d6b:0002 Linux Foundation 2.0 root hub\n"
                "Bus 003 Device 002: ID 06cb:00bd Synaptics Fingerprint\n"
                "Bus 003 Device 002: ID 06cb:00bd Synaptics Fingerprint\n"
            ),
        ]
        merged = maint.merge_device_fleet(existing, observed, "2026-12-26T02:00:00Z")
        devs = merged["devices"]

        # Root hub skipped, duplicate USB deduped, unplugged BT mouse preserved
        self.assertNotIn("usb:1d6b:0002", devs)
        self.assertEqual(len(devs), 3)

        # Unplugged previously seen device preserved with old last_seen
        unplugged = devs["bt:AA:BB:CC:DD:EE:01"]
        self.assertFalse(unplugged["currently_connected"])
        self.assertEqual(unplugged["last_seen"], "2026-12-20T00:00:00Z")

        # Existing connected device keeps original first_seen and updates last_seen
        reseen = devs["usb:06cb:00bd"]
        self.assertTrue(reseen["currently_connected"])
        self.assertEqual(reseen["first_seen"], "2026-12-01T00:00:00Z")
        self.assertEqual(reseen["last_seen"], "2026-12-26T02:00:00Z")

        # Newly seen BT device added
        new_bt = devs["bt:CA:D8:32:02:83:57"]
        self.assertTrue(new_bt["currently_connected"])
        self.assertEqual(new_bt["first_seen"], "2026-12-26T02:00:00Z")


class TestCliAndNixSyntax(unittest.TestCase):
    def test_cli_offline_json_is_read_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "device-fleet.json"
            proc = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "--offline", "--json", "--ledger", str(ledger)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["offline"])
            self.assertIn("maintenance_score", payload)
            self.assertGreaterEqual(payload["maintenance_score"], 0)
            self.assertLessEqual(payload["maintenance_score"], 100)
            self.assertIn("owner_actions", payload)
            self.assertIn("layers", payload)
            self.assertFalse(payload["layers"]["device_fleet"]["ledger_written"])
            self.assertFalse(ledger.exists(), "Pure --json must not write ledger file")

    def test_unavailable_flake_lock_reports_action_and_penalizes_score(self) -> None:
        layers = {
            "firmware": {"updates": [], "power_ready_for_bios_update": True},
            "storage": {"boot_status": "OK", "boot_free_mib": 500.0, "root_free_pct": 40.0, "units": {}},
            "kernel_flake": {"flake_age_days": None, "flake_status": "UNAVAILABLE"},
            "security_backups": {"redteam_drill": {"present": False}, "units": {}},
        }
        score, actions = maint.compute_score_and_actions(layers, offline=True)
        self.assertLess(score, 100)
        self.assertTrue(any("flake" in a.lower() for a in actions))

        for status in ("unavailable", "error"):
            with self.subTest(status=status):
                layers["firmware"]["status"] = status
                failed_score, failed_actions = maint.compute_score_and_actions(layers, offline=True)
                self.assertEqual(failed_score, score - 5)
                self.assertTrue(any("Firmware" in a and status in a for a in failed_actions))

    def test_cli_write_report_writes_report_and_ledger(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "device-fleet.json"
            report = Path(tmp) / "latest-brief.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_PATH),
                    "--offline",
                    "--ledger",
                    str(ledger),
                    "--write-report",
                    str(report),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertTrue(report.is_file())
            self.assertTrue(ledger.is_file())
            report_data = json.loads(report.read_text(encoding="utf-8"))
            self.assertTrue(report_data["layers"]["device_fleet"]["ledger_written"])

    def test_nix_module_parses(self) -> None:
        proc = subprocess.run(
            ["nix-instantiate", "--parse", str(NIX_MODULE_PATH)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)


class TestMaintenanceCoverage(unittest.IsolatedAsyncioTestCase):
    async def test_dashboard_brief(self) -> None:
        route = REPO_ROOT / "dashboard/backend/api/routes/maintenance.py"
        spec = importlib.util.spec_from_file_location("maintenance", route)
        assert spec and spec.loader
        api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(api)
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "brief.json"
            with patch.dict(os.environ, AQ_MAINT_BRIEF_REPORT=str(report)):
                live = await api.get_maintenance_brief()
                self.assertEqual(live["status"], "ok")
                self.assertEqual(live["source"], "live-cli")
                self.assertFalse(live["cached"])
                self.assertEqual(await api.get_maintenance_brief(), dict(live, cached=True))
                report.write_text(json.dumps(live))
                api._cache.clear()
                self.assertEqual(await api.get_maintenance_brief(), dict(live, source="report-file"))
                os.utime(report, (0, 0))
                api._cache.clear()
                with patch.object(api.subprocess, "check_output", side_effect=OSError("private")):
                    failed = await api.get_maintenance_brief()
                self.assertEqual(failed["status"], "unavailable")
                self.assertNotIn("private", json.dumps(failed))

    def test_coverage_wiring(self) -> None:
        html = (REPO_ROOT / "dashboard.html").read_text()
        js = (REPO_ROOT / "assets/dashboard.js").read_text()
        qa = (REPO_ROOT / "scripts/testing/harness_qa/phases/phase0.py").read_text()
        self.assertIn('id="section-maintenance-health"', html)
        self.assertIn("/api/maintenance/brief", js)
        self.assertIn("loadMaintenanceHealth()", js)
        self.assertIn('passed(4, "87.4.1"', qa)
        self.assertIn('[*command, "--json", "--offline"]', qa)
        self.assertIn("scripts/system/aq-maint-brief", qa)
        route_src = (REPO_ROOT / "dashboard/backend/api/routes/maintenance.py").read_text()
        nix_src = (REPO_ROOT / "nix/modules/hardware/system-maintenance-health.nix").read_text()
        self.assertIn("/var/lib/ai-stack/maintenance/latest-brief.json", route_src)
        self.assertIn("/var/lib/ai-stack/maintenance/latest-brief.json", nix_src)


if __name__ == "__main__":
    unittest.main()
