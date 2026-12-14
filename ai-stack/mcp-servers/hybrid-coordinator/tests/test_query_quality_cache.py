"""Exercise the HTTP query path with realistic route_search results."""

import ast
import asyncio
import importlib.util
import logging
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Optional

import pytest


COORDINATOR = Path(__file__).resolve().parents[1]
QUERY = "How does the coordinator rank matching source files?"
RESULT = {
    "route": "hybrid",
    "backend": "local",
    "response": (
        "The coordinator combines keyword and vector results, ranks the combined "
        "matches, and uses the highest ranked source files to synthesize an answer."
    ),
    "results": {"keyword": [{"path": "search.py", "score": 0.91}]},
    "latency_ms": 126.4,
}


@pytest.fixture
def query_cache(monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "_query_quality_cache", COORDINATOR / "extensions/quality_cache.py"
    )
    assert spec is not None and spec.loader is not None
    cache = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, cache)
    spec.loader.exec_module(cache)

    path = COORDINATOR / "http_server_impl.py"
    definition = next(
        node for node in ast.parse(path.read_text()).body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "_execute_query_search"
    )
    scope = {
        "Any": Any,
        "Dict": Dict,
        "Optional": Optional,
        "asyncio": asyncio,
        "os": os,
        "logger": logging.getLogger(__name__),
        "Config": SimpleNamespace(AI_SEARCH_SCORE_THRESHOLD=0.5),
        "_get_cached_response": cache.get_cached_response,
        "_cache_response": cache.cache_response,
        "_should_use_cache": cache.should_use_cache,
    }
    exec(compile(ast.Module(body=[definition], type_ignores=[]), str(path), "exec"), scope)

    def search(result, *, query=QUERY, generate_response=True):
        async def route_search(**kwargs):
            assert kwargs["generate_response"] is generate_response
            return result

        scope["_route_search"] = route_search

        async def run():
            return await scope["_execute_query_search"](query, {}, False, {}, generate_response)

        return asyncio.run(run())

    return search, cache


def test_synthesized_response_without_score_is_cached(query_cache):
    search, cache = query_cache

    assert search(RESULT) == RESULT
    cached = search(RESULT)
    assert cached["from_cache"] is True
    assert cached["response"] == RESULT["response"]
    assert cache.CACHE_QUALITY_THRESHOLD <= cached["cache_metadata"]["quality_score"] <= 100
    metrics = cache.get_cache_stats()
    assert metrics["cache_writes"] == metrics["cache_hits"] == 1


@pytest.mark.parametrize("cache_populated", [False, True], ids=["empty", "populated"])
def test_retrieval_only_bypasses_response_cache(query_cache, cache_populated):
    search, cache = query_cache
    retrieval = {"results": RESULT["results"]}

    if cache_populated:
        assert search(RESULT) == RESULT
        assert search(RESULT)["from_cache"] is True

    stats_before = cache.get_cache_stats()
    assert search(retrieval, generate_response=False) == retrieval
    assert cache.get_cache_stats() == stats_before


def test_short_query_does_not_enter_response_cache(query_cache):
    search, cache = query_cache

    assert search(RESULT, query="coordinator") == RESULT
    assert cache.get_cache_stats()["cache_writes"] == 0


@pytest.mark.parametrize("overrides", [
    {"response": ""},
    {"response": " \n "},
    {"error": "route_search_failed"},
    {"truncated": True, "truncation_reason": "llm_timeout"},
    {"finish_reason": "length"},
    {"finish_reason": "content_filter"},
    {"results": {"synthesis_fallback": "llm_timeout"}},
    {"quality_score": 0},
])
def test_unusable_synthesis_does_not_enter_cache(query_cache, overrides):
    search, cache = query_cache
    result = RESULT | overrides

    assert search(result) == result
    assert cache.get_cached_response(QUERY, context={}) is None
    assert cache.get_cache_stats()["cache_writes"] == 0
