#!/usr/bin/env python3
"""Regression tests for GraphRAG knowledge graph search."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-stack" / "mcp-servers" / "hybrid-coordinator"))

from knowledge import graph_search  # noqa: E402


class FakeResponse:
    status_code = 200

    def __init__(self, results):
        self._results = results

    def json(self):
        return {"results": self._results}


class FakeAIDB:
    def __init__(self):
        self.calls = []

    async def post(self, path, json=None, headers=None):
        self.calls.append((path, json, headers))
        query = (json or {}).get("query", "")
        if query == "orchestrator":
            return FakeResponse([
                {"id": "1", "metadata": {"subject": "HybridCoordinator", "object": "Qdrant"}},
            ])
        return FakeResponse([
            {"id": f"hop-{query}", "metadata": {"subject": query, "object": "AIDB"}},
        ])


async def main_async() -> int:
    graph_search.init(FakeAIDB(), aidb_api_key="test-key")
    result = await graph_search.graph_search("orchestrator", depth=2, top_k=5)
    assert result["hop_depth"] == 2, result
    assert result["entity_count"] >= 2, result
    assert result["results"], result

    empty = await graph_search.graph_search("", depth=2, top_k=5)
    assert empty.get("error") == "empty_query", empty
    assert "degraded" not in result, result

    class Refusing(FakeAIDB):
        async def post(self, path, json=None, headers=None):
            raise ConnectionError("refused")

    class HopsFail(FakeAIDB):
        async def post(self, path, json=None, headers=None):
            resp = await super().post(path, json=json, headers=headers)
            if len(self.calls) > 1:
                resp.status_code = 503
            return resp

    class Slow(FakeAIDB):
        async def post(self, path, json=None, headers=None):
            await asyncio.sleep(5)
            return FakeResponse([])

    class NoMatches(FakeAIDB):
        async def post(self, path, json=None, headers=None):
            return FakeResponse([])

    graph_search.GRAPH_TIMEOUT_S = 0.05
    for backend, reason, has_results in (
        (Refusing(), "ConnectionError", False),
        (HopsFail(), "http_503", True),
        (Slow(), "timeout", False),
        (NoMatches(), None, False),
    ):
        graph_search.init(backend)
        got = await graph_search.graph_search("orchestrator")
        assert got.get("degraded") == reason, (type(backend).__name__, got)
        assert bool(got["results"]) == has_results, (type(backend).__name__, got)
    print("PASS: GraphRAG search clamps inputs and expands entity hops")
    return 0


def main() -> int:
    return asyncio.run(main_async())


if __name__ == "__main__":
    raise SystemExit(main())
