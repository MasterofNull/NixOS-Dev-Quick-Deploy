#!/usr/bin/env python3
"""Offline contract + adversarial tests for aq-live-oracle and aq-yield-report."""
from __future__ import annotations

import http.server
import importlib.machinery
import importlib.util
import json
import os
import tempfile
import threading
import unittest
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, rel: str):
    loader = importlib.machinery.SourceFileLoader(name, str(ROOT / rel))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


oracle = _load("aq_live_oracle", "scripts/testing/aq-live-oracle")
yld = _load("aq_yield_report", "scripts/ai/aq-yield-report")


class _Handler(http.server.BaseHTTPRequestHandler):
    routes: ClassVar[dict] = {}

    def do_GET(self):
        status, body = self.routes.get(self.path, (404, "{}"))
        self.send_response(status)
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, format: str, *args: object) -> None:
        pass


class OracleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def test_metric_value_cold_start_and_labels(self):
        self.assertEqual(oracle.metric_value("", "m"), 0.0)
        txt = 'm{local_port="2222"} 3\nm{local_port="22"} 5\n# m 99\nmx 7\n'
        self.assertEqual(oracle.metric_value(txt, "m", 'local_port="2222"'), 3.0)
        self.assertEqual(oracle.metric_value(txt, "m"), 8.0)

    def test_metric_value_garbage_ignored(self):
        self.assertEqual(oracle.metric_value('m{a="b"} notanumber\n', "m"), 0.0)

    def test_http_get_never_raises(self):
        self.assertEqual(oracle.http_get("http://127.0.0.1:1/x", timeout=1)[0], 0)
        self.assertEqual(oracle.http_get("not a url")[0], 0)

    def test_unauthorized_requires_exactly_401(self):
        _Handler.routes = {"/open": (200, "{}"), "/closed": (401, "{}")}
        self.assertTrue(oracle.probe_unauthorized(self.port, "/closed")[0])
        self.assertFalse(oracle.probe_unauthorized(self.port, "/open")[0])  # fail-open must FAIL
        self.assertFalse(oracle.probe_unauthorized(self.port, "/missing")[0])  # 404 is not 401

    def test_unreachable_service_fails(self):
        self.assertFalse(oracle.probe_unauthorized(1, "/x")[0])

    def test_health_pgvector_mismatch_fails(self):
        _Handler.routes = {"/health": (200, json.dumps({"status": "ok", "pgvector": "error: abi"}))}
        self.assertFalse(oracle.probe_health("aidb", self.port, oracle._aidb_check)[0])
        _Handler.routes = {"/health": (200, json.dumps({"status": "ok", "pgvector": "ok"}))}
        self.assertTrue(oracle.probe_health("aidb", self.port, oracle._aidb_check)[0])

    def test_health_non_json_and_non_200_fail(self):
        _Handler.routes = {"/health": (200, "<html>")}
        self.assertFalse(oracle.probe_health("x", self.port, oracle._status_ok)[0])
        _Handler.routes = {"/health": (503, "{}")}
        self.assertFalse(oracle.probe_health("x", self.port, oracle._status_ok)[0])
        _Handler.routes = {"/health": (200, "[1]")}
        self.assertFalse(oracle.probe_health("x", self.port, oracle._status_ok)[0])

    def test_status_ok_accepts_ok_and_healthy_only(self):
        self.assertIsNone(oracle._status_ok({"status": "healthy"}))
        self.assertIsNone(oracle._status_ok({"status": "OK"}))
        self.assertIsNotNone(oracle._status_ok({"status": "degraded"}))
        self.assertIsNotNone(oracle._status_ok({}))

    def test_traversal_leak_detected(self):
        path = "/api/aistack/agent-runs/..%2F..%2Fetc%2Fpasswd/guidance"
        os.environ["AQ_ORACLE_DASHBOARD_PORT"] = str(self.port)
        try:
            _Handler.routes = {path: (200, "root:x:0:0:")}
            self.assertFalse(oracle.probe_dashboard_traversal()[0])
            _Handler.routes = {path: (404, '{"detail":"Not Found"}')}
            self.assertTrue(oracle.probe_dashboard_traversal()[0])
        finally:
            del os.environ["AQ_ORACLE_DASHBOARD_PORT"]

    def test_stack_trace_and_5xx_detected(self):
        path = "/api/aistack/agent-runs/aq-oracle-nonexistent-run/guidance"
        os.environ["AQ_ORACLE_DASHBOARD_PORT"] = str(self.port)
        try:
            _Handler.routes = {path: (200, '{"e":"Traceback (most recent call last)"}')}
            self.assertFalse(oracle.probe_dashboard_missing_run()[0])
            _Handler.routes = {path: (500, "{}")}
            self.assertFalse(oracle.probe_dashboard_missing_run()[0])
            _Handler.routes = {path: (200, "not json")}
            self.assertFalse(oracle.probe_dashboard_missing_run()[0])
            _Handler.routes = {path: (200, '{"has_guidance": false}')}
            self.assertTrue(oracle.probe_dashboard_missing_run()[0])
        finally:
            del os.environ["AQ_ORACLE_DASHBOARD_PORT"]

    def test_crashing_probe_fails_and_empty_run_not_ok(self):
        def boom():
            raise RuntimeError("x")

        rep = oracle.run([("boom", boom), ("fine", lambda: (True, "ok"))])
        self.assertFalse(rep["ok"])
        self.assertIn("crashed", rep["probes"][0]["detail"])
        self.assertFalse(oracle.run([])["ok"])

    def test_only_filter_and_unknown_probe(self):
        rep = oracle.run([("a", lambda: (True, "")), ("b", lambda: (False, ""))], {"a"})
        self.assertTrue(rep["ok"])
        self.assertEqual(len(rep["probes"]), 1)
        self.assertEqual(oracle.main(["--only", "nope"]), 2)

    def test_probe_names_unique(self):
        names = [n for n, _ in oracle.build_probes()]
        self.assertEqual(len(names), len(set(names)))


