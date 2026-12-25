#!/usr/bin/env python3
"""Unit & integration tests for Milestone B: Unified Causal Context Packet (aq-context-packet v2).

Covers:
- Strict <= 2000-token (<= 8000-char) budget enforcement and tight-cap deterministic truncation.
- Fail-open behavior when Tempo and MemoryBroker are offline (honest sources_status).
- Bi-temporal filtering of MemoryBroker facts (drops expired & superseded, keeps active).
- Live Tempo trace ingestion and error prioritization.
- Beads ready-queue + active claims + config/ci-checks.json owning test mapping + git log.
- Path-traversal rejection on files (library, CLI, and FastAPI route).
- CLI --task --json and --markdown (plus legacy v1 file/symbol compatibility).
- Active callers: dispatch.build_causal_packet_prompt(), aq-workspace context,
  and FastAPI GET /api/observability/causal-packet (TestClient + bare-runner async fallback).
"""
from __future__ import annotations

import asyncio
import http.server
import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
LIB_DIR = REPO / "scripts" / "ai" / "lib"
TOOL = REPO / "scripts" / "ai" / "aq-context-packet"
WORKSPACE = REPO / "scripts" / "ai" / "aq-workspace"

if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import causal_context
import dispatch


def _unused_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _StubServer:
    """Minimal loopback HTTP server returning canned JSON per path prefix."""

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


