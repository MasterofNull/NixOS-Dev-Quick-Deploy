"""
Agent memory store/recall module for hybrid-coordinator.

Provides store_agent_memory and recall_agent_memory backed by Qdrant.

Extracted from server.py (Phase 6.1 decomposition).

Usage in server.py:
    import memory_manager
    memory_manager.init(
        qdrant_client=qdrant_client,
        embed_fn=embed_text,
        record_telemetry_fn=record_telemetry_event,
        hybrid_search_fn=hybrid_search,
        tree_search_fn=tree_search,
        memory_collections=MEMORY_COLLECTIONS,
    )
    result = await memory_manager.store_agent_memory("episodic", "summary...")
    result = await memory_manager.recall_agent_memory("query")
"""

import asyncio
import logging
import json
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional
from uuid import uuid4

from qdrant_client.models import PointStruct

from config import Config
from rag_reflection import (
    reflect_on_retrieval,
    should_reflect,
    get_reflection_stats,
)
from shared.telemetry_privacy import redact_secrets, scrub_telemetry_payload

logger = logging.getLogger("hybrid-coordinator")

LEGACY_MEMORY_TYPE_ALIASES = {
    "fact": "semantic",
    "decision": "procedural",
    "context": "episodic",
    "error": "error_solutions",
    "error_solution": "error_solutions",
    "interaction": "interaction_history",
}

# Injected from server.py
_qdrant: Optional[Any] = None
_embed: Optional[Callable] = None
_record_telemetry: Optional[Callable] = None
_hybrid_search: Optional[Callable] = None
_tree_search: Optional[Callable] = None
_memory_collections: Dict[str, str] = {}

MAX_MEMORY_SUMMARY_CHARS = 2000
MAX_MEMORY_CONTENT_CHARS = 8000
MAX_MEMORY_METADATA_JSON_CHARS = 12000

# Batch 2.1: Memory system improvements
MEMORY_DEDUP_THRESHOLD = 0.95  # Cosine similarity threshold for deduplication
MEMORY_RETRY_ATTEMPTS = 3
MEMORY_RETRY_BASE_DELAY = 0.5  # seconds

@dataclass
class MemoryLatencyMetrics:
    """Tracks memory operation latency."""
    store_latencies: deque = field(default_factory=lambda: deque(maxlen=100))
    recall_latencies: deque = field(default_factory=lambda: deque(maxlen=100))
    dedup_skips: int = 0
    retry_successes: int = 0
    retry_failures: int = 0

_memory_metrics = MemoryLatencyMetrics()


