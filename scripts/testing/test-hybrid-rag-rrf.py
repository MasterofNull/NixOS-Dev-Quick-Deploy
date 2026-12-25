#!/usr/bin/env python3
"""Unit and integration tests for Wave E1 hybrid BM25 + dense RRF & optional /v1/rerank hook."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import socket
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
HYBRID_DIR = ROOT / "ai-stack" / "mcp-servers" / "hybrid-coordinator"
HYBRID_RERANK_PATH = HYBRID_DIR / "hybrid_rerank.py"
SEARCH_ROUTER_PATH = HYBRID_DIR / "knowledge" / "search_router.py"

if str(HYBRID_DIR) not in sys.path:
    sys.path.insert(0, str(HYBRID_DIR))

import hybrid_rerank


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def test_code_aware_tokenization_and_bm25_rrf_recall_lift() -> None:
    """Exact symbol/path query: dense ranks target #4, BM25+RRF promotes it to #1."""
    tokens = hybrid_rerank.tokenize_code_aware(
        "services.llama-cpp.extraFlags SearchRouter reciprocal_rank_fusion nix/modules/core/options.nix"
    )
    for expected in (
        "services.llama-cpp.extraflags",
        "extra",
        "flags",
        "search",
        "router",
        "reciprocal_rank_fusion",
        "reciprocal",
        "options.nix",
    ):
        assert_true(expected in tokens, f"expected code-aware token {expected!r} in {tokens}")

    query = "services.llama-cpp.extraFlags nix/modules/core/options.nix hybridPort"

    # Dense retrieval ranks the exact target doc #4 (index 3) behind 3 broad semantic docs.
    dense_results: list[dict[str, Any]] = [
        {
            "collection": "codebase-context",
            "id": "doc-generic-1",
            "score": 0.91,
            "source": "semantic",
            "payload": {
                "file_path": "docs/architecture/overview.md",
                "title": "System Architecture Overview",
                "content": "High-level design overview of local inference and model serving architecture.",
            },
        },
        {
            "collection": "codebase-context",
            "id": "doc-generic-2",
            "score": 0.88,
            "source": "semantic",
            "payload": {
                "file_path": "docs/agent-guides/01-QUICK-START.md",
                "title": "Agent Quick Start",
                "content": "Quick start guide for running development workflows on the workstation.",
            },
        },
        {
            "collection": "codebase-context",
            "id": "doc-generic-3",
            "score": 0.85,
            "source": "semantic",
            "payload": {
                "file_path": "README.md",
                "title": "Repository Introduction",
                "content": "Introductory documentation covering deployment goals and hardware tiers.",
            },
        },
        {
            "collection": "codebase-context",
            "id": "doc-target-options",
            "score": 0.72,
            "source": "semantic",
            "payload": {
                "file_path": "nix/modules/core/options.nix",
                "title": "Core Port and Service Options",
                "content": "Defines hybridPort = 8003 and services.llama-cpp.extraFlags declaratively.",
            },
        },
    ]

    dense_rank_before = next(
        idx for idx, item in enumerate(dense_results, start=1) if item["id"] == "doc-target-options"
    )
    assert_true(dense_rank_before == 4, f"expected dense rank 4 before fusion, got {dense_rank_before}")
    mrr_before = 1.0 / dense_rank_before

    bm25_scores = hybrid_rerank.bm25_lexical_scores(query, dense_results)
    assert_true(bm25_scores[3] > 0.0, f"expected positive BM25 score on target doc, got {bm25_scores}")
    assert_true(
        bm25_scores[3] > max(bm25_scores[0], bm25_scores[1], bm25_scores[2]),
        f"expected target doc to lead BM25 scores, got {bm25_scores}",
    )

    fused = hybrid_rerank.fuse_and_rerank(query, dense_results, rerank_url="")
    assert_true(len(fused) == 4, f"expected 4 fused docs, got {len(fused)}")
    top_doc = fused[0]
    assert_true(
        top_doc["id"] == "doc-target-options",
        f"expected BM25+RRF to promote doc-target-options from #4 to #1, got {top_doc['id']} ({fused})",
    )
    assert_true(top_doc["dense_rank"] == 4, f"expected dense_rank=4, got {top_doc['dense_rank']}")
    assert_true(top_doc["lexical_rank"] == 1, f"expected lexical_rank=1, got {top_doc['lexical_rank']}")
    assert_true(top_doc["rrf_score"] > fused[1]["rrf_score"], "top RRF score must exceed runner-up")

    mrr_after = 1.0 / 1.0
    assert_true(mrr_after > mrr_before, f"expected MRR lift: {mrr_before} -> {mrr_after}")

    # Verify determinism across repeated runs.
    fused_repeat = hybrid_rerank.fuse_and_rerank(query, dense_results, rerank_url="")
    assert_true(
        [item["id"] for item in fused] == [item["id"] for item in fused_repeat],
        "RRF ordering must be deterministic",
    )


