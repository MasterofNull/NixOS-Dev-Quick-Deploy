#!/usr/bin/env python3
"""Bi-temporal fact expiry, supersession, and write-gate tests for MemoryBroker & memory_service."""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from aiohttp.test_utils import make_mocked_request

REPO_ROOT = Path(__file__).resolve().parents[2]
HC_ROOT = REPO_ROOT / "ai-stack" / "mcp-servers" / "hybrid-coordinator"
if str(HC_ROOT) not in sys.path:
    sys.path.insert(0, str(HC_ROOT))

import memory_broker
from memory import memory_service


class _InMemoryStore:
    """Minimal in-memory backing store implementing store/recall/list contracts."""

    def __init__(self) -> None:
        self.rows: List[Dict[str, Any]] = []
        self._seq = 0

    async def store(
        self,
        *,
        memory_type: str,
        summary: str,
        content: str,
        metadata: Dict[str, Any],
    ) -> Dict[str, Any]:
        self._seq += 1
        mem_id = f"fact-{self._seq}"
        meta_copy = dict(metadata)
        meta_copy["memory_id"] = mem_id
        row = {
            "memory_id": mem_id,
            "id": mem_id,
            "memory_type": memory_type,
            "summary": summary,
            "content": content,
            "ingestion_time": meta_copy.get("ingestion_time"),
            "event_time": meta_copy.get("event_time"),
            "valid_from": meta_copy.get("valid_from"),
            "valid_until": meta_copy.get("valid_until"),
            "superseded_by": meta_copy.get("superseded_by"),
            "fact_key": meta_copy.get("fact_key"),
            "metadata": meta_copy,
            "context": dict(meta_copy),
        }
        self.rows.append(row)
        return {"status": "stored", "memory_id": mem_id, "memory_type": memory_type}

    async def recall(
        self,
        *,
        query: str,
        memory_types: List[str],
        limit: int = 10,
        retrieval_mode: str = "hybrid",
        valid_at: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        filtered = [r for r in self.rows if r["memory_type"] in memory_types]
        return {"status": "ok", "results": filtered[:limit]}

    async def list_memories(
        self,
        *,
        memory_type: str = "semantic",
        scope: Optional[str] = None,
        limit: Optional[int] = None,
        valid_at: Optional[datetime] = None,
        include_expired: bool = False,
    ) -> Dict[str, Any]:
        filtered = [r for r in self.rows if r["memory_type"] == memory_type]
        if scope:
            filtered = [r for r in filtered if (r.get("metadata") or {}).get("scope") == scope]
        if limit is not None:
            filtered = filtered[:limit]
        return {"status": "ok", "results": filtered}


class _JsonRequest:
    """Thin wrapper over aiohttp make_mocked_request with async json()."""

    def __init__(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None) -> None:
        self._req = make_mocked_request(method, path)
        self._payload = payload

    @property
    def rel_url(self):
        return self._req.rel_url

    async def json(self) -> Any:
        return self._payload


async def _run_all() -> None:
    store = _InMemoryStore()
    broker = memory_broker.MemoryBroker(
        store_fn=store.store,
        recall_fn=store.recall,
        list_fn=store.list_memories,
    )

    prev_broker = memory_broker._broker
    memory_broker._broker = broker
    try:
        # (0) Write-gate rejects empty and too-short noise facts (<8 chars) cleanly.
        noise_req = _JsonRequest(
            "POST",
            "/api/memory/facts",
            {"facts": [{"fact": ""}, {"fact": "ok"}, {"fact": "  1234567  "}]},
        )
        noise_resp = await memory_service.handle_memory_facts_post(noise_req)  # type: ignore[arg-type]
        assert noise_resp.status == 200
        noise_body = json.loads(noise_resp.text)
        assert noise_body["stored"] == 0, f"expected 0 stored for noise facts, got {noise_body}"
        assert noise_body["rejected"] == 3, f"expected 3 rejected noise facts, got {noise_body}"

        direct_reject = await broker.write("semantic", "short")
        assert direct_reject["status"] == "rejected"
        assert direct_reject["reason"] == "fact_too_short"

        # (a) Storing fact v1 with fact_key="k1" sets valid_from, valid_until=None, superseded_by=None.
        post_v1 = _JsonRequest(
            "POST",
            "/api/memory/facts",
            {
                "facts": [
                    {
                        "fact": "HUD theme defaults to obsidian dark mode",
                        "scope": "ui",
                        "fact_key": "k1",
                        "source": "test-bitemporal",
                    }
                ]
            },
        )
        resp_v1 = await memory_service.handle_memory_facts_post(post_v1)  # type: ignore[arg-type]
        assert resp_v1.status == 200
        body_v1 = json.loads(resp_v1.text)
        assert body_v1["stored"] == 1
        assert len(body_v1["memory_ids"]) == 1
        v1_id = body_v1["memory_ids"][0]

        get_after_v1 = await memory_service.handle_memory_facts_get(
            make_mocked_request("GET", "/api/memory/facts?limit=10")
        )
        facts_v1 = json.loads(get_after_v1.text)["facts"]
        assert len(facts_v1) == 1
        assert facts_v1[0]["id"] == v1_id
        assert facts_v1[0]["fact_key"] == "k1"
        assert facts_v1[0]["valid_from"] is not None
        assert facts_v1[0]["valid_until"] is None
        assert facts_v1[0]["superseded_by"] is None
        # Verify valid_from parses as ISO-8601
        datetime.fromisoformat(facts_v1[0]["valid_from"].replace("Z", "+00:00"))

        await asyncio.sleep(0.01)

        # (b) Storing fact v2 with fact_key="k1" marks v1 superseded_by=v2.id and valid_until!=None.
        post_v2 = _JsonRequest(
            "POST",
            "/api/memory/facts",
            {
                "facts": [
                    {
                        "fact": "HUD theme switched to alabaster light mode",
                        "scope": "ui",
                        "fact_key": "k1",
                        "source": "test-bitemporal",
                    }
                ]
            },
        )
        resp_v2 = await memory_service.handle_memory_facts_post(post_v2)  # type: ignore[arg-type]
        assert resp_v2.status == 200
        body_v2 = json.loads(resp_v2.text)
        assert body_v2["stored"] == 1
        v2_id = body_v2["memory_ids"][0]
        assert v2_id != v1_id

        # (c) Default listing returns only v2 (newest-first).
        get_default = await memory_service.handle_memory_facts_get(
            make_mocked_request("GET", "/api/memory/facts?limit=10")
        )
        assert get_default.status == 200
        default_facts = json.loads(get_default.text)["facts"]
        assert len(default_facts) == 1, f"expected only active v2, got {default_facts}"
        assert default_facts[0]["id"] == v2_id
        assert default_facts[0]["fact"] == "HUD theme switched to alabaster light mode"
        assert default_facts[0]["superseded_by"] is None
        assert default_facts[0]["valid_until"] is None

        # (d) include_superseded=true returns both v2 and v1 (newest-first), with v1 superseded.
        get_all = await memory_service.handle_memory_facts_get(
            make_mocked_request("GET", "/api/memory/facts?limit=10&include_superseded=true")
        )
        assert get_all.status == 200
        all_facts = json.loads(get_all.text)["facts"]
        assert len(all_facts) == 2, f"expected v2 and v1, got {all_facts}"
        assert [f["id"] for f in all_facts] == [v2_id, v1_id], f"expected newest-first [v2, v1], got {all_facts}"
        v2_fact, v1_fact = all_facts[0], all_facts[1]
        assert v2_fact["superseded_by"] is None
        assert v1_fact["superseded_by"] == v2_id, f"expected v1.superseded_by={v2_id}, got {v1_fact}"
        assert v1_fact["valid_until"] is not None, f"expected v1.valid_until!=None, got {v1_fact}"
        datetime.fromisoformat(v1_fact["valid_until"].replace("Z", "+00:00"))

        # (e) Exact normalized text supersession (even without fact_key).
        await asyncio.sleep(0.01)
        res_dup_1 = await broker.write("semantic", "LiteLLM proxy listens on port 4000")
        await asyncio.sleep(0.01)
        res_dup_2 = await broker.write("semantic", "  litellm   proxy listens on port 4000  ")
        assert res_dup_1["status"] == "stored"
        assert res_dup_2["status"] == "stored"
        assert res_dup_1["memory_id"] in res_dup_2.get("superseded_ids", [])

        active_after_dup = await broker.list_recent("semantic", limit=10)
        active_ids = [r["memory_id"] for r in active_after_dup]
        assert res_dup_2["memory_id"] in active_ids
        assert res_dup_1["memory_id"] not in active_ids

        all_after_dup = await broker.list_recent("semantic", limit=10, include_superseded=True)
        dup_1_row = next(r for r in all_after_dup if r["memory_id"] == res_dup_1["memory_id"])
        assert dup_1_row["superseded_by"] == res_dup_2["memory_id"]
        assert dup_1_row["valid_until"] is not None
    finally:
        memory_broker._broker = prev_broker


def main() -> None:
    asyncio.run(_run_all())
    print("PASS: test-bitemporal-memory.py (all bi-temporal metadata, supersession, and write-gate assertions passed)")


if __name__ == "__main__":
    main()
