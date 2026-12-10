#!/usr/bin/env python3
"""Exercise switchboard tracing through the ASGI proxy and HTTP upstream."""

import asyncio
import builtins
import importlib.util
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx


class SwitchboardTracingTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[2] / "ai-stack/switchboard/switchboard.py"
        spec = importlib.util.spec_from_file_location("_switchboard_tracing_test", path)
        assert spec is not None and spec.loader is not None
        self.switchboard = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = self.switchboard
        self.addCleanup(sys.modules.pop, spec.name)
        spec.loader.exec_module(self.switchboard)

    def request_models(self):
        client_class = httpx.AsyncClient

        def upstream(request):
            self.assertEqual(request.url.path, "/v1/models")
            return httpx.Response(200, json={"data": [{"id": "local-model"}]})

        def upstream_client(**kwargs):
            return client_class(transport=httpx.MockTransport(upstream), **kwargs)

        self.enterContext(patch.object(self.switchboard.httpx, "AsyncClient", upstream_client))
        self.enterContext(patch.object(self.switchboard, "ROUTING_MODE", "local_only"))
        self.enterContext(patch.object(self.switchboard, "PROFILE_CATALOG", {}))

        async def run():
            self.enterContext(patch.object(self.switchboard, "_local_sem", asyncio.Semaphore(1)))
            transport = httpx.ASGITransport(app=self.switchboard.app)
            async with client_class(transport=transport, base_url="http://switchboard.test") as client:
                return await client.get("/v1/models")

        response = asyncio.run(run())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"data": [{"id": "local-model"}]})

    def test_route_and_upstream_span_attributes(self):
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

        self.enterContext(patch.object(
            self.switchboard, "_tracer", SimpleNamespace(start_as_current_span=start_span)
        ))
        self.request_models()

        route_parent, route = spans["switchboard.route"]
        upstream_parent, upstream = spans["switchboard.upstream"]
        self.assertIsNone(route_parent)
        self.assertEqual(upstream_parent, "switchboard.route")
        self.assertEqual(route["ai.profile"], "default")
        self.assertEqual(route["ai.route.provider"], "local")
        self.assertEqual(route["ai.route.reason"], "routing_mode")
        for attrs in (route, upstream):
            self.assertEqual(attrs["http.status_code"], 200)
            self.assertGreaterEqual(attrs["ai.route.latency_ms"], 0)

    def test_missing_sdk_keeps_proxy_available(self):
        original_import = builtins.__import__

        def import_without_otel(name, *args, **kwargs):
            if name.startswith("opentelemetry."):
                raise ImportError("OpenTelemetry unavailable")
            return original_import(name, *args, **kwargs)

        with (
            patch.dict("os.environ", {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector.test"}),
            patch.object(builtins, "__import__", import_without_otel),
        ):
            self.switchboard._init_tracing()

        self.assertIsNone(self.switchboard._tracer)
        self.request_models()

    def check_tracer_failure(self, failure):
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

        self.enterContext(patch.object(
            self.switchboard, "_tracer", SimpleNamespace(start_as_current_span=start_span)
        ))
        self.request_models()

    def test_span_start_failure_keeps_proxy_available(self):
        self.check_tracer_failure("start")

    def test_span_attribute_failure_keeps_proxy_available(self):
        self.check_tracer_failure("set_attributes")

    def test_span_export_failure_keeps_proxy_available(self):
        self.check_tracer_failure("end")


if __name__ == "__main__":
    unittest.main()
