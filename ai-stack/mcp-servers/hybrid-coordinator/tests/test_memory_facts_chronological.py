import asyncio
import json
import sys
import types
from pathlib import Path

from aiohttp.test_utils import make_mocked_request

HC_ROOT = Path(__file__).resolve().parents[1]
if str(HC_ROOT) not in sys.path:
    sys.path.insert(0, str(HC_ROOT))

import memory_broker
from knowledge import memory_manager
from memory import memory_service


class _FakePoint:
    def __init__(self, point_id: str, payload: dict):
        self.id = point_id
        self.payload = payload


class _FakeQdrant:
    def __init__(self, pages):
        self._pages = pages
        self.calls = []

    def scroll(self, **kwargs):
        self.calls.append(kwargs)
        offset = kwargs.get("offset") or 0
        if offset >= len(self._pages):
            return ([], None)
        next_offset = offset + 1 if offset + 1 < len(self._pages) else None
        return (self._pages[offset], next_offset)


def test_list_agent_memories_orders_newest_first_and_filters(monkeypatch):
    pages = [
        [
            _FakePoint(
                "old-1",
                {
                    "memory_id": "old-1",
                    "memory_type": "semantic",
                    "content": "older fact",
                    "timestamp": 1700000100,
                    "ingestion_time": "2026-01-01T00:00:00.100000+00:00",
                    "valid_from": 1700000100,
                    "valid_until": 0,
                    "scope": "arch",
                },
            ),
            _FakePoint(
                "superseded-1",
                {
                    "memory_id": "superseded-1",
                    "memory_type": "semantic",
                    "content": "obsolete fact",
                    "timestamp": 1700000200,
                    "ingestion_time": "2026-06-01T00:00:00+00:00",
                    "valid_from": 1700000200,
                    "valid_until": 0,
                    "scope": "arch",
                },
            ),
            _FakePoint(
                "expired-1",
                {
                    "memory_id": "expired-1",
                    "memory_type": "semantic",
                    "content": "expired fact",
                    "timestamp": 1799999999,
                    "ingestion_time": "2026-12-24T00:00:00+00:00",
                    "valid_from": 1700000000,
                    "valid_until": 1700000500,
                    "scope": "arch",
                },
            ),
        ],
        [
            _FakePoint(
                "new-a",
                {
                    "memory_id": "new-a",
                    "memory_type": "semantic",
                    "content": "newest fact A",
                    "timestamp": 1798091878,
                    "ingestion_time": "2026-12-24T05:57:58.100000+00:00",
                    "valid_from": 1798091878,
                    "valid_until": 0,
                    "scope": "arch",
                },
            ),
            _FakePoint(
                "new-b",
                {
                    "memory_id": "new-b",
                    "memory_type": "semantic",
                    "content": "newest fact B",
                    "timestamp": 1798091878,
                    "ingestion_time": "2026-12-24T05:57:58.900000+00:00",
                    "valid_from": 1798091878,
                    "valid_until": 0,
                    "scope": "arch",
                    "supersedes": "superseded-1",
                },
            ),
            _FakePoint(
                "other-scope",
                {
                    "memory_id": "other-scope",
                    "memory_type": "semantic",
                    "content": "different scope",
                    "timestamp": 1798099999,
                    "ingestion_time": "2026-12-24T06:59:59+00:00",
                    "valid_from": 1798099999,
                    "valid_until": 0,
                    "scope": "other",
                },
            ),
        ],
    ]
    fake_qdrant = _FakeQdrant(pages)
    monkeypatch.setattr(memory_manager, "_qdrant", fake_qdrant)
    monkeypatch.setattr(memory_manager, "_memory_collections", {"semantic": "agent-memory-semantic"})

    res = asyncio.run(memory_manager.list_agent_memories("semantic", scope="arch", limit=10))
    assert res["status"] == "ok"
    ids = [row["memory_id"] for row in res["results"]]
    assert ids == ["new-b", "new-a", "old-1"]


def test_handle_memory_facts_get_routes_chronological_vs_semantic(monkeypatch):
    calls = {"read": [], "list_recent": []}

    class _FakeBroker:
        async def read(self, memory_type, query, **kwargs):
            calls["read"].append((memory_type, query, kwargs))
            return [{"content": "semantic match", "context": {"scope": "arch"}}]

        async def list_recent(self, memory_type, **kwargs):
            calls["list_recent"].append((memory_type, kwargs))
            return [
                {
                    "content": "latest chronological fact",
                    "context": {"scope": kwargs.get("scope") or "arch", "ingestion_time": "2026-12-24T06:00:00Z"},
                }
            ]

    monkeypatch.setattr(memory_broker, "get_broker", lambda: _FakeBroker())

    # 1. Without ?query= -> deterministic chronological list_recent (no hardcoded semantic query)
    req_no_query = make_mocked_request("GET", "/api/memory/facts?limit=5")
    resp_no_query = asyncio.run(memory_service.handle_memory_facts_get(req_no_query))
    body_no_query = json.loads(resp_no_query.text)
    assert resp_no_query.status == 200
    assert len(calls["list_recent"]) == 1
    assert len(calls["read"]) == 0
    assert body_no_query["facts"][0]["fact"] == "latest chronological fact"

    # 2. With ?query=<term> -> hybrid semantic search via mb.read
    req_with_query = make_mocked_request("GET", "/api/memory/facts?query=routing&limit=5")
    resp_with_query = asyncio.run(memory_service.handle_memory_facts_get(req_with_query))
    body_with_query = json.loads(resp_with_query.text)
    assert resp_with_query.status == 200
    assert len(calls["read"]) == 1
    assert calls["read"][0][1] == "routing"
    assert body_with_query["facts"][0]["fact"] == "semantic match"
