"""
memory_broker.py — Unified memory abstraction layer (Phase 54.1)

Wraps the existing store_agent_memory / recall_agent_memory callables from
memory_manager.py with:
  - Typed memory taxonomy: working | episodic | semantic | procedural
  - Temporal validity: valid_from / valid_until metadata on every write
  - Contradiction detection: cosine similarity + keyword antonyms flag conflicts
  - Single callable interface for all coordinator code

Usage:
    from memory_broker import MemoryBroker, get_broker

    broker = get_broker()
    await broker.write("semantic", "Python asyncio uses an event loop", context={"source": "docs"})
    results = await broker.read("semantic", "how does asyncio work", top_k=3)

    # Temporal write (expires in 1 hour):
    await broker.write("working", "current task: deploy phase 54", ttl_seconds=3600)
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timezone, timedelta
from typing import Any, Callable, Dict, List, Optional

import memory_superseder
import consensus_manager

logger = logging.getLogger("hybrid-coordinator")

# Memory read/write timeout — configurable for cold-start or high-load environments.
# Increase AI_MEMORY_BROKER_RW_TIMEOUT_S if reads time out on post-rebuild cold Qdrant.
_BROKER_RW_TIMEOUT: float = float(os.environ.get("AI_MEMORY_BROKER_RW_TIMEOUT_S", "10.0"))

# Write-gate minimum fact length (rejects empty/trivial noise facts cleanly).
_MIN_FACT_CHARS: int = 8

# ---------------------------------------------------------------------------
# Valid memory types — matches Qdrant collection suffixes in memory_manager.py
# ---------------------------------------------------------------------------
MEMORY_TYPES = frozenset({"working", "episodic", "semantic", "procedural", "error_solutions", "interaction_history"})

# Contradiction signal pairs (heuristic; expands over time)
_CONTRADICTION_ANTONYMS: List[tuple] = [
    ("enabled", "disabled"),
    ("active", "inactive"),
    ("up", "down"),
    ("healthy", "unhealthy"),
    ("available", "unavailable"),
    ("true", "false"),
    ("on", "off"),
]

# ---------------------------------------------------------------------------
# Module-level references — injected via init() from server.py
# ---------------------------------------------------------------------------
_store_fn: Optional[Callable] = None
_recall_fn: Optional[Callable] = None
_list_fn: Optional[Callable] = None
_broker: Optional["MemoryBroker"] = None


def init(store_fn: Callable, recall_fn: Callable, list_fn: Optional[Callable] = None) -> None:
    """Wire in store/recall callables from server.py. Call once at startup."""
    global _store_fn, _recall_fn, _list_fn, _broker
    _store_fn = store_fn
    _recall_fn = recall_fn
    _list_fn = list_fn
    _broker = MemoryBroker(
        store_fn=store_fn,
        recall_fn=recall_fn,
        superseder=memory_superseder.get_superseder(),
        consensus_manager=consensus_manager.get_manager(),
        list_fn=list_fn,
    )
    consensus_manager.init(broker=_broker)
    logger.info("memory_broker: initialized (store=%s recall=%s)", store_fn, recall_fn)


def get_broker() -> "MemoryBroker":
    """Return the singleton MemoryBroker; raises if init() has not been called."""
    if _broker is None:
        raise RuntimeError("MemoryBroker not initialized — call memory_broker.init() first")
    return _broker


# ---------------------------------------------------------------------------
# MemoryBroker
# ---------------------------------------------------------------------------

class MemoryBroker:
    """
    Unified read/write interface for all coordinator memory stores.

    All writes carry ISO-8601 timestamps for temporal filtering.
    Contradiction detection flags conflicting facts rather than silently
    overwriting them.
    """

    def __init__(
        self,
        store_fn: Callable,
        recall_fn: Callable,
        superseder: Optional[Any] = None,
        consensus_manager: Optional[Any] = None,
        list_fn: Optional[Callable] = None,
    ) -> None:
        self._store = store_fn
        self._recall = recall_fn
        self._superseder = superseder
        self._consensus = consensus_manager
        self._list = list_fn
        # Bi-temporal supersession index: old_id -> {"superseded_by": new_id, "valid_until": iso, "reason": str}
        self._superseded_records: Dict[str, Dict[str, Any]] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def write(
        self,
        memory_type: str,
        content: str,
        *,
        context: Optional[Dict[str, Any]] = None,
        ttl_seconds: Optional[int] = None,
        valid_from: Optional[datetime] = None,
        valid_until: Optional[datetime] = None,
        event_time: Optional[datetime] = None,  # Phase 60.1: when the real-world event occurred
        fact_key: Optional[str] = None,         # Bi-temporal subject/topic key for deterministic supersession
        source: str = "coordinator",
        check_contradictions: bool = True,
        supersede: bool = True,
        promote: bool = True,
    ) -> Dict[str, Any]:
        """
        Write a memory entry with write-gate validation, contradiction detection,
        and bi-temporal supersession (valid_from / valid_until / superseded_by).
        """
        _validate_type(memory_type)

        # Write-gate: reject empty or trivially short noise facts cleanly.
        normalized_content = str(content or "").strip()
        if len(normalized_content) < _MIN_FACT_CHARS:
            logger.debug(
                "memory_broker.write_rejected reason=fact_too_short type=%s len=%d",
                memory_type,
                len(normalized_content),
            )
            return {
                "status": "rejected",
                "reason": "fact_too_short",
                "min_chars": _MIN_FACT_CHARS,
                "memory_type": memory_type,
            }

        ctx_dict: Dict[str, Any] = dict(context) if isinstance(context, dict) else {}
        raw_fact_key = fact_key if fact_key is not None else ctx_dict.get("fact_key")
        fact_key_val: Optional[str] = str(raw_fact_key or "").strip()[:128] or None
        norm_content_key = _normalize_fact_text(normalized_content)

        superseded_id = None
        bitemporal_matches: List[tuple[Dict[str, Any], str]] = []

        # Bi-temporal write-gate: find active facts sharing fact_key or exact normalized text.
        if supersede:
            bitemporal_matches = await self._find_supersession_candidates(
                memory_type=memory_type,
                normalized_content=normalized_content,
                norm_content_key=norm_content_key,
                fact_key=fact_key_val,
            )

        # Phase 55.1 — Memory Supersession (Logical Versioning)
        if check_contradictions:
            existing = await self.read(memory_type, normalized_content, top_k=2, include_superseded=True)
            for entry in existing:
                if self.check_contradiction(entry.get("content", ""), normalized_content):
                    # Phase 65.2 (Gemini security condition): never auto-supersede active_constraint facts.
                    # Constraint facts require explicit human review — auto-supersession is disabled for them.
                    entry_state = (entry.get("metadata") or {}).get("state") or entry.get("state") or ""
                    if entry_state == "active_constraint":
                        logger.warning(
                            "memory_broker.contradiction_blocked_constraint type=%s conflicting_id=%s",
                            memory_type, entry.get("id"),
                        )
                        # Emit safety event so dashboard surfaces the blocked attempt
                        asyncio.create_task(self._emit_contradiction_event(
                            entry.get("id", ""), normalized_content, blocked=True
                        ))
                        return {
                            "status": "contradiction_blocked",
                            "memory_type": memory_type,
                            "conflicting_entry": entry.get("id"),
                            "reason": "Contradicts an active_constraint fact — requires explicit review",
                        }

                    if supersede and self._superseder:
                        superseded_id = self._superseder.resolve_lineage(normalized_content, [entry])
                        logger.info(
                            "memory_broker.superseding: old_id=%s content=%r -> new_content=%r",
                            superseded_id, entry.get("content"), normalized_content
                        )
                        # Phase 65.2: emit contradiction_detected event after successful supersession
                        asyncio.create_task(self._emit_contradiction_event(
                            superseded_id or entry.get("id", ""), normalized_content, blocked=False
                        ))
                        break  # Only supersede the most relevant match
                    elif supersede and bitemporal_matches:
                        # Key/text match handles bi-temporal supersession even without a superseder ledger.
                        break
                    else:
                        logger.warning(
                            "memory_broker.contradiction detected type=%s content=%r existing=%r",
                            memory_type, normalized_content, entry.get("content")
                        )
                        return {
                            "status": "contradiction_blocked",
                            "memory_type": memory_type,
                            "conflicting_entry": entry.get("id"),
                            "reason": "New entry contradicts existing memory"
                        }

        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        valid_from_dt = _parse_optional_dt(valid_from) or _parse_optional_dt(ctx_dict.get("valid_from")) or now
        valid_until_dt = _parse_optional_dt(valid_until)
        if valid_until_dt is None and ctx_dict.get("valid_until") not in (None, "", 0, "0"):
            valid_until_dt = _parse_optional_dt(ctx_dict.get("valid_until"))
        if ttl_seconds is not None and valid_until_dt is None:
            valid_until_dt = now + timedelta(seconds=ttl_seconds)

        metadata: Dict[str, Any] = {
            "memory_type": memory_type,
            "valid_from": valid_from_dt.isoformat(),
            "valid_until": valid_until_dt.isoformat() if valid_until_dt else None,
            "superseded_by": None,
            "fact_key": fact_key_val,
            # Phase 60.1: bitemporal — event_time = when the real-world event occurred
            # ingestion_time is implicit (now). event_time defaults to ingestion_time.
            "event_time": (event_time or now).isoformat(),
            "ingestion_time": now_iso,
            "source": source,
            "broker_write": True,
        }

        if superseded_id and self._superseder:
            metadata.update(self._superseder.prepare_superseded_metadata(superseded_id))

        if ctx_dict:
            metadata.update(ctx_dict)
            # Keep canonical bi-temporal fields well-formed after context merge.
            metadata["valid_from"] = valid_from_dt.isoformat()
            metadata["valid_until"] = valid_until_dt.isoformat() if valid_until_dt else None
            metadata["superseded_by"] = None
            metadata["fact_key"] = fact_key_val

        try:
            start_time = time.perf_counter()
            result = await asyncio.wait_for(
                self._store(
                    memory_type=memory_type,
                    summary=normalized_content,
                    content=normalized_content,
                    metadata=metadata,
                ),
                timeout=8.0,
            )
            latency = time.perf_counter() - start_time
            new_id = str(result.get("memory_id") or result.get("id") or "").strip()
            logger.debug(
                "memory_broker.write type=%s len=%d id=%s supersedes=%s key_matches=%d",
                memory_type, len(normalized_content), new_id or "?", superseded_id, len(bitemporal_matches)
            )
            status = "superseded" if (superseded_id or bitemporal_matches) else "success"

            # Phase 60.2 + Bi-temporal supersession: record supersession only after
            # the replacement write is accepted.
            superseded_old_ids: List[str] = []
            if result.get("status") in {"stored", "success", "queued"}:
                if bitemporal_matches and new_id:
                    for old_entry, match_reason in bitemporal_matches:
                        old_id = str(old_entry.get("memory_id") or old_entry.get("id") or "").strip()
                        if not old_id or old_id == new_id:
                            continue
                        await self._mark_superseded(
                            memory_type=memory_type,
                            entry=old_entry,
                            old_id=old_id,
                            new_id=new_id,
                            valid_until_iso=now_iso,
                            replacement=normalized_content,
                            reason=match_reason,
                        )
                        superseded_old_ids.append(old_id)

                if superseded_id and superseded_id not in superseded_old_ids:
                    if new_id:
                        await self._mark_superseded(
                            memory_type=memory_type,
                            entry=None,
                            old_id=str(superseded_id),
                            new_id=new_id,
                            valid_until_iso=now_iso,
                            replacement=normalized_content,
                            reason="contradiction_detected",
                        )
                        superseded_old_ids.append(str(superseded_id))
                    elif self._superseder:
                        try:
                            await self._superseder.supersede(
                                fact_id=superseded_id,
                                replacement=normalized_content[:500],
                                reason="contradiction_detected",
                            )
                        except Exception as _sup_exc:
                            logger.warning("memory_broker.supersede_record_failed exc=%s", _sup_exc)

            if superseded_old_ids or superseded_id:
                try:
                    from metrics import MEMORY_SUPERSESSIONS_TOTAL
                    MEMORY_SUPERSESSIONS_TOTAL.labels(memory_type=memory_type).inc()
                except (ImportError, Exception):
                    pass

            _record_broker_metrics("write", memory_type, status, latency)

            # Phase 57 — Global Consensus: Evaluate for Institutional Promotion
            if result.get("status") in ["stored", "success"] and promote and self._consensus:
                # Do not re-promote institutional facts to avoid infinite loops
                if not metadata.get("institutional"):
                    asyncio.create_task(self._consensus.evaluate_for_promotion(
                        memory_type=memory_type,
                        content=normalized_content,
                        metadata=metadata
                    ))

            if superseded_old_ids and isinstance(result, dict):
                result = dict(result)
                result["superseded_ids"] = superseded_old_ids
            return result
        except asyncio.TimeoutError:
            logger.warning("memory_broker.write timeout type=%s", memory_type)
            _record_broker_metrics("write", memory_type, "timeout", 8.0)
            return {"status": "timeout", "memory_type": memory_type}
        except Exception as exc:
            logger.warning("memory_broker.write error type=%s exc=%s", memory_type, exc)
            _record_broker_metrics("write", memory_type, "error", 0.0)
            return {"status": "error", "detail": str(exc), "memory_type": memory_type}

    async def _find_supersession_candidates(
        self,
        *,
        memory_type: str,
        normalized_content: str,
        norm_content_key: str,
        fact_key: Optional[str],
    ) -> List[tuple[Dict[str, Any], str]]:
        """Locate active entries sharing the same non-empty fact_key or exact normalized text."""
        try:
            use_list = self._list is not None
            if not use_list:
                try:
                    from knowledge import memory_manager as _mm
                    use_list = getattr(_mm, "_qdrant", None) is not None
                except ImportError:
                    use_list = False

            if use_list:
                active_rows = await self.list_recent(
                    memory_type,
                    limit=200,
                    include_expired=False,
                    include_superseded=False,
                )
            else:
                active_rows = await self.read(
                    memory_type,
                    normalized_content,
                    top_k=10,
                    include_expired=False,
                    include_superseded=False,
                )
        except Exception as exc:
            logger.debug("memory_broker.supersession_lookup_skip exc=%s", exc)
            return []

        matches: List[tuple[Dict[str, Any], str]] = []
        seen_ids: set[str] = set()
        for entry in active_rows:
            if not isinstance(entry, dict):
                continue
            meta = entry.get("metadata") or entry.get("context") or {}
            entry_state = meta.get("state") or entry.get("state") or ""
            if entry_state == "active_constraint":
                continue

            entry_id = str(entry.get("memory_id") or entry.get("id") or "").strip()
            if entry_id and entry_id in seen_ids:
                continue

            entry_key = str(meta.get("fact_key") or entry.get("fact_key") or "").strip() or None
            entry_text = _normalize_fact_text(entry.get("content") or entry.get("text") or "")

            reason: Optional[str] = None
            if fact_key and entry_key and entry_key == fact_key:
                reason = f"fact_key_match:{fact_key}"
            elif entry_text and entry_text == norm_content_key:
                reason = "exact_text_match"

            if reason:
                if entry_id:
                    seen_ids.add(entry_id)
                matches.append((entry, reason))

        return matches

    async def _mark_superseded(
        self,
        *,
        memory_type: str,
        entry: Optional[Dict[str, Any]],
        old_id: str,
        new_id: str,
        valid_until_iso: str,
        replacement: str,
        reason: str,
    ) -> None:
        """Stamp superseded_by and valid_until onto an older fact across memory + Qdrant."""
        self._superseded_records[old_id] = {
            "superseded_by": new_id,
            "valid_until": valid_until_iso,
            "reason": reason,
        }

        if isinstance(entry, dict):
            entry["superseded_by"] = new_id
            entry["valid_until"] = valid_until_iso
            if isinstance(entry.get("metadata"), dict):
                entry["metadata"]["superseded_by"] = new_id
                entry["metadata"]["valid_until"] = valid_until_iso
            if isinstance(entry.get("context"), dict):
                entry["context"]["superseded_by"] = new_id
                entry["context"]["valid_until"] = valid_until_iso

        # Best-effort durable Qdrant payload update when Qdrant client is wired.
        try:
            from knowledge import memory_manager as _mm
            qdrant = getattr(_mm, "_qdrant", None)
            col = getattr(_mm, "_memory_collections", {}).get(memory_type)
            if qdrant is not None and col and hasattr(qdrant, "set_payload"):
                await asyncio.to_thread(
                    qdrant.set_payload,
                    collection_name=col,
                    payload={"superseded_by": new_id, "valid_until": valid_until_iso},
                    points=[old_id],
                )
        except Exception as _qexc:
            logger.debug("memory_broker.qdrant_set_payload_skip old_id=%s exc=%s", old_id, _qexc)

        if self._superseder:
            try:
                await self._superseder.supersede(
                    fact_id=old_id,
                    replacement=replacement[:500],
                    reason=reason,
                    metadata={"superseded_by": new_id},
                )
            except Exception as _sup_exc:
                logger.warning("memory_broker.supersede_record_failed exc=%s", _sup_exc)

    async def read(
        self,
        memory_type: str,
        query: str,
        *,
        top_k: int = 5,
        include_expired: bool = False,
        include_superseded: bool = False,
        valid_at: Optional[datetime] = None,  # Phase 60.1: time-travel — return facts valid at this instant
    ) -> List[Dict[str, Any]]:
        """
        Retrieve memory entries relevant to query.

        Filters out temporally expired entries and superseded facts.

        Returns:
            List of result dicts (content, score, metadata, valid_until)
        """
        _validate_type(memory_type)

        try:
            start_time = time.perf_counter()
            raw = await asyncio.wait_for(
                self._recall(
                    query=query,
                    memory_types=[memory_type],
                    limit=top_k * 2,   # extra for filtering
                    retrieval_mode="hybrid",
                    valid_at=valid_at,
                ),
                timeout=_BROKER_RW_TIMEOUT,
            )
            latency = time.perf_counter() - start_time
            _record_broker_metrics("read", memory_type, "success", latency)
        except asyncio.TimeoutError:
            logger.warning("memory_broker.read timeout type=%s", memory_type)
            _record_broker_metrics("read", memory_type, "timeout", _BROKER_RW_TIMEOUT)
            return []
        except Exception as exc:
            logger.warning("memory_broker.read error type=%s exc=%s", memory_type, exc)
            _record_broker_metrics("read", memory_type, "error", 0.0)
            return []

        rows = raw.get("results", []) if isinstance(raw, dict) else []
        rows = self._filter_memory_rows(
            rows,
            valid_at=valid_at,
            include_expired=include_expired,
            include_superseded=include_superseded,
        )
        return rows[:top_k]

    def _annotate_superseded_rows(self, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Apply in-process bi-temporal supersession markers onto read rows."""
        if not self._superseded_records:
            return rows
        annotated: List[Dict[str, Any]] = []
        for r in rows:
            if not isinstance(r, dict):
                annotated.append(r)
                continue
            fid = str(r.get("memory_id") or r.get("id") or "")
            rec = self._superseded_records.get(fid)
            if not rec:
                annotated.append(r)
                continue
            row_copy = dict(r)
            row_copy["superseded_by"] = rec["superseded_by"]
            row_copy["valid_until"] = rec["valid_until"]
            if isinstance(row_copy.get("metadata"), dict):
                meta_copy = dict(row_copy["metadata"])
                meta_copy["superseded_by"] = rec["superseded_by"]
                meta_copy["valid_until"] = rec["valid_until"]
                row_copy["metadata"] = meta_copy
            if isinstance(row_copy.get("context"), dict):
                ctx_copy = dict(row_copy["context"])
                ctx_copy["superseded_by"] = rec["superseded_by"]
                ctx_copy["valid_until"] = rec["valid_until"]
                row_copy["context"] = ctx_copy
            annotated.append(row_copy)
        return annotated

    def _filter_memory_rows(
        self,
        rows: List[Dict[str, Any]],
        *,
        valid_at: Optional[datetime] = None,
        include_expired: bool = False,
        include_superseded: bool = False,
    ) -> List[Dict[str, Any]]:
        """Apply temporal and supersession filters consistently across read paths."""
        rows = self._annotate_superseded_rows(rows)

        if valid_at is not None:
            rows = [r for r in rows if _is_valid_at(r, valid_at)]
        elif not include_expired:
            if include_superseded:
                # Superseded facts carry valid_until=<supersession_time>; keep them
                # when include_superseded=True is explicitly requested.
                rows = [r for r in rows if (not _is_expired(r)) or bool(_get_superseded_by(r))]
            else:
                rows = [r for r in rows if not _is_expired(r)]

        if not include_superseded:
            superseded_by_link: set = set()
            for r in rows:
                meta = r.get("metadata") or r.get("context") or {}
                sid = meta.get("supersedes") or r.get("supersedes")
                if sid:
                    superseded_by_link.add(str(sid))

            def _is_row_superseded(r: dict) -> bool:
                fid = str(r.get("memory_id") or r.get("id") or "")
                if fid and fid in superseded_by_link:
                    return True
                if valid_at is None and _get_superseded_by(r):
                    return True
                if fid and fid in self._superseded_records:
                    if valid_at is None:
                        return True
                    sup_vu = _parse_optional_dt(self._superseded_records[fid].get("valid_until"))
                    if sup_vu is not None:
                        va = valid_at if valid_at.tzinfo is not None else valid_at.replace(tzinfo=timezone.utc)
                        if va >= sup_vu:
                            return True
                if self._superseder is not None and fid:
                    return self._superseder.is_superseded(fid, valid_at=valid_at)
                return False

            rows = [r for r in rows if not _is_row_superseded(r)]

        return rows

    async def list_recent(
        self,
        memory_type: str = "semantic",
        *,
        scope: str = "",
        limit: int = 10,
        include_expired: bool = False,
        include_superseded: bool = False,
        valid_at: Optional[datetime] = None,
    ) -> List[Dict[str, Any]]:
        """List active memory entries deterministically newest-first without semantic query."""
        _validate_type(memory_type)
        limit_val = max(1, int(limit))
        scope_val = str(scope or "").strip() or None

        list_callable = self._list
        if list_callable is None:
            try:
                from knowledge import memory_manager as _mm

                if getattr(_mm, "_qdrant", None) is not None:
                    list_callable = _mm.list_agent_memories
            except ImportError:
                list_callable = None

        try:
            start_time = time.perf_counter()
            if list_callable is not None:
                raw = await asyncio.wait_for(
                    list_callable(
                        memory_type=memory_type,
                        scope=scope_val,
                        limit=limit_val * 2,
                        valid_at=valid_at,
                        include_expired=(include_expired or include_superseded),
                    ),
                    timeout=_BROKER_RW_TIMEOUT,
                )
            else:
                raw = await asyncio.wait_for(
                    self._recall(
                        query="",
                        memory_types=[memory_type],
                        limit=max(limit_val * 3, 20),
                        retrieval_mode="hybrid",
                        valid_at=valid_at,
                    ),
                    timeout=_BROKER_RW_TIMEOUT,
                )
            latency = time.perf_counter() - start_time
            _record_broker_metrics("list_recent", memory_type, "success", latency)
        except asyncio.TimeoutError:
            logger.warning("memory_broker.list_recent timeout type=%s", memory_type)
            _record_broker_metrics("list_recent", memory_type, "timeout", _BROKER_RW_TIMEOUT)
            return []
        except Exception as exc:
            logger.warning("memory_broker.list_recent error type=%s exc=%s", memory_type, exc)
            _record_broker_metrics("list_recent", memory_type, "error", 0.0)
            return []

        rows = raw.get("results", []) if isinstance(raw, dict) else []
        if scope_val:
            rows = [
                r for r in rows
                if str((r.get("metadata") or r.get("context") or {}).get("scope") or "") == scope_val
            ]
        rows = self._filter_memory_rows(
            rows,
            valid_at=valid_at,
            include_expired=include_expired,
            include_superseded=include_superseded,
        )
        rows.sort(key=_chronological_sort_key, reverse=True)
        return rows[:limit_val]

    async def read_all_types(
        self,
        query: str,
        *,
        top_k: int = 3,
        include_expired: bool = False,
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Read from all memory types in parallel and return by type."""
        results = await asyncio.gather(
            *[self.read(t, query, top_k=top_k, include_expired=include_expired) for t in MEMORY_TYPES],
            return_exceptions=True,
        )
        return {
            t: (r if isinstance(r, list) else [])
            for t, r in zip(MEMORY_TYPES, results)
        }

    async def _emit_contradiction_event(self, old_id: str, new_content: str, *, blocked: bool) -> None:
        """Phase 65.2: fire-and-forget event to /api/agent-events for contradiction detection.

        sub_type='contradiction_detected' allows ContinuousLearning to cluster and surface
        memory conflicts in the dashboard Tool Execution Heatmap / Agent Events panel.
        Phase 103: blocked contradictions also push to attention archive (auto_ok, passive).
        Silently skips if coordinator event bus is unreachable.
        """
        try:
            import aiohttp
            payload = {
                "event_type": "memory",
                "sub_type": "contradiction_detected",
                "agent": "coordinator",
                "outcome": "blocked" if blocked else "superseded",
                "summary": f"Contradiction: old_id={old_id[:16]} new={new_content[:80]}",
                "latency_ms": 0,
            }
            async with aiohttp.ClientSession() as _s:
                await _s.post(
                    "http://127.0.0.1:8003/api/agent-events",
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=2),
                )
        except Exception:
            pass  # Non-critical — never block memory writes on event bus failures

        # Phase 103: blocked (hard) contradictions are surfaced to attention archive so
        # operators can investigate without polling the dashboard event bus.
        if blocked:
            try:
                from attention_queue import push
                push(
                    source="memory-broker",
                    severity="medium",
                    autonomy_boundary="auto_ok",
                    title=f"Memory contradiction blocked: {old_id[:24]}",
                    detail=(
                        f"New content contradicts existing institutional memory and was blocked. "
                        f"old_id={old_id[:32]} | new={new_content[:120]}"
                    ),
                    proposed_action=(
                        "Review conflicting memory entries. Resolve via aq-commit-facts if one "
                        "entry is stale. No immediate action required."
                    ),
                )
            except Exception:
                pass

    def check_contradiction(self, existing: str, candidate: str) -> bool:
        """
        Heuristic contradiction check between two memory strings.

        Returns True if the candidate likely contradicts the existing entry.
        """
        e_lower = existing.lower()
        c_lower = candidate.lower()

        # Simple antonym pair check on shared subject tokens
        for word_a, word_b in _CONTRADICTION_ANTONYMS:
            if (word_a in e_lower and word_b in c_lower) or (word_b in e_lower and word_a in c_lower):
                try:
                    from metrics import MEMORY_CONTRADICTIONS_DETECTED
                    MEMORY_CONTRADICTIONS_DETECTED.labels(memory_type="unknown").inc()
                except (ImportError, Exception):
                    pass
                return True
        return False


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _record_broker_metrics(operation: str, memory_type: str, status: str, latency: float) -> None:
    """Record Memory Broker metrics to Prometheus."""
    try:
        from metrics import MEMORY_BROKER_OPERATIONS, MEMORY_BROKER_LATENCY
        MEMORY_BROKER_OPERATIONS.labels(
            operation=operation,
            memory_type=memory_type,
            status=status
        ).inc()
        if status == "success" and latency > 0:
            MEMORY_BROKER_LATENCY.labels(
                operation=operation,
                memory_type=memory_type
            ).observe(latency)
    except (ImportError, Exception):
        pass


def _validate_type(memory_type: str) -> None:
    if memory_type not in MEMORY_TYPES:
        raise ValueError(
            f"Invalid memory_type {memory_type!r}. Must be one of: {sorted(MEMORY_TYPES)}"
        )


def _normalize_fact_text(text: Any) -> str:
    """Normalize fact text for exact-duplicate supersession comparisons."""
    return " ".join(str(text or "").strip().lower().split())


def _parse_optional_dt(value: Any) -> Optional[datetime]:
    """Parse an optional datetime or ISO-8601 string into a UTC-aware datetime."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        if value <= 0:
            return None
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped or stripped == "0":
            return None
        try:
            parsed = datetime.fromisoformat(stripped.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def _get_superseded_by(row: Dict[str, Any]) -> Optional[str]:
    """Return superseded_by ID if present on row or its metadata/context."""
    meta = row.get("metadata") or row.get("context") or {}
    val = meta.get("superseded_by") if isinstance(meta, dict) else None
    if not val:
        val = row.get("superseded_by")
    val_str = str(val or "").strip()
    return val_str or None


def _coerce_ts(value: Any) -> float:
    if value in (None, "", False) or isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return 0.0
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
            return 0.0
    return 0.0


def _chronological_sort_key(row: Dict[str, Any]) -> tuple[float, float, float, float, float, str]:
    meta = row.get("metadata") or row.get("context") or {}
    ingestion_ts = _coerce_ts(row.get("ingestion_time") or meta.get("ingestion_time"))
    ts_val = _coerce_ts(meta.get("timestamp"))
    vf_val = _coerce_ts(meta.get("valid_from") or row.get("valid_from"))
    event_ts = _coerce_ts(row.get("event_time") or meta.get("event_time"))
    primary_ts = max(ingestion_ts, ts_val, vf_val)
    mem_id = str(row.get("memory_id") or row.get("id") or "")
    return (primary_ts, ingestion_ts, ts_val, vf_val, event_ts, mem_id)


def _is_expired(row: Dict[str, Any]) -> bool:
    """Return True if the row's valid_until has passed."""
    meta = row.get("metadata") or row.get("context") or {}
    vu = meta.get("valid_until") if isinstance(meta, dict) else None
    if vu in (None, "", 0, "0"):
        vu = row.get("valid_until")
    if not vu:
        return False
    vu_ts = _coerce_ts(vu)
    if vu_ts > 0:
        return datetime.now(timezone.utc).timestamp() >= vu_ts
    return False


def _is_valid_at(row: Dict[str, Any], point_in_time: datetime) -> bool:
    """Phase 60.1: Return True if the fact was valid at `point_in_time`.

    A fact is valid at T when:
      valid_from <= T  AND  (valid_until IS NULL OR valid_until > T)
    """
    meta = row.get("metadata") or {}
    try:
        vf = meta.get("valid_from")
        vu = meta.get("valid_until")
        valid_from = datetime.fromisoformat(vf) if vf else None
        valid_until = datetime.fromisoformat(vu) if vu else None
        if valid_from and point_in_time < valid_from:
            return False
        if valid_until and point_in_time >= valid_until:
            return False
        return True
    except (ValueError, TypeError):
        try:
            vf = meta.get("valid_from")
            vu = meta.get("valid_until")
            point_ts = int(point_in_time.timestamp())
            valid_from_ts = int(float(vf)) if vf not in (None, "", False) else None
            valid_until_ts = int(float(vu)) if vu not in (None, "", False, 0, "0") else None
            if valid_from_ts is not None and point_ts < valid_from_ts:
                return False
            if valid_until_ts is not None and point_ts >= valid_until_ts:
                return False
            return True
        except (ValueError, TypeError):
            return True  # parse error → include rather than silently drop


# ---------------------------------------------------------------------------
# HTTP handler — GET /memory/broker/status
# ---------------------------------------------------------------------------

async def handle_broker_status(request) -> Any:
    """Return broker initialization status and type definitions."""
    from aiohttp import web  # local import to avoid circular
    return web.json_response({
        "initialized": _broker is not None,
        "memory_types": sorted(MEMORY_TYPES),
        "contradiction_pairs": len(_CONTRADICTION_ANTONYMS),
        "store_fn_available": _store_fn is not None,
        "recall_fn_available": _recall_fn is not None,
    })
