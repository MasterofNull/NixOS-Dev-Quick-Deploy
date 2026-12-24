#!/usr/bin/env python3
"""Unit and live-probe tests for Unified LiteLLM Routing + W3C Traceparent headers."""
from __future__ import annotations

import json
import os
import re
import socket
import sys
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

REPO_ROOT = Path(__file__).resolve().parents[2]
SHARED_DIR = REPO_ROOT / "ai-stack" / "mcp-servers"
HYBRID_DIR = SHARED_DIR / "hybrid-coordinator"
CONTRACT_PATH = REPO_ROOT / "contracts" / "active-wiring-contract-v1.json"

for p in (str(SHARED_DIR), str(HYBRID_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from shared.llm_config import (  # noqa: E402
    _is_endpoint_reachable,
    build_trace_headers,
    resolve_llm_endpoint,
)

W3C_TRACEPARENT_RE = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-(0[01])$")


@contextmanager
def _temp_env(updates: dict[str, str | None]) -> Iterator[None]:
    saved = {k: os.environ.get(k) for k in updates}
    try:
        for k, v in updates.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _unused_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_build_trace_headers() -> None:
    headers = build_trace_headers()
    assert "traceparent" in headers
    assert "X-Ouros-Caller" in headers
    m = W3C_TRACEPARENT_RE.match(headers["traceparent"])
    assert m is not None, f"Invalid traceparent: {headers['traceparent']}"
    assert int(m.group(1), 16) != 0
    assert int(m.group(2), 16) != 0
    assert m.group(3) == "01"

    explicit_tid = "0123456789abcdef0123456789abcdef"
    explicit_pid = "fedcba9876543210"
    h2 = build_trace_headers(
        trace_id=explicit_tid,
        parent_id=explicit_pid,
        caller="hybrid-coordinator",
        sampled=False,
        extra_headers={"X-Custom": "1"},
    )
    assert h2["traceparent"] == f"00-{explicit_tid}-{explicit_pid}-00"
    assert h2["X-Ouros-Caller"] == "hybrid-coordinator"
    assert h2["X-Custom"] == "1"

    # Invalid / all-zero trace_id must be replaced with a fresh valid W3C trace_id.
    h3 = build_trace_headers(trace_id="0" * 32)
    m3 = W3C_TRACEPARENT_RE.match(h3["traceparent"])
    assert m3 is not None and m3.group(1) != "0" * 32

    h4 = build_trace_headers(trace_id="not-a-valid-hex-id")
    assert W3C_TRACEPARENT_RE.match(h4["traceparent"]) is not None


def test_resolve_llm_endpoint_and_fallback() -> None:
    dead_port = _unused_loopback_port()
    dead_litellm = f"http://127.0.0.1:{dead_port}"
    fallback_llama = "http://127.0.0.1:8080"

    # 1. Explicit disable via USE_LITELLM_ROUTING=0 always selects LLAMA_URL.
    with _temp_env({
        "USE_LITELLM_ROUTING": "0",
        "LITELLM_URL": "http://127.0.0.1:4000",
        "LLAMA_URL": fallback_llama,
    }):
        assert resolve_llm_endpoint(check_reachable=False) == fallback_llama

    # 2. Enabled with check_reachable=False selects LITELLM_URL.
    with _temp_env({
        "USE_LITELLM_ROUTING": "1",
        "LITELLM_URL": "http://127.0.0.1:4000/",
        "LLAMA_URL": fallback_llama,
    }):
        assert resolve_llm_endpoint(check_reachable=False) == "http://127.0.0.1:4000"

    # 3. Unreachable LiteLLM safely falls back to LLAMA_URL.
    with _temp_env({
        "USE_LITELLM_ROUTING": "1",
        "LITELLM_URL": dead_litellm,
        "LLAMA_URL": fallback_llama,
    }):
        assert resolve_llm_endpoint(check_reachable=True, timeout=0.2) == fallback_llama

    # 4. Reachable loopback listener selects LiteLLM.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        live_port = srv.getsockname()[1]
        live_url = f"http://127.0.0.1:{live_port}"
        with _temp_env({
            "USE_LITELLM_ROUTING": "1",
            "LITELLM_URL": live_url,
            "LLAMA_URL": fallback_llama,
        }):
            assert resolve_llm_endpoint(check_reachable=True, timeout=0.5) == live_url


def test_hybrid_coordinator_config_wiring() -> None:
    with _temp_env({
        "AI_STRICT_ENV": "false",
        "LITELLM_URL": "http://127.0.0.1:4000",
        "OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:4318/v1/traces",
    }):
        import config as hybrid_config  # type: ignore[import-not-found]

        assert hasattr(hybrid_config.Config, "LITELLM_URL")
        assert hasattr(hybrid_config.Config, "OTEL_EXPORTER_OTLP_ENDPOINT")
        assert hybrid_config.Config.LITELLM_URL.startswith("http://127.0.0.1:")
        assert "/v1/traces" in hybrid_config.Config.OTEL_EXPORTER_OTLP_ENDPOINT


def test_active_wiring_contract_litellm_entry() -> None:
    data = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    examples = data.get("examples", [])
    litellm_entries = [e for e in examples if isinstance(e, dict) and e.get("producer") == "ai-litellm"]
    assert litellm_entries, "Missing ai-litellm entry in contracts/active-wiring-contract-v1.json"
    entry = litellm_entries[0]
    callers = entry.get("active_callers", [])
    assert any("llm_config.py" in c for c in callers)
    assert any("hybrid-coordinator" in c for c in callers)
    proof = entry.get("live_traffic_proof", {})
    assert "/v1/models" in proof.get("command_or_endpoint", "")
    assert "/v1/chat/completions" in proof.get("command_or_endpoint", "")


def test_live_litellm_probes() -> None:
    base = os.environ.get("LITELLM_URL", "http://127.0.0.1:4000").rstrip("/")
    if not _is_endpoint_reachable(base, timeout=0.5):
        print(f"SKIP [live]: {base} not reachable")
        return

    trace_headers = build_trace_headers(caller="test-litellm-routing")

    # Probe 1: /health/liveliness
    req_live = urllib.request.Request(f"{base}/health/liveliness", headers=trace_headers)
    with urllib.request.urlopen(req_live, timeout=3.0) as resp:
        body = resp.read().decode("utf-8", errors="replace").strip()
        assert resp.status == 200, f"Expected 200 from /health/liveliness, got {resp.status}"
        assert "alive" in body.lower(), f"Unexpected liveliness body: {body!r}"
        print(f"LIVE PASS: GET {base}/health/liveliness -> {resp.status} {body}")

    # Probe 2: /v1/models (authenticated if key available, otherwise verify 401 auth gate)
    models_headers = dict(trace_headers)
    api_key = (os.environ.get("LITELLM_API_KEY") or os.environ.get("LITELLM_MASTER_KEY") or "").strip()
    if api_key:
        models_headers["Authorization"] = f"Bearer {api_key}"

    req_models = urllib.request.Request(f"{base}/v1/models", headers=models_headers)
    try:
        with urllib.request.urlopen(req_models, timeout=3.0) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            assert resp.status == 200
            assert isinstance(payload.get("data"), list)
            print(f"LIVE PASS: GET {base}/v1/models -> 200 ({len(payload['data'])} models)")
    except urllib.error.HTTPError as exc:
        if exc.code == 401 and not api_key:
            print(f"LIVE PASS: GET {base}/v1/models -> 401 auth-gated (master key required)")
        else:
            raise


def main() -> int:
    test_build_trace_headers()
    test_resolve_llm_endpoint_and_fallback()
    test_hybrid_coordinator_config_wiring()
    test_active_wiring_contract_litellm_entry()
    test_live_litellm_probes()
    print("PASS: test-litellm-routing.py all unit and live checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
