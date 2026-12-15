#!/usr/bin/env python3
"""Coordinator chat/completions must stream SSE through; the REPL must name empty-message errors.

Live bug: the coordinator buffered stream=True completions (TTFB == total, 81.6 s measured) and the
REPL's ReadTimeout printed "Streaming error:" with an empty message.
"""

import asyncio
import importlib.machinery
import importlib.util
import sys
import time
from pathlib import Path
from unittest.mock import patch

import httpx
from aiohttp import web
from aiohttp.test_utils import TestServer

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-stack/mcp-servers/hybrid-coordinator"))
import extensions.openai_a2a_handlers as handlers  # noqa: E402

UPSTREAM_DELAY_S = 3.0


def require(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


async def fake_upstream(request: web.Request) -> web.StreamResponse:
    resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
    await resp.prepare(request)
    await resp.write(b': keepalive\n\n')
    await resp.write(b'data: {"choices":[{"delta":{"content":"hel"}}]}\n\n')
    await asyncio.sleep(UPSTREAM_DELAY_S)
    await resp.write(b'data: {"choices":[{"delta":{"content":"lo"}}]}\n\n')
    await resp.write(b"data: [DONE]\n\n")
    await resp.write_eof()
    return resp


async def measure_ttfb(upstream_handler=fake_upstream) -> tuple[float, float, bytes]:
    up = TestServer(_app("/v1/chat/completions", upstream_handler))
    await up.start_server()
    handlers._switchboard_url = str(up.make_url("")).rstrip("/")
    handlers._error_payload = lambda code, exc: {"error": code, "detail": repr(exc)}
    handlers._ai_coordinator_route_openai_chat_payload = lambda payload, **kw: {
        "recommended_profile": "default", "task_archetype": "chat", "model_class": "local", "complexity": "low",
    }
    co = TestServer(_app("/v1/chat/completions", handlers.handle_openai_chat_completions))
    await co.start_server()
    try:
        t0 = time.monotonic()
        ttfb = None
        body = b""
        async with httpx.AsyncClient(timeout=30) as c:
            async with c.stream(
                "POST", str(co.make_url("/v1/chat/completions")),
                json={"model": "x", "messages": [{"role": "user", "content": "hi"}], "stream": True},
            ) as r:
                require(r.status_code == 200, f"status {r.status_code}")
                try:
                    async for chunk in r.aiter_raw():
                        if ttfb is None and chunk:
                            ttfb = time.monotonic() - t0
                        body += chunk
                except httpx.RemoteProtocolError:
                    if upstream_handler is not truncated_upstream:
                        raise
                else:
                    require(upstream_handler is not truncated_upstream, "truncated SSE got clean EOF")
        return ttfb or 0.0, time.monotonic() - t0, body
    finally:
        await co.close()
        await up.close()


async def truncated_upstream(request: web.Request) -> web.StreamResponse:
    resp = web.StreamResponse(headers={"Content-Type": "Text/Event-Stream"})
    await resp.prepare(request)
    await resp.write(b": partial\n\n")
    assert request.transport is not None
    request.transport.close()
    return resp


def _app(path: str, handler) -> web.Application:
    app = web.Application()
    app.router.add_post(path, handler)
    return app


def load_repl():
    loader = importlib.machinery.SourceFileLoader("aq_coordinator_repl", str(ROOT / "scripts/ai/aq-coordinator-repl"))
    spec = importlib.util.spec_from_loader("aq_coordinator_repl", loader)
    require(spec is not None and spec.loader is not None, "cannot load aq-coordinator-repl")
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def main() -> None:
    ttfb, total, body = asyncio.run(measure_ttfb())
    print(f"TTFB={ttfb:.2f}s total={total:.2f}s (upstream delay {UPSTREAM_DELAY_S}s)")
    require(ttfb < UPSTREAM_DELAY_S * 0.5, f"first chunk must arrive before upstream finishes (ttfb={ttfb:.2f}s)")
    require(total >= UPSTREAM_DELAY_S, "stream must still carry the delayed chunk")
    require(b"hel" in body and b"lo" in body and b"[DONE]" in body, "all SSE events must pass through")

    with patch.object(web.StreamResponse, "force_close", autospec=True,
                      side_effect=web.StreamResponse.force_close) as closed:
        _, _, partial = asyncio.run(measure_ttfb(truncated_upstream))
        require(any(call.args[0].headers.get("X-AI-Profile") for call in closed.call_args_list),
                "coordinator must force-close its prepared response")
    require(partial == b": partial\n\n", f"unexpected body after truncation: {partial!r}")

    repl = load_repl()
    t = repl.stream_timeout()
    require(t.connect == 10.0 and t.read >= 180.0, f"REPL timeout must be connect 10s, read >=180s: {t}")
    empty = httpx.ReadTimeout("")
    require(str(empty) == "", "precondition: ReadTimeout str is empty")
    msg = repl.describe_exception(empty, 120.4, False)
    require("ReadTimeout" in msg and "first token" in msg and "120s" in msg, msg)
    require("next token" in repl.describe_exception(empty, 5, True), "post-first-token wording")
    require(repl.describe_exception(RuntimeError(""), 1, False) == "RuntimeError", "empty generic error names type")
    require(repl.describe_exception(ValueError("bad"), 1, False) == "ValueError: bad", "non-empty keeps message")
    print("ok local chat streaming (coordinator passthrough + REPL error detail)")


if __name__ == "__main__":
    main()
