"""
memory/memory_service.py — MemoryService for the hybrid-coordinator.

Phase R2.3 (Strangler Fig): extracted from http_server.py:run_http_mode() closures.
Handles:
  POST /api/memory/facts      — commit structured facts from aq-commit-facts
  GET  /api/memory/facts      — retrieve stored facts (aq-session-start)
  GET  /memory/journal        — agentic memory journal entries
  GET  /memory/journal/stats  — journal aggregate stats
  *    /memory/supersede*     — temporal memory supersession (delegated to extensions)
  *    /memory/crystalline*   — crystalline session distillation (delegated to extensions)

No runtime DI required — all dependencies importable at module level.
"""

from __future__ import annotations

from datetime import datetime, timezone as _tz
import logging
import time

from aiohttp import web

import agentic_memory_journal as _journal
import memory_broker

logger = logging.getLogger(__name__)

_MIN_FACT_CHARS = 8


def _parse_iso_dt(raw: object) -> datetime | None:
    if raw in (None, "", 0, "0") or isinstance(raw, bool):
        return None
    try:
        dt = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_tz.utc)
        return dt
    except (ValueError, TypeError):
        return None


def _normalize_valid_until(value: object) -> object:
    if value in (None, "", 0, "0", False):
        return None
    return value


# ---------------------------------------------------------------------------
# Route handlers
# ---------------------------------------------------------------------------


async def handle_memory_facts_post(request: web.Request) -> web.Response:
    """POST /api/memory/facts — store structured facts from aq-commit-facts.

    Writes each fact to MemoryBroker semantic store with bi-temporal metadata
    (valid_from, valid_until, superseded_by, fact_key) and write-gate validation.
    Body: {"facts": [{"fact":str, "scope":str, "confidence":float, "source":str,
                      "fact_key":str (optional), "valid_from":str (ISO 8601, optional),
                      "valid_until":str (ISO 8601, optional),
                      "event_time":str (ISO 8601, optional — Phase 60.1 bitemporal)}]}
    """
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)

    facts = data.get("facts") or []
    if not isinstance(facts, list):
        return web.json_response({"error": "facts must be array"}, status=400)

    stored = 0
    rejected = 0
    memory_ids: list[str] = []
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    mb = memory_broker.get_broker()
    for f in facts[:8]:  # cap at 8 per call
        if not isinstance(f, dict):
            rejected += 1
            continue
        fact_text = str(f.get("fact") or "").strip()[:500]
        if len(fact_text) < _MIN_FACT_CHARS:
            rejected += 1
            continue

        now_dt = datetime.now(_tz.utc)
        event_time_dt = _parse_iso_dt(f.get("event_time"))
        valid_from_dt = _parse_iso_dt(f.get("valid_from")) or now_dt
        valid_until_dt = _parse_iso_dt(f.get("valid_until"))
        fact_key = str(f.get("fact_key") or "").strip()[:128] or None

        try:
            result = await mb.write(
                memory_type="semantic",
                content=fact_text,
                valid_from=valid_from_dt,
                valid_until=valid_until_dt,
                event_time=event_time_dt,
                fact_key=fact_key,
                context={
                    "scope":         str(f.get("scope") or "other")[:64],
                    "confidence":    float(f.get("confidence") or 0.8),
                    "source":        str(f.get("source") or "aq-commit-facts")[:128],
                    "valid_from":    valid_from_dt.isoformat(),
                    "valid_until":   valid_until_dt.isoformat() if valid_until_dt else None,
                    "superseded_by": None,
                    "fact_key":      fact_key,
                    "origin":        "commit_facts",
                },
            )
            # "skipped" (dedup) = already present; "queued" = fire-and-forget accepted
            if result.get("status") in {"stored", "skipped", "queued", "success", "superseded"}:
                stored += 1
                mid = result.get("memory_id") or result.get("id")
                if mid:
                    memory_ids.append(str(mid))
            elif result.get("status") == "rejected":
                rejected += 1
            else:
                logger.warning("memory_facts_store_unexpected status=%r result=%r", result.get("status"), result)
        except Exception as _exc:
            logger.warning("memory_facts_store_skip err=%r", _exc)

    return web.json_response({
        "stored": stored,
        "rejected": rejected,
        "memory_ids": memory_ids,
        "timestamp": ts,
    })


