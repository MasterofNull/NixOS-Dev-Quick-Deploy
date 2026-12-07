#!/usr/bin/env python3
"""Consumer proofs for the SMALL_RESIDENT tier and the shared embedding instance.

Stub HTTP servers stand in for llama.cpp (no inference):
  1. dispatch.py DirectRunner sends a SMALL_RESIDENT task class to LLAMA_SMALL_RESIDENT_URL
  2. a MID/LARGE task class, an over-budget max_tokens, an unset env var, and a dead small
     server all keep the request on the main model (fail-open, never-skip-local)
  3. switchboard's semantic-similarity path calls EMBEDDING_URL/v1/embeddings (the shared
     embedding instance) and returns the cosine of the stub vectors
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-stack" / "mcp-servers" / "shared"))
sys.path.insert(0, str(ROOT / "scripts" / "ai" / "lib"))
os.environ["SLOT_QUEUE"] = "0"


def make_stub(hits: list[str]):
    class Stub(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _json(self, obj):
            body = json.dumps(obj).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                return self._json({"status": "ok"})
            return self._json([{"id": 0, "is_processing": False}])

        def do_POST(self):
            n = int(self.headers["Content-Length"])
            json.loads(self.rfile.read(n))  # body must be valid JSON
            hits.append(self.path)
            if self.path == "/v1/embeddings":
                return self._json({"data": [{"embedding": [1.0, 0.0]}, {"embedding": [1.0, 0.0]}]})
            chunks = [{"choices": [{"delta": {"content": "ok"}, "finish_reason": None}]},
                      {"choices": [{"delta": {}, "finish_reason": "stop"}]},
                      {"choices": [], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for c in chunks:
                self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")

    srv = HTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def run_direct(main_url: str, prompt: str, max_tokens: int, outdir: Path, name: str) -> None:
    import dispatch
    from task_config import TaskConfig

    cfg = TaskConfig(mode="direct", role="implementer", max_tokens=max_tokens, timeout_secs=20,
                     llama_url=main_url, hybrid_url=main_url, ralph_url=main_url, task_type="structured")
    assert dispatch.DirectRunner().run(cfg, prompt, outdir / f"{name}.log", task_id=name), "runner failed"


def main() -> int:
    import dispatch

    main_hits: list[str] = []
    small_hits: list[str] = []
    main_srv, main_url = make_stub(main_hits)
    small_srv, small_url = make_stub(small_hits)
    out = Path(tempfile.mkdtemp(prefix="small-resident-test-"))

    os.environ["LLAMA_SMALL_RESIDENT_URL"] = small_url
    os.environ["LLAMA_SMALL_RESIDENT_MAX_TOKENS"] = "512"
    os.environ["LLAMA_SMALL_RESIDENT_SLOT_TOKENS"] = "0"

    # 1. SMALL_RESIDENT class -> small server only, even with the GPU queue enabled
    with patch.dict(os.environ, {"SLOT_QUEUE": "1"}), patch.object(
        dispatch._slot_queue, "acquire"
    ) as acquire:
        run_direct(main_url, "classify these tickets by severity", 256, out, "small")
        acquire.assert_not_called()
    assert small_hits == ["/v1/chat/completions"] and main_hits == [], (small_hits, main_hits)

    # 2a. MID_RESIDENT class (diff_analysis) -> main
    run_direct(main_url, "analyze this diff for regressions", 256, out, "mid")
    # 2b. SMALL class but over the max_tokens bound -> main
    run_direct(main_url, "classify these tickets by severity", 2048, out, "big")
    assert main_hits == ["/v1/chat/completions"] * 2 and len(small_hits) == 1, (small_hits, main_hits)

    # 2b2. SMALL class but prompt larger than one slot -> main (not a rejected small-server call)
    os.environ["LLAMA_SMALL_RESIDENT_SLOT_TOKENS"] = "2048"
    run_direct(main_url, "classify these tickets by severity " + "x" * 9000, 256, out, "oversize")
    assert len(main_hits) == 3 and len(small_hits) == 1, (small_hits, main_hits)

    # A short prompt can still exceed the slot once system messages are added.
    with patch.object(dispatch, "_load_grounding", return_value="x" * 4700):
        run_direct(main_url, "classify these tickets by severity", 256, out, "grounded")
    assert len(main_hits) == 4 and len(small_hits) == 1, (small_hits, main_hits)
    del os.environ["LLAMA_SMALL_RESIDENT_SLOT_TOKENS"]

    # 2c. env unset -> main
    del os.environ["LLAMA_SMALL_RESIDENT_URL"]
    run_direct(main_url, "classify these tickets by severity", 256, out, "unset")
    assert len(main_hits) == 5 and len(small_hits) == 1

    # 2d. small server dead -> fail open to main
    small_srv.shutdown()
    small_srv.server_close()
    os.environ["LLAMA_SMALL_RESIDENT_URL"] = small_url
    run_direct(main_url, "classify these tickets by severity", 256, out, "dead")
    assert len(main_hits) == 6 and len(small_hits) == 1

    # 3. switchboard embedding consumer -> shared embedding instance
    embed_hits: list[str] = []
    embed_srv, embed_url = make_stub(embed_hits)
    os.environ["EMBEDDING_URL"] = embed_url
    sys.path.insert(0, str(ROOT / "ai-stack" / "switchboard"))
    import httpx
    import switchboard

    # Private members are not in switchboard's public typing surface; read them through
    # an Any-typed alias and assert they exist so a rename fails with a clear message.
    sb: Any = switchboard
    assert hasattr(sb, "_embed_client") and hasattr(sb, "_get_semantic_similarity"), (
        "switchboard._embed_client/_get_semantic_similarity missing"
    )

    async def go() -> float:
        sb._embed_client = httpx.AsyncClient(timeout=5)
        try:
            return await sb._get_semantic_similarity("alpha query", "alpha doc")
        finally:
            await sb._embed_client.aclose()

    sim = asyncio.run(go())
    assert embed_hits == ["/v1/embeddings"] and abs(sim - 1.0) < 1e-9, (embed_hits, sim)
    print("PASS small-resident routing (7 cases) + switchboard embedding consumer")
    return 0


if __name__ == "__main__":
    sys.exit(main())
