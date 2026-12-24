#!/usr/bin/env python3
"""Regression tests for audit arguments and skill import URL validation."""

import ast
import asyncio
import ipaddress
import json
import os
import socket
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict
from unittest.mock import AsyncMock, Mock

import httpx
import pytest


ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def audit_logger(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "dashboard/backend"))
    from api.routes import security

    run = Mock(return_value=SimpleNamespace(returncode=0, stdout="[]", stderr=""))
    monkeypatch.setattr(security.subprocess, "run", run)
    return security, run


@pytest.mark.parametrize("action,options", [
    ("--action", {}), ("stats", {"offset": 1}), ("query", {"unexpected": "x"}),
    ("query", {"actor": "--help"}), ("query", {"actor": "user;invalid"}),
    ("query", {"event_type": "user\ninvalid"}), ("query", {"limit": True}),
    ("query", {"limit": 1001}), ("query", {"offset": -1}),
])
def test_audit_rejects_invalid_arguments(audit_logger, action, options):
    security, run = audit_logger
    assert "error" in security.run_audit_logger(action, **options)
    run.assert_not_called()


def test_audit_passes_approved_arguments(audit_logger):
    security, run = audit_logger
    assert security.run_audit_logger("query", actor="operator name", limit=10) == []
    assert run.call_args.args[0] == [
        "python3", str(security.AUDIT_LOGGER_SCRIPT), "--stdin-json",
    ]
    assert json.loads(run.call_args.kwargs["input"]) == {
        "action": "query",
        "actor": "operator name",
        "limit": 10,
    }
    assert run.call_args.kwargs["shell"] is False


@pytest.fixture
def skill_fetch(monkeypatch):
    # Load the outbound boundary without starting AIDB or its database clients.
    path = ROOT / "ai-stack/mcp-servers/aidb/server.py"
    names = {"_ssrf_policy_config", "_fetch_skill_import"}
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    functions = [node for node in tree.body if getattr(node, "name", None) in names]
    namespace = dict(asyncio=asyncio, ipaddress=ipaddress, os=os, socket=socket,
                     httpx=httpx, Dict=Dict, Any=Any)
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(path), "exec"), namespace)
    monkeypatch.setenv("AIDB_OUTBOUND_ALLOWLIST", "allowed.example,169.254.169.254")
    monkeypatch.delenv("AIDB_ALLOW_PLAINTEXT_HTTP", raising=False)
    resolver = AsyncMock()
    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", resolver)
    requests = Mock(return_value=httpx.Response(200, text="skill"))
    client = httpx.AsyncClient
    make_client = Mock(side_effect=lambda **options: client(transport=httpx.MockTransport(requests), **options))
    monkeypatch.setattr(httpx, "AsyncClient", make_client)
    return namespace["_fetch_skill_import"], resolver, requests, make_client


@pytest.mark.parametrize("url", [
    "file:///example", "https://unlisted.example/skill", "http://allowed.example/skill",
    "https://someone@allowed.example/skill", "https://allowed.example:0/skill",
])
def test_skill_import_rejects_unapproved_urls(skill_fetch, url):
    fetch, resolver, requests, _ = skill_fetch
    with pytest.raises(PermissionError):
        asyncio.run(fetch(url))
    resolver.assert_not_called()
    requests.assert_not_called()


@pytest.mark.parametrize("addresses", [
    [], ["169.254.169.254"], ["127.0.0.1"], ["::ffff:127.0.0.1"],
    ["93.184.216.34", "10.0.0.1"], ["224.0.0.1"],
])
def test_skill_import_rejects_nonpublic_resolution(skill_fetch, addresses):
    fetch, resolver, requests, make_client = skill_fetch
    resolver.return_value = [(0, 0, 0, "", (address, 443)) for address in addresses]
    hostname = "169.254.169.254" if addresses == ["169.254.169.254"] else "allowed.example"
    with pytest.raises(PermissionError):
        asyncio.run(fetch(f"https://{hostname}/skill"))
    requests.assert_not_called()
    make_client.assert_not_called()


def test_skill_import_requires_configured_host(skill_fetch, monkeypatch):
    fetch, resolver, requests, _ = skill_fetch
    monkeypatch.delenv("AIDB_OUTBOUND_ALLOWLIST")
    with pytest.raises(PermissionError):
        asyncio.run(fetch("https://allowed.example/skill"))
    resolver.assert_not_called()
    requests.assert_not_called()


@pytest.mark.parametrize("redirect", [False, True])
def test_skill_import_pins_public_address_and_disables_redirects(skill_fetch, redirect):
    fetch, resolver, requests, make_client = skill_fetch
    resolver.return_value = [(0, 0, 0, "", ("93.184.216.34", 8443))]
    url = "https://allowed.example:8443/skill?version=1"
    if redirect:
        requests.return_value = httpx.Response(302, headers={"Location": "https://unlisted.example/"})
        with pytest.raises(httpx.HTTPStatusError):
            asyncio.run(fetch(url))
    else:
        assert asyncio.run(fetch(url)).text == "skill"

    resolver.assert_awaited_once_with("allowed.example", 8443, type=socket.SOCK_STREAM)
    requests.assert_called_once()
    request = requests.call_args.args[0]
    assert str(request.url) == "https://93.184.216.34:8443/skill?version=1"
    assert request.headers["Host"] == "allowed.example:8443"
    assert request.extensions["sni_hostname"] == "allowed.example"
    assert make_client.call_args.kwargs["follow_redirects"] is False
    assert make_client.call_args.kwargs["trust_env"] is False


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__]))
