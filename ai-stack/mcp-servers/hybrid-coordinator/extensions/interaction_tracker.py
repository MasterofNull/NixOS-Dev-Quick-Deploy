"""
Interaction tracking, feedback recording, pattern extraction, and training-data archive
for the hybrid-coordinator.

Extracted from server.py (Phase 6.1 decomposition).

Usage:
    import interaction_tracker
    interaction_tracker.init(
        qdrant_client=qdrant_client,
        postgres_client=postgres_client,
        llama_cpp_client=llama_cpp_client,
        embed_fn=embed_text,
        store_memory_fn=store_agent_memory,
        record_telemetry_fn=record_telemetry_event,
        performance_window=performance_window,
        collections=COLLECTIONS,
    )
    interaction_id = await interaction_tracker.track_interaction(...)
"""

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from uuid import UUID, uuid4

from config import Config
from qdrant_client.models import FieldCondition, Filter, MatchValue, PointStruct, Range
from shared.llm_config import build_llama_payload

logger = logging.getLogger("hybrid-coordinator")

# ---------------------------------------------------------------------------
# Module-level state — populated by init()
# ---------------------------------------------------------------------------
_qdrant: Optional[Any] = None
_postgres: Optional[Any] = None
_llama_cpp: Optional[Any] = None
_embed: Optional[Callable] = None
_store_memory: Optional[Callable] = None
_record_telemetry: Optional[Callable] = None
_perf_window: Any = None
_collections: Dict[str, Any] = {}


def init(
    *,
    qdrant_client: Any,
    postgres_client: Optional[Any],
    llama_cpp_client: Any,
    embed_fn: Callable,
    store_memory_fn: Callable,
    record_telemetry_fn: Callable,
    performance_window: Any,
    collections: Dict[str, Any],
) -> None:
    """Inject runtime dependencies.  Call once from server.py initialize_server()."""
    global _qdrant, _postgres, _llama_cpp, _embed, _store_memory, _record_telemetry, _perf_window, _collections
    _qdrant = qdrant_client
    _postgres = postgres_client
    _llama_cpp = llama_cpp_client
    _embed = embed_fn
    _store_memory = store_memory_fn
    _record_telemetry = record_telemetry_fn
    _perf_window = performance_window
    _collections = collections


# ---------------------------------------------------------------------------
# Value Scoring
# ---------------------------------------------------------------------------

def compute_value_score(interaction: Dict[str, Any]) -> float:
    """Score interaction value (0-1) based on multiple factors."""
    if not _learning_sink_policy(interaction)["positive"]:
        return 0.0
    score = 0.0
    if interaction.get("outcome") == "success":
        score += 0.4
    elif interaction.get("outcome") == "partial":
        score += 0.2
    reusability = estimate_reusability(interaction.get("query", ""))
    score += 0.2 * reusability
    complexity = estimate_complexity(interaction.get("response", ""))
    score += 0.1 * complexity
    score += 0.1 * 0.5  # novelty — simplified
    return min(score, 1.0)


_ATTRIBUTION_VALUES = frozenset({
    "agent_error", "infrastructure_error", "infeasible", "cancelled", "unknown",
})


def _normalize_attribution(attribution: Any) -> str:
    return attribution if attribution in _ATTRIBUTION_VALUES else "unknown"


def _learning_sink_policy(interaction: Dict[str, Any]) -> Dict[str, bool]:
    """Return the sole eligibility decision used by learning-side sinks."""
    attribution_supplied = interaction.get("attribution_supplied") is True
    attribution = _normalize_attribution(interaction.get("attribution"))
    outcome = interaction.get("outcome")
    positive_outcome = outcome in {"success", "partial"}
    feedback = interaction.get("user_feedback", 0)
    try:
        negative_feedback = int(feedback) < 0
    except (TypeError, ValueError):
        negative_feedback = False
    positive = not attribution_supplied and positive_outcome
    negative = (
        attribution_supplied
        and attribution == "agent_error"
        and not positive_outcome
        and (outcome == "failure" or negative_feedback)
    )
    return {"positive": positive, "negative": negative, "learning_eligible": positive or negative}


