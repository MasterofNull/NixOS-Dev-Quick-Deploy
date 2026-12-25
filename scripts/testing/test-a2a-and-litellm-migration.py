#!/usr/bin/env python3
"""Unit tests for A2A Agent Card (`/.well-known/agent-card.json`) and
high-frequency `:8085` -> `LITELLM_URL` migration in dispatch.py & local_preflight.py.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[2]
MCP_SERVERS_DIR = REPO_ROOT / "ai-stack" / "mcp-servers"
HYBRID_DIR = MCP_SERVERS_DIR / "hybrid-coordinator"
SCRIPTS_LIB_DIR = REPO_ROOT / "scripts" / "ai" / "lib"

for p in (str(MCP_SERVERS_DIR), str(HYBRID_DIR), str(SCRIPTS_LIB_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)


@contextlib.contextmanager
def _temp_env(overrides: dict[str, str | None]):
    saved = {k: os.environ.get(k) for k in overrides}
    try:
        for k, v in overrides.items():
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


@contextlib.contextmanager
def _ephemeral_tcp_server():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    port = srv.getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        srv.close()


def _unused_loopback_url() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{port}"


def test_a2a_agent_card_handler_and_contract() -> None:
    os.environ.setdefault("AI_STRICT_ENV", "false")
    from extensions import openai_a2a_handlers as a2a
    from middleware import auth as auth_mw

    # Public loopback accessibility without API key
    assert "/.well-known/agent-card.json" in auth_mw.PUBLIC_PATHS, (
        "/.well-known/agent-card.json must be in PUBLIC_PATHS"
    )
    assert "/.well-known/agent.json" in auth_mw.PUBLIC_PATHS, (
        "/.well-known/agent.json must be in PUBLIC_PATHS"
    )

    secret_canary = "sk-canary-never-leak-9f8e7d6c"
    with _temp_env({
        "LITELLM_API_KEY": secret_canary,
        "HYBRID_API_KEY": secret_canary,
        "OPENAI_API_KEY": secret_canary,
        "ANTHROPIC_API_KEY": secret_canary,
        "LITELLM_URL": f"http://user:{secret_canary}@127.0.0.1:4000",
    }):
        mock_req = SimpleNamespace(scheme="http", host="127.0.0.1:8003")
        resp = asyncio.run(a2a.handle_well_known_a2a(mock_req))

    assert resp.status == 200, f"expected 200, got {resp.status}"
    raw_body = resp.text or ""
    assert secret_canary not in raw_body, "agent card leaked a secret value!"
    assert "api_key" not in raw_body.lower(), "agent card must not expose api_key fields"

    card = json.loads(raw_body)
    assert card["name"] == "Ouros Hybrid Coordinator", f"unexpected name: {card.get('name')}"
    assert isinstance(card.get("protocolVersion"), str) and card["protocolVersion"].startswith("0."), (
        f"invalid protocolVersion: {card.get('protocolVersion')}"
    )
    assert card.get("url") == "http://localhost:8003/", f"unexpected url: {card.get('url')}"
    assert card.get("endpoint") == "http://localhost:8003/", f"unexpected endpoint: {card.get('endpoint')}"

    caps = card.get("capabilities") or {}
    assert caps.get("streaming") is True
    assert caps.get("pushNotifications") is False
    assert caps.get("stateTransitionHistory") is True

    skill_ids = {s["id"] for s in (card.get("skills") or []) if isinstance(s, dict) and "id" in s}
    required_skills = {
        "rag-query",
        "frontier-research",
        "code-review",
        "security-audit",
        "durable-workflow",
    }
    missing = required_skills - skill_ids
    assert not missing, f"missing required A2A skills: {sorted(missing)}"

    assert card.get("lanes") == ["claude", "gemini", "codex", "local-qwen"], (
        f"unexpected lanes: {card.get('lanes')}"
    )
    assert card.get("routing_gateway") == "litellm", f"unexpected routing_gateway: {card.get('routing_gateway')}"
    assert card.get("tracing") == "otel-genai", f"unexpected tracing: {card.get('tracing')}"
    assert card["endpoints"]["routingGateway"] == "http://127.0.0.1:4000", (
        f"routingGateway URL not sanitized: {card['endpoints'].get('routingGateway')}"
    )
    print("PASS: test_a2a_agent_card_handler_and_contract")


def test_dispatch_and_preflight_litellm_resolution() -> None:
    import dispatch as D
    import local_preflight as LP

    swb_url = "http://127.0.0.1:8085"
    dead_litellm = _unused_loopback_url()

    with _ephemeral_tcp_server() as live_litellm:
        # 1. LiteLLM reachable & USE_LITELLM_ROUTING unset -> prefers LiteLLM
        with _temp_env({
            "USE_LITELLM_ROUTING": None,
            "LITELLM_URL": live_litellm,
            "SWITCHBOARD_URL": swb_url,
        }):
            assert D.resolve_switchboard_or_litellm_url() == live_litellm
            assert LP.resolve_preflight_assist_url() == live_litellm

        # 2. LiteLLM reachable & USE_LITELLM_ROUTING=1 -> prefers LiteLLM
        with _temp_env({
            "USE_LITELLM_ROUTING": "1",
            "LITELLM_URL": live_litellm,
            "SWITCHBOARD_URL": swb_url,
        }):
            assert D.resolve_switchboard_or_litellm_url() == live_litellm
            assert LP.resolve_preflight_assist_url() == live_litellm

        # 3. LiteLLM reachable & USE_LITELLM_ROUTING=0 -> forces switchboard fallback
        with _temp_env({
            "USE_LITELLM_ROUTING": "0",
            "LITELLM_URL": live_litellm,
            "SWITCHBOARD_URL": swb_url,
        }):
            assert D.resolve_switchboard_or_litellm_url() == swb_url
            assert LP.resolve_preflight_assist_url() == swb_url

    # 4. LiteLLM unreachable -> automatic transparent fallback to switchboard
    with _temp_env({
        "USE_LITELLM_ROUTING": "1",
        "LITELLM_URL": dead_litellm,
        "SWITCHBOARD_URL": swb_url,
    }):
        assert D.resolve_switchboard_or_litellm_url() == swb_url
        assert LP.resolve_preflight_assist_url() == swb_url

    print("PASS: test_dispatch_and_preflight_litellm_resolution")


def main() -> int:
    test_a2a_agent_card_handler_and_contract()
    test_dispatch_and_preflight_litellm_resolution()
    print("ALL PASS: A2A agent card + LiteLLM migration tests")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