class CausalContextPacketTests(unittest.TestCase):
    def test_budget_enforcement_default_and_tight_cap(self) -> None:
        now = time.time()
        huge_facts = [
            {
                "id": f"fact-{i}",
                "scope": "architecture",
                "source": "test",
                "fact": f"Important causal architectural invariant #{i}: " + ("x" * 200),
                "event_time": "2026-12-24T20:00:00Z",
                "valid_from": now - 3600,
                "valid_until": None,
                "superseded_by": None,
            }
            for i in range(8)
        ]
        huge_traces = [
            {
                "traceID": f"{i:032x}",
                "rootServiceName": "hybrid-coordinator",
                "rootTraceName": f"POST /api/workflow/run-{i} error timeout",
                "durationMs": 2500 + i * 100,
            }
            for i in range(5)
        ]
        with _StubServer({"/api/memory/facts": (200, {"facts": huge_facts})}) as mem_srv, \
             _StubServer({"/api/search": (200, {"traces": huge_traces})}) as tempo_srv:
            # Default 2000-token cap
            pkt = causal_context.build_causal_context_packet(
                "diagnose hybrid-coordinator causal context packet timeout",
                ["scripts/ai/aq-context-packet", "scripts/ai/lib/causal_context.py"],
                max_tokens=2000,
                repo_root=REPO,
                memory_base_url=mem_srv.base_url,
                tempo_base_url=tempo_srv.base_url,
                now_epoch=now,
            )
            self.assertEqual(pkt["schema_version"], "causal-context-packet/v2")
            self.assertLessEqual(pkt["budget_used"]["tokens"], 2000)
            self.assertLessEqual(pkt["budget_used"]["chars"], 8000)
            self.assertLessEqual(len(pkt["markdown"]), 8000)
            self.assertEqual(pkt["sources_status"]["memory_facts"]["status"], "ok")
            self.assertEqual(pkt["sources_status"]["tempo_traces"]["status"], "ok")

            # Tight 120-token cap forces deterministic truncation
            tight = causal_context.build_causal_context_packet(
                "diagnose hybrid-coordinator causal context packet timeout",
                ["scripts/ai/aq-context-packet", "scripts/ai/lib/causal_context.py"],
                max_tokens=120,
                repo_root=REPO,
                memory_base_url=mem_srv.base_url,
                tempo_base_url=tempo_srv.base_url,
                now_epoch=now,
            )
            self.assertLessEqual(tight["budget_used"]["tokens"], 120)
            self.assertLessEqual(tight["budget_used"]["chars"], 480)
            self.assertLessEqual(len(tight["markdown"]), 480)
            self.assertTrue(len(tight["truncated_sections"]) > 0)

    def test_fail_open_when_memory_and_tempo_offline(self) -> None:
        dead_mem = f"http://127.0.0.1:{_unused_local_port()}"
        dead_tempo = f"http://127.0.0.1:{_unused_local_port()}"
        pkt = causal_context.build_causal_context_packet(
            "verify offline resilience for causal context",
            ["scripts/ai/aq-context-packet"],
            max_tokens=2000,
            repo_root=REPO,
            memory_base_url=dead_mem,
            tempo_base_url=dead_tempo,
            http_timeout_s=0.5,
        )
        self.assertEqual(pkt["sources_status"]["memory_facts"]["status"], "unavailable")
        self.assertEqual(pkt["sources_status"]["tempo_traces"]["status"], "unavailable")
        self.assertEqual(pkt["sections"]["memory_facts"], [])
        self.assertEqual(pkt["sections"]["tempo_traces"], [])
        # Local sources still succeed
        self.assertEqual(pkt["sources_status"]["code_ownership"]["status"], "ok")
        self.assertIn("memory_facts=unavailable", pkt["markdown"])
        self.assertIn("tempo_traces=unavailable", pkt["markdown"])

    def test_bitemporal_memory_filters_expired_and_superseded(self) -> None:
        now = 1_800_000_000.0
        facts = [
            {
                "id": "active-1",
                "scope": "memory",
                "source": "test",
                "fact": "Active causal fact about context packets.",
                "valid_from": now - 100,
                "valid_until": None,
                "superseded_by": None,
            },
            {
                "id": "expired-1",
                "scope": "memory",
                "source": "test",
                "fact": "Expired fact that must be excluded.",
                "valid_from": now - 1000,
                "valid_until": now - 10,
                "superseded_by": None,
            },
            {
                "id": "superseded-1",
                "scope": "memory",
                "source": "test",
                "fact": "Superseded fact that must be excluded.",
                "valid_from": now - 500,
                "valid_until": None,
                "superseded_by": "active-1",
            },
            {
                "id": "active-future-expiry",
                "scope": "memory",
                "source": "test",
                "fact": "Valid until tomorrow.",
                "valid_from": now - 50,
                "valid_until": now + 86400,
                "superseded_by": None,
            },
        ]
        dead_tempo = f"http://127.0.0.1:{_unused_local_port()}"
        with _StubServer({"/api/memory/facts": (200, {"facts": facts})}) as mem_srv:
            pkt = causal_context.build_causal_context_packet(
                "context packets memory",
                [],
                repo_root=REPO,
                memory_base_url=mem_srv.base_url,
                tempo_base_url=dead_tempo,
                http_timeout_s=0.5,
                now_epoch=now,
            )
            ids = [f["id"] for f in pkt["sections"]["memory_facts"]]
            self.assertEqual(set(ids), {"active-1", "active-future-expiry"})
            self.assertEqual(pkt["sources_status"]["memory_facts"]["filtered_out"], 2)

    def test_beads_ready_queue_and_ci_checks_ownership(self) -> None:
        dead_mem = f"http://127.0.0.1:{_unused_local_port()}"
        dead_tempo = f"http://127.0.0.1:{_unused_local_port()}"
        pkt = causal_context.build_causal_context_packet(
            "update aq-context-packet and dev_tracker",
            ["scripts/ai/aq-context-packet", "scripts/ai/lib/dev_tracker.py"],
            repo_root=REPO,
            memory_base_url=dead_mem,
            tempo_base_url=dead_tempo,
            http_timeout_s=0.5,
        )
        self.assertEqual(pkt["sources_status"]["beads"]["status"], "ok")
        self.assertEqual(pkt["sources_status"]["code_ownership"]["status"], "ok")
        check_ids = {c["id"] for c in pkt["sections"]["code_ownership"]["owning_checks"]}
        self.assertTrue(
            bool(check_ids & {"tests-aq", "tests-context", "tests-misc-s-z"}),
            f"expected owning test group in {check_ids}",
        )
        self.assertTrue(len(pkt["sections"]["code_ownership"]["recent_commits"]) >= 1)

    def test_path_traversal_rejected(self) -> None:
        for bad in ("../etc/passwd", "/etc/passwd", "scripts/../../etc/shadow", "a\x00b.py", "-rf"):
            with self.assertRaises(ValueError, msg=f"expected ValueError for {bad!r}"):
                causal_context.validate_repo_files([bad], REPO)

        # CLI also rejects traversal with non-zero exit
        proc = subprocess.run(
            [sys.executable, str(TOOL), "--task", "test traversal", "--files", "../etc/passwd", "--json"],
            capture_output=True,
            text=True,
            cwd=REPO,
            timeout=15,
            check=False,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("invalid input", proc.stderr.lower())

    def test_cli_json_and_markdown_modes(self) -> None:
        env = {
            **os.environ,
            "MEMORY_BROKER_URL": f"http://127.0.0.1:{_unused_local_port()}",
            "TEMPO_URL": f"http://127.0.0.1:{_unused_local_port()}",
        }
        p_json = subprocess.run(
            [
                sys.executable,
                str(TOOL),
                "--task",
                "verify causal context cli",
                "--files",
                "scripts/ai/aq-context-packet",
                "--max-tokens",
                "1500",
                "--json",
            ],
            capture_output=True,
            text=True,
            cwd=REPO,
            env=env,
            timeout=20,
            check=False,
        )
        self.assertEqual(p_json.returncode, 0, p_json.stderr)
        data = json.loads(p_json.stdout)
        self.assertEqual(data["schema_version"], "causal-context-packet/v2")
        self.assertLessEqual(data["budget_used"]["tokens"], 1500)

        p_md = subprocess.run(
            [
                sys.executable,
                str(TOOL),
                "--task",
                "verify causal context cli",
                "--files",
                "scripts/ai/aq-context-packet",
                "--markdown",
            ],
            capture_output=True,
            text=True,
            cwd=REPO,
            env=env,
            timeout=20,
            check=False,
        )
        self.assertEqual(p_md.returncode, 0, p_md.stderr)
        self.assertIn("# Causal Context Packet (v2)", p_md.stdout)
        self.assertIn("verify causal context cli", p_md.stdout)

    def test_active_callers_dispatch_and_workspace(self) -> None:
        # 1. dispatch.build_causal_packet_prompt()
        old_mem = os.environ.get("MEMORY_BROKER_URL")
        old_tempo = os.environ.get("TEMPO_URL")
        os.environ["MEMORY_BROKER_URL"] = f"http://127.0.0.1:{_unused_local_port()}"
        os.environ["TEMPO_URL"] = f"http://127.0.0.1:{_unused_local_port()}"
        try:
            block = dispatch.build_causal_packet_prompt(
                "check dispatch causal helper",
                files=["scripts/ai/lib/dispatch.py"],
                max_tokens=800,
            )
        finally:
            if old_mem is None:
                os.environ.pop("MEMORY_BROKER_URL", None)
            else:
                os.environ["MEMORY_BROKER_URL"] = old_mem
            if old_tempo is None:
                os.environ.pop("TEMPO_URL", None)
            else:
                os.environ["TEMPO_URL"] = old_tempo

        self.assertIn("<causal-context-packet>", block)
        self.assertIn("</causal-context-packet>", block)
        self.assertLessEqual(causal_context.estimate_tokens(block), 850)

        # 2. aq-workspace context subcommand
        env = {
            **os.environ,
            "MEMORY_BROKER_URL": f"http://127.0.0.1:{_unused_local_port()}",
            "TEMPO_URL": f"http://127.0.0.1:{_unused_local_port()}",
        }
        p_ws = subprocess.run(
            ["bash", str(WORKSPACE), "context", "--task", "workspace context smoke", "--json"],
            capture_output=True,
            text=True,
            cwd=REPO,
            env=env,
            timeout=20,
            check=False,
        )
        self.assertEqual(p_ws.returncode, 0, p_ws.stderr)
        ws_data = json.loads(p_ws.stdout)
        self.assertEqual(ws_data["schema_version"], "causal-context-packet/v2")

    def _load_observability_module(self):
        backend_dir = REPO / "dashboard" / "backend"
        if str(backend_dir) not in sys.path:
            sys.path.insert(0, str(backend_dir))
        spec = importlib.util.spec_from_file_location(
            "observability_route_test",
            backend_dir / "api" / "routes" / "observability.py",
        )
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_fastapi_observability_causal_packet_route(self) -> None:
        old_mem = os.environ.get("MEMORY_BROKER_URL")
        old_tempo = os.environ.get("TEMPO_URL")
        os.environ["MEMORY_BROKER_URL"] = f"http://127.0.0.1:{_unused_local_port()}"
        os.environ["TEMPO_URL"] = f"http://127.0.0.1:{_unused_local_port()}"
        try:
            try:
                from fastapi import FastAPI
                from fastapi.testclient import TestClient
            except ImportError:
                self._run_direct_route_fallback()
                return

            obs = self._load_observability_module()
            app = FastAPI()
            app.include_router(obs.router, prefix="/api")
            client = TestClient(app)

            r_ok = client.get(
                "/api/observability/causal-packet",
                params={"task": "inspect observability route", "files": "scripts/ai/aq-context-packet"},
            )
            self.assertEqual(r_ok.status_code, 200, r_ok.text)
            body = r_ok.json()
            self.assertEqual(body["schema_version"], "causal-context-packet/v2")
            self.assertLessEqual(body["budget_used"]["tokens"], 2000)

            r_bad = client.get(
                "/api/observability/causal-packet",
                params={"task": "traversal probe", "files": "../../etc/passwd"},
            )
            self.assertEqual(r_bad.status_code, 400)
            self.assertNotIn("Traceback", r_bad.text)
            self.assertNotIn("/etc/passwd", r_bad.text)
        finally:
            if old_mem is None:
                os.environ.pop("MEMORY_BROKER_URL", None)
            else:
                os.environ["MEMORY_BROKER_URL"] = old_mem
            if old_tempo is None:
                os.environ.pop("TEMPO_URL", None)
            else:
                os.environ["TEMPO_URL"] = old_tempo

    def _run_direct_route_fallback(self) -> None:
        """Fallback for bare CI Python runners without fastapi installed."""
        # Stub minimal fastapi symbols so observability.py can be imported and invoked
        class _FakeHTTPException(Exception):
            def __init__(self, status_code: int, detail: str = "") -> None:
                super().__init__(detail)
                self.status_code = status_code
                self.detail = detail

        class _FakeRouter:
            def get(self, *_args: Any, **_kwargs: Any):
                return lambda fn: fn

        fake_fastapi = types.ModuleType("fastapi")
        fake_fastapi.APIRouter = _FakeRouter  # type: ignore[attr-defined]
        fake_fastapi.HTTPException = _FakeHTTPException  # type: ignore[attr-defined]
        fake_fastapi.Query = lambda default=None, **_kw: default  # type: ignore[attr-defined]

        prev = sys.modules.get("fastapi")
        sys.modules["fastapi"] = fake_fastapi
        try:
            obs = self._load_observability_module()
            res = asyncio.run(
                obs.get_causal_context_packet(
                    task="inspect observability route",
                    files="scripts/ai/aq-context-packet",
                    max_tokens=2000,
                )
            )
            self.assertEqual(res["schema_version"], "causal-context-packet/v2")
            self.assertLessEqual(res["budget_used"]["tokens"], 2000)

            with self.assertRaises(_FakeHTTPException) as ctx:
                asyncio.run(
                    obs.get_causal_context_packet(
                        task="traversal probe",
                        files="../../etc/passwd",
                        max_tokens=2000,
                    )
                )
            self.assertEqual(ctx.exception.status_code, 400)
        finally:
            if prev is None:
                sys.modules.pop("fastapi", None)
            else:
                sys.modules["fastapi"] = prev


    def test_resolve_default_repo_root_prefers_repo_root_over_nix_store(self) -> None:
        from unittest import mock

        # 1. REPO_ROOT pointing to a real checkout wins even when cwd is outside the repo
        #    and __file__ appears to live inside /nix/store.
        tmp_dir = Path(tempfile.gettempdir())
        with mock.patch.dict(os.environ, {"REPO_ROOT": str(REPO)}, clear=False), \
             mock.patch.object(causal_context, "__file__", "/nix/store/fake-ouros-assets/bin/lib/causal_context.py"), \
             mock.patch.object(Path, "cwd", return_value=tmp_dir):
            self.assertEqual(causal_context._resolve_default_repo_root(), REPO.resolve())

        # 2. A /nix/store REPO_ROOT is rejected and cwd walk-up resolves the real repo root.
        with mock.patch.dict(os.environ, {"REPO_ROOT": "/nix/store"}, clear=False), \
             mock.patch.object(causal_context, "__file__", "/nix/store/fake-ouros-assets/bin/lib/causal_context.py"), \
             mock.patch.object(Path, "cwd", return_value=REPO / "scripts" / "ai"):
            self.assertEqual(causal_context._resolve_default_repo_root(), REPO.resolve())

    def test_observability_causal_packet_respects_repo_root_env(self) -> None:
        from unittest import mock

        old_mem = os.environ.get("MEMORY_BROKER_URL")
        old_tempo = os.environ.get("TEMPO_URL")
        old_repo = os.environ.get("REPO_ROOT")
        os.environ["MEMORY_BROKER_URL"] = f"http://127.0.0.1:{_unused_local_port()}"
        os.environ["TEMPO_URL"] = f"http://127.0.0.1:{_unused_local_port()}"
        os.environ["REPO_ROOT"] = str(REPO)
        try:
            try:
                from fastapi import FastAPI
                from fastapi.testclient import TestClient
            except ImportError:
                self._run_direct_route_fallback()
                return

            obs = self._load_observability_module()
            tmp_dir = Path(tempfile.gettempdir())
            with mock.patch.object(
                obs,
                "__file__",
                "/nix/store/fake-aq-dashboard-src/dashboard/backend/api/routes/observability.py",
            ), mock.patch.object(Path, "cwd", return_value=tmp_dir):
                self.assertEqual(obs._resolve_causal_repo_root(), REPO.resolve())
                app = FastAPI()
                app.include_router(obs.router, prefix="/api")
                client = TestClient(app)
                resp = client.get(
                    "/api/observability/causal-packet",
                    params={"task": "live check", "files": "scripts/ai/aq-context-packet"},
                )
                self.assertEqual(resp.status_code, 200, resp.text)
                body = resp.json()
                self.assertEqual(body["schema_version"], "causal-context-packet/v2")
                self.assertEqual(body["files"], ["scripts/ai/aq-context-packet"])
                self.assertEqual(body["sources_status"]["code_ownership"]["status"], "ok")
        finally:
            if old_mem is None:
                os.environ.pop("MEMORY_BROKER_URL", None)
            else:
                os.environ["MEMORY_BROKER_URL"] = old_mem
            if old_tempo is None:
                os.environ.pop("TEMPO_URL", None)
            else:
                os.environ["TEMPO_URL"] = old_tempo
            if old_repo is None:
                os.environ.pop("REPO_ROOT", None)
            else:
                os.environ["REPO_ROOT"] = old_repo


if __name__ == "__main__":
    unittest.main()