class YieldTests(unittest.TestCase):
    @staticmethod
    def _row(i, status, agent="codex", model="m1", **kw):
        return {"id": f"r{i}", "agent": agent, "status": status, "model_effective": model,
                "created": "2026-12-20T00:00:00Z", **kw}

    def test_counts_and_null_tokens_not_zero(self):
        rows = [self._row(1, "done", output_bytes=10, tokens_in=100, tokens_out=50),
                self._row(2, "done", output_bytes=0),
                self._row(3, "failed"), self._row(4, "orphaned")]
        (g,) = yld.compute(rows)
        self.assertEqual((g["dispatches"], g["done"], g["verified"], g["abandoned"]), (4, 2, 1, 1))
        self.assertAlmostEqual(g["pass_rate"], 2 / 3, places=3)
        self.assertEqual(g["median_tokens"], 150)
        self.assertEqual((g["metered"], g["unmetered"]), (1, 2))

    def test_all_unmetered_median_is_none(self):
        (g,) = yld.compute([self._row(1, "done", output_bytes=5)])
        self.assertIsNone(g["median_tokens"])

    def test_abandoned_only_group_has_no_pass_rate(self):
        (g,) = yld.compute([self._row(1, "cancelled")])
        self.assertIsNone(g["pass_rate"])
        self.assertEqual(g["yield_score"], 0.0)

    def test_wilson_penalizes_small_samples(self):
        self.assertLess(yld.wilson_lower(3, 3), yld.wilson_lower(90, 100))
        self.assertEqual(yld.wilson_lower(0, 0), 0.0)
        self.assertGreaterEqual(yld.wilson_lower(0, 5), 0.0)

    def test_later_rows_override_and_junk_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "registry.jsonl"
            p.write_text('{"id":"a","agent":"x","status":"running"}\nnot json\n[1]\n{"no_id":1}\n'
                         '{"id":"a","status":"done","output_bytes":3}\n')
            rows = yld.load_rows(p)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["status"], rows[0]["agent"]), ("done", "x"))

    def test_since_and_role_filters(self):
        rows = [self._row(1, "done", role="review"), self._row(2, "done", role="implement")]
        now = datetime(2026, 12, 23, tzinfo=UTC)
        self.assertEqual(yld.compute(rows, role="review")[0]["dispatches"], 1)
        self.assertEqual(yld.compute(rows, since_days=1, now=now), [])
        self.assertEqual(yld.compute(rows, since_days=10, now=now)[0]["dispatches"], 2)

    def test_bool_and_negative_tokens_rejected(self):
        (g,) = yld.compute([self._row(1, "done", output_bytes=1, tokens_in=True, tokens_out=-5)])
        self.assertIsNone(g["median_tokens"])
        self.assertEqual(g["unmetered"], 1)

    def test_model_and_lane_fallbacks(self):
        self.assertEqual(yld.model_of({"model_effective": "unknown", "resolved_model": "r"}), "r")
        self.assertEqual(yld.model_of({}), "unknown")
        (g,) = yld.compute([self._row(1, "done", effective_lane="unknown", agent="gemini")])
        self.assertEqual(g["lane"], "gemini")

    def test_missing_registry_exit_2(self):
        self.assertEqual(yld.main(["--registry", "/nonexistent/registry.jsonl"]), 2)

    def test_table_renders_dashes_for_unmeasured(self):
        out = yld.render_table(yld.compute([self._row(1, "done", output_bytes=1)]))
        self.assertIn("--", out)


if __name__ == "__main__":
    unittest.main(verbosity=1)