def build_learning_lineage_event(
    interaction: dict[str, Any], *, verified: bool = True, poisoned: bool = False
) -> dict[str, Any]:
    """Emit an OpenLineage + OTel GenAI attribution event for an interaction record (LA-2/LA-3)."""
    from telemetry.otel_genai import build_openlineage_learning_event

    return build_openlineage_learning_event(
        run_id=str(interaction.get("interaction_id") or interaction.get("id") or uuid4()),
        job_name="hybrid_coordinator.interaction_tracker",
        model=str(interaction.get("model_used") or interaction.get("model") or "local-default"),
        model_version=str(interaction.get("model_version") or "unknown"),
        role=str(interaction.get("agent_type") or "agent"),
        outcome=str(interaction.get("outcome") or "unknown"),
        attribution=interaction.get("attribution"),
        attribution_supplied=interaction.get("attribution_supplied") is True,
        user_feedback=int(interaction.get("user_feedback") or 0),
        verified=verified,
        poisoned=poisoned,
    )


def _emit_learning_and_experience_telemetry(
    interaction_id: str,
    interaction: dict[str, Any],
) -> None:
    """Fail-open OpenLineage + OTel GenAI experience-yield telemetry hook (LA-2..LA-4 / EC-C1..M3)."""
    try:
        from telemetry.otel_genai import emit_experience_yield_span

        payload = dict(interaction)
        payload.setdefault("interaction_id", interaction_id)
        lineage_event = build_learning_lineage_event(payload)
        spool_path = (os.getenv("AQ_EXPERIENCE_SPOOL_PATH") or "").strip() or None
        yield_span = emit_experience_yield_span(
            run_id=interaction_id,
            model=str(payload.get("model_used") or payload.get("model") or "local-default"),
            model_version=str(payload.get("model_version") or "unknown"),
            role=str(payload.get("agent_type") or "agent"),
            outcome=str(payload.get("outcome") or "unknown"),
            attribution=payload.get("attribution"),
            attribution_supplied=payload.get("attribution_supplied") is True,
            user_feedback=int(payload.get("user_feedback") or 0),
            duration_ms=float(payload.get("latency_ms") or 0.0),
            input_tokens=int(payload.get("input_tokens") or 0),
            output_tokens=int(payload.get("output_tokens") or payload.get("tokens_used") or 0),
            spool_path=spool_path,
        )
        if _record_telemetry is not None:
            _record_telemetry(
                "learning_lineage_emitted",
                {
                    "interaction_id": interaction_id,
                    "learning_eligible": bool(
                        lineage_event.get("run", {})
                        .get("facets", {})
                        .get("genai_attribution", {})
                        .get("learning_eligible", False)
                    ),
                    "otel_ok": bool(yield_span.get("otel", {}).get("ok", False)),
                },
            )
    except Exception as exc:
        logger.debug("learning_experience_telemetry_skipped interaction_id=%s error=%s", interaction_id, exc)


def estimate_reusability(query: str) -> float:
    """Estimate how likely this query pattern will recur."""
    reusable_keywords = ["how to", "best practice", "configure", "setup", "install"]
    keyword_count = sum(1 for kw in reusable_keywords if kw.lower() in query.lower())
    return min(keyword_count * 0.25, 1.0)


def estimate_complexity(response: str) -> float:
    """Estimate response complexity."""
    steps = response.count("1.") + response.count("2.") + response.count("3.")
    code_blocks = response.count("```")
    length_score = min(len(response) / 2000, 1.0)
    return min((steps * 0.1 + code_blocks * 0.15 + length_score * 0.5), 1.0)


# ---------------------------------------------------------------------------
# Simple feedback
# ---------------------------------------------------------------------------

async def record_simple_feedback(
    interaction_id: str,
    rating: int,
    note: str = "",
    query: str = "",
) -> str:
    """Persist a raw simple rating without inferring a performance signal."""
    feedback_id = str(uuid4())
    if _postgres is not None:
        try:
            await _postgres.execute(
                """
                INSERT INTO learning_feedback (
                    feedback_id, interaction_id, query,
                    correction, rating, source
                ) VALUES (%s, %s, %s, %s, %s, %s)
                """,
                feedback_id,
                interaction_id,
                query[:500] if query else "",
                note[:1000] if note else "",
                rating,
                "user-rating",
            )
        except Exception as exc:
            logger.warning("feedback_postgres_failed error=%s", exc)
    logger.info("simple_feedback_recorded interaction_id=%s rating=%d", interaction_id, rating)
    return feedback_id


