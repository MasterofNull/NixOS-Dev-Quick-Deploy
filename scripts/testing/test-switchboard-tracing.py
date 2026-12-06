"""Exercise switchboard tracing through the ASGI proxy and HTTP upstream."""

import asyncio
import builtins
import importlib.util
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest


@pytest.fixture
def switchboard(monkeypatch):
    path = Path(__file__).resolve().parents[2] / "ai-stack/switchboard/switchboard.py"
    spec = importlib.util.spec_from_file_location("_switchboard_tracing_test", path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


def request_models(switchboard, monkeypatch):
    client_class = httpx.AsyncClient

    def upstream(request):
        assert request.url.path == "/v1/models"
        return httpx.Response(200, json={"data": [{"id": "local-model"}]})

    def upstream_client(**kwargs):
        return client_class(transport=httpx.MockTransport(upstream), **kwargs)

    monkeypatch.setattr(switchboard.httpx, "AsyncClient", upstream_client)
    monkeypatch.setattr(switchboard, "ROUTING_MODE", "local_only")
    monkeypatch.setattr(switchboard, "PROFILE_CATALOG", {})

    async def run():
        monkeypatch.setattr(switchboard, "_local_sem", asyncio.Semaphore(1))
        transport = httpx.ASGITransport(app=switchboard.app)
        async with client_class(transport=transport, base_url="http://switchboard.test") as client:
            return await client.get("/v1/models")

    response = asyncio.run(run())
    assert response.status_code == 200
    assert response.json() == {"data": [{"id": "local-model"}]}


def test_route_and_upstream_span_attributes(switchboard, monkeypatch):
    active = []
    spans = {}

    @contextmanager
    def start_span(name, **kwargs):
        attrs = {}
        parent = active[-1] if active else None
        spans[name] = (parent, attrs)
        active.append(name)
        try:
            yield SimpleNamespace(set_attributes=attrs.update)
        finally:
            active.pop()

    monkeypatch.setattr(switchboard, "_tracer", SimpleNamespace(start_as_current_span=start_span))
    request_models(switchboard, monkeypatch)

    route_parent, route = spans["switchboard.route"]
    upstream_parent, upstream = spans["switchboard.upstream"]
    assert route_parent is None
    assert upstream_parent == "switchboard.route"
    assert route["ai.profile"] == "default"
    assert route["ai.route.provider"] == "local"
    assert route["ai.route.reason"] == "routing_mode"
    for attrs in (route, upstream):
        assert attrs["http.status_code"] == 200
        assert attrs["ai.route.latency_ms"] >= 0


def test_missing_sdk_keeps_proxy_available(switchboard, monkeypatch):
    original_import = builtins.__import__

    def import_without_otel(name, *args, **kwargs):
        if name.startswith("opentelemetry."):
            raise ImportError("OpenTelemetry unavailable")
        return original_import(name, *args, **kwargs)

    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector.test")
    monkeypatch.setattr(builtins, "__import__", import_without_otel)
    switchboard._init_tracing()

    assert switchboard._tracer is None
    request_models(switchboard, monkeypatch)


@pytest.mark.parametrize("failure", ["start", "set_attributes", "end"])
def test_tracer_failure_keeps_proxy_available(switchboard, monkeypatch, failure):
    def set_attributes(attributes):
        if failure == "set_attributes":
            raise RuntimeError("attribute recording failed")

    @contextmanager
    def start_span(name, **kwargs):
        if failure == "start":
            raise RuntimeError("span start failed")
        yield SimpleNamespace(set_attributes=set_attributes)
        if failure == "end":
            raise RuntimeError("span export failed")

    monkeypatch.setattr(switchboard, "_tracer", SimpleNamespace(start_as_current_span=start_span))
    request_models(switchboard, monkeypatch)