def test_mocked_cross_encoder_rerank_and_fallback() -> None:
    """Mock /v1/rerank endpoint blends scores and falls back safely when unreachable."""
    captured_requests: list[dict[str, Any]] = []

    class MockRerankHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            if self.path != "/v1/rerank":
                self.send_response(404)
                self.end_headers()
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8")
            payload = json.loads(raw)
            captured_requests.append(payload)

            # Intentionally score document index 1 highest to verify cross-encoder blending.
            response = {
                "results": [
                    {"index": 0, "relevance_score": 0.12},
                    {"index": 1, "relevance_score": 0.98},
                    {"index": 2, "relevance_score": 0.25},
                ]
            }
            encoded = json.dumps(response).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format: str, *args: Any) -> None:
            _ = (format, args)
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), MockRerankHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    docs = [
        {"id": "d0", "rrf_score": 0.015, "text": "first candidate doc"},
        {"id": "d1", "rrf_score": 0.014, "text": "second candidate doc with exact answer"},
        {"id": "d2", "rrf_score": 0.010, "text": "third candidate doc"},
    ]

    try:
        reranked = hybrid_rerank.optional_cross_encoder_rerank(
            "exact answer query",
            docs,
            rerank_url=f"http://127.0.0.1:{port}/v1/rerank",
            timeout_s=2.0,
            blend_weight=0.7,
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)

    assert_true(len(captured_requests) == 1, f"expected 1 rerank request, got {len(captured_requests)}")
    assert_true(captured_requests[0]["top_n"] == 3, f"unexpected top_n: {captured_requests[0]}")
    assert_true(len(captured_requests[0]["documents"]) == 3, "expected 3 documents sent to /v1/rerank")
    assert_true(reranked[0]["id"] == "d1", f"expected d1 promoted by cross-encoder, got {reranked[0]['id']}")
    assert_true(
        reranked[0]["cross_encoder_score"] == 0.98,
        f"expected cross_encoder_score=0.98, got {reranked[0].get('cross_encoder_score')}",
    )
    assert_true("blended_score" in reranked[0], "expected blended_score in reranked output")

    # Fallback when RERANK_URL is unset.
    prev_env = os.environ.pop("RERANK_URL", None)
    try:
        noop = hybrid_rerank.optional_cross_encoder_rerank("exact answer query", docs)
        assert_true([d["id"] for d in noop] == ["d0", "d1", "d2"], "unset RERANK_URL must preserve RRF order")
        assert_true("cross_encoder_score" not in noop[0], "unset RERANK_URL must not attach cross_encoder_score")
    finally:
        if prev_env is not None:
            os.environ["RERANK_URL"] = prev_env

    # Fallback when RERANK_URL points to an unreachable loopback port.
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    closed_port = sock.getsockname()[1]
    sock.close()

    fallback = hybrid_rerank.optional_cross_encoder_rerank(
        "exact answer query",
        docs,
        rerank_url=f"http://127.0.0.1:{closed_port}/v1/rerank",
        timeout_s=0.3,
    )
    assert_true(
        [d["id"] for d in fallback] == ["d0", "d1", "d2"],
        f"unreachable RERANK_URL must fall back cleanly to RRF order, got {[d['id'] for d in fallback]}",
    )


