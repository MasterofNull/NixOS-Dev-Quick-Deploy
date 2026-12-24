#!/usr/bin/env python3
"""Unit tests for the HUD journal notification benign-noise filter in ouros-quickshell-telemetry."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
TELEMETRY_SCRIPT = REPO_ROOT / "scripts" / "system" / "ouros-quickshell-telemetry"
TAP_SCRIPT = REPO_ROOT / "scripts" / "system" / "ouros-notification-tap"


def _load_script_module(name: str, path: Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = mod
    loader.exec_module(mod)
    return mod


def _load_telemetry_module():
    return _load_script_module("ouros_quickshell_telemetry_under_test", TELEMETRY_SCRIPT)


def _load_tap_module():
    return _load_script_module("ouros_notification_tap_under_test", TAP_SCRIPT)


class HudNotificationNoiseFilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load_telemetry_module()

    def test_filters_dbus_broker_duplicate_name_reload_spam(self) -> None:
        msg = (
            "Ignoring duplicate name 'org.freedesktop.Notifications' in service file "
            "'/nix/store/abc123-cosmic-notifications/share/dbus-1/services/org.freedesktop.Notifications.service'"
        )
        self.assertTrue(self.mod._is_benign_journal_notification("dbus-broker-launch", msg))

    def test_filters_gnome_keyring_already_registered_spam(self) -> None:
        msg = "asked to register item /org/freedesktop/secrets/collection/login/1, but it's already registered"
        self.assertTrue(self.mod._is_benign_journal_notification("gnome-keyring-daemon", msg))

    def test_preserves_real_dbus_and_keyring_errors(self) -> None:
        self.assertFalse(
            self.mod._is_benign_journal_notification(
                "dbus-broker-launch",
                "Activation request for 'org.example.Service' failed: unit not found",
            )
        )
        self.assertFalse(
            self.mod._is_benign_journal_notification(
                "gnome-keyring-daemon",
                "Failed to unlock login keyring: permission denied",
            )
        )

    def test_never_filters_health_spider_sudo_systemd_or_security_alerts(self) -> None:
        critical_cases = [
            ("health-spider", "Service ai-hybrid-coordinator failed health probe on :8003"),
            ("health-spider", "Ignoring duplicate name check failed during probe"),
            ("sudo", "hyperd : 3 incorrect password attempts ; TTY=pts/0"),
            ("sudo", "PAM authentication failure; user already registered in lockout"),
            ("systemd", "ai-aidb.service: Failed with result 'exit-code'."),
            ("aq-active-defense", "Blocked suspicious inbound probe on port 8889"),
        ]
        for source, msg in critical_cases:
            with self.subTest(source=source, msg=msg):
                self.assertFalse(self.mod._is_benign_journal_notification(source, msg))

    def test_collect_journal_notifications_drops_spam_and_keeps_alerts(self) -> None:
        entries = [
            {
                "SYSLOG_IDENTIFIER": "dbus-broker-launch",
                "MESSAGE": "Ignoring duplicate name 'org.foo.Bar' in service file '/nix/store/xyz/foo.service'",
                "PRIORITY": "4",
                "__REALTIME_TIMESTAMP": "1766590000000000",
                "__CURSOR": "c1",
            },
            {
                "SYSLOG_IDENTIFIER": "gnome-keyring-daemon",
                "MESSAGE": "asked to register item /org/freedesktop/secrets/collection/login/2, but it's already registered",
                "PRIORITY": "4",
                "__REALTIME_TIMESTAMP": "1766590001000000",
                "__CURSOR": "c2",
            },
            {
                "SYSLOG_IDENTIFIER": "health-spider",
                "MESSAGE": "Dashboard API probe failed with HTTP 500",
                "PRIORITY": "3",
                "__REALTIME_TIMESTAMP": "1766590002000000",
                "__CURSOR": "c3",
            },
            {
                "SYSLOG_IDENTIFIER": "sudo",
                "MESSAGE": "authentication failure for user hyperd",
                "PRIORITY": "3",
                "__REALTIME_TIMESTAMP": "1766590003000000",
                "__CURSOR": "c4",
            },
        ]
        fake_stdout = "\n".join(json.dumps(e) for e in entries)
        with mock.patch.object(self.mod, "_run", return_value=(0, fake_stdout)):
            items = self.mod._collect_journal_notifications()
        sources = [it["source"] for it in items]
        self.assertEqual(sources, ["health-spider", "sudo"])

    def test_load_notifications_state_purges_cached_benign_journal_items(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            state_file = Path(td) / "notifications-history.json"
            state_file.write_text(
                json.dumps(
                    {
                        "cleared_before_ts": 0,
                        "dismissed_ids": [],
                        "items": [
                            {
                                "id": "jnl:deadbeef0001",
                                "ts": 1766590000,
                                "source": "dbus-broker-launch",
                                "severity": "warning",
                                "title": "Ignoring duplicate name 'org.foo.Bar' in service file '/nix/store/xyz'",
                                "body": "",
                                "read": False,
                            },
                            {
                                "id": "jnl:deadbeef0002",
                                "ts": 1766590001,
                                "source": "health-spider",
                                "severity": "error",
                                "title": "Real alert",
                                "body": "",
                                "read": False,
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with mock.patch.object(self.mod, "NOTIFICATIONS_STATE_FILE", state_file):
                loaded = self.mod._load_notifications_state()
        self.assertEqual([it["source"] for it in loaded["items"]], ["health-spider"])

    def test_notification_history_caps_are_raised(self) -> None:
        self.assertEqual(self.mod.NOTIFICATIONS_MAX_ITEMS, 250)
        self.assertEqual(self.mod.NOTIFICATIONS_MAX_DISMISSED, 500)


class NotificationTapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tap = _load_tap_module()

    def test_tap_caps_match_telemetry(self) -> None:
        self.assertEqual(self.tap.NOTIFICATIONS_MAX_ITEMS, 250)
        self.assertEqual(self.tap.NOTIFICATIONS_MAX_DISMISSED, 500)

    def test_process_monitor_stream_records_desktop_notify_and_filters_benign(self) -> None:
        stream = [
            "method call time=1766590100.125 sender=:1.42 -> destination=org.freedesktop.Notifications serial=7 path=/org/freedesktop/Notifications; interface=org.freedesktop.Notifications; member=Notify\n",
            '   string "notify-send"\n',
            "   uint32 0\n",
            '   string "dialog-information"\n',
            '   string "Deploy Finished"\n',
            '   string "NixOS switch completed cleanly."\n',
            "   array [\n",
            "   ]\n",
            "   array [\n",
            "      dict entry(\n",
            '         string "urgency"\n',
            "         variant             byte 1\n",
            "      )\n",
            "   ]\n",
            "   int32 -1\n",
            "method call time=1766590105.500 sender=:1.43 -> destination=org.freedesktop.Notifications serial=8 path=/org/freedesktop/Notifications; interface=org.freedesktop.Notifications; member=Notify\n",
            '   string "dbus-broker-launch"\n',
            "   uint32 0\n",
            '   string ""\n',
            '   string "Ignoring duplicate name \'org.foo.Bar\'"\n',
            '   string "in service file \'/nix/store/xyz/foo.service\'"\n',
            "   array [\n",
            "   ]\n",
            "   array [\n",
            "   ]\n",
            "   int32 -1\n",
            "method call time=1766590110.000 sender=:1.44 -> destination=org.freedesktop.Notifications serial=9 path=/org/freedesktop/Notifications; interface=org.freedesktop.Notifications; member=Notify\n",
            '   string "health-spider"\n',
            "   uint32 0\n",
            '   string "dialog-error"\n',
            '   string "Service Alert"\n',
            '   string "ai-hybrid-coordinator failed probe"\n',
            "   array [\n",
            "   ]\n",
            "   array [\n",
            "      dict entry(\n",
            '         string "urgency"\n',
            "         variant             byte 2\n",
            "      )\n",
            "   ]\n",
            "   int32 5000\n",
        ]
        with tempfile.TemporaryDirectory() as td:
            state_file = Path(td) / "notifications-history.json"
            count = self.tap.process_monitor_stream(stream, state_file=state_file)
            self.assertEqual(count, 2)
            saved = json.loads(state_file.read_text(encoding="utf-8"))
        items = saved["items"]
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["source"], "health-spider")
        self.assertEqual(items[0]["severity"], "error")
        self.assertEqual(items[0]["title"], "Service Alert")
        self.assertEqual(items[1]["source"], "notify-send")
        self.assertEqual(items[1]["severity"], "info")
        self.assertEqual(items[1]["title"], "Deploy Finished")
        self.assertEqual(items[1]["body"], "NixOS switch completed cleanly.")

    def test_persists_immediately_while_stream_stays_open(self) -> None:
        """Latest notification must be written before the next event or EOF arrives."""
        observed_before_eof: list[bool] = []
        with tempfile.TemporaryDirectory() as td:
            state_file = Path(td) / "notifications-history.json"

            def live_stream():
                for line in (
                    "method call time=1766590200.000 sender=:1.42 -> destination=org.freedesktop.Notifications serial=10 path=/org/freedesktop/Notifications; interface=org.freedesktop.Notifications; member=Notify\n",
                    '   string "notify-send"\n',
                    "   uint32 0\n",
                    '   string ""\n',
                    '   string "Immediate Alert"\n',
                    '   string "Must persist while idle"\n',
                    "   array [\n",
                    "   ]\n",
                    "   array [\n",
                    "   ]\n",
                    "   int32 -1\n",
                ):
                    yield line
                # Stream is still open (idle desktop): check state_file before EOF!
                observed_before_eof.append(state_file.is_file())
                if state_file.is_file():
                    saved = json.loads(state_file.read_text(encoding="utf-8"))
                    self.assertEqual(len(saved["items"]), 1)
                    self.assertEqual(saved["items"][0]["title"], "Immediate Alert")

            count = self.tap.process_monitor_stream(live_stream(), state_file=state_file)
            self.assertEqual(count, 1)
            self.assertEqual(observed_before_eof, [True])

    def test_multiline_body_with_error_and_signal_lines_is_not_split(self) -> None:
        stream = [
            "method call time=1766590300.000 sender=:1.50 -> destination=org.freedesktop.Notifications serial=11 path=/org/freedesktop/Notifications; interface=org.freedesktop.Notifications; member=Notify\n",
            '   string "health-spider"\n',
            "   uint32 0\n",
            '   string ""\n',
            '   string "Unit Failed"\n',
            '   string "First line\n',
            "error: connection refused on :8003\n",
            "signal SIGTERM received\n",
            'method call failed"\n',
            "   array [\n",
            "   ]\n",
            "   array [\n",
            "   ]\n",
            "   int32 5000\n",
        ]
        with tempfile.TemporaryDirectory() as td:
            state_file = Path(td) / "notifications-history.json"
            count = self.tap.process_monitor_stream(stream, state_file=state_file)
            self.assertEqual(count, 1)
            saved = json.loads(state_file.read_text(encoding="utf-8"))
        self.assertEqual(len(saved["items"]), 1)
        self.assertIn("error: connection refused", saved["items"][0]["body"])
        self.assertIn("signal SIGTERM received", saved["items"][0]["body"])

    def test_trailing_backslash_body_does_not_swallow_next_notification(self) -> None:
        stream = [
            "method call time=1766590400.000 sender=:1.51 -> destination=org.freedesktop.Notifications serial=12 path=/org/freedesktop/Notifications; interface=org.freedesktop.Notifications; member=Notify\n",
            '   string "notify-send"\n',
            "   uint32 0\n",
            '   string ""\n',
            '   string "FIRST"\n',
            '   string "path C:\\"\n',
            "   array [\n",
            "   ]\n",
            "   array [\n",
            "   ]\n",
            "   int32 -1\n",
            "method call time=1766590401.000 sender=:1.52 -> destination=org.freedesktop.Notifications serial=13 path=/org/freedesktop/Notifications; interface=org.freedesktop.Notifications; member=Notify\n",
            '   string "notify-send"\n',
            "   uint32 0\n",
            '   string ""\n',
            '   string "SECOND"\n',
            '   string "after backslash"\n',
            "   array [\n",
            "   ]\n",
            "   array [\n",
            "   ]\n",
            "   int32 -1\n",
        ]
        with tempfile.TemporaryDirectory() as td:
            state_file = Path(td) / "notifications-history.json"
            count = self.tap.process_monitor_stream(stream, state_file=state_file)
            self.assertEqual(count, 2)
            saved = json.loads(state_file.read_text(encoding="utf-8"))
        self.assertEqual([it["title"] for it in saved["items"]], ["SECOND", "FIRST"])


if __name__ == "__main__":
    unittest.main()
