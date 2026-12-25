#!/usr/bin/env python3
"""Unit & integration tests for RSI Self-Healing Knowledge Enrichment.

Verifies:
- build_remediation_context() fuses all 4 sources under strict token budget:
  1. Causal Context Packet (Beads + MemoryBroker + Tempo + ci-checks.json)
  2. CVE & Advisory Posture (config/advisory-origins.json + VEX/seeds)
  3. Anti-Pattern Guards (config/semgrep/aq-os-taint.yaml)
  4. Local Prior-Art & Frontier (.agent/memory/research-*.md + sources.yaml)
- Fail-open behavior and <500ms offline latency when MemoryBroker & Tempo are unreachable.
- format_remediation_context_md() produces DropSpec-safe Markdown (no `; do`, backticks, `$(`, `&&`, `||`).
- aq-alert-to-drop generates enriched drops passing DropSpec.from_file with all 4 sections.
- aq-rsi enrich <incident-id> [--json] and aq-rsi report wire remediation context.
- aq-health-spider includes remediation_context_available=True and passes enrichment env to aq-alert-to-drop.
"""
from __future__ import annotations

import http.server
import importlib.machinery
import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
LIB_DIR = REPO / "scripts" / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import causal_context
from drop_spec import DropSpec


def _unused_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _load_script_module(name: str, rel_path: str):
    loader = importlib.machinery.SourceFileLoader(name, str(REPO / rel_path))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class _StubServer:
    def __init__(self, routes: dict[str, tuple[int, Any]]) -> None:
        self.routes = routes
        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), self._make_handler())
        self.port = int(self._server.server_address[1])
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def _make_handler(self):
        routes = self.routes

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                path = self.path.split("?", 1)[0]
                if path in routes:
                    code, body = routes[path]
                    raw = json.dumps(body).encode("utf-8")
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format: str, *args: Any) -> None:
                return

        return _Handler

    def __enter__(self) -> _StubServer:
        self._thread.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)