def _load_search_router_module() -> Any:
    config_module = types.ModuleType("config")

    class DummyConfig:
        AI_AUTONOMY_MAX_RETRIEVAL_RESULTS = 8
        AI_SEARCH_SCORE_THRESHOLD = 0.45
        AI_ROUTE_COLLECTION_SEMANTIC_TIMEOUT_SECONDS = 1.0
        AI_ROUTE_COLLECTION_KEYWORD_TIMEOUT_SECONDS = 1.0

    class DummyRoutingConfig:
        async def get_threshold(self) -> float:
            return 0.5

    config_module.Config = DummyConfig  # type: ignore[attr-defined]
    config_module.RoutingConfig = DummyRoutingConfig  # type: ignore[attr-defined]
    sys.modules["config"] = config_module

    metrics_module = types.ModuleType("metrics")

    class DummyCounter:
        def labels(self, **_kwargs: Any) -> DummyCounter:
            return self

        def inc(self) -> None:
            return None

    metrics_module.AUTONOMY_BUDGET_EXCEEDED = DummyCounter()  # type: ignore[attr-defined]
    metrics_module.LLM_BACKEND_SELECTIONS = DummyCounter()  # type: ignore[attr-defined]
    metrics_module.ROUTE_DECISIONS = DummyCounter()  # type: ignore[attr-defined]
    metrics_module.ROUTE_ERRORS = DummyCounter()  # type: ignore[attr-defined]
    sys.modules["metrics"] = metrics_module

    spec = importlib.util.spec_from_file_location("search_router_wave_e1_test", SEARCH_ROUTER_PATH)
    assert_true(spec is not None and spec.loader is not None, "failed to create spec for search_router")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_active_caller_in_hybrid_coordinator() -> None:
    """Verify knowledge/search_router.py imports and actively calls hybrid_rerank.fuse_and_rerank."""
    source_text = SEARCH_ROUTER_PATH.read_text(encoding="utf-8")
    assert_true("import hybrid_rerank" in source_text, "search_router.py must import hybrid_rerank")
    assert_true(
        "hybrid_rerank.fuse_and_rerank" in source_text and "asyncio.to_thread" in source_text,
        "search_router.py must call hybrid_rerank.fuse_and_rerank via asyncio.to_thread",
    )

    search_router = _load_search_router_module()
    assert_true(hasattr(search_router, "hybrid_rerank"), "loaded search_router missing hybrid_rerank attribute")

    points = [
        types.SimpleNamespace(
            id="p1",
            score=0.90,
            payload={"file_path": "docs/overview.md", "title": "Overview", "content": "General architecture notes."},
        ),
        types.SimpleNamespace(
            id="p2",
            score=0.87,
            payload={"file_path": "docs/guide.md", "title": "Guide", "content": "Operator onboarding notes."},
        ),
        types.SimpleNamespace(
            id="p3",
            score=0.84,
            payload={"file_path": "README.md", "title": "Readme", "content": "Project introduction text."},
        ),
        types.SimpleNamespace(
            id="p4",
            score=0.73,
            payload={
                "file_path": "nix/modules/core/options.nix",
                "title": "Core options",
                "content": "services.llama-cpp.extraFlags and hybridPort configuration.",
            },
        ),
    ]

    class StubQdrant:
        def query_points(self, **_kwargs: Any) -> Any:
            return types.SimpleNamespace(points=points)

        def scroll(self, **_kwargs: Any) -> tuple[list[Any], None]:
            return (points, None)

    async def _run() -> dict[str, Any]:
        async def embed_fn(_query: str) -> list[float]:
            return [0.1, 0.2, 0.3]

        router = search_router.SearchRouter(
            qdrant_client=StubQdrant(),
            embed_fn=embed_fn,
            call_breaker_fn=lambda _name, fn: fn(),
            check_local_health_fn=lambda: True,
            wait_for_model_fn=lambda timeout=30.0: True,
            get_local_loading_fn=lambda: False,
            routing_config=search_router.RoutingConfig(),
            record_telemetry_fn=lambda *_args, **_kwargs: None,
            collections={"codebase-context": {}},
        )
        return await router.hybrid_search(
            query="services.llama-cpp.extraFlags nix/modules/core/options.nix",
            collections=["codebase-context"],
            limit=5,
            keyword_limit=5,
            score_threshold=0.5,
        )

    result = asyncio.run(_run())
    combined = result["combined_results"]
    assert_true(len(combined) == 4, f"expected 4 combined results, got {len(combined)}")
    assert_true(
        combined[0]["id"] == "p4",
        f"expected SearchRouter.hybrid_search to promote exact match p4 to #1, got {combined[0]['id']}",
    )
    assert_true(combined[0].get("rrf_score", 0.0) > 0.0, "combined result missing rrf_score")
    assert_true(combined[0].get("dense_rank") == 4, f"expected dense_rank=4, got {combined[0].get('dense_rank')}")
    assert_true(combined[0].get("lexical_rank") == 1, f"expected lexical_rank=1, got {combined[0].get('lexical_rank')}")


def main() -> int:
    test_code_aware_tokenization_and_bm25_rrf_recall_lift()
    test_mocked_cross_encoder_rerank_and_fallback()
    test_active_caller_in_hybrid_coordinator()
    print("PASS: hybrid BM25+RRF recall@1 lift, /v1/rerank hook + fallback, and SearchRouter wiring verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