async def _record_query_gap(
    query_hash: str,
    query_text: str,
    score: float,
    collection: str = "unknown",
) -> None:
    """Phase 3.2.1 — Insert a low-confidence query into the query_gaps table."""
    if _postgres is None:
        return
    try:
        await _postgres.execute(
            """
            INSERT INTO query_gaps (query_hash, query_text, score, collection)
            VALUES (%s, %s, %s, %s)
            """,
            query_hash, query_text, score, collection,
        )
        logger.info("query_gap_recorded score=%.3f collection=%s", score, collection)
    except Exception as exc:
        logger.debug("query_gap_insert_failed error=%s", exc)


async def get_feedback_variant_stats(tag: str, days: Optional[int] = None) -> Dict[str, Any]:
    """Summarize feedback ratings for a tag (e.g., variant:model-a)."""
    if _postgres is None:
        raise RuntimeError("Postgres client not configured")
    query = """
        SELECT
            COUNT(*) AS total,
            COUNT(rating) AS rated,
            AVG(rating)::float AS avg_rating
        FROM learning_feedback
        WHERE tags ? %s
    """
    params: List[Any] = [tag]
    if days and days > 0:
        query += " AND created_at >= NOW() - (%s || ' days')::interval"
        params.append(str(days))
    rows = await _postgres.fetch_all(query, *params)
    if not rows:
        return {"tag": tag, "total": 0, "rated": 0, "avg_rating": None}
    row = rows[0]
    return {
        "tag": tag,
        "total": int(row.get("total", 0) or 0),
        "rated": int(row.get("rated", 0) or 0),
        "avg_rating": row.get("avg_rating"),
    }


# ---------------------------------------------------------------------------
# PRSI Gap Sync
# ---------------------------------------------------------------------------

_gap_sync_last_error: Optional[str] = None


async def sync_query_gaps_to_jsonl(
    jsonl_path: str = "/var/log/nixos-ai-stack/query-gaps.jsonl",
    limit: int = 200,
) -> int:
    """Export top recurring query gaps from PostgreSQL to JSONL consumed by hints_engine."""
    global _gap_sync_last_error
    if _postgres is None:
        return 0
    try:
        rows = await _postgres.fetch_all(
            """
            SELECT query_text, COUNT(*) AS occurrences, AVG(score) AS avg_score
            FROM query_gaps
            GROUP BY query_text
            ORDER BY occurrences DESC, avg_score ASC
            LIMIT %s
            """,
            limit,
        )
        path = Path(jsonl_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps({
                    "query_text": row["query_text"],
                    "occurrences": int(row.get("occurrences") or 1),
                    "avg_score": float(row.get("avg_score") or 0),
                }) + "\n")
        tmp.replace(path)
        if _gap_sync_last_error is not None:
            logger.info("gap_sync_recovered after=%s", _gap_sync_last_error)
            _gap_sync_last_error = None
        logger.info("gap_sync_complete written=%d path=%s", len(rows), jsonl_path)
        return len(rows)
    except Exception as exc:
        # 5-minute loop: warn on first occurrence of an error, then stay quiet until it changes or clears.
        if _gap_sync_last_error != str(exc):
            logger.warning("sync_query_gaps_failed error=%s", exc)
            _gap_sync_last_error = str(exc)
        return 0


