#!/usr/bin/env python3
"""Contract and unit tests for Tempo service graphs, Arize Phoenix OTLP dual-export,
the /api/observability/service-graph + /api/observability/trace-to-eval APIs, and
the 4-level interactive data-flow visualization map in the AI Command Center.
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT / "dashboard" / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from api.routes import observability as obs
from fastapi import HTTPException


def _make_fake_request(host: str = "127.0.0.1", api_key: str = "") -> types.SimpleNamespace:
    headers = {"X-API-Key": api_key} if api_key else {}
    return types.SimpleNamespace(
        client=types.SimpleNamespace(host=host),
        headers=headers,
    )


class ObservabilityServiceGraphApiTests(unittest.TestCase):
    def test_service_graph_aggregates_tempo_prometheus_and_health(self) -> None:
        fake_traces = {
            "status": "ok",
            "source": "tempo",
            "count": 2,
            "traces": [
                {
                    "trace_id": "0123456789abcdef0123456789abcdef",
                    "root_service": "hybrid-coordinator",
                    "root_name": "POST /chat/completions",
                    "duration_ms": 240,
                },
                {
                    "trace_id": "fedcba9876543210fedcba9876543210",
                    "root_service": "hybrid-coordinator",
                    "root_name": "POST /query/rag",
                    "duration_ms": 80,
                },
            ],
        }
        fake_prom = [
            {"client": "hybrid-coordinator", "server": "ai-litellm", "calls": 14, "failed": False},
            {"client": "hybrid-coordinator", "server": "qdrant", "calls": 9, "failed": True},
        ]
        fake_nats = {"status": "healthy", "in_msgs": 5, "out_msgs": 5}

        def fake_probe(sid: str, meta: dict[str, str], timeout: float) -> dict[str, object]:
            return {
                "id": sid,
                "label": meta["label"],
                "status": "healthy",
                "latency_ms": 4.2,
            }

        with (
            patch.object(obs, "_fetch_tempo_traces_sync", return_value=fake_traces),
            patch.object(obs, "_fetch_prometheus_service_graph_sync", return_value=fake_prom),
            patch.object(obs, "_fetch_nats_varz_sync", return_value=fake_nats),
            patch.object(obs, "_probe_http_sync", side_effect=fake_probe),
        ):
            result = asyncio.run(obs.get_observability_service_graph())

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["source"], "tempo+prometheus+health")
        self.assertIsInstance(result["nodes"], list)
        self.assertIsInstance(result["edges"], list)

        nodes_by_id = {n["id"]: n for n in result["nodes"]}
        for required_key in ("id", "label", "role", "status", "calls", "avg_ms", "error_count"):
            self.assertIn(required_key, nodes_by_id["hybrid-coordinator"])

        self.assertGreaterEqual(nodes_by_id["ai-litellm"]["calls"], 14)
        self.assertEqual(nodes_by_id["qdrant"]["error_count"], 9)
        self.assertEqual(nodes_by_id["qdrant"]["status"], "degraded")

        edges_by_pair = {(e["source"], e["target"]): e for e in result["edges"]}
        self.assertIn(("hybrid-coordinator", "ai-litellm"), edges_by_pair)
        llm_edge = edges_by_pair[("hybrid-coordinator", "ai-litellm")]
        self.assertGreaterEqual(llm_edge["calls"], 15)
        self.assertIn("0123456789abcdef0123456789abcdef", llm_edge["sample_trace_ids"])

    def test_service_graph_fail_open_never_leaks_raw_exception(self) -> None:
        internal_err = "internal-socket-error-xyz987"
        with (
            patch.object(obs, "_fetch_tempo_traces_sync", side_effect=RuntimeError(internal_err)),
            patch.object(obs, "_fetch_prometheus_service_graph_sync", side_effect=OSError(internal_err)),
            patch.object(obs, "_fetch_nats_varz_sync", side_effect=RuntimeError(internal_err)),
            patch.object(obs, "_probe_http_sync", side_effect=RuntimeError(internal_err)),
        ):
            result = asyncio.run(obs.get_observability_service_graph())

        serialized = json.dumps(result)
        self.assertNotIn(internal_err, serialized)
        self.assertEqual(result["status"], "unavailable")
        self.assertTrue(len(result["nodes"]) >= 6)
        self.assertTrue(len(result["edges"]) >= 1)


class TraceToEvalApiTests(unittest.TestCase):
    def test_valid_trace_to_eval_writes_sanitized_jsonl_with_0600(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            req = obs.TraceToEvalRequest(
                trace_id="0123456789abcdef0123456789abcdef",
                service="hybrid-coordinator",
                operation="POST /api/query",
                note="Slow RAG retrieval\nneeds regression check",
            )
            with patch.dict(os.environ, {"TRACE_EVAL_REPO_ROOT": tmpdir}):
                res = asyncio.run(obs.post_trace_to_eval(req, _make_fake_request("127.0.0.1")))  # type: ignore[arg-type]

            self.assertTrue(res["ok"])
            self.assertEqual(res["path"], ".agents/evals/trace-regression-cases.jsonl")
            self.assertEqual(res["trace_id"], "0123456789abcdef0123456789abcdef")

            out_file = Path(tmpdir) / ".agents" / "evals" / "trace-regression-cases.jsonl"
            self.assertTrue(out_file.exists())
            mode = stat.S_IMODE(out_file.stat().st_mode)
            self.assertEqual(mode, 0o600)

            lines = out_file.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            entry = json.loads(lines[0])
            self.assertEqual(entry["trace_id"], "0123456789abcdef0123456789abcdef")
            self.assertEqual(entry["service"], "hybrid-coordinator")
            self.assertEqual(entry["operation"], "POST /api/query")
            self.assertNotIn("\n", entry["note"])

    def test_trace_to_eval_uses_repo_root_without_trace_eval_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            req = obs.TraceToEvalRequest(
                trace_id="fedcba9876543210fedcba9876543210",
                service="dashboard",
                operation="GET /api/observability/service-graph",
                note="Production REPO_ROOT fallback check",
            )
            env_patch = {"REPO_ROOT": tmpdir}
            with patch.dict(os.environ, env_patch):
                os.environ.pop("TRACE_EVAL_REPO_ROOT", None)
                res = asyncio.run(obs.post_trace_to_eval(req, _make_fake_request("127.0.0.1")))  # type: ignore[arg-type]

            self.assertTrue(res["ok"])
            out_file = Path(tmpdir) / ".agents" / "evals" / "trace-regression-cases.jsonl"
            self.assertTrue(out_file.exists())
            entry = json.loads(out_file.read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(entry["trace_id"], "fedcba9876543210fedcba9876543210")

    def test_trace_to_eval_rejects_unauthorized_non_loopback(self) -> None:
        req = obs.TraceToEvalRequest(
            trace_id="0123456789abcdef0123456789abcdef",
            service="hybrid-coordinator",
            operation="GET /health",
        )
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(obs.post_trace_to_eval(req, _make_fake_request("192.0.2.55")))  # type: ignore[arg-type]
        self.assertEqual(ctx.exception.status_code, 403)

    def test_trace_to_eval_rejects_invalid_and_injection_payloads(self) -> None:
        bad_cases = [
            ("not-a-hex-trace-id!!", "hybrid-coordinator", "GET /query", ""),
            ("0123456789abcdef", "../etc/passwd", "GET /query", ""),
            ("0123456789abcdef", "hybrid-coordinator", "<script>alert(1)</script>", ""),
            ("0123456789abcdef", "hybrid-coordinator", "GET /query", "<script>evil()</script>"),
        ]
        for trace_id, service, operation, note in bad_cases:
            req = obs.TraceToEvalRequest(
                trace_id=trace_id,
                service=service,
                operation=operation,
                note=note,
            )
            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(obs.post_trace_to_eval(req, _make_fake_request("127.0.0.1")))  # type: ignore[arg-type]
            self.assertEqual(ctx.exception.status_code, 400, f"Expected 400 for {(trace_id, service, operation, note)}")


class FrontendAndNixContractTests(unittest.TestCase):
    def test_dashboard_js_syntax_and_safe_dom_construction(self) -> None:
        js_path = ROOT / "assets" / "dashboard.js"
        proc = subprocess.run(["node", "--check", str(js_path)], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)

        js_text = js_path.read_text(encoding="utf-8")
        for token in (
            "loadObservabilityServiceGraph",
            "renderDataFlowGraphSvg",
            "submitTraceToEval",
            "/observability/service-graph",
            "/observability/trace-to-eval",
            "+ Add to Eval Suite",
            'createElementNS(svgNs, "svg")',
        ):
            self.assertIn(token, js_text)

        # Ensure our new data-flow block uses zero innerHTML
        start_idx = js_text.index("const _obsDataFlowState")
        end_idx = js_text.index("async function loadObservabilityServiceGraph()") + 2400
        snippet = js_text[start_idx:end_idx]
        self.assertNotIn("innerHTML", snippet)

    def test_dashboard_html_has_unique_data_flow_ids(self) -> None:
        html_text = (ROOT / "dashboard.html").read_text(encoding="utf-8")
        for elem_id in (
            "section-data-flow-map",
            "obsDataFlowSvgWrap",
            "obsDataFlowBadge",
            "section-neural-data-flow-mirror",
            "neuralDataFlowSvgWrap",
            "neuralDataFlowBadge",
        ):
            self.assertEqual(html_text.count(f'id="{elem_id}"'), 1, f"Duplicate or missing id={elem_id}")

    def test_nix_tempo_metrics_generator_prometheus_and_phoenix_config(self) -> None:
        mon_text = (ROOT / "nix" / "modules" / "services" / "monitoring.nix").read_text(encoding="utf-8")
        self.assertIn("service_graphs:", mon_text)
        self.assertIn("span_metrics:", mon_text)
        self.assertIn("- service-graphs", mon_text)
        self.assertIn("- span-metrics", mon_text)
        self.assertIn("http://127.0.0.1:${toString mon.prometheusPort}/api/v1/write", mon_text)
        self.assertIn("--web.enable-remote-write-receiver", mon_text)

        mcp_text = (ROOT / "nix" / "modules" / "services" / "mcp-servers.nix").read_text(encoding="utf-8")
        self.assertIn("otlphttp/phoenix:", mcp_text)
        self.assertIn("${toString cfg.monitoring.tracing.phoenixPort}", mcp_text)
        self.assertIn("cfg.monitoring.tracing.phoenixEnable", mcp_text)
        # Ensure Phoenix exporter stays indented under `exporters:` (2 spaces after Nix '' strip) when enabled
        self.assertIn(r"\n  otlphttp/phoenix:\n    endpoint:", mcp_text)

        dash_nix = (ROOT / "nix" / "modules" / "services" / "command-center-dashboard.nix").read_text(encoding="utf-8")
        self.assertIn('"${dashboardRoot}/.agents/evals"', dash_nix)
        self.assertIn('d ${dashboardRoot}/.agents/evals 0750', dash_nix)

        opt_text = (ROOT / "nix" / "modules" / "core" / "options.nix").read_text(encoding="utf-8")
        self.assertIn("phoenixEnable = lib.mkOption", opt_text)
        self.assertIn("phoenixPort = lib.mkOption", opt_text)
        self.assertIn("phoenix = lib.mkOption", opt_text)


if __name__ == "__main__":
    unittest.main()
