#!/usr/bin/env python3
"""Unit tests for the Observability & Alerting Spine Wave.

Covers:
  1. Declarative Prometheus alerting rules YAML structure + NixOS module wiring
  2. Unified NATS CloudEvents (`ouros.events.alert.<severity>`) formatting + fail-open
  3. aq-health-spider 3-pass auto-resolve reconciler + protected alert refusal
  4. Semgrep `aq-os-python-silent-200-catchall` rule validation
  5. System-journal notification collector parsing & fail-open behavior
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts" / "ai" / "lib"))


def _load_script_module(name: str, path: Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class TestPrometheusAlertRules(unittest.TestCase):
    def test_prometheus_rules_yaml_structure_and_required_alerts(self) -> None:
        rules_path = REPO_ROOT / "config" / "prometheus" / "ouros-alerts.yml"
        self.assertTrue(rules_path.is_file(), f"Missing {rules_path}")

        try:
            import yaml  # type: ignore
        except ImportError:
            yaml = None

        raw = rules_path.read_text(encoding="utf-8")
        required = {
            "OurosServiceDown": ("high", "2m"),
            "OurosThermalCritical": ("high", "1m"),
            "OurosHighSwapUsage": ("medium", "5m"),
            "OurosCoordinator5xxSurge": ("high", "2m"),
        }

        if yaml is not None:
            doc = yaml.safe_load(raw)
            self.assertIsInstance(doc, dict)
            groups = doc.get("groups")
            self.assertIsInstance(groups, list)
            self.assertGreaterEqual(len(groups), 1)
            by_alert: dict[str, dict] = {}
            for grp in groups:
                self.assertIn("name", grp)
                self.assertIsInstance(grp.get("rules"), list)
                for rule in grp["rules"]:
                    by_alert[rule["alert"]] = rule

            for alert_name, (expected_sev, expected_for) in required.items():
                self.assertIn(alert_name, by_alert, f"Missing alert {alert_name}")
                rule = by_alert[alert_name]
                self.assertTrue(str(rule.get("expr", "")).strip())
                self.assertEqual(rule.get("for"), expected_for)
                self.assertEqual(rule.get("labels", {}).get("severity"), expected_sev)
                ann = rule.get("annotations", {})
                self.assertTrue(str(ann.get("summary", "")).strip())
                self.assertTrue(str(ann.get("description", "")).strip())
        else:
            for alert_name in required:
                self.assertIn(f"alert: {alert_name}", raw)

    def test_prometheus_rules_wired_in_monitoring_module(self) -> None:
        mon_path = REPO_ROOT / "nix" / "modules" / "services" / "monitoring.nix"
        content = mon_path.read_text(encoding="utf-8")
        self.assertIn("ruleFiles", content)
        self.assertIn("config/prometheus/ouros-alerts.yml", content)


class TestNatsAlertSpine(unittest.TestCase):
    def test_alert_subject_normalization_and_cloudevent_envelope(self) -> None:
        import nats_events

        self.assertEqual(nats_events.alert_subject("high"), "ouros.events.alert.high")
        self.assertEqual(nats_events.alert_subject("CRITICAL"), "ouros.events.alert.critical")
        self.assertEqual(nats_events.alert_subject("warning"), "ouros.events.alert.medium")
        self.assertEqual(nats_events.alert_subject("unknown"), "ouros.events.alert.medium")

        env = nats_events.build_cloudevent(
            nats_events.alert_subject("high"),
            {"action": "raised", "title": "HTTP Failure in zone aidb"},
            source="health-spider",
        )
        self.assertEqual(env["specversion"], "1.0")
        self.assertEqual(env["type"], "ouros.events.alert.high")
        self.assertEqual(env["source"], "health-spider")
        self.assertEqual(env["datacontenttype"], "application/json")
        self.assertEqual(env["data"]["action"], "raised")

    def test_publish_alert_event_fail_open_when_nats_unreachable(self) -> None:
        import nats_events

        with mock.patch.dict(os.environ, {"OUROS_NATS_HOST": "127.0.0.1", "OUROS_NATS_PORT": "19999"}):
            ok = nats_events.publish_alert_event(
                "high",
                "raised",
                {"title": "unreachable-nats-test"},
                source="health-spider",
                timeout=0.05,
            )
        self.assertFalse(ok)


class TestHealthSpiderAutoResolveReconciler(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.spider = _load_script_module("aq_health_spider_mod", REPO_ROOT / "scripts" / "ai" / "aq-health-spider")

    def test_three_consecutive_passes_auto_resolve_and_emit_nats(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            streaks_file = Path(td) / "streaks.json"
            pending = [
                {
                    "id": "alert-slot-1",
                    "source": "health-spider",
                    "severity": "high",
                    "autonomy_boundary": "human_gate",
                    "title": "llama.cpp slot wedged on port 8080",
                    "status": "pending",
                }
            ]
            resolved_calls: list[tuple] = []
            nats_calls: list[tuple] = []

            def fake_resolve(aid, status, resolved_by="", note=""):
                resolved_calls.append((aid, status, resolved_by, note))
                return True

            def fake_nats(sev, action, payload, source="health-spider"):
                nats_calls.append((sev, action, payload, source))
                return True

            # Pass 1 -> streak 1 (not resolved)
            r1 = self.spider.reconcile_resolved_alerts(
                ["llama.cpp slot wedged"],
                streaks_path=streaks_file,
                pending_alerts=pending,
                resolve_fn=fake_resolve,
                nats_publish_fn=fake_nats,
            )
            self.assertEqual(r1, [])
            self.assertEqual(len(resolved_calls), 0)

            # Pass 2 -> streak 2 (not resolved)
            r2 = self.spider.reconcile_resolved_alerts(
                ["llama.cpp slot wedged"],
                streaks_path=streaks_file,
                pending_alerts=pending,
                resolve_fn=fake_resolve,
                nats_publish_fn=fake_nats,
            )
            self.assertEqual(r2, [])
            self.assertEqual(len(resolved_calls), 0)

            # Unhealthy check resets streak to 0
            r_fail = self.spider.reconcile_resolved_alerts(
                [],
                unhealthy_probe_keys=["llama.cpp slot wedged"],
                streaks_path=streaks_file,
                pending_alerts=pending,
                resolve_fn=fake_resolve,
                nats_publish_fn=fake_nats,
            )
            self.assertEqual(r_fail, [])

            # Three fresh consecutive passes -> resolves on 3rd pass
            for idx in range(2):
                rx = self.spider.reconcile_resolved_alerts(
                    ["llama.cpp slot wedged"],
                    streaks_path=streaks_file,
                    pending_alerts=pending,
                    resolve_fn=fake_resolve,
                    nats_publish_fn=fake_nats,
                )
                self.assertEqual(rx, [], f"Should not resolve on pass {idx + 1}")

            r3 = self.spider.reconcile_resolved_alerts(
                ["llama.cpp slot wedged"],
                streaks_path=streaks_file,
                pending_alerts=pending,
                resolve_fn=fake_resolve,
                nats_publish_fn=fake_nats,
            )
            self.assertEqual(len(r3), 1)
            self.assertEqual(r3[0]["alert_id"], "alert-slot-1")
            self.assertEqual(
                r3[0]["audit_note"],
                "Auto-resolved by health-spider after 3 consecutive healthy checks",
            )
            self.assertEqual(len(resolved_calls), 1)
            self.assertEqual(
                resolved_calls[0][3],
                "Auto-resolved by health-spider after 3 consecutive healthy checks",
            )
            self.assertEqual(len(nats_calls), 1)
            self.assertEqual(nats_calls[0][0], "high")
            self.assertEqual(nats_calls[0][1], "resolved")

    def test_refuses_to_auto_resolve_security_active_defense_and_gate_alerts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            streaks_file = Path(td) / "streaks.json"
            protected_pending = [
                {
                    "id": "sec-1",
                    "source": "active-defense",
                    "severity": "critical",
                    "autonomy_boundary": "human_gate",
                    "title": "HTTP Failure in zone aidb",
                    "status": "pending",
                },
                {
                    "id": "sec-2",
                    "source": "health-spider",
                    "severity": "high",
                    "autonomy_boundary": "human_gate",
                    "title": "[GATE] HTTP Failure in zone aidb owner approval",
                    "status": "pending",
                },
                {
                    "id": "sec-3",
                    "source": "health-spider",
                    "severity": "medium",
                    "autonomy_boundary": "rebuild_required",
                    "title": "HTTP Failure in zone aidb rebuild needed",
                    "status": "pending",
                },
                {
                    "id": "sec-4",
                    "source": "health-spider",
                    "severity": "high",
                    "autonomy_boundary": "human_gate",
                    "title": "Security tamper alert: HTTP Failure in zone aidb",
                    "status": "pending",
                },
                {
                    "id": "sec-5",
                    "source": "health-spider",
                    "severity": "high",
                    "autonomy_boundary": "human_gate",
                    "title": "HTTP Failure in zone aidb",
                    "payload": {"security": True},
                    "status": "pending",
                },
            ]
            resolved_calls: list[tuple] = []

            def fake_resolve(*args, **kwargs):
                resolved_calls.append((args, kwargs))
                return True

            for _ in range(4):
                res = self.spider.reconcile_resolved_alerts(
                    ["HTTP Failure in zone aidb"],
                    streaks_path=streaks_file,
                    pending_alerts=protected_pending,
                    resolve_fn=fake_resolve,
                    nats_publish_fn=lambda *a, **k: True,
                )
                self.assertEqual(res, [])
            self.assertEqual(resolved_calls, [])


class TestSemgrepSilent200Guard(unittest.TestCase):
    def test_semgrep_rule_exists_and_validates(self) -> None:
        cfg = REPO_ROOT / "config" / "semgrep" / "aq-os-taint.yaml"
        text = cfg.read_text(encoding="utf-8")
        self.assertIn("id: aq-os-python-silent-200-catchall", text)
        self.assertIn("dashboard/backend/api/routes/**", text)
        self.assertIn("ai-stack/mcp-servers/hybrid-coordinator/**", text)

        semgrep_bin = shutil.which("semgrep")
        if semgrep_bin:
            proc = subprocess.run(
                [semgrep_bin, "--validate", "--config", str(cfg)],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"semgrep --validate failed:\nstdout={proc.stdout}\nstderr={proc.stderr}",
            )


class TestSystemJournalNotificationCollector(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.telemetry = _load_script_module(
            "ouros_quickshell_telemetry_mod",
            REPO_ROOT / "scripts" / "system" / "ouros-quickshell-telemetry",
        )

    def test_parse_system_journal_entries_and_fail_open(self) -> None:
        sample_lines = "\n".join(
            [
                json.dumps(
                    {
                        "__CURSOR": "s=abc;i=1",
                        "__REALTIME_TIMESTAMP": "1766600000000000",
                        "PRIORITY": "3",
                        "_SYSTEMD_UNIT": "ai-hybrid-coordinator.service",
                        "MESSAGE": "Upstream timeout calling llama-cpp",
                    }
                ),
                json.dumps(
                    {
                        "__CURSOR": "s=abc;i=2",
                        "__REALTIME_TIMESTAMP": "1766600005000000",
                        "PRIORITY": "2",
                        "_SYSTEMD_UNIT": "command-center-dashboard-api.service",
                        "MESSAGE": [65, 112, 112, 65, 114, 109, 111, 114, 32, 68, 69, 78, 73, 69, 68],
                    }
                ),
                "not-json-garbage",
            ]
        )
        with mock.patch.object(self.telemetry, "_run", return_value=(0, sample_lines)) as mock_run:
            items = self.telemetry._collect_system_journal_notifications()
            self.assertEqual(len(items), 2)
            self.assertTrue(items[0]["id"].startswith("sysjnl:"))
            self.assertEqual(items[0]["source"], "ai-hybrid-coordinator.service")
            self.assertEqual(items[0]["title"], "Upstream timeout calling llama-cpp")
            self.assertEqual(items[1]["source"], "command-center-dashboard-api.service")
            self.assertEqual(items[1]["title"], "AppArmor DENIED")
            called_cmd = mock_run.call_args[0][0]
            self.assertIn("ai-*", called_cmd)
            self.assertIn("llama-cpp", called_cmd)
            self.assertIn("command-center-dashboard-api", called_cmd)
            self.assertEqual(mock_run.call_args[1]["timeout"], 0.08)

        # Fail-open on journalctl error or exception
        with mock.patch.object(self.telemetry, "_run", return_value=(1, "")):
            self.assertEqual(self.telemetry._collect_system_journal_notifications(), [])
        with mock.patch.object(self.telemetry, "_run", side_effect=RuntimeError("boom")):
            self.assertEqual(self.telemetry._collect_system_journal_notifications(), [])


if __name__ == "__main__":
    unittest.main()