async def handle_memory_facts_get(request: web.Request) -> web.Response:
    """GET /api/memory/facts — retrieve stored facts (used by aq-session-start).

    Query params:
      query=<str>              — optional hybrid semantic/RRF search; if omitted, returns
                                 deterministic newest-first active facts from the store
      scope=<str>              — filter by scope
      limit=<int>              — default 10, max 50
      valid_at=<iso8601>       — Phase 60.1: time-travel; return facts valid at this instant
      include_superseded=<bool> — include superseded/expired facts (default false)
    """
    scope = request.rel_url.query.get("scope", "").strip()
    query_param = request.rel_url.query.get("query", "").strip()
    include_superseded = (
        request.rel_url.query.get("include_superseded", "").strip().lower()
        in {"1", "true", "yes"}
    )
    try:
        limit = max(1, min(int(request.rel_url.query.get("limit", "10")), 50))
    except (ValueError, TypeError):
        limit = 10

    valid_at = None
    valid_at_str = request.rel_url.query.get("valid_at", "")
    if valid_at_str:
        valid_at = _parse_iso_dt(valid_at_str)
        if valid_at is None:
            return web.json_response({"error": "invalid valid_at format; use ISO 8601"}, status=400)

    mb = memory_broker.get_broker()
    try:
        if query_param:
            results = await mb.read(
                memory_type="semantic",
                query=query_param,
                top_k=min(limit * 3, 50) if scope else limit,
                valid_at=valid_at,
                include_expired=include_superseded,
                include_superseded=include_superseded,
            )
        else:
            if hasattr(mb, "list_recent"):
                results = await mb.list_recent(
                    memory_type="semantic",
                    scope=scope,
                    limit=limit,
                    valid_at=valid_at,
                    include_expired=include_superseded,
                    include_superseded=include_superseded,
                )
            else:
                from knowledge import memory_manager as _mm
                raw = await _mm.list_agent_memories(
                    memory_type="semantic",
                    scope=scope or None,
                    limit=limit,
                    valid_at=valid_at,
                    include_expired=include_superseded,
                )
                results = raw.get("results", []) if isinstance(raw, dict) else []
    except Exception as _exc:
        return web.json_response({"facts": [], "error": str(_exc)})

    facts = []
    for item in (results if isinstance(results, list) else []):
        content = item.get("content") or item.get("text") or ""
        ctx = item.get("context") or item.get("metadata") or {}
        if scope and ctx.get("scope", "") != scope:
            continue
        superseded_by = ctx.get("superseded_by") if ctx.get("superseded_by") is not None else item.get("superseded_by")
        valid_until = _normalize_valid_until(
            ctx.get("valid_until") if ctx.get("valid_until") is not None else item.get("valid_until")
        )
        if not include_superseded and valid_at is None:
            if superseded_by:
                continue
            if valid_until is not None and memory_broker._is_expired({"valid_until": valid_until}):
                continue
        facts.append({
            "id":             item.get("memory_id") or item.get("id") or ctx.get("memory_id"),
            "fact":           content[:500],
            "scope":          ctx.get("scope", ""),
            "confidence":     ctx.get("confidence", 0.8),
            "source":         ctx.get("source", ""),
            "fact_key":       ctx.get("fact_key") if ctx.get("fact_key") is not None else item.get("fact_key"),
            "event_time":     ctx.get("event_time") or item.get("event_time"),      # Phase 60.1: bitemporal
            "ingestion_time": ctx.get("ingestion_time") or item.get("ingestion_time"),
            "valid_from":     ctx.get("valid_from") if ctx.get("valid_from") is not None else item.get("valid_from"),
            "valid_until":    valid_until,
            "superseded_by":  superseded_by,
        })
    return web.json_response({"facts": facts[:limit]})


async def handle_journal_entries(request: web.Request) -> web.Response:
    """GET /memory/journal — agentic memory journal entries."""
    try:
        params = request.rel_url.query
        entries = await _journal.get_entries(
            limit=int(params.get("limit", "50")),
            model_id=params.get("model_id") or None,
            tier=params.get("tier") or None,
            task_archetype=params.get("task_archetype") or None,
            success_only=params.get("success_only", "").lower() == "true",
            errors_only=params.get("errors_only", "").lower() == "true",
            since_epoch=float(params.get("since_epoch", "0")),
        )
        return web.json_response({"entries": entries, "count": len(entries)})
    except Exception as exc:
        logger.exception("handle_journal_entries error: %s", exc)
        return web.json_response({"error": str(exc)}, status=500)


async def handle_journal_stats(request: web.Request) -> web.Response:
    """GET /memory/journal/stats — journal aggregate statistics."""
    try:
        params = request.rel_url.query
        stats = await _journal.get_stats(
            since_epoch=float(params.get("since_epoch", "0")),
        )
        return web.json_response(stats)
    except Exception as exc:
        logger.exception("handle_journal_stats error: %s", exc)
        return web.json_response({"error": str(exc)}, status=500)


# ---------------------------------------------------------------------------
# Route registration helper (called from router.py)
# ---------------------------------------------------------------------------


def register_routes(app: web.Application) -> None:
    """Register all MemoryService routes on the given aiohttp Application."""
    app.router.add_post("/api/memory/facts", handle_memory_facts_post)
    app.router.add_get("/api/memory/facts", handle_memory_facts_get)
    app.router.add_get("/memory/journal", handle_journal_entries)
    app.router.add_get("/memory/journal/stats", handle_journal_stats)

    # Temporal memory supersession (already extracted to extensions/)
    from extensions import memory_superseder as _superseder_routes
    _superseder_routes.register_routes(app)

    # Crystalline session distillation (already extracted to extensions/)
    from extensions import memory_crystallizer as _crystallizer_routes
    _crystallizer_routes.register_routes(app)