def _coerce_temporal_float(value: Any, *, default: float = 0.0) -> float:
    """Normalize memory temporal fields to epoch seconds with sub-second precision."""
    if value in (None, "", False) or isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return default
        try:
            return float(stripped)
        except ValueError:
            pass
        try:
            parsed = datetime.fromisoformat(stripped.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.timestamp()
        except ValueError:
            logger.debug(
                "Ignoring unparsable memory temporal field (type=%s, len=%d)",
                type(value).__name__,
                len(stripped),
            )
            return default
    return default


def _coerce_temporal_epoch(value: Any, *, default: int = 0) -> int:
    """Normalize memory temporal fields to integer epoch seconds.

    MemoryBroker writes ISO-8601 timestamps, while older direct memory writes
    used integer epochs. Recall filtering must accept both shapes; otherwise
    broker-written memories can become unretrievable or raise type errors during
    `valid_from` / `valid_until` comparisons.
    """
    return int(_coerce_temporal_float(value, default=float(default)))


def normalize_memory_type(memory_type: str) -> str:
    """Map legacy caller aliases onto canonical memory tiers."""
    normalized = str(memory_type or "").strip().lower()
    return LEGACY_MEMORY_TYPE_ALIASES.get(normalized, normalized)


def coerce_memory_summary(summary: Optional[str], content: Optional[str]) -> str:
    """Prefer explicit summary, but fall back to content for legacy callers."""
    summary_text = str(summary or "").strip()
    if summary_text:
        return summary_text
    return str(content or "").strip()


# Phase 12.3 — Memory validation gate (PoW): block poisoned or trivially empty writes.
_MEMORY_POISON_TOKENS = frozenset({
    "<|im_end|>", "<|endoftext|>", "</s>", "<|end|>",
    "<|eot_id|>", "<|start_header_id|>", "<|end_header_id|>",
})
_MEMORY_MIN_CONTENT_CHARS = 20


def validate_memory_content(summary: str, content: Optional[str]) -> None:
    """Raise ValueError if the memory payload fails basic quality checks.

    Guards:
    - Trivially short summary/content (likely noise or an empty agent call)
    - Stop-token leakage that would poison the vector index with model artifacts
    """
    text = (str(content or "") + " " + summary).strip()
    if len(text) < _MEMORY_MIN_CONTENT_CHARS:
        raise ValueError(
            f"memory_too_short: combined content+summary must be "
            f">={_MEMORY_MIN_CONTENT_CHARS} chars, got {len(text)}"
        )
    for tok in _MEMORY_POISON_TOKENS:
        if tok in text:
            raise ValueError(
                f"memory_poison_token: payload contains stop token '{tok}'"
            )


def _sanitize_memory_text(value: Optional[str], *, field_name: str, max_chars: int) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    redacted, detected = redact_secrets(text)
    if detected:
        logger.warning(
            "memory_secret_redacted field=%s redacted=%s count=%d",
            field_name,
            True,
            len(detected),
        )
    return redacted[:max_chars]


def _sanitize_metadata(metadata: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not metadata:
        return {}
    scrubbed = scrub_telemetry_payload(metadata)
    try:
        encoded = json.dumps(scrubbed, sort_keys=True)
    except TypeError:
        encoded = json.dumps(scrub_telemetry_payload({"value": str(metadata)}), sort_keys=True)
        scrubbed = json.loads(encoded)["value"]
        return {"value": str(scrubbed)[:MAX_MEMORY_METADATA_JSON_CHARS]}
    if len(encoded) > MAX_MEMORY_METADATA_JSON_CHARS:
        logger.warning("memory_metadata_truncated size=%d", len(encoded))
        return {"truncated_metadata": encoded[:MAX_MEMORY_METADATA_JSON_CHARS]}
    return scrubbed


def _cosine_similarity(vec1: List[float], vec2: List[float]) -> float:
    """Calculate cosine similarity between two vectors."""
    if len(vec1) != len(vec2):
        return 0.0
    dot_product = sum(a * b for a, b in zip(vec1, vec2))
    magnitude1 = sum(a * a for a in vec1) ** 0.5
    magnitude2 = sum(b * b for b in vec2) ** 0.5
    if magnitude1 == 0 or magnitude2 == 0:
        return 0.0
    return dot_product / (magnitude1 * magnitude2)


def _query_qdrant_points(
    collection: str,
    embedding: List[float],
    *,
    limit: int,
    score_threshold: Optional[float] = None,
) -> List[Any]:
    """Support both legacy and current Qdrant client query APIs."""
    query_points = getattr(_qdrant, "query_points", None)
    if callable(query_points):
        result = query_points(
            collection_name=collection,
            query=embedding,
            limit=limit,
            score_threshold=score_threshold,
        )
        return list(getattr(result, "points", []) or [])

    legacy_search = getattr(_qdrant, "search", None)
    if callable(legacy_search):
        return list(
            legacy_search(
                collection_name=collection,
                query_vector=embedding,
                limit=limit,
                score_threshold=score_threshold,
            )
            or []
        )

    raise AttributeError("Qdrant client supports neither query_points nor search")


async def _check_memory_duplicate(
    collection: str,
    embedding: List[float],
    threshold: float = MEMORY_DEDUP_THRESHOLD
) -> bool:
    """Check if a similar memory already exists. Returns True if duplicate found."""
    try:
        search_results = _query_qdrant_points(
            collection,
            embedding,
            limit=1,
        )
        if search_results and len(search_results) > 0:
            top_score = search_results[0].score
            if top_score >= threshold:
                logger.debug(f"Duplicate memory detected (score={top_score:.3f} >= {threshold})")
                return True
        return False
    except Exception as exc:
        logger.warning(f"Deduplication check failed: {exc}")
        return False  # Proceed with storage if check fails


def init(
    *,
    qdrant_client: Any,
    embed_fn: Callable,
    record_telemetry_fn: Callable,
    hybrid_search_fn: Callable,
    tree_search_fn: Callable,
    memory_collections: Dict[str, str],
) -> None:
    """Inject runtime dependencies. Call once from server.py initialize_server()."""
    global _qdrant, _embed, _record_telemetry, _hybrid_search, _tree_search, _memory_collections
    _qdrant = qdrant_client
    _embed = embed_fn
    _record_telemetry = record_telemetry_fn
    _hybrid_search = hybrid_search_fn
    _tree_search = tree_search_fn
    _memory_collections = memory_collections


async def store_agent_memory(
    memory_type: str,
    summary: str,
    *,
    content: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Store agent memory in typed collections with retry and deduplication (Batch 2.1)."""
    start_time = time.time()

    if not Config.AI_MEMORY_ENABLED:
        return {"status": "disabled"}

    normalized_type = normalize_memory_type(memory_type)
    normalized_summary = _sanitize_memory_text(
        coerce_memory_summary(summary, content),
        field_name="summary",
        max_chars=MAX_MEMORY_SUMMARY_CHARS,
    )
    if not normalized_summary:
        raise ValueError("summary or content required")

    collection = _memory_collections.get(normalized_type)
    if not collection:
        raise ValueError("memory_type must be episodic|semantic|procedural|error_solutions|interaction_history")

    sanitized_content = _sanitize_memory_text(
        content or normalized_summary,
        field_name="content",
        max_chars=MAX_MEMORY_CONTENT_CHARS,
    )
    sanitized_metadata = _sanitize_metadata(metadata)
    
    # Phase 13.1: Temporal Facts (valid_from/valid_until)
    now_ts = int(datetime.now().timestamp())
    valid_from = _coerce_temporal_epoch(sanitized_metadata.pop("valid_from", now_ts), default=now_ts)
    valid_until = _coerce_temporal_epoch(sanitized_metadata.pop("valid_until", 0), default=0) # 0 means forever
    
    memory_id = str(uuid4())
    payload = {
        "memory_id": memory_id,
        "memory_type": normalized_type,
        "summary": normalized_summary,
        "content": sanitized_content,
        "timestamp": now_ts,
        "valid_from": valid_from,
        "valid_until": valid_until,
    }
    if sanitized_metadata:
        payload.update(sanitized_metadata)

    # Fire-and-forget: schedule the blocking embed+dedup+upsert as a background task.
    # The embedding RPC to llama-embed blocks 7s P50; callers don't need confirmation.
    # memory_id is pre-generated so callers can reference it before storage completes.
    asyncio.create_task(
        _persist_agent_memory(
            memory_id=memory_id,
            collection=collection,
            normalized_type=normalized_type,
            payload=payload,
            embed_text=f"{normalized_type}\n{normalized_summary}\n{sanitized_content}",
        )
    )
    return {
        "status": "queued",
        "memory_id": memory_id,
        "memory_type": normalized_type,
    }


async def _persist_agent_memory(
    *,
    memory_id: str,
    collection: str,
    normalized_type: str,
    payload: Dict[str, Any],
    embed_text: str,
) -> None:
    """Background coroutine: embed, dedup-check, and upsert a memory point."""
    start_time = time.time()
    try:
        embedding = await _embed(embed_text)

        # Batch 2.1: Deduplication check
        is_duplicate = await _check_memory_duplicate(collection, embedding)
        if is_duplicate:
            _memory_metrics.dedup_skips += 1
            return

        # Batch 2.1: Retry logic with exponential backoff
        last_exception = None
        for attempt in range(MEMORY_RETRY_ATTEMPTS):
            try:
                _qdrant.upsert(
                    collection_name=collection,
                    points=[PointStruct(id=memory_id, vector=embedding, payload=payload)],
                )
                if attempt > 0:
                    _memory_metrics.retry_successes += 1
                    logger.info(f"Memory store succeeded on retry attempt {attempt + 1}")

                elapsed_ms = (time.time() - start_time) * 1000
                _memory_metrics.store_latencies.append(elapsed_ms)
                _record_telemetry(
                    "agent_memory_store",
                    {
                        "memory_id": memory_id,
                        "memory_type": normalized_type,
                        "collection": collection,
                        "latency_ms": round(elapsed_ms, 1),
                        "retry_attempt": attempt,
                    },
                )
                return

            except Exception as exc:
                error_text = str(exc)
                if "Vector dimension error" in error_text:
                    logger.warning(
                        "Agent memory storage disabled due to embedding/collection dimension mismatch",
                        extra={"memory_type": normalized_type, "collection": collection, "memory_id": memory_id},
                    )
                    return

                last_exception = exc
                if attempt < MEMORY_RETRY_ATTEMPTS - 1:
                    delay = MEMORY_RETRY_BASE_DELAY * (2 ** attempt)
                    logger.warning(
                        f"Memory store failed on attempt {attempt + 1}/{MEMORY_RETRY_ATTEMPTS}, retrying in {delay}s: {exc}"
                    )
                    await asyncio.sleep(delay)
                else:
                    _memory_metrics.retry_failures += 1
                    logger.error(f"Memory store failed after {MEMORY_RETRY_ATTEMPTS} attempts: {exc}")

        if last_exception:
            raise last_exception

    except Exception as exc:
        logger.error(f"Background memory persist failed for {memory_id}: {exc}")


def _build_memory_row(
    payload: Dict[str, Any],
    *,
    point_id: Any,
    score: Any,
    sources: Any,
    valid_from: int,
    valid_until: int,
) -> Dict[str, Any]:
    """Normalize a Qdrant memory point payload into the standard recall row dict."""
    return {
        "memory_id": payload.get("memory_id") or point_id,
        "memory_type": payload.get("memory_type"),
        "summary": payload.get("summary"),
        "content": payload.get("content"),
        "score": score,
        "sources": sources,
        "source": payload.get("source"),
        "source_agent": payload.get("source_agent") or payload.get("agent_id"),
        "event_time": payload.get("event_time"),
        "ingestion_time": payload.get("ingestion_time"),
        "valid_from": valid_from,
        "valid_until": valid_until,
        "supersedes": payload.get("supersedes"),
        "superseded_by": payload.get("superseded_by"),
        "schema_version": payload.get("schema_version") or payload.get("memory_schema_version"),
        # Preserve sanitized payload metadata for MemoryBroker consumers
        # such as /api/memory/facts scope filtering and supersession.
        "metadata": payload,
        "context": payload,
    }


def _scroll_memory_points(collection: str, *, scope: Optional[str] = None) -> List[Any]:
    """Scroll all points in a memory collection synchronously (called via to_thread)."""
    scroll_filter = None
    if scope:
        try:
            from qdrant_client.models import FieldCondition, Filter, MatchValue

            scroll_filter = Filter(
                must=[FieldCondition(key="scope", match=MatchValue(value=scope))]
            )
        except Exception:
            scroll_filter = None

    points: List[Any] = []
    offset: Any = None
    for _ in range(200):  # bounded guard (100k points max)
        batch, next_offset = _qdrant.scroll(
            collection_name=collection,
            scroll_filter=scroll_filter,
            limit=500,
            offset=offset,
            with_payload=True,
            with_vectors=False,
        )
        if not batch:
            break
        points.extend(batch)
        if next_offset is None:
            break
        offset = next_offset
    return points


async def list_agent_memories(
    memory_type: str = "semantic",
    *,
    scope: Optional[str] = None,
    limit: Optional[int] = None,
    valid_at: Optional[datetime] = None,
    include_expired: bool = False,
) -> Dict[str, Any]:
    """List active memories deterministically newest-first without a search query."""
    start_time = time.time()

    if not Config.AI_MEMORY_ENABLED:
        return {"status": "disabled", "results": []}

    normalized_type = normalize_memory_type(memory_type)
    collection = _memory_collections.get(normalized_type)
    if not collection or _qdrant is None:
        return {"status": "ok", "results": []}

    limit_value = max(1, int(limit or Config.AI_MEMORY_MAX_RECALL_ITEMS))
    scope_filter = str(scope or "").strip() or None

    points = await asyncio.to_thread(_scroll_memory_points, collection, scope=scope_filter)

    superseded_ids: set[str] = set()
    raw_points: List[tuple[Any, Dict[str, Any]]] = []
    for pt in points:
        payload = getattr(pt, "payload", None) or {}
        if not isinstance(payload, dict):
            continue
        sid = payload.get("supersedes")
        if sid:
            superseded_ids.add(str(sid))
        raw_points.append((getattr(pt, "id", None), payload))

    now_ts = int(time.time())
    filter_ts = int(valid_at.timestamp()) if isinstance(valid_at, datetime) else now_ts
    candidates: List[tuple[tuple[float, float, float, float, float, str], Dict[str, Any]]] = []

    for pt_id, payload in raw_points:
        mem_id = str(payload.get("memory_id") or pt_id or "")
        if mem_id and mem_id in superseded_ids:
            continue
        if scope_filter and str(payload.get("scope") or "") != scope_filter:
            continue

        vf = _coerce_temporal_epoch(payload.get("valid_from", 0), default=0)
        vu = _coerce_temporal_epoch(payload.get("valid_until", 0), default=0)
        if valid_at is not None:
            if vf > 0 and filter_ts < vf:
                continue
            if vu > 0 and filter_ts >= vu:
                continue
        elif not include_expired:
            if vu > 0 and now_ts >= vu:
                continue

        ingestion_ts = _coerce_temporal_float(payload.get("ingestion_time"), default=0.0)
        ts_val = _coerce_temporal_float(payload.get("timestamp"), default=0.0)
        vf_val = _coerce_temporal_float(payload.get("valid_from"), default=0.0)
        event_ts = _coerce_temporal_float(payload.get("event_time"), default=0.0)
        primary_ts = max(ingestion_ts, ts_val, vf_val)
        sort_key = (primary_ts, ingestion_ts, ts_val, vf_val, event_ts, mem_id)

        row = _build_memory_row(
            payload,
            point_id=pt_id,
            score=None,
            sources=["scroll"],
            valid_from=vf,
            valid_until=vu,
        )
        candidates.append((sort_key, row))

    candidates.sort(key=lambda pair: pair[0], reverse=True)
    memory_rows = [row for _, row in candidates[:limit_value]]

    elapsed_ms = (time.time() - start_time) * 1000
    _memory_metrics.recall_latencies.append(elapsed_ms)

    return {
        "status": "ok",
        "mode": "chronological",
        "results": memory_rows,
        "latency_ms": round(elapsed_ms, 1),
    }


async def recall_agent_memory(
    query: str,
    memory_types: Optional[List[str]] = None,
    limit: Optional[int] = None,
    retrieval_mode: str = "hybrid",
    valid_at: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Recall memories using hybrid/tree retrieval with latency tracking (Batch 2.1)."""
    start_time = time.time()

    if not Config.AI_MEMORY_ENABLED:
        return {"status": "disabled", "results": []}

    requested_types = [normalize_memory_type(item) for item in (memory_types or list(_memory_collections.keys()))]
    collections = [_memory_collections[m] for m in requested_types if m in _memory_collections]
    if not collections:
        return {"status": "ok", "results": []}

    limit_value = max(1, int(limit or Config.AI_MEMORY_MAX_RECALL_ITEMS))
    use_tree = retrieval_mode == "tree" and Config.AI_TREE_SEARCH_ENABLED
    sanitized_query = _sanitize_memory_text(query, field_name="query", max_chars=512)
    mode = "tree" if use_tree else "hybrid"
    valid_at_iso = valid_at.isoformat() if isinstance(valid_at, datetime) else None
    retrieval_plan: Dict[str, Any] = {
        "schema_version": "retrieval_plan.v1",
        "query": sanitized_query,
        "memory_types": requested_types,
        "collections": collections,
        "strategies": [mode],
        "filters": {
            "valid_at": valid_at_iso,
            "exclude_expired": valid_at_iso is None,
            "exclude_superseded": True,
        },
        "candidate_limit": limit_value,
        "final_k": limit_value,
    }

    if use_tree:
        search_result = await _tree_search(
            query=sanitized_query,
            collections=collections,
            limit=limit_value,
            keyword_limit=limit_value,
            score_threshold=Config.AI_SEARCH_SCORE_THRESHOLD,
        )
    else:
        search_result = await _hybrid_search(
            query=sanitized_query,
            collections=collections,
            limit=limit_value,
            keyword_limit=limit_value,
            score_threshold=Config.AI_SEARCH_SCORE_THRESHOLD,
        )

    raw_results = search_result.get("combined_results", [])
    retrieval_plan["candidate_count"] = len(raw_results)

    # Batch 9.1: Reflection loop for RAG quality improvement
    reflection_metadata = None
    if should_reflect(sanitized_query):
        # Helper function for retry
        async def _retry_search(expanded_query: str):
            if use_tree:
                return await _tree_search(
                    query=expanded_query,
                    collections=collections,
                    limit=limit_value,
                    keyword_limit=limit_value,
                    score_threshold=Config.AI_SEARCH_SCORE_THRESHOLD,
                )
            else:
                return await _hybrid_search(
                    query=expanded_query,
                    collections=collections,
                    limit=limit_value,
                    keyword_limit=limit_value,
                    score_threshold=Config.AI_SEARCH_SCORE_THRESHOLD,
                )

        # Apply reflection loop
        final_results, reflection_metadata = await reflect_on_retrieval(
            query=sanitized_query,
            results=raw_results,
            retrieval_func=_retry_search,
            min_confidence=0.6,
            max_retries=2,
        )
        raw_results = final_results
        retrieval_plan["strategies"].append("reflection")
        retrieval_plan["reflection_applied"] = True
        retrieval_plan["candidate_count_after_reflection"] = len(raw_results)
    else:
        retrieval_plan["reflection_applied"] = False

    memory_rows = []
    now_ts = int(time.time())
    filter_ts = int(valid_at.timestamp()) if isinstance(valid_at, datetime) else now_ts
    
    for item in raw_results:
        payload = item.get("payload") or {}
        
        # Phase 13.1: Temporal filtering
        vf = _coerce_temporal_epoch(payload.get("valid_from", 0), default=0)
        vu = _coerce_temporal_epoch(payload.get("valid_until", 0), default=0)
        
        if vf > 0 and filter_ts < vf:
            continue # Not yet valid
        if vu > 0 and filter_ts >= vu:
            continue # Expired
            
        memory_rows.append(
            _build_memory_row(
                payload,
                point_id=item.get("id"),
                score=item.get("score"),
                sources=item.get("sources"),
                valid_from=vf,
                valid_until=vu,
            )
        )
        if len(memory_rows) >= limit_value:
            break

    # Batch 2.1: Track recall latency
    elapsed_ms = (time.time() - start_time) * 1000
    _memory_metrics.recall_latencies.append(elapsed_ms)

    _record_telemetry(
        "agent_memory_recall",
        {
            "query": sanitized_query[:200],
            "results": len(memory_rows),
            "mode": "tree" if use_tree else "hybrid",
            "memory_types": requested_types,
            "retrieval_plan": retrieval_plan,
            "reflection_applied": reflection_metadata is not None,
            "reflection_retries": reflection_metadata.get("retry_count", 0) if reflection_metadata else 0,
            "latency_ms": round(elapsed_ms, 1),
        },
    )

    result = {
        "status": "ok",
        "query": sanitized_query,
        "mode": mode,
        "results": memory_rows,
        "retrieval_plan": {**retrieval_plan, "final_count": len(memory_rows)},
        "latency_ms": round(elapsed_ms, 1),
    }

    # Include reflection metadata if applied
    if reflection_metadata:
        result["reflection"] = reflection_metadata

    return result


# ---------------------------------------------------------------------------
# Batch 2.1: Memory Latency Metrics
# ---------------------------------------------------------------------------

def get_memory_latency_metrics() -> Dict[str, Any]:
    """
    Get memory operation latency and reliability metrics.

    Returns:
        Dictionary with latency stats, dedup/retry counters
    """
    store_latencies_list = list(_memory_metrics.store_latencies)
    recall_latencies_list = list(_memory_metrics.recall_latencies)

    store_avg = sum(store_latencies_list) / len(store_latencies_list) if store_latencies_list else 0.0
    recall_avg = sum(recall_latencies_list) / len(recall_latencies_list) if recall_latencies_list else 0.0

    # P95 calculation
    def p95(values):
        if not values:
            return 0.0
        sorted_vals = sorted(values)
        idx = int(len(sorted_vals) * 0.95)
        return sorted_vals[min(idx, len(sorted_vals) - 1)]

    return {
        "store_latency_avg_ms": round(store_avg, 1),
        "store_latency_p95_ms": round(p95(store_latencies_list), 1),
        "recall_latency_avg_ms": round(recall_avg, 1),
        "recall_latency_p95_ms": round(p95(recall_latencies_list), 1),
        "total_store_ops": len(store_latencies_list),
        "total_recall_ops": len(recall_latencies_list),
        "dedup_skips": _memory_metrics.dedup_skips,
        "retry_successes": _memory_metrics.retry_successes,
        "retry_failures": _memory_metrics.retry_failures,
        "active": True,
    }
