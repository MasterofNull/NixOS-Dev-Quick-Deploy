"""
eval_runner.py — Continuous spec-driven evaluation (Phase 54.6 + 60.5)

Provides:
  - POST /eval/run        — trigger 12-case benchmark + full aq-qa suite
  - GET  /eval/trend      — last 10 eval runs + RAGAS metric averages (Phase 60.5)
  - POST /eval/score-query — record per-query RAGAS metrics (Phase 60.5)

Schema:
    eval_trend(
        id            SERIAL PRIMARY KEY,
        phase_tag     TEXT NOT NULL,
        score         FLOAT NOT NULL,
        checks_passed INTEGER NOT NULL,
        checks_failed INTEGER NOT NULL,
        run_at        TIMESTAMPTZ NOT NULL DEFAULT now()
    )

    eval_results (Phase 60.5 — per-query RAGAS metrics):
        id                SERIAL PRIMARY KEY
        query_text        TEXT
        intent            TEXT
        answer_relevance  FLOAT   -- cosine(query_embed, response_embed) via llama-embed
        context_precision FLOAT   -- fraction of retrieved docs with non-empty content
        faithfulness      FLOAT   -- Qwen-as-judge 0-1 (async 10% sample, nullable)
        run_at            TIMESTAMPTZ NOT NULL DEFAULT now()

Pre-commit hook integration:
    tier0-validation-gate.sh calls GET /eval/trend and compares latest
    score against previous; blocks if delta > 5%.
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

# shared/ is at ai-stack/mcp-servers/shared/ — parents[1] from this file's location.
_SHARED_PATH = str(Path(__file__).resolve().parents[1])
if _SHARED_PATH not in sys.path:
    sys.path.insert(0, _SHARED_PATH)

from shared.llm_config import build_llama_payload  # noqa: E402

logger = logging.getLogger("hybrid-coordinator")

# ---------------------------------------------------------------------------
# RAGAS config (Phase 60.5 — AM-G1 hybrid strategy)
# ---------------------------------------------------------------------------
_EMBED_URL = os.getenv("LLAMA_EMBED_URL", "http://127.0.0.1:8081")
_LLM_URL = os.getenv("LLAMA_CPP_BASE_URL", "http://127.0.0.1:8080")
# Set RAGAS_FAITHFULNESS_ENABLED=true to enable async Qwen faithfulness scoring.
# Off by default — inline faithfulness adds 3-8s on CPU fallback (AM-C1).
_FAITHFULNESS_ENABLED = os.getenv("RAGAS_FAITHFULNESS_ENABLED", "false").lower() == "true"
_FAITHFULNESS_SAMPLE_RATE = float(os.getenv("RAGAS_FAITHFULNESS_SAMPLE_RATE", "0.10"))

_DDL_EVAL_TREND = """
CREATE TABLE IF NOT EXISTS eval_trend (
    id            SERIAL PRIMARY KEY,
    phase_tag     TEXT NOT NULL,
    score         FLOAT NOT NULL,
    checks_passed INTEGER NOT NULL DEFAULT 0,
    checks_failed INTEGER NOT NULL DEFAULT 0,
    run_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_eval_trend_run_at ON eval_trend (run_at DESC);
"""

# Phase 60.5 — per-query RAGAS metrics table
_DDL_EVAL_RESULTS = """
CREATE TABLE IF NOT EXISTS eval_results (
    id                SERIAL PRIMARY KEY,
    query_text        TEXT,
    intent            TEXT,
    llm_model         TEXT,
    answer_relevance  FLOAT,
    context_precision FLOAT,
    faithfulness      FLOAT,
    run_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_eval_results_run_at ON eval_results (run_at DESC);
"""

# Migration: add llm_model to existing eval_results tables (idempotent)
_DDL_EVAL_RESULTS_MIGRATE = """
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name='eval_results' AND column_name='llm_model'
    ) THEN
        ALTER TABLE eval_results ADD COLUMN llm_model TEXT;
    END IF;
END$$;
"""

_REPO_ROOT = Path(os.getenv(
    "REPO_ROOT",
    str(Path(__file__).parent.parent.parent.parent),
))
_AQ_QA_SCRIPT = _REPO_ROOT / "scripts" / "ai" / "aq-qa"


def _resolve_aq_qa() -> Optional[Path]:
    """Locate aq-qa whether running from a repo checkout or a Nix store closure."""
    env_bin = os.getenv("AQ_QA_BIN", "").strip()
    if env_bin:
        p = Path(env_bin)
        if p.exists():
            return p
    if _AQ_QA_SCRIPT.exists():
        return _AQ_QA_SCRIPT
    which_bin = shutil.which("aq-qa")
    if which_bin:
        return Path(which_bin)
    for fallback in (
        Path("/run/current-system/sw/bin/aq-qa"),
        Path("/etc/profiles/per-user/hyperd/bin/aq-qa"),
    ):
        if fallback.exists():
            return fallback
    return None

_pg: Optional[Any] = None
_schema_ready: bool = False


def init(postgres_client: Any) -> None:
    global _pg
    _pg = postgres_client
    logger.info("eval_runner: initialized")


async def ensure_schema() -> None:
    global _schema_ready
    if _schema_ready or _pg is None:
        return
    try:
        await _pg.execute(_DDL_EVAL_TREND)
        await _pg.execute(_DDL_EVAL_RESULTS)
        await _pg.execute(_DDL_EVAL_RESULTS_MIGRATE)
        _schema_ready = True
        logger.info("eval_runner: schema ready (eval_trend + eval_results)")
    except Exception as exc:
        logger.warning("eval_runner: schema setup failed: %s", exc)


# ---------------------------------------------------------------------------
# RAGAS scoring functions (Phase 60.5)
# ---------------------------------------------------------------------------

async def _embed(text: str) -> Optional[List[float]]:
    """Call llama-embed to get a text embedding. Returns None on failure."""
    try:
        import aiohttp
        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{_EMBED_URL}/v1/embeddings",
                json={"model": "text-embedding", "input": text[:1024]},
                timeout=aiohttp.ClientTimeout(total=3.0),
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return data["data"][0]["embedding"]
    except Exception as exc:
        logger.debug("eval_runner._embed failed: %s", exc)
    return None


def _cosine_sim(a: List[float], b: List[float]) -> float:
    """Cosine similarity between two embedding vectors."""
    try:
        import numpy as np
        va, vb = np.array(a, dtype=float), np.array(b, dtype=float)
        denom = np.linalg.norm(va) * np.linalg.norm(vb)
        if denom < 1e-9:
            return 0.0
        return float(np.dot(va, vb) / denom)
    except Exception:
        return 0.0


async def score_answer_relevance(query: str, response: str) -> Optional[float]:
    """
    Answer Relevance: cosine similarity between query and response embeddings.
    Uses llama-embed:8081 (fast, <50ms typical). Returns None if embed unavailable.
    """
    if not query or not response:
        return None
    q_emb, r_emb = await asyncio.gather(_embed(query), _embed(response))
    if q_emb is None or r_emb is None:
        return None
    return round(_cosine_sim(q_emb, r_emb), 4)


def score_context_precision(retrieved_docs: List[Any]) -> float:
    """
    Context Precision (simplified): fraction of retrieved docs with non-empty content.
    A proper implementation would check each doc's relevance to the query via embedding;
    this lightweight version measures retrieval completeness (no empty/stub results).
    """
    if not retrieved_docs:
        return 0.0
    def _doc_text(d: dict) -> str:
        # Phase 141: docs nest content under payload (Qdrant result structure)
        top = d.get("content") or d.get("text") or d.get("snippet") or ""
        if top:
            return str(top)
        p = d.get("payload") or {}
        return str(
            p.get("content") or p.get("solution") or p.get("text") or
            p.get("context") or p.get("snippet") or ""
        )
    non_empty = sum(1 for d in retrieved_docs if isinstance(d, dict) and _doc_text(d).strip())
    return round(non_empty / len(retrieved_docs), 4)


_FAITHFULNESS_STOPWORDS = {
    "about",
    "after",
    "also",
    "from",
    "have",
    "into",
    "only",
    "that",
    "their",
    "there",
    "this",
    "were",
    "what",
    "when",
    "where",
    "with",
    "would",
}


def _faithfulness_token_set(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9][a-z0-9_.:/-]{2,}", text.lower())
        if token not in _FAITHFULNESS_STOPWORDS
    }


def _heuristic_faithfulness(context: str, response: str) -> Optional[float]:
    """Cheap grounding fallback used when the local judge is skipped or unavailable."""
    ctx_tokens = _faithfulness_token_set(context)
    rsp_tokens = _faithfulness_token_set(response)
    if not ctx_tokens or not rsp_tokens:
        return None
    overlap = len(ctx_tokens & rsp_tokens) / max(1, len(rsp_tokens))
    return round(min(1.0, max(0.0, overlap)), 4)


async def score_faithfulness_async(
    query: str,
    context: str,
    response: str,
) -> Optional[float]:
    """
    Faithfulness (AM-C1): Qwen-as-judge scoring 0–1 with a cheap fallback.
    The expensive judge is called only when RAGAS_FAITHFULNESS_ENABLED=true AND
    the random sample hits. Non-sampled rows use a lexical grounding fallback so
    enabled faithfulness does not stay null forever when the judge is saturated.
    Adds 3–8s on judge hits — NEVER called inline on the response path.
    Returns None (not 0) when context is absent — modal: only scores when meaningful.
    """
    if not _FAITHFULNESS_ENABLED:
        return None
    if not context or len(context.strip()) < 20:
        # Phase 161: modal guard — no context means no faithfulness signal.
        # Scoring against empty context would bias the average toward 0 artificially.
        return None
    if random.random() > _FAITHFULNESS_SAMPLE_RATE:
        return _heuristic_faithfulness(context, response)
    prompt = (
        "You are a faithfulness judge evaluating whether an AI response is grounded "
        "in the provided retrieved context. Faithfulness measures ONLY whether the "
        "response relies on information from the context — not whether the response "
        "is correct or helpful in general. A response using only context facts scores "
        "1.0. A response adding facts absent from the context scores lower.\n"
        "Output ONLY a single decimal number between 0 and 1 (e.g. 0.85). No explanation.\n\n"
        f"Query: {query[:300]}\n\n"
        f"Retrieved Context: {context[:800]}\n\n"
        f"Response: {response[:800]}\n\n"
        "Faithfulness score (0-1):"
    )
    try:
        import aiohttp
        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{_LLM_URL}/v1/chat/completions",
                json=build_llama_payload(
                    [{"role": "user", "content": prompt}],
                    max_tokens=8,
                    temperature=0.0,
                    model="local",
                ),
                timeout=aiohttp.ClientTimeout(total=15.0),
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    text = data["choices"][0]["message"]["content"].strip()
                    return round(min(1.0, max(0.0, float(text))), 4)
    except Exception as exc:
        logger.debug("eval_runner.faithfulness_failed: %s", exc)
    fallback = _heuristic_faithfulness(context, response)
    if fallback is not None:
        logger.info("eval_runner.faithfulness_fallback_used")
    return fallback


async def record_query_metrics(
    *,
    query_text: str,
    intent: str,
    answer_relevance: Optional[float],
    context_precision: Optional[float],
    faithfulness: Optional[float],
    llm_model: Optional[str] = None,
) -> None:
    """
    Persist per-query RAGAS metrics to eval_results. Fire-and-forget — never awaited inline.
    llm_model tracks which model produced the response (model-agnostic eval).
    """
    if _pg is None:
        return
    await ensure_schema()
    try:
        await _pg.execute(
            """
            INSERT INTO eval_results
                (query_text, intent, llm_model, answer_relevance, context_precision, faithfulness, run_at)
            VALUES (%s, %s, %s, %s, %s, %s, now())
            """,
            query_text[:500] if query_text else "",
            intent or "",
            llm_model or "",
            answer_relevance,
            context_precision,
            faithfulness,
        )
    except Exception as exc:
        logger.debug("eval_runner.record_query_metrics error: %s", exc)


async def _fetch_ragas_averages(window: int = 100) -> Dict[str, Any]:
    """Return rolling averages of RAGAS metrics from the last N eval_results rows."""
    if _pg is None:
        return {}
    await ensure_schema()
    try:
        rows = await _pg.fetch_all(
            """
            SELECT
                AVG(answer_relevance)  AS answer_relevance_avg,
                AVG(context_precision) AS context_precision_avg,
                AVG(faithfulness)      AS faithfulness_avg,
                COUNT(faithfulness)    AS faithfulness_sample_count,
                COUNT(*)               AS sample_count
            FROM (
                SELECT answer_relevance, context_precision, faithfulness
                FROM eval_results
                ORDER BY run_at DESC
                LIMIT %s
            ) sub
            """,
            window,
        )
        if rows:
            r = rows[0]
            def _fmt(v: Any) -> Optional[float]:
                return round(float(v), 4) if v is not None else None
            return {
                "answer_relevance_avg": _fmt(r["answer_relevance_avg"]),
                "context_precision_avg": _fmt(r["context_precision_avg"]),
                "faithfulness_avg": _fmt(r["faithfulness_avg"]),
                "faithfulness_enabled": _FAITHFULNESS_ENABLED,
                "faithfulness_sample_count": int(r["faithfulness_sample_count"] or 0),
                "sample_count": int(r["sample_count"] or 0),
            }
    except Exception as exc:
        logger.debug("eval_runner._fetch_ragas_averages error: %s", exc)
    return {}


async def _fetch_ragas_by_model(window: int = 100) -> Dict[str, Any]:
    """Return per-model RAGAS averages from the last N eval_results rows.

    Supports the model-agnostic mandate: every active model's eval metrics
    are surfaced individually so no model is invisible in monitoring.
    """
    if _pg is None:
        return {}
    await ensure_schema()
    try:
        rows = await _pg.fetch_all(
            """
            SELECT
                COALESCE(llm_model, 'unknown') AS model,
                AVG(answer_relevance)           AS answer_relevance_avg,
                AVG(context_precision)          AS context_precision_avg,
                AVG(faithfulness)               AS faithfulness_avg,
                COUNT(faithfulness)             AS faithfulness_sample_count,
                COUNT(*)                        AS sample_count
            FROM (
                SELECT llm_model, answer_relevance, context_precision, faithfulness
                FROM eval_results
                ORDER BY run_at DESC
                LIMIT %s
            ) sub
            GROUP BY COALESCE(llm_model, 'unknown')
            ORDER BY sample_count DESC
            """,
            window,
        )
        def _fmt(v: Any) -> Optional[float]:
            return round(float(v), 4) if v is not None else None
        return {
            r["model"]: {
                "answer_relevance_avg": _fmt(r["answer_relevance_avg"]),
                "context_precision_avg": _fmt(r["context_precision_avg"]),
                "faithfulness_avg": _fmt(r["faithfulness_avg"]),
                "faithfulness_sample_count": int(r["faithfulness_sample_count"] or 0),
                "sample_count": int(r["sample_count"] or 0),
            }
            for r in rows
        }
    except Exception as exc:
        logger.debug("eval_runner._fetch_ragas_by_model error: %s", exc)
    return {}


async def _run_aq_qa() -> Dict[str, Any]:
    """Run aq-qa 0 as subprocess; parse passed/failed counts."""
    aq_qa_bin = _resolve_aq_qa()
    if aq_qa_bin is None:
        return {"passed": 0, "failed": 0, "total": 0, "error": "aq-qa not found"}
    run_cwd = str(_REPO_ROOT) if _REPO_ROOT.exists() else None
    try:
        proc = await asyncio.create_subprocess_exec(
            str(aq_qa_bin), "0",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=run_cwd,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=120.0)
        output = stdout.decode("utf-8", errors="replace")

        # Parse "X passed / Y failed" from aq-qa output
        passed = failed = 0
        for line in output.splitlines():
            if "passed" in line and "failed" in line:
                parts = line.replace("/", " ").split()
                nums = [int(p) for p in parts if p.isdigit()]
                if len(nums) >= 2:
                    passed, failed = nums[0], nums[1]
                    break

        total = passed + failed
        score = round(passed / max(total, 1) * 100, 1)
        return {"passed": passed, "failed": failed, "total": total, "score": score, "output": output[:2000]}
    except asyncio.TimeoutError:
        return {"passed": 0, "failed": 0, "total": 0, "error": "aq-qa timeout"}
    except Exception as exc:
        return {"passed": 0, "failed": 0, "total": 0, "error": str(exc)}


async def _store_result(phase_tag: str, score: float, passed: int, failed: int) -> None:
    if _pg is None:
        return
    await ensure_schema()
    try:
        await _pg.execute(
            """
            INSERT INTO eval_trend (phase_tag, score, checks_passed, checks_failed, run_at)
            VALUES (%s, %s, %s, %s, now())
            """,
            phase_tag, score, passed, failed,
        )
    except Exception as exc:
        logger.warning("eval_runner._store_result error: %s", exc)


async def _fetch_trend(limit: int = 10) -> List[Dict[str, Any]]:
    if _pg is None:
        return []
    await ensure_schema()
    try:
        rows = await _pg.fetch_all(
            """
            SELECT id, phase_tag, score, checks_passed, checks_failed, run_at
            FROM eval_trend ORDER BY run_at DESC LIMIT %s
            """,
            limit,
        )
        return [
            {
                "id": r["id"],
                "phase_tag": r["phase_tag"],
                "score": r["score"],
                "checks_passed": r["checks_passed"],
                "checks_failed": r["checks_failed"],
                "run_at": r["run_at"].isoformat() if r["run_at"] else None,
            }
            for r in rows
        ]
    except Exception as exc:
        logger.warning("eval_runner._fetch_trend error: %s", exc)
        return []


# ---------------------------------------------------------------------------
# HTTP handlers
# ---------------------------------------------------------------------------

async def handle_eval_run(request) -> Any:
    """
    POST /eval/run

    Body (optional): {"phase_tag": "54.1"}
    Triggers aq-qa 0, stores result, returns summary.
    Returns 202 immediately; eval runs in background.
    """
    from aiohttp import web

    try:
        body = await request.json()
    except Exception:
        body = {}

    phase_tag = body.get("phase_tag", "manual")

    async def _run_and_store():
        result = await _run_aq_qa()
        score = result.get("score", 0.0)
        passed = result.get("passed", 0)
        failed = result.get("failed", 0)
        await _store_result(phase_tag, score, passed, failed)
        logger.info(
            "eval_runner.run phase=%s score=%.1f passed=%d failed=%d",
            phase_tag, score, passed, failed,
        )

    asyncio.create_task(_run_and_store())

    return web.json_response(
        {
            "status": "accepted",
            "phase_tag": phase_tag,
            "message": "eval running in background; poll GET /eval/trend for results",
        },
        status=202,
    )


async def handle_eval_trend(request) -> Any:
    """GET /eval/trend — last 10 eval runs + Phase 60.5 RAGAS metric averages."""
    from aiohttp import web
    try:
        limit = min(int(request.rel_url.query.get("limit", 10)), 50)
        runs, ragas, by_model = await asyncio.gather(
            _fetch_trend(limit),
            _fetch_ragas_averages(window=100),
            _fetch_ragas_by_model(window=100),
        )
        return web.json_response({
            "runs": runs,
            "count": len(runs),
            "ragas_metrics": ragas,   # Phase 60.5 — global averages
            "ragas_by_model": by_model,  # model-agnostic per-model breakdown
        })
    except Exception as exc:
        return web.json_response({"error": str(exc)}, status=500)


async def handle_eval_score_query(request) -> Any:
    """
    POST /eval/score-query — record per-query RAGAS metrics (Phase 60.5).

    Body: {
        "query": "...",
        "response": "...",
        "intent": "...",
        "retrieved_docs": [...],   // optional list of {content: ...} dicts
        "context": "..."           // optional joined context string for faithfulness
    }

    Computes answer_relevance (embed cosine) and context_precision synchronously;
    faithfulness async/sampled. Returns metric values immediately.
    """
    from aiohttp import web
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)

    query = data.get("query", "")
    response = data.get("response", "")
    intent = data.get("intent", "")
    llm_model = data.get("llm_model") or data.get("model") or os.getenv("ACTIVE_LLM_MODEL", "")
    retrieved_docs = data.get("retrieved_docs") or []
    context = data.get("context") or " ".join(
        d.get("content", "") for d in retrieved_docs if isinstance(d, dict)
    )

    ar = await score_answer_relevance(query, response)
    cp = score_context_precision(retrieved_docs)

    # Faithfulness: fire async, don't block response
    async def _faith_and_record():
        faith = await score_faithfulness_async(query, context, response) if context.strip() else None
        await record_query_metrics(
            query_text=query,
            intent=intent,
            llm_model=llm_model,
            answer_relevance=ar,
            context_precision=cp,
            faithfulness=faith,
        )

    asyncio.create_task(_faith_and_record())

    return web.json_response({
        "answer_relevance": ar,
        "context_precision": cp,
        "faithfulness": None,  # computed async; check GET /eval/trend for rolling avg
        "faithfulness_enabled": _FAITHFULNESS_ENABLED,
    })