async def sync_feedback_corrections_to_gaps(
    jsonl_path: str = "/var/log/nixos-ai-stack/query-gaps.jsonl",
    limit: int = 50,
    min_occurrences: int = 2,
) -> int:
    """Append negatively-rated queries from learning_feedback into the gaps JSONL."""
    if _postgres is None:
        return 0
    try:
        feedback_rows = await _postgres.fetch_all(
            """
            SELECT feedback_id, interaction_id, query, rating
            FROM learning_feedback
            WHERE rating < 0 AND query != '' AND interaction_id IS NOT NULL
            ORDER BY created_at DESC
            LIMIT %s
            """,
            limit * 20,
        )
        if not feedback_rows:
            return 0
        # Eligibility comes only from the linked interaction (#750 sink policy); fail closed on lookup errors.
        # Qdrant ids must be UUIDs; one malformed id would fail the whole batch, so drop those rows.
        valid_rows = []
        for row in feedback_rows:
            try:
                row["interaction_id"] = str(UUID(str(row["interaction_id"])))
            except ValueError:
                continue
            valid_rows.append(row)
        feedback_rows = valid_rows
        if not feedback_rows or _qdrant is None:
            return 0
        try:
            ids = list({r["interaction_id"] for r in feedback_rows})
            linked = _qdrant.retrieve(collection_name="interaction-history", ids=ids)
        except Exception as exc:  # noqa: BLE001
            logger.warning("sync_feedback_corrections_lookup_failed error=%s", exc)
            return 0
        stored = {}
        for p in linked or []:
            try:
                stored[str(UUID(str(p.id)))] = p.payload
            except ValueError:
                continue
        by_query: Dict[str, List[float]] = {}
        for row in feedback_rows:
            payload = stored.get(row["interaction_id"])
            if payload is None:
                continue
            interaction = dict(payload)
            interaction["user_feedback"] = row["rating"]
            if _learning_sink_policy(interaction)["negative"]:
                by_query.setdefault(row["query"], []).append(float(row["rating"]))
        rows = [
            {"query": q, "occurrences": len(r), "avg_rating": sum(r) / len(r)}
            for q, r in by_query.items()
            if len(r) >= min_occurrences
        ]
        rows.sort(key=lambda r: (-r["occurrences"], r["avg_rating"]))
        rows = rows[:limit]
        if not rows:
            return 0
        path = Path(jsonl_path)
        existing: set = set()
        try:
            with open(path, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line:
                        try:
                            existing.add(json.loads(line).get("query_text", ""))
                        except Exception:
                            pass
        except FileNotFoundError:
            pass
        new_rows = [r for r in rows if r.get("query", "") not in existing]
        if not new_rows:
            return 0
        with open(path, "a", encoding="utf-8") as fh:
            for row in new_rows:
                fh.write(json.dumps({
                    "query_text": row["query"],
                    "occurrences": int(row.get("occurrences") or 1),
                    "avg_score": float(row.get("avg_rating") or -1.0),
                    "source": "feedback_negative",
                }) + "\n")
        logger.info("feedback_corrections_synced appended=%d", len(new_rows))
        return len(new_rows)
    except Exception as exc:
        logger.warning("sync_feedback_corrections_failed error=%s", exc)
        return 0


# ---------------------------------------------------------------------------
# Interaction Tracking
# ---------------------------------------------------------------------------

async def track_interaction(
    query: str,
    response: str,
    agent_type: str,
    model_used: str,
    context_ids: List[str],
    outcome: str = "unknown",
    user_feedback: int = 0,
    tokens_used: int = 0,
    latency_ms: int = 0,
    attribution: Optional[str] = None,
) -> str:
    """Store interaction in Qdrant for learning."""
    interaction_id = str(uuid4())
    timestamp = int(datetime.now().timestamp())
    interaction = {
        "query": query,
        "response": response,
        "agent_type": agent_type,
        "model_used": model_used,
        "context_provided": context_ids,
        "outcome": outcome,
        "user_feedback": user_feedback,
        "attribution_raw": attribution,
        "attribution": _normalize_attribution(attribution),
        "attribution_supplied": attribution is not None,
        "tokens_used": tokens_used,
        "latency_ms": latency_ms,
        "timestamp": timestamp,
        "value_score": 0.0,
    }
    interaction["learning_eligible"] = _learning_sink_policy(interaction)["learning_eligible"]
    query_embedding = await _embed(query)
    try:
        _qdrant.upsert(
            collection_name="interaction-history",
            points=[PointStruct(id=interaction_id, vector=query_embedding, payload=interaction)],
        )
        if Config.AI_MEMORY_ENABLED and _store_memory is not None:
            await _store_memory(
                "interaction_history",
                summary=f"{agent_type} interaction: {query[:120]}",
                content=response[:600],
                metadata={
                    "query": query,
                    "response": response[:2000],
                    "outcome": outcome,
                    "tags": [f"model:{model_used}", f"agent:{agent_type}"],
                },
            )
        logger.info("Tracked interaction: %s", interaction_id)
        if _record_telemetry is not None:
            _record_telemetry(
                "interaction_tracked",
                {
                    "interaction_id": interaction_id,
                    "agent_type": agent_type,
                    "model_used": model_used,
                    "tokens_used": tokens_used,
                    "latency_ms": latency_ms,
                    "context_count": len(context_ids),
                },
            )
        _emit_learning_and_experience_telemetry(interaction_id, interaction)
        return interaction_id
    except Exception as exc:
        logger.error("Error tracking interaction: %s", exc)
        return ""


async def update_interaction_outcome(
    interaction_id: str, outcome: str, user_feedback: int = 0, attribution: Optional[str] = None
) -> None:
    """Update interaction with outcome and compute value score."""
    try:
        result = _qdrant.retrieve(collection_name="interaction-history", ids=[interaction_id])
        if not result:
            logger.error("Interaction not found: %s", interaction_id)
            return
        interaction = result[0].payload
        interaction["outcome"] = outcome
        interaction["user_feedback"] = user_feedback
        if attribution is not None:
            interaction["attribution_raw"] = attribution
            interaction["attribution"] = _normalize_attribution(attribution)
            interaction["attribution_supplied"] = True
        policy = _learning_sink_policy(interaction)
        interaction["learning_eligible"] = policy["learning_eligible"]
        value_score = compute_value_score(interaction)
        interaction["value_score"] = value_score
        _qdrant.set_payload(
            collection_name="interaction-history",
            payload=interaction,
            points=[interaction_id],
        )
        logger.info("Updated interaction %s: outcome=%s, value=%.2f", interaction_id, outcome, value_score)
        _emit_learning_and_experience_telemetry(interaction_id, interaction)
        try:
            import model_optimization as _model_optimization

            query_text = str(interaction.get("query", "") or "")
            response_text = str(interaction.get("response", "") or "")
            model_used = str(interaction.get("model_used", "") or "")
            agent_type = str(interaction.get("agent_type", "") or "general")
            latency_ms = float(interaction.get("latency_ms", 0) or 0.0)

            if policy["positive"] and query_text and response_text:
                await _model_optimization.capture_training_example(
                    query=query_text,
                    response=response_text,
                    outcome=outcome,
                    user_feedback=user_feedback,
                    latency_ms=latency_ms,
                    metadata={
                        "interaction_id": interaction_id,
                        "agent_type": agent_type,
                        "model_used": model_used,
                        "value_score": value_score,
                    },
                )

            if model_used and policy["learning_eligible"]:
                accuracy = 1.0 if outcome == "success" else 0.5 if outcome == "partial" else 0.0
                await _model_optimization.record_model_performance(
                    model_id=model_used,
                    task_type=agent_type,
                    accuracy=accuracy,
                    latency_ms=latency_ms,
                    quality_score=value_score,
                )
        except Exception as exc:
            logger.warning("model_optimization_outcome_integration_failed interaction_id=%s error=%s", interaction_id, exc)
        if policy["positive"] and value_score >= Config.HIGH_VALUE_THRESHOLD and Config.PATTERN_EXTRACTION_ENABLED:
            await extract_patterns(interaction)
            if Config.AI_MEMORY_ENABLED and outcome == "success" and _store_memory is not None:
                await _store_memory(
                    "procedural",
                    summary=f"Successful procedure: {interaction.get('query', '')[:120]}",
                    content=interaction.get("response", "")[:1500],
                    metadata={
                        "trigger": interaction.get("query", ""),
                        "procedure": interaction.get("response", "")[:2000],
                        "outcome": outcome,
                        "value_score": value_score,
                    },
                )
        if policy["positive"] and interaction.get("context_provided"):
            await update_context_metrics(interaction["context_provided"], outcome == "success")
    except Exception as exc:
        logger.error("Error updating interaction outcome: %s", exc)


async def update_context_metrics(context_ids: List[str], success: bool) -> None:
    """Update success rates and access counts for context items."""
    collections_to_update = [
        "codebase-context", "skills-patterns", "error-solutions", "best-practices",
    ]
    for collection_name in collections_to_update:
        for context_id in context_ids:
            try:
                result = _qdrant.retrieve(collection_name=collection_name, ids=[context_id])
                if result:
                    payload = result[0].payload
                    payload["access_count"] = payload.get("access_count", 0) + 1
                    payload["last_accessed"] = int(datetime.now().timestamp())
                    if "success_rate" in payload:
                        current_rate = payload.get("success_rate", 0.5)
                        payload["success_rate"] = current_rate * 0.9 + (1.0 if success else 0.0) * 0.1
                    _qdrant.set_payload(
                        collection_name=collection_name,
                        payload=payload,
                        points=[context_id],
                    )
            except Exception as exc:
                logger.warning("Error updating context %s in %s: %s", context_id, collection_name, exc)


# ---------------------------------------------------------------------------
# Pattern Extraction
# ---------------------------------------------------------------------------

async def extract_patterns(interaction: Dict[str, Any]) -> None:
    """Extract reusable patterns from successful interactions using local LLM."""
    if _llama_cpp is None:
        return
    prompt = f"""Analyze this successful interaction and extract reusable patterns:

Query: {interaction.get('query', '')}
Response: {interaction.get('response', '')[:500]}...

Extract:
1. What problem was solved?
2. What approach was used?
3. What skills/knowledge were applied?
4. What can be generalized for future use?

Return a JSON object with these fields:
{{
    "problem_type": "brief description",
    "solution_approach": "general approach used",
    "skills_used": ["skill1", "skill2"],
    "generalizable_pattern": "reusable pattern description"
}}

JSON:"""
    try:
        response = await _llama_cpp.post(
            "/chat/completions",
            json=build_llama_payload([{"role": "user", "content": prompt}], max_tokens=500, temperature=0.3, task_type="reasoning"),
            timeout=60.0,
        )
        response.raise_for_status()
        result = response.json()
        content = result["choices"][0]["message"]["content"]
        if "```json" in content:
            json_str = content.split("```json")[1].split("```")[0].strip()
        elif "{" in content:
            json_str = content[content.index("{"):content.rindex("}") + 1]
        else:
            json_str = content
        pattern_data = json.loads(json_str)
        await store_pattern(pattern_data, interaction)
        logger.info("Extracted pattern: %s", pattern_data.get("problem_type", "Unknown"))
    except Exception as exc:
        logger.error("Error extracting patterns: %s", exc)


async def store_pattern(pattern_data: Dict[str, Any], source_interaction: Dict[str, Any]) -> None:
    """Store extracted pattern in skills-patterns collection."""
    skill = {
        "skill_name": pattern_data.get("problem_type", "Unknown Skill"),
        "description": pattern_data.get("generalizable_pattern", ""),
        "usage_pattern": pattern_data.get("solution_approach", ""),
        "success_examples": [source_interaction.get("response", "")[:500]],
        "failure_examples": [],
        "prerequisites": [],
        "related_skills": pattern_data.get("skills_used", []),
        "value_score": source_interaction.get("value_score", 0.7),
        "last_updated": int(datetime.now().timestamp()),
    }
    embedding = await _embed(skill["description"])
    similar = _qdrant.query_points(
        collection_name="skills-patterns",
        query=embedding,
        limit=1,
        score_threshold=0.9,
    ).points
    if similar:
        existing_id = str(similar[0].id)
        existing_payload = similar[0].payload
        existing_payload["success_examples"].append(skill["success_examples"][0])
        existing_value = existing_payload.get("value_score", 0.5)
        existing_payload["value_score"] = existing_value * 0.8 + skill["value_score"] * 0.2
        existing_payload["last_updated"] = skill["last_updated"]
        _qdrant.set_payload(collection_name="skills-patterns", payload=existing_payload, points=[existing_id])
        logger.info("Updated existing pattern: %s", existing_id)
    else:
        pattern_id = str(uuid4())
        _qdrant.upsert(
            collection_name="skills-patterns",
            points=[PointStruct(id=pattern_id, vector=embedding, payload=skill)],
        )
        logger.info("Created new pattern: %s", pattern_id)


# ---------------------------------------------------------------------------
# Training data export
# ---------------------------------------------------------------------------

async def generate_fine_tuning_dataset() -> str:
    """
    Export high-value interactions to JSONL (OpenAI chat format) for archival and
    potential off-device fine-tuning.
    """
    try:
        high_value_interactions = _qdrant.scroll(
            collection_name="interaction-history",
            scroll_filter=Filter(
                must=[
                    FieldCondition(key="value_score", range=Range(gte=Config.HIGH_VALUE_THRESHOLD)),
                    FieldCondition(key="outcome", match=MatchValue(value="success")),
                    FieldCondition(key="learning_eligible", match=MatchValue(value=True)),
                ]
            ),
            limit=1000,
        )[0]
        training_data = []
        for point in high_value_interactions:
            payload = point.payload
            if payload.get("learning_eligible") is not True:
                continue
            training_data.append({
                "messages": [
                    {"role": "system", "content": "You are a helpful NixOS and coding assistant specialized in system configuration and development."},
                    {"role": "user", "content": payload.get("query", "")},
                    {"role": "assistant", "content": payload.get("response", "")},
                ]
            })
        os.makedirs(os.path.dirname(Config.FINETUNE_DATA_PATH), exist_ok=True)
        with open(Config.FINETUNE_DATA_PATH, "w") as f:
            for item in training_data:
                f.write(json.dumps(item) + "\n")
        logger.info("Generated fine-tuning dataset: %d examples at %s", len(training_data), Config.FINETUNE_DATA_PATH)
        return Config.FINETUNE_DATA_PATH
    except Exception as exc:
        logger.error("Error generating fine-tuning dataset: %s", exc)
        return ""


async def record_learning_feedback(
    query: str,
    correction: str,
    original_response: Optional[str] = None,
    interaction_id: Optional[str] = None,
    rating: Optional[int] = None,
    tags: Optional[List[str]] = None,
    model: Optional[str] = None,
    variant: Optional[str] = None,
) -> str:
    """Store user corrections for learning."""
    feedback_id = str(uuid4())
    resolved_tags = list(tags or [])
    if model:
        resolved_tags.append(f"model:{model}")
    if variant:
        resolved_tags.append(f"variant:{variant}")
    payload = {
        "feedback_id": feedback_id,
        "interaction_id": interaction_id,
        "query": query,
        "original_response": original_response,
        "correction": correction,
        "rating": rating,
        "tags": resolved_tags,
        "model": model,
        "variant": variant,
        "timestamp": int(datetime.now().timestamp()),
    }
    embedding = await _embed(f"{query}\n{correction}")
    try:
        _qdrant.upsert(
            collection_name="learning-feedback",
            points=[PointStruct(id=feedback_id, vector=embedding, payload=payload)],
        )
        feedback_policy = {"negative": False}
        if interaction_id and rating is not None and rating < 0:
            try:
                linked = _qdrant.retrieve(collection_name="interaction-history", ids=[interaction_id])
                if linked:
                    linked_interaction = dict(linked[0].payload)
                    linked_interaction["user_feedback"] = rating
                    feedback_policy = _learning_sink_policy(linked_interaction)
            except Exception as exc:  # noqa: BLE001
                logger.warning("learning_feedback_interaction_lookup_failed interaction_id=%s error=%s", interaction_id, exc)
        if feedback_policy["negative"] and Config.AI_MEMORY_ENABLED and _store_memory:
            await _store_memory(
                "error_solutions",
                summary=f"User correction for query: {query[:120]}",
                content=correction,
                metadata={"query": query, "interaction_id": interaction_id, "tags": resolved_tags},
            )
        if _postgres is not None:
            try:
                await _postgres.execute(
                    """
                    INSERT INTO learning_feedback (
                        feedback_id, interaction_id, query, original_response,
                        correction, rating, tags, source
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                    """,
                    feedback_id, interaction_id, query, original_response,
                    correction, rating, json.dumps(resolved_tags), "hybrid-coordinator",
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("learning_feedback_postgres_failed error=%s", exc)
        _record_telemetry("learning_feedback", {"feedback_id": feedback_id})
    except Exception as exc:  # noqa: BLE001
        logger.error("learning_feedback_store_failed error=%s", exc)
        return ""
    return feedback_id