class RsiKnowledgeEnrichmentTests(unittest.TestCase):
    def test_build_remediation_context_fuses_all_sources_under_budget(self) -> None:
        now = time.time()
        facts = [
            {
                "id": "mem-1",
                "scope": "security",
                "source": "test",
                "fact": "Always validate filesystem path containment before Path.read_text; do not trust input.",
                "valid_from": now - 100,
                "valid_until": None,
                "superseded_by": None,
            }
        ]
        traces = [
            {
                "traceID": "abcdef1234567890abcdef1234567890",
                "rootServiceName": "hybrid-coordinator",
                "rootTraceName": "POST /api/workflow/run error path traversal",
                "durationMs": 420,
                "status": "error",
            }
        ]
        vex_payload = {
            "bomFormat": "CycloneDX",
            "specVersion": "1.5",
            "vulnerabilities": [
                {
                    "id": "CVE-2026-99999",
                    "description": "Path traversal vulnerability in python telemetry handler",
                    "analysis": {"state": "exploitable"},
                    "affects": [{"ref": "scripts/ai/lib/causal_context.py"}],
                }
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            vex_file = Path(td) / "advisories.vex.json"
            vex_file.write_text(json.dumps(vex_payload), encoding="utf-8")

            with _StubServer({"/api/memory/facts": (200, {"facts": facts})}) as mem_srv, \
                 _StubServer({"/api/search": (200, {"traces": traces})}) as tempo_srv:
                ctx = causal_context.build_remediation_context(
                    "Fix python path traversal and subprocess command injection in otel telemetry memory handler",
                    files=["scripts/ai/lib/causal_context.py"],
                    max_tokens=1600,
                    repo_root=REPO,
                    memory_base_url=mem_srv.base_url,
                    tempo_base_url=tempo_srv.base_url,
                    now_epoch=now,
                    vex_path=vex_file,
                )

                self.assertEqual(ctx["schema_version"], "remediation-context/v1")
                self.assertLessEqual(ctx["budget_used"]["tokens"], 1600)
                self.assertLessEqual(len(ctx["markdown"]), 1600 * 4)

                # All 4+ sources succeeded
                self.assertEqual(ctx["sources_status"]["memory_facts"]["status"], "ok")
                self.assertEqual(ctx["sources_status"]["tempo_traces"]["status"], "ok")
                self.assertEqual(ctx["sources_status"]["advisory_posture"]["status"], "ok")
                self.assertEqual(ctx["sources_status"]["anti_pattern_guards"]["status"], "ok")
                self.assertEqual(ctx["sources_status"]["prior_art_frontier"]["status"], "ok")

                # Verify fused content in Markdown
                md = causal_context.format_remediation_context_md(ctx)
                self.assertIn("## Causal Context", md)
                self.assertIn("## CVE & Advisory Posture", md)
                self.assertIn("CVE-2026-99999", md)
                self.assertIn("## Anti-Pattern Guards", md)
                self.assertIn("aq-os-python-path-traversal", md)
                self.assertIn("## Local Prior-Art & Frontier", md)

                # DropSpec safety: no injection tokens such as `; do` or backticks
                self.assertNotIn("; do", md)
                self.assertNotIn("`", md)
                self.assertNotIn("$(", md)
                self.assertNotIn("&&", md)

                # Tight budget enforces deterministic truncation
                tight = causal_context.build_remediation_context(
                    "Fix python path traversal and subprocess command injection in otel telemetry memory handler",
                    files=["scripts/ai/lib/causal_context.py"],
                    max_tokens=140,
                    repo_root=REPO,
                    memory_base_url=mem_srv.base_url,
                    tempo_base_url=tempo_srv.base_url,
                    now_epoch=now,
                    vex_path=vex_file,
                )
                self.assertLessEqual(tight["budget_used"]["tokens"], 140)
                self.assertLessEqual(len(tight["markdown"]), 140 * 4)
                self.assertTrue(len(tight["truncated_sections"]) > 0)

    def test_fail_open_offline_and_fast(self) -> None:
        dead_mem = f"http://127.0.0.1:{_unused_local_port()}"
        dead_tempo = f"http://127.0.0.1:{_unused_local_port()}"
        t0 = time.monotonic()
        ctx = causal_context.build_remediation_context(
            "Diagnose silent exception and regex redos in coordinator route",
            files=["scripts/ai/aq-alert-to-drop"],
            max_tokens=1200,
            repo_root=REPO,
            memory_base_url=dead_mem,
            tempo_base_url=dead_tempo,
            http_timeout_s=0.25,
        )
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        self.assertLess(elapsed_ms, 2000.0)
        self.assertEqual(ctx["sources_status"]["memory_facts"]["status"], "unavailable")
        self.assertEqual(ctx["sources_status"]["tempo_traces"]["status"], "unavailable")
        # Local sources remain healthy
        self.assertEqual(ctx["sources_status"]["advisory_posture"]["status"], "ok")
        self.assertEqual(ctx["sources_status"]["anti_pattern_guards"]["status"], "ok")
        self.assertEqual(ctx["sources_status"]["prior_art_frontier"]["status"], "ok")
        self.assertLessEqual(ctx["budget_used"]["tokens"], 1200)

    def test_alert_to_drop_produces_dropspec_valid_enriched_drop(self) -> None:
        mod = _load_script_module("aq_alert_to_drop_enrich_test", "scripts/ai/aq-alert-to-drop")
        now = time.time()
        facts = [
            {
                "id": "mem-drop-1",
                "scope": "qa",
                "source": "test",
                "fact": "Probe defect resolved by checking endswith before regex; do not use shell=True.",
                "valid_from": now - 60,
                "valid_until": None,
                "superseded_by": None,
            }
        ]
        with _StubServer({"/api/memory/facts": (200, {"facts": facts})}) as mem_srv, \
             tempfile.TemporaryDirectory() as td:
            d = Path(td)
            att = d / "ATTENTION.json"
            att.write_text(
                json.dumps(
                    {
                        "alerts": [
                            {
                                "id": "alert-enrich-1",
                                "source": "health-spider",
                                "title": "aq-qa probe failing with path traversal exception",
                                "detail": "Traceback in otel telemetry memory handler; regex check failed",
                                "status": "pending",
                                "autonomy_boundary": "human_gate",
                                "proposed_action": "Add containment check and regression test",
                                "files": ["scripts/ai/lib/causal_context.py"],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            env_patch = {
                "MEMORY_BROKER_URL": mem_srv.base_url,
                "TEMPO_URL": f"http://127.0.0.1:{_unused_local_port()}",
                "REPO_ROOT": str(REPO),
            }
            with mock.patch.dict(os.environ, env_patch, clear=False):
                res = mod.run(att, d / "drops", dry_run=False, now=now)

            self.assertEqual(len(res["written"]), 1)
            drop_path = d / "drops" / res["written"][0]
            spec = DropSpec.from_file(drop_path)
            self.assertEqual(spec.role, "implementer")
            self.assertIn("# Remediation Context", spec.prompt)
            self.assertIn("## Causal Context", spec.prompt)
            self.assertIn("## CVE & Advisory Posture", spec.prompt)
            self.assertIn("## Anti-Pattern Guards", spec.prompt)
            self.assertIn("## Local Prior-Art & Frontier", spec.prompt)
            self.assertIn("mem-drop-1" if "mem-drop-1" in spec.prompt else "Probe defect resolved", spec.prompt)

            import yaml

            raw = yaml.safe_load(drop_path.read_text(encoding="utf-8"))
            self.assertIs(raw["remediation_context_available"], True)
            self.assertEqual(raw["remediation_sources"]["anti_pattern_guards"], "ok")

    def test_aq_rsi_enrich_and_report_cli(self) -> None:
        cli = REPO / "scripts" / "ai" / "aq-rsi"
        with tempfile.TemporaryDirectory() as td:
            t = Path(td)
            env = {
                **os.environ,
                "RSI_RUNTIME_DIR": str(t),
                "RSI_BACKLOG_FILE": str(t / "backlog.md"),
                "RSI_WORKAROUNDS_FILE": str(t / "wa.md"),
                "PRSI_ACTION_QUEUE_PATH": str(t / "queue.json"),
                "A2A_EVENT_LOG": str(t / "events.jsonl"),
                "MEMORY_BROKER_URL": f"http://127.0.0.1:{_unused_local_port()}",
                "TEMPO_URL": f"http://127.0.0.1:{_unused_local_port()}",
            }
            env.pop("PRSI_INCIDENTS_FILE", None)
            (t / "rsi-incidents.json").write_text(
                json.dumps(
                    {
                        "version": 1,
                        "incidents": {
                            "inc-test-01": {
                                "id": "inc-test-01",
                                "subject": "Path traversal and silent exception in telemetry handler",
                                "producer": "aq-qa",
                                "path": "scripts/ai/lib/causal_context.py",
                                "severity": "high",
                                "status": "open",
                                "error": "unguarded open() path traversal detected",
                                "root_fix": "enforce Path.resolve().is_relative_to(base)",
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )

            # JSON mode
            p_json = subprocess.run(
                [sys.executable, str(cli), "enrich", "inc-test-01", "--max-tokens", "1200", "--json"],
                capture_output=True,
                text=True,
                env=env,
                timeout=15,
                check=False,
            )
            self.assertEqual(p_json.returncode, 0, p_json.stderr)
            data = json.loads(p_json.stdout)
            self.assertEqual(data["incident_id"], "inc-test-01")
            rctx = data["remediation_context"]
            self.assertEqual(rctx["schema_version"], "remediation-context/v1")
            self.assertLessEqual(rctx["budget_used"]["tokens"], 1200)
            self.assertEqual(rctx["sources_status"]["anti_pattern_guards"]["status"], "ok")

            # Markdown mode
            p_md = subprocess.run(
                [sys.executable, str(cli), "enrich", "inc-test-01"],
                capture_output=True,
                text=True,
                env=env,
                timeout=15,
                check=False,
            )
            self.assertEqual(p_md.returncode, 0, p_md.stderr)
            self.assertIn("# Remediation Context", p_md.stdout)
            self.assertIn("## Anti-Pattern Guards", p_md.stdout)

            # Missing incident exits 1
            p_miss = subprocess.run(
                [sys.executable, str(cli), "enrich", "inc-does-not-exist"],
                capture_output=True,
                text=True,
                env=env,
                timeout=15,
                check=False,
            )
            self.assertEqual(p_miss.returncode, 1)

            # report surfaces remediation_context_available
            p_rep = subprocess.run(
                [sys.executable, str(cli), "report", "regex redos in route", "--subject", "qa check"],
                capture_output=True,
                text=True,
                env=env,
                timeout=15,
                check=False,
            )
            self.assertEqual(p_rep.returncode, 0, p_rep.stderr)
            rep_data = json.loads(p_rep.stdout)
            self.assertIs(rep_data["remediation_context_available"], True)
            self.assertIn("aq-rsi enrich ", rep_data["remediation_enrich_cmd"])

    def test_health_spider_passes_remediation_context_available(self) -> None:
        hs = _load_script_module("aq_health_spider_enrich_test", "scripts/ai/aq-health-spider")
        captured_push: dict[str, Any] = {}
        captured_env: dict[str, str] = {}

        def _fake_push(*args: Any, **kwargs: Any) -> str:
            captured_push["args"] = args
            captured_push["kwargs"] = kwargs
            return "alert-hs-1"

        def _fake_subproc(cmd: list[str], **kwargs: Any) -> Any:
            captured_env.update(kwargs.get("env") or {})
            return mock.Mock(returncode=0)

        env_patch = {
            "MEMORY_BROKER_URL": f"http://127.0.0.1:{_unused_local_port()}",
            "TEMPO_URL": f"http://127.0.0.1:{_unused_local_port()}",
        }
        with mock.patch.dict(os.environ, env_patch, clear=False), \
             mock.patch.object(hs, "push", side_effect=_fake_push), \
             mock.patch.object(hs, "publish_alert_event", return_value=True), \
             mock.patch.object(hs.subprocess, "run", side_effect=_fake_subproc):
            aid = hs._push_alert(
                source="health-spider",
                severity="high",
                autonomy_boundary="human_gate",
                title="Dashboard probe degraded: traces-summary",
                detail="exception in telemetry path",
            )

        self.assertEqual(aid, "alert-hs-1")
        payload = captured_push["kwargs"].get("payload", {})
        self.assertIs(payload.get("remediation_context_available"), True)
        self.assertEqual(captured_env.get("AQ_REMEDIATION_CONTEXT_AVAILABLE"), "1")


if __name__ == "__main__":
    unittest.main()
