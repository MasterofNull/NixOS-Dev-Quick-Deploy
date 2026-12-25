#!/usr/bin/env python3
"""
Tests for scripts/data/aq-qdrant-optimize.

Exercises audit --json, apply --dry-run --json, and apply against an in-process
mock Qdrant HTTP server to verify:
  - exact Qdrant PATCH /collections/<name> payload for int8 scalar quantization
  - min-points filtering
  - scratch collection reporting and default exclusion from quantization
  - idempotency (second apply issues zero PATCH requests)
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "data" / "aq-qdrant-optimize"

EXPECTED_PATCH_PAYLOAD = {
    "quantization_config": {
        "scalar": {
            "type": "int8",
            "quantile": 0.99,
            "always_ram": True,
        }
    }
}


def _initial_collections() -> dict[str, dict[str, Any]]:
    return {
        "codebase-context": {
            "status": "green",
            "points_count": 10000,
            "config": {
                "params": {"vectors": {"size": 1024, "distance": "Cosine"}},
                "quantization_config": None,
            },
        },
        "named-vectors-col": {
            "status": "green",
            "points_count": 500,
            "config": {
                "params": {
                    "vectors": {
                        "dense": {"size": 768, "distance": "Cosine"},
                        "title": {"size": 256, "distance": "Cosine"},
                    }
                },
                "quantization_config": None,
            },
        },
        "already-quantized": {
            "status": "green",
            "points_count": 2000,
            "config": {
                "params": {"vectors": {"size": 1024, "distance": "Cosine"}},
                "quantization_config": {
                    "scalar": {"type": "int8", "quantile": 0.99, "always_ram": True}
                },
            },
        },
        "tiny-collection": {
            "status": "green",
            "points_count": 25,
            "config": {
                "params": {"vectors": {"size": 1024, "distance": "Cosine"}},
                "quantization_config": None,
            },
        },
        "agent-ctx-local-20261224-orphan": {
            "status": "green",
            "points_count": 300,
            "config": {
                "params": {"vectors": {"size": 1024, "distance": "Cosine"}},
                "quantization_config": None,
            },
        },
    }


class MockQdrantServer:
    def __init__(self) -> None:
        self.collections: dict[str, dict[str, Any]] = copy.deepcopy(_initial_collections())
        self.patch_calls: list[tuple[str, dict[str, Any]]] = []
        server_ref = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send_json(self, status: int, body: dict[str, Any]) -> None:
                raw = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                if self.path == "/collections":
                    cols = [{"name": k} for k in sorted(server_ref.collections)]
                    self._send_json(200, {"result": {"collections": cols}, "status": "ok"})
                    return
                if self.path.startswith("/collections/"):
                    name = self.path.split("/collections/", 1)[1]
                    if name in server_ref.collections:
                        self._send_json(
                            200,
                            {"result": server_ref.collections[name], "status": "ok"},
                        )
                        return
                self._send_json(404, {"status": {"error": "not found"}})

            def do_PATCH(self) -> None:
                if self.path.startswith("/collections/"):
                    name = self.path.split("/collections/", 1)[1]
                    if name in server_ref.collections:
                        length = int(self.headers.get("Content-Length", "0"))
                        raw = self.rfile.read(length).decode("utf-8")
                        payload = json.loads(raw)
                        server_ref.patch_calls.append((name, payload))
                        if "quantization_config" in payload:
                            server_ref.collections[name]["config"]["quantization_config"] = (
                                payload["quantization_config"]
                            )
                        self._send_json(200, {"result": True, "status": "ok"})
                        return
                self._send_json(404, {"status": {"error": "not found"}})

        self._httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._httpd.server_port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def __enter__(self) -> MockQdrantServer:
        self._thread.start()
        return self

    def __exit__(self, *args: object) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


class TestQdrantOptimize(unittest.TestCase):
    def test_audit_json_reports_quantization_ram_and_scratch(self) -> None:
        with MockQdrantServer() as srv:
            proc = _run_cli("audit", "--url", srv.url, "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)

            self.assertEqual(data["collections_total"], 5)
            self.assertEqual(data["quantized_count"], 1)
            self.assertEqual(data["unquantized_count"], 4)
            self.assertEqual(data["total_points"], 12825)
            self.assertEqual(data["scratch_collections_count"], 1)
            self.assertEqual(
                data["scratch_collections"][0]["name"],
                "agent-ctx-local-20261224-orphan",
            )
            self.assertEqual(data["scratch_gc_delegate"], "scripts/ai/qdrant-scratch-gc.py")
            # Every collection has 1024 total dims (named-vectors-col is 768+256=1024).
            self.assertGreater(data["estimated_float32_mb"], data["estimated_int8_mb"])
            self.assertGreater(data["estimated_savings_mb"], 0.0)
            self.assertEqual(srv.patch_calls, [])

    def test_apply_dry_run_makes_no_mutations(self) -> None:
        with MockQdrantServer() as srv:
            proc = _run_cli("apply", "--url", srv.url, "--min-points", "100", "--dry-run", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)

            self.assertTrue(data["dry_run"])
            self.assertEqual(data["applied_count"], 0)
            self.assertEqual(data["would_apply_count"], 2)
            planned_names = {item["name"] for item in data["would_apply"]}
            self.assertEqual(planned_names, {"codebase-context", "named-vectors-col"})
            for item in data["would_apply"]:
                self.assertEqual(item["payload"], EXPECTED_PATCH_PAYLOAD)

            skip_reasons = {item["name"]: item["reason"] for item in data["skipped"]}
            self.assertEqual(
                skip_reasons,
                {
                    "already-quantized": "already_quantized",
                    "tiny-collection": "below_min_points",
                    "agent-ctx-local-20261224-orphan": "scratch_collection",
                },
            )
            self.assertEqual(srv.patch_calls, [])

    def test_apply_patches_exact_payload_and_is_idempotent(self) -> None:
        with MockQdrantServer() as srv:
            first = _run_cli("apply", "--url", srv.url, "--min-points", "100", "--json")
            self.assertEqual(first.returncode, 0, first.stderr)
            first_data = json.loads(first.stdout)

            self.assertFalse(first_data["dry_run"])
            self.assertEqual(first_data["applied_count"], 2)
            self.assertEqual(len(srv.patch_calls), 2)
            patched_by_name = dict(srv.patch_calls)
            self.assertEqual(set(patched_by_name), {"codebase-context", "named-vectors-col"})
            for payload in patched_by_name.values():
                self.assertEqual(payload, EXPECTED_PATCH_PAYLOAD)

            # Second apply must be a no-op (idempotent).
            second = _run_cli("apply", "--url", srv.url, "--min-points", "100", "--json")
            self.assertEqual(second.returncode, 0, second.stderr)
            second_data = json.loads(second.stdout)

            self.assertEqual(second_data["applied_count"], 0)
            self.assertEqual(len(srv.patch_calls), 2)
            second_reasons = {item["name"]: item["reason"] for item in second_data["skipped"]}
            self.assertEqual(second_reasons["codebase-context"], "already_quantized")
            self.assertEqual(second_reasons["named-vectors-col"], "already_quantized")
            self.assertEqual(second_reasons["already-quantized"], "already_quantized")


if __name__ == "__main__":
    unittest.main()
