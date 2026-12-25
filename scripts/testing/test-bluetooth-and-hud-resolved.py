#!/usr/bin/env python3
"""Tests for Realtek RTL8852AE Bluetooth NixOS config and HUD Recently Resolved drawer."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
TELEMETRY_SCRIPT = REPO_ROOT / "scripts" / "system" / "ouros-quickshell-telemetry"
BASE_NIX = REPO_ROOT / "nix" / "home" / "base.nix"
P14S_NIX = REPO_ROOT / "nix" / "modules" / "host-classes" / "p14s-amd-ai-workstation.nix"
DESKTOP_NIX = REPO_ROOT / "nix" / "modules" / "roles" / "desktop.nix"


def _load_telemetry_module():
    loader = importlib.machinery.SourceFileLoader("ouros_quickshell_telemetry_resolved_test", str(TELEMETRY_SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = mod
    loader.exec_module(mod)
    return mod


class RealtekBluetoothNixEvalTests(unittest.TestCase):
    def test_hyperd_ai_dev_realtek_bt_and_bluez_settings(self) -> None:
        if shutil.which("nix") is None:
            self.skipTest("nix binary not available in this environment")
        expr = (
            "cfg: { "
            "udev = cfg.services.udev.extraRules; "
            "modprobe = cfg.boot.extraModprobeConfig; "
            "bt = cfg.hardware.bluetooth.settings; "
            "}"
        )
        proc = subprocess.run(
            [
                "nix",
                "eval",
                "--json",
                f"{REPO_ROOT}#nixosConfigurations.hyperd-ai-dev.config",
                "--apply",
                expr,
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"nix eval failed (rc={proc.returncode}):\n{proc.stderr}",
        )
        data = json.loads(proc.stdout)

        udev = str(data.get("udev", ""))
        self.assertIn('ATTR{idVendor}=="0bda"', udev)
        self.assertIn('ATTR{idProduct}=="4852"', udev)
        self.assertIn('ATTR{power/control}="on"', udev)

        modprobe = str(data.get("modprobe", ""))
        self.assertIn("options btusb enable_autosuspend=0", modprobe)
        self.assertIn("options rtw89_pci disable_aspm_l1=y disable_aspm_l1ss=y", modprobe)

        bt = data.get("bt") or {}
        general = bt.get("General") or {}
        policy = bt.get("Policy") or {}
        self.assertIs(general.get("FastConnectable"), True)
        self.assertIs(general.get("Experimental"), True)
        self.assertEqual(general.get("JustWorksRepairing"), "always")
        self.assertIs(policy.get("AutoEnable"), True)
        self.assertEqual(policy.get("ReconnectAttempts"), 7)
        self.assertEqual(policy.get("ReconnectIntervals"), "1,2,4,8,16,32,64")


class HudResolvedAlertsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load_telemetry_module()

    def test_resolved_alerts_separation_fields_ttl_cap_and_dismiss(self) -> None:
        now_ts = int(time.time())
        recent_iso_1 = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts - 180))
        recent_iso_2 = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts - 3700))
        recent_iso_3 = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts - 45))
        stale_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts - (25 * 3600)))

        alerts = [
            {
                "id": "active-1",
                "status": "pending",
                "severity": "high",
                "source": "health-spider",
                "title": "Active pending alert",
                "detail": "Needs human review",
                "created_at": recent_iso_3,
            },
            {
                "id": "res-1",
                "status": "auto_resolved",
                "severity": "medium",
                "source": "rsi-monitor",
                "title": "Restarted stalled worker",
                "resolution_note": "Restarted ai-hybrid-coordinator and verified /health 200",
                "resolved_by": "self-healer",
                "resolved_at": recent_iso_1,
            },
            {
                "id": "res-2",
                "status": "approved",
                "severity": "low",
                "source": "approval-inbox",
                "title": "Approved cache compaction",
                "reason": "Disk headroom restored above 25%",
                "resolved_at": recent_iso_2,
            },
            {
                "id": "res-3",
                "status": "resolved",
                "severity": "medium",
                "source": "aq-alerts",
                "title": "Cleared transient DNS hiccup",
                "resolved_by": "owner",
                "resolved_at": recent_iso_3,
            },
            {
                "id": "res-stale",
                "status": "resolved",
                "severity": "low",
                "source": "aq-alerts",
                "title": "Old alert beyond 24h TTL",
                "resolution_note": "Expired yesterday",
                "resolved_at": stale_iso,
            },
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            attn_dir = tmp / "attention"
            attn_dir.mkdir(parents=True, exist_ok=True)
            (attn_dir / "ATTENTION.json").write_text(json.dumps({"alerts": alerts}), encoding="utf-8")

            notif_state = tmp / "notifications-history.json"
            dismissed_file = tmp / "dismissed-resolved.json"

            with (
                mock.patch.dict(os.environ, {"ATTENTION_QUEUE_DIR": str(attn_dir)}),
                mock.patch.object(self.mod, "NOTIFICATIONS_STATE_FILE", notif_state),
                mock.patch.object(self.mod, "DISMISSED_RESOLVED_FILE", dismissed_file),
                mock.patch.object(self.mod, "_collect_journal_notifications", return_value=[]),
                mock.patch.object(self.mod, "_collect_system_journal_notifications", return_value=[]),
            ):
                # Active vs resolved separation in defense + notifications
                pending_count, pending_list = self.mod._read_pending_alerts()
                self.assertEqual(pending_count, 1)
                self.assertEqual([a["id"] for a in pending_list], ["active-1"])

                notif = self.mod._read_notifications()
                self.assertEqual(notif["unread"], 1)
                self.assertEqual([i["id"] for i in notif["items"]], ["attn:active-1"])

                resolved = notif["resolved_alerts"]
                self.assertEqual(notif["resolved_count"], 3)
                self.assertEqual([r["id"] for r in resolved], ["res-3", "res-1", "res-2"])

                by_id = {r["id"]: r for r in resolved}
                self.assertNotIn("res-stale", by_id)
                self.assertIn("Restarted ai-hybrid-coordinator", by_id["res-1"]["resolved_how"])
                self.assertIn("self-healer", by_id["res-1"]["resolved_how"])
                self.assertEqual(by_id["res-1"]["resolved_at"], recent_iso_1)
                self.assertTrue(by_id["res-1"]["age_label"].endswith("m ago"))
                self.assertEqual(by_id["res-2"]["resolved_how"], "Disk headroom restored above 25%")
                self.assertTrue(by_id["res-2"]["age_label"].endswith("h ago"))
                self.assertEqual(by_id["res-3"]["resolved_how"], "Resolved by owner")
                self.assertEqual(by_id["res-3"]["age_label"], "just now")

                # Dismiss single resolved alert via CLI subcommand
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = self.mod.main(["dismiss-resolved", "res-1"])
                self.assertEqual(rc, 0)
                out_single = json.loads(buf.getvalue())["notifications"]
                self.assertEqual([r["id"] for r in out_single["resolved_alerts"]], ["res-3", "res-2"])
                self.assertTrue(dismissed_file.is_file())
                saved = json.loads(dismissed_file.read_text(encoding="utf-8"))
                self.assertIn("res-1", saved["dismissed_ids"])

                # Dismiss all remaining resolved alerts via CLI subcommand
                buf_all = io.StringIO()
                with redirect_stdout(buf_all):
                    rc_all = self.mod.main(["dismiss-resolved", "--all"])
                self.assertEqual(rc_all, 0)
                out_all = json.loads(buf_all.getvalue())["notifications"]
                self.assertEqual(out_all["resolved_alerts"], [])
                self.assertEqual(out_all["resolved_count"], 0)
                # Active alert remains untouched
                self.assertEqual(out_all["unread"], 1)

    def test_resolved_alerts_max_25_cap(self) -> None:
        now_ts = int(time.time())
        alerts = [
            {
                "id": f"auto-{i}",
                "status": "auto_resolved",
                "source": "rsi-monitor",
                "title": f"Auto-healed #{i}",
                "resolution_note": f"Fixed #{i}",
                "resolved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now_ts - i * 60)),
            }
            for i in range(35)
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            attn_dir = tmp / "attention"
            attn_dir.mkdir(parents=True, exist_ok=True)
            (attn_dir / "ATTENTION.json").write_text(json.dumps({"alerts": alerts}), encoding="utf-8")
            with (
                mock.patch.dict(os.environ, {"ATTENTION_QUEUE_DIR": str(attn_dir)}),
                mock.patch.object(self.mod, "DISMISSED_RESOLVED_FILE", tmp / "dismissed-resolved.json"),
            ):
                resolved = self.mod._collect_resolved_alerts(now=now_ts)
                self.assertEqual(len(resolved), 25)
                self.assertEqual(resolved[0]["id"], "auto-0")
                self.assertEqual(resolved[-1]["id"], "auto-24")

    def test_qml_hud_has_collapsible_resolved_drawer(self) -> None:
        text = BASE_NIX.read_text(encoding="utf-8")
        self.assertIn("Recently Resolved (Auto-Healed)", text)
        self.assertIn('"dismiss-resolved", "--all"', text)
        self.assertIn('"dismiss-resolved", String(modelData.id)', text)
        self.assertIn("notifMenu.resolvedExpanded", text)


if __name__ == "__main__":
    unittest.main()
