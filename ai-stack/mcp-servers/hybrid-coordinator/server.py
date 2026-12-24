#!/usr/bin/env python3
"""
Hybrid Agent Coordinator MCP Server

Coordinates between local LLMs and remote agents while implementing
continuous learning through interaction tracking and pattern extraction.

Features:
- Context augmentation from Qdrant
- Query routing (local vs remote)
- Outcome tracking and value scoring
- Pattern extraction and storage
- Fine-tuning data generation
- Telemetry file locking (P2-REL-003)
"""

import asyncio
import sys
from pathlib import Path

# Stability Backbone (Phase 55.2): Ensure shared utilities are on path
_REPO_ROOT = Path(__file__).resolve().parents[3]
_SHARED_PATH = str(_REPO_ROOT / "ai-stack" / "mcp-servers")
if _SHARED_PATH not in sys.path:
    sys.path.insert(0, _SHARED_PATH)

import fcntl  # P2-REL-003: File locking for telemetry
import hashlib
import json
import logging
import os
import random
import re
import time
from datetime import datetime, timezone
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union
from uuid import uuid4

from enum import Enum
from pydantic import BaseModel, Field

import httpx
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from opentelemetry.sdk.trace.export import BatchSpanProcessor
import structlog
from structlog.contextvars import bind_contextvars, merge_contextvars, clear_contextvars
from mcp import Tool
from mcp.server import Server
from mcp.types import CallToolResult, ListToolsResult, TextContent
from prometheus_client import Counter, Gauge, Histogram, generate_latest, CONTENT_TYPE_LATEST
from qdrant_client import QdrantClient
from qdrant_client.models import (
    CollectionInfo,
    Distance,
    FieldCondition,
    Filter,
    HnswConfigDiff,
    MatchValue,
    PointStruct,
    Range,
    VectorParams,
)

from shared.auth_http_client import create_embeddings_client
from shared.circuit_breaker import CircuitBreakerError, CircuitBreakerRegistry, CircuitState
from shared.telemetry_privacy import scrub_telemetry_payload
from context_compression import ContextCompressor
from embedding_cache import EmbeddingCache
# Phase 6.1 — extracted modules
from metrics import (
    REQUEST_COUNT, REQUEST_ERRORS, REQUEST_LATENCY, PROCESS_MEMORY_BYTES,
    ROUTE_DECISIONS, ROUTE_ERRORS, DISCOVERY_DECISIONS, DISCOVERY_LATENCY,
    AUTONOMY_BUDGET_EXCEEDED, LLM_BACKEND_LATENCY, LLM_BACKEND_SELECTIONS,
)
from config import (
    HYBRID_SETTINGS, STRICT_ENV, _require_env, _enforce_startup_env,
    _read_secret,
    Config, RoutingConfig, routing_config,
    OptimizationProposalType, OptimizationProposal, apply_proposal,
    PerformanceWindow, performance_window,
)
from shared.ssrf_protection import assert_safe_outbound_url  # for user-supplied URL validation
import capability_discovery
import collections_config
import embedder
import harness_eval
import http_server_impl as http_server  # R2.9: shim deleted, import impl directly
import interaction_tracker
import memory_manager
import memory_superseder
import drift_analyzer
import consensus_arbiter
import memory_crystallizer
import mcp_handlers
import model_loader
import model_probe
import route_handler
import federated_integration
import federated_mcp_handlers
import model_optimization
import advanced_features
from semantic_cache import SemanticCache
from interaction_tracker import (
    compute_value_score, track_interaction, update_interaction_outcome,
    update_context_metrics, extract_patterns, store_pattern,
    generate_fine_tuning_dataset, record_simple_feedback,
    _record_query_gap, get_feedback_variant_stats,
)
from search_router import (
    SearchRouter,
    looks_like_sql as _looks_like_sql,
    normalize_tokens as _normalize_tokens,
    payload_matches_tokens as _payload_matches_tokens,
    rerank_combined_results as _rerank_combined_results,
    tree_expand_queries as _tree_expand_queries,
)
SERVICE_NAME = "hybrid-coordinator"
SERVICE_VERSION = os.getenv("SERVICE_VERSION", "1.0.0")


def configure_logging() -> None:
    bind_contextvars(service=SERVICE_NAME, version=SERVICE_VERSION)
    timestamper = structlog.processors.TimeStamper(fmt="iso", utc=True)
    pre_chain = [
        merge_contextvars,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        timestamper,
    ]
    formatter = structlog.stdlib.ProcessorFormatter(
        processor=structlog.processors.JSONRenderer(),
        foreign_pre_chain=pre_chain,
    )

    handler = logging.StreamHandler()
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(logging.INFO)
    root.addHandler(handler)

    access_logger = logging.getLogger("aiohttp.access")
    access_logger.handlers.clear()
    access_logger.propagate = True

    structlog.configure(
        processors=pre_chain + [structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


configure_logging()
logger = logging.getLogger(SERVICE_NAME)
# STRICT_ENV, _require_env, _enforce_startup_env → imported from config


async def _preflight_check() -> None:
    """
    Phase 1.5.2 — TCP connectivity probe for hard dependencies before accepting requests.
    Logs 'preflight_check: passed' on success; raises RuntimeError on any failure.
    """
    import socket
    from urllib.parse import urlparse

    deps: list[tuple[str, str, int]] = []

    # Redis
    redis_raw = os.getenv("REDIS_URL", "redis://localhost:6379")
    r = urlparse(redis_raw)
    deps.append(("Redis", r.hostname or "localhost", r.port or 6379))

    # Qdrant
    qdrant_raw = os.getenv("QDRANT_URL", "http://localhost:6333")
    q = urlparse(qdrant_raw)
    deps.append(("Qdrant", q.hostname or "localhost", q.port or 6333))

    # Postgres
    deps.append((
        "PostgreSQL",
        os.getenv("POSTGRES_HOST", "localhost"),
        int(os.getenv("POSTGRES_PORT", "5432")),
    ))

    failed: list[str] = []
    for name, host, port in deps:
        try:
            with socket.create_connection((host, port), timeout=5):
                logger.info("preflight_check dep=%s host=%s port=%d status=reachable", name, host, port)
        except OSError as exc:
            logger.error("preflight_check dep=%s host=%s port=%d status=unreachable error=%s",
                         name, host, port, exc)
            failed.append(f"{name} ({host}:{port})")

    if failed:
        raise RuntimeError(f"preflight_check failed — unreachable dependencies: {', '.join(failed)}")

    logger.info("preflight_check status=passed")


def configure_tracing() -> None:
    if os.getenv("OTEL_TRACING_ENABLED", "true").lower() != "true":
        return
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    if not endpoint:
        if STRICT_ENV:
            raise RuntimeError("AI_STRICT_ENV requires OTEL_EXPORTER_OTLP_ENDPOINT when OTEL_TRACING_ENABLED=true")
        return
    resource = Resource.create({"service.name": SERVICE_NAME})
    sample_rate = float(os.getenv("OTEL_SAMPLE_RATE", "1.0"))
    sampler = ParentBased(TraceIdRatioBased(sample_rate))
    provider = TracerProvider(resource=resource, sampler=sampler)
    exporter = OTLPSpanExporter(endpoint=endpoint, insecure=True)
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)


configure_tracing()
TRACER = trace.get_tracer(SERVICE_NAME)

# Global clients
qdrant_client: Optional[QdrantClient] = None
llama_cpp_client: Optional[httpx.AsyncClient] = None
llama_cpp_reasoning_client: Optional[httpx.AsyncClient] = None
embedding_client: Optional[httpx.AsyncClient] = None
aidb_client: Optional[httpx.AsyncClient] = None
multi_turn_manager: Optional[Any] = None
federated_integration_client: Optional[federated_integration.FederatedIntegration] = None
feedback_api: Optional[Any] = None
progressive_disclosure: Optional[Any] = None
learning_pipeline: Optional[Any] = None  # Continuous learning pipeline
postgres_client: Optional[Any] = None
context_compressor: Optional[ContextCompressor] = None
embedding_cache: Optional[EmbeddingCache] = None

CIRCUIT_BREAKERS = CircuitBreakerRegistry(
    default_config={
        "failure_threshold": int(os.getenv("HYBRID_CB_FAILURE_THRESHOLD", "5")),
        "timeout": float(os.getenv("HYBRID_CB_TIMEOUT_SECONDS", "30")),
        "success_threshold": int(os.getenv("HYBRID_CB_SUCCESS_THRESHOLD", "2")),
    }
)

_CONTINUOUS_TELEMETRY_DIR = os.path.expanduser(
    os.getenv(
        "CONTINUOUS_LEARNING_TELEMETRY_DIR",
        os.path.join(os.getenv("DATA_DIR", "~/.local/share/nixos-ai-stack/hybrid"), "telemetry"),
    )
)
TELEMETRY_PATH = os.path.expanduser(
    os.getenv(
        "HYBRID_TELEMETRY_PATH",
        os.getenv(
            "TELEMETRY_PATH",
            os.path.join(_CONTINUOUS_TELEMETRY_DIR, "hybrid-events.jsonl"),
        ),
    )
)
_telemetry_enabled_raw = os.getenv("HYBRID_TELEMETRY_ENABLED")
if _telemetry_enabled_raw is None:
    _telemetry_enabled_raw = os.getenv("AI_TELEMETRY_ENABLED")
if _telemetry_enabled_raw is None:
    _telemetry_enabled_raw = "true" if os.getenv("CONTINUOUS_LEARNING_TELEMETRY_DIR") or os.getenv("HYBRID_TELEMETRY_PATH") else "false"
TELEMETRY_ENABLED = str(_telemetry_enabled_raw).lower() == "true"

HYBRID_STATS = {
    "total_queries": 0,
    "context_hits": 0,
    "last_query_at": None,
    "agent_types": {},
    "capability_discovery": {
        "invoked": 0,
        "skipped": 0,
        "cache_hits": 0,
        "errors": 0,
        "last_decision": "unknown",
        "last_reason": "not-evaluated",
    },
}

DISCOVERY_CACHE: Dict[str, Dict[str, Any]] = {}
DISCOVERY_CACHE_LOCK = asyncio.Lock()

# Prometheus metrics → imported from metrics.py


def _get_process_memory_bytes() -> int:
    try:
        with open("/proc/self/statm", "r", encoding="utf-8") as handle:
            rss_pages = int(handle.read().split()[1])
        return rss_pages * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError) as e:
        logger.debug("Failed to read process memory: %s", e)
        return 0


def record_query_stats(agent_type: str, context_found: bool) -> None:
    HYBRID_STATS["total_queries"] += 1
    if context_found:
        HYBRID_STATS["context_hits"] += 1
    HYBRID_STATS["last_query_at"] = datetime.now(timezone.utc).isoformat()
    agent_stats = HYBRID_STATS["agent_types"]
    agent_stats[agent_type] = agent_stats.get(agent_type, 0) + 1


def snapshot_stats() -> Dict[str, Any]:
    stats = dict(HYBRID_STATS)
    total = stats.get("total_queries", 0) or 0
    stats["context_hit_rate"] = (stats.get("context_hits", 0) / total) if total else 0.0
    return stats


def record_telemetry_event(event_type: str, payload: Dict[str, Any]) -> None:
    if not TELEMETRY_ENABLED:
        return

    scrubbed_event = scrub_telemetry_payload(
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": event_type,
            "event_type": event_type,
            **payload,
        }
    )
    serialized_line = json.dumps(scrubbed_event, sort_keys=True) + "\n"
    os.makedirs(os.path.dirname(TELEMETRY_PATH), exist_ok=True)

    # P2-REL-003: Write with file locking and restrictive permissions (0o600)
    fd = os.open(TELEMETRY_PATH, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            handle.write(serialized_line)
            handle.flush()
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def error_payload(message: str, exc: Exception) -> Dict[str, str]:
    error_id = uuid4().hex[:12]
    logger.exception("%s error_id=%s", message, error_id)
    return {"error": message, "error_id": error_id}


def _call_with_breaker(name: str, func: Callable[[], Any]) -> Any:
    breaker = CIRCUIT_BREAKERS.get(name)
    return breaker.call(func)


async def _call_with_breaker_async(name: str, coro: Callable[[], Any]) -> Any:
    breaker = CIRCUIT_BREAKERS.get(name)
    if breaker.state == CircuitState.OPEN:
        raise CircuitBreakerError(name, breaker.timeout)
    try:
        result = await coro()
        await breaker._on_success()
        return result
    except Exception:
        await breaker._on_failure()
        raise


# Config, RoutingConfig, OptimizationProposal, PerformanceWindow → imported from config.py


# ============================================================================
# ============================================================================
# Local LLM Liveness Probe + Model Loading Queue
# (state and logic moved to model_loader.py — Phase 6.1)
# ============================================================================

async def _check_local_llm_health() -> bool:
    return await model_loader.check_local_llm_health()


async def _wait_for_local_model(timeout: float = 30.0) -> bool:
    return await model_loader.wait_for_local_model(timeout=timeout)



# ============================================================================
# Qdrant Collection Management — see collections_config.py
COLLECTIONS = collections_config.COLLECTIONS
MEMORY_COLLECTIONS = collections_config.MEMORY_COLLECTIONS

HARNESS_STATS = {
    "total_runs": 0,
    "passed": 0,
    "failed": 0,
    "failure_taxonomy": {},
    "last_run_at": None,
    "scorecards_generated": 0,
}


async def _embed_text_uncached(text: str) -> List[float]:
    return await embedder.embed_text_uncached(text)


async def embed_text(text: str, variant_tag: str = "") -> List[float]:
    return await embedder.embed_text(text, variant_tag=variant_tag)


# ============================================================================
# Value Scoring Algorithm
# ============================================================================


# ============================================================================
# Context Augmentation
# ============================================================================


# SemanticCache instance (instantiated in initialize_server())
_semantic_cache: Optional[Any] = None


async def augment_query_with_context(
    query: str, agent_type: str = "remote"
) -> Dict[str, Any]:
    """Delegate to SemanticCache.augment."""
    return await _semantic_cache.augment(query, agent_type)



# SearchRouter instance (instantiated in initialize_server())
_search_router: Optional["SearchRouter"] = None


async def hybrid_search(
    query: str,
    collections: Optional[List[str]] = None,
    limit: int = 5,
    keyword_limit: int = 5,
    score_threshold: float = Config.AI_SEARCH_SCORE_THRESHOLD,
    keyword_pool: int = 60,
) -> Dict[str, Any]:
    return await _search_router.hybrid_search(
        query, collections=collections, limit=limit,
        keyword_limit=keyword_limit, score_threshold=score_threshold,
        keyword_pool=keyword_pool,
    )


async def tree_search(
    query: str,
    collections: Optional[List[str]] = None,
    limit: int = 5,
    keyword_limit: int = 5,
    score_threshold: float = Config.AI_SEARCH_SCORE_THRESHOLD,
) -> Dict[str, Any]:
    return await _search_router.tree_search(
        query, collections=collections, limit=limit,
        keyword_limit=keyword_limit, score_threshold=score_threshold,
    )


async def select_llm_backend(
    prompt: str,
    context_quality: float,
    force_local: bool = False,
    force_remote: bool = False,
    requires_structured_output: bool = False,
) -> str:
    return await _search_router.select_backend(
        prompt, context_quality,
        force_local=force_local,
        force_remote=force_remote,
        requires_structured_output=requires_structured_output,
    )




async def route_search(
    query: str,
    mode: str = "auto",
    prefer_local: bool = True,
    context: Optional[Dict[str, Any]] = None,
    limit: int = 5,
    keyword_limit: int = 5,
    score_threshold: float = Config.AI_SEARCH_SCORE_THRESHOLD,
    generate_response: bool = False,
    max_tokens_override: Optional[int] = None,
) -> Dict[str, Any]:
    """Delegate to route_handler.route_search."""
    return await route_handler.route_search(
        query=query, mode=mode, prefer_local=prefer_local, context=context,
        limit=limit, keyword_limit=keyword_limit, score_threshold=score_threshold,
        generate_response=generate_response, max_tokens_override=max_tokens_override,
    )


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
    return await interaction_tracker.record_learning_feedback(
        query=query, correction=correction, original_response=original_response,
        interaction_id=interaction_id, rating=rating, tags=tags,
        model=model, variant=variant,
    )


async def list_tools() -> List[Tool]:
    tools = list(mcp_handlers.TOOL_DEFINITIONS)
    # Add federated learning tools if available
    if federated_integration_client is not None:
        tools.extend(federated_mcp_handlers.FEDERATED_TOOL_DEFINITIONS)
    return tools


async def call_tool(name: str, arguments: Any) -> List[TextContent]:
    # Check if it's a federated learning tool
    federated_tool_names = {
        "recommend_agent_for_task",
        "get_agent_recommendations",
        "track_task_completion",
        "get_federated_stats",
    }
    if name in federated_tool_names and federated_integration_client is not None:
        return await federated_mcp_handlers.dispatch_federated_tool(name, arguments)

    # Otherwise, dispatch to regular handlers
    return await mcp_handlers.dispatch_tool(name, arguments)


# mcp>=2 registers handlers via Server(on_*=...) with (ctx, params) signatures.
async def _on_list_tools(_ctx: Any, _params: Any) -> ListToolsResult:
    return ListToolsResult(tools=await list_tools())


async def _on_call_tool(_ctx: Any, params: Any) -> CallToolResult:
    content = await call_tool(params.name, params.arguments or {})
    return CallToolResult(content=list(content))


app = Server(
    "hybrid-coordinator",
    on_list_tools=_on_list_tools,
    on_call_tool=_on_call_tool,
)


# ============================================================================
# Server Initialization
# ============================================================================


def _env_float(name: str, default: float) -> float:
    """Parse a positive float env var; a typo must not crash coordinator startup."""
    raw = os.getenv(name)
    try:
        value = float(raw) if raw else default
    except ValueError:
        logger.warning("%s=%r is not a number; using %s", name, raw, default)
        return default
    return value if value > 0 else default


async def initialize_server():
    """Initialize global clients and collections"""
    global qdrant_client, llama_cpp_client, llama_cpp_reasoning_client, switchboard_client, embedding_client, aidb_client, multi_turn_manager, feedback_api, progressive_disclosure, learning_pipeline, postgres_client, context_compressor, embedding_cache, federated_integration_client

    _enforce_startup_env()
    await _preflight_check()
    logger.info("Initializing Hybrid Agent Coordinator...")

    # Initialize Qdrant client
    qdrant_client = QdrantClient(
        url=Config.QDRANT_URL,
        api_key=Config.QDRANT_API_KEY,
        timeout=30.0,
    )

    # Initialize llama.cpp client (system-configured loopback service; no SSRF check needed)
    llama_cpp_client = httpx.AsyncClient(base_url=Config.LLAMA_CPP_URL, timeout=Config.LLAMA_CPP_INFERENCE_TIMEOUT)
    if Config.LLAMA_CPP_REASONING_URL and Config.LLAMA_CPP_REASONING_URL != Config.LLAMA_CPP_URL:
        llama_cpp_reasoning_client = httpx.AsyncClient(
            base_url=Config.LLAMA_CPP_REASONING_URL,
            timeout=Config.LLAMA_CPP_INFERENCE_TIMEOUT,
        )
    else:
        llama_cpp_reasoning_client = None
    # Switchboard client — routes complex tasks to remote LLM via x-ai-route header
    switchboard_client = httpx.AsyncClient(base_url=Config.SWITCHBOARD_URL, timeout=Config.LLAMA_CPP_INFERENCE_TIMEOUT)

    # Initialize embedding client (internal service, with auth)
    embedding_client = create_embeddings_client(timeout=30.0)

    # Initialize embedding cache (Redis, keyed by model fingerprint)
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")
    embedding_cache = EmbeddingCache(
        redis_url=redis_url,
        model_name=Config.EMBEDDING_MODEL,
        cache_epoch=Config.CACHE_EPOCH,
    )
    await embedding_cache.initialize(flush_on_model_change=True)
    logger.info("✓ Embedding cache initialized (model=%s)", Config.EMBEDDING_MODEL)

    # Wire embedder module
    embedder.init(
        embedding_client=embedding_client,
        embedding_cache_ref=lambda: embedding_cache,
    )

    # Probe the loaded model to detect capabilities (thinking mode, t/s, context length)
    # and compute hardware-accurate token budgets. Non-blocking: falls back to safe
    # defaults if llama.cpp is not yet ready (model still loading).
    try:
        _profile = await model_probe.probe(Config.LLAMA_CPP_URL)
        Config._apply_model_profile(_profile)
        logger.info(
            "model_probe applied: model=%s tps=%.1f thinking=%s "
            "budgets interactive=%d synthesis=%d heavy=%d",
            _profile.model_id, _profile.measured_tps_output, _profile.has_thinking_mode,
            _profile.budget_interactive, _profile.budget_synthesis, _profile.budget_heavy,
        )
    except Exception as _probe_err:
        logger.warning("model_probe failed (using defaults): %s", _probe_err)

    # Initialize AIDB client (system-configured loopback service; no SSRF check needed)
    aidb_client = httpx.AsyncClient(base_url=Config.AIDB_URL, timeout=30.0)
    # Phase 6.1 — wire extracted capability_discovery module
    capability_discovery.init(
        aidb_client=aidb_client,
        stats=HYBRID_STATS["capability_discovery"],
    )

    # Create collections
    await collections_config.initialize_collections(qdrant_client)
    context_compressor = ContextCompressor()

    # Initialize multi-turn context manager
    from multi_turn_context import MultiTurnContextManager
    multi_turn_manager = MultiTurnContextManager(
        qdrant_client=qdrant_client,
        redis_url=_require_env("REDIS_URL"),
        llama_cpp_url=Config.LLAMA_CPP_URL
    )
    await multi_turn_manager.initialize()
    logger.info("✓ Multi-turn context manager initialized")

    # Initialize feedback API (OPTIONAL - disabled by default for token optimization)
    feedback_api = None
    if Config.REMOTE_LLM_FEEDBACK_ENABLED:
        from remote_llm_feedback import RemoteLLMFeedback
        feedback_api = RemoteLLMFeedback(
            qdrant_client=qdrant_client,
            multi_turn_manager=multi_turn_manager,
            llama_cpp_url=Config.LLAMA_CPP_URL
        )
        logger.info("✓ Remote LLM feedback API initialized")
    else:
        logger.info("⚠ Remote LLM feedback DISABLED (token optimization)")

    # Initialize progressive disclosure API
    from progressive_disclosure import ProgressiveDisclosure
    progressive_disclosure = ProgressiveDisclosure(
        qdrant_client=qdrant_client,
        multi_turn_manager=multi_turn_manager,
        feedback_api=feedback_api
    )
    logger.info("✓ Progressive disclosure API initialized")

    # Phase 54.5: Initialize PostgreSQL client for Observability Spine (Traces & Evals)
    postgres_client = None
    if os.getenv("POSTGRES_ENABLED", "true").lower() == "true":
        from shared.postgres_client import PostgresClient
        pg_password = (
            _read_secret(os.getenv("POSTGRES_PASSWORD_FILE", ""))
            or _read_secret("/run/secrets/postgres_password")
            or ""
        )
        try:
            postgres_client = PostgresClient(
                host=_require_env("POSTGRES_HOST"),
                port=int(_require_env("POSTGRES_PORT")),
                database=_require_env("POSTGRES_DB"),
                user=_require_env("POSTGRES_USER"),
                password=pg_password,
                sslmode=os.getenv("POSTGRES_SSLMODE"),
                sslrootcert=os.getenv("POSTGRES_SSLROOTCERT"),
                sslcert=os.getenv("POSTGRES_SSLCERT"),
                sslkey=os.getenv("POSTGRES_SSLKEY"),
            )
            await postgres_client.connect()
            logger.info("✓ PostgreSQL client connected (Observability Spine active)")
        except Exception as exc:
            logger.warning("PostgreSQL connection failed (Traces/Evals will degrade): %s", exc)

    # Initialize continuous learning pipeline
    if os.getenv("CONTINUOUS_LEARNING_ENABLED", "true").lower() == "true":
        from continuous_learning import ContinuousLearningPipeline

        # Use the global postgres_client
        learning_pipeline = ContinuousLearningPipeline(
            settings=HYBRID_SETTINGS,
            qdrant_client=qdrant_client,
            postgres_client=postgres_client
        )

        # Start background learning task
        asyncio.create_task(learning_pipeline.start())
        logger.info("✓ Continuous learning pipeline started")

        # Initialize federated learning integration (Phase 2)
        federated_integration_client = federated_integration.FederatedIntegration(
            pg_host=_require_env("POSTGRES_HOST"),
            pg_port=int(_require_env("POSTGRES_PORT")),
            pg_user=_require_env("POSTGRES_USER"),
            pg_database=_require_env("POSTGRES_DB"),
            pg_password=pg_password,
            enable_capability_routing=True,
            enable_pattern_injection=True,
        )
        try:
            await federated_integration_client.connect()
            federated_mcp_handlers.set_federated_integration(federated_integration_client)
            logger.info("✓ Federated learning integration initialized")
        except Exception as exc:
            logger.warning(f"⚠ Federated learning integration unavailable: {exc}")
            federated_integration_client = None
    else:
        learning_pipeline = None
        federated_integration_client = None
        logger.info("⚠ Continuous learning DISABLED (federated learning also disabled)")

    # G-1 (arch-revamp Round 4) — wire GarbageCollector background scheduler
    try:
        import asyncpg as _asyncpg
        from extensions.garbage_collector import GarbageCollector, run_gc_scheduler
        _gc_dsn = (
            f"postgresql://{_require_env('POSTGRES_USER')}:"
            f"{pg_password}@{_require_env('POSTGRES_HOST')}:"
            f"{_require_env('POSTGRES_PORT')}/{_require_env('POSTGRES_DB')}"
        )
        _gc_pool = await _asyncpg.create_pool(_gc_dsn, min_size=1, max_size=2)
        _gc = GarbageCollector(db_pool=_gc_pool, qdrant_client=qdrant_client)
        asyncio.create_task(run_gc_scheduler(_gc, interval_seconds=3600))
        logger.info("✓ GarbageCollector background scheduler started (interval=1h)")
    except Exception as _gc_exc:
        logger.warning("⚠ GarbageCollector unavailable: %s", _gc_exc)

    # Phase 54.5/54.6 — wire TraceCollector + EvalRunner postgres client
    import trace_collector as _tc54
    import eval_runner as _er54
    from core.llm_client import LLMClient
    
    _tc54.init(postgres_client=postgres_client)
    _er54.init(postgres_client=postgres_client)
    memory_superseder.init(postgres_client=postgres_client)
    
    # Drift Analyzer (L6) initialization
    drift_analyzer.init(postgres_client=postgres_client)
    drift_analyzer.get_analyzer().set_embed_fn(embed_text)
    consensus_arbiter.init(embed_fn=embed_text)

    async def _store_crystallized_insight(insight: str, metadata: Dict[str, Any]) -> Dict[str, Any]:
        return await memory_manager.store_agent_memory(
            "episodic",
            insight,
            content=insight,
            metadata=metadata,
        )

    # Memory Crystallizer (L5) initialization
    # Batch distillation on the APU needs minutes for prefill+generation; 120s default timed out.
    crystallizer_llm = LLMClient(
        provider="local",
        base_url=Config.SWITCHBOARD_URL,
        timeout=_env_float("CRYSTALLIZER_LLM_TIMEOUT_S", 900.0),
    )
    memory_crystallizer.init(
        postgres_client=postgres_client,
        store_insight_fn=_store_crystallized_insight,
        llama_client=crystallizer_llm,
        broker=None, # resolves dynamically via broker property or http_server_impl wiring (P1-1)
    )

    # Homeostasis Manager (L6 Active Remediation)
    import homeostasis_manager
    homeostasis_manager.init(
        drift_analyzer=drift_analyzer.get_analyzer(),
        crystallizer=memory_crystallizer.get_crystallizer(),
        route_handler=None # wired later
    )

    # Phase 61 — Context Lifecycle Manager (CLM: Hot→Warm→Cold)
    try:
        from knowledge import context_lifecycle_manager as _clm61
        redis_url_clm = getattr(Config, "REDIS_URL", "redis://localhost:6379")
        llm_url_clm = getattr(Config, "LLAMA_CPP_BASE_URL", "http://127.0.0.1:8080")
        await _clm61.init(
            redis_url=redis_url_clm,
            llm_url=llm_url_clm,
            store_fn=memory_manager.store_agent_memory,
        )
        logger.info("✓ ContextLifecycleManager initialized (hot→warm→cold)")
    except Exception as _clm_exc:
        logger.warning("⚠ ContextLifecycleManager init failed (non-fatal): %s", _clm_exc)

    # Phase 63 — GraphRAG knowledge search
    try:
        from knowledge import graph_search as _gs63
        _gs63.init(aidb_client, aidb_api_key=getattr(Config, "AIDB_API_KEY", ""))
        logger.info("✓ GraphRAG graph_search initialized (knowledge-graph project)")
    except Exception as _gs_exc:
        logger.warning("⚠ graph_search init failed (non-fatal): %s", _gs_exc)

    if postgres_client is not None:
        try:
            await _tc54.ensure_schema(postgres_client)
            await _er54.ensure_schema()
            await memory_superseder.get_superseder().ensure_schema()
            await memory_crystallizer.get_crystallizer().ensure_schema()
            await drift_analyzer.get_analyzer().ensure_schema()
            logger.info("✓ Phase 54/55 trace, eval, supersession, drift, and crystallization schemas ready")
        except Exception as _e54:
            logger.warning("Phase 54 schema init error (non-fatal): %s", _e54)

    # Phase 6.1 — wire extracted interaction_tracker module
    interaction_tracker.init(
        qdrant_client=qdrant_client,
        postgres_client=postgres_client,
        llama_cpp_client=llama_cpp_client,
        embed_fn=embed_text,
        store_memory_fn=memory_manager.store_agent_memory,
        record_telemetry_fn=record_telemetry_event,
        performance_window=performance_window,
        collections=COLLECTIONS,
    )

    # Phase 5 — model optimization integration
    model_optimization.init(
        qdrant_client=qdrant_client,
        embed_fn=embed_text,
        record_telemetry_fn=record_telemetry_event,
    )
    logger.info("✓ Model optimization module initialized")

    # Phase 6-10 — advanced repo-grounded feature activation
    advanced_features.init(
        qdrant_client=qdrant_client,
        embed_fn=embed_text,
        record_telemetry_fn=record_telemetry_event,
    )
    logger.info("✓ Advanced features module initialized")

    # PRSI gap-sync: export PostgreSQL gaps + feedback corrections to hints JSONL every 5 min
    async def _gap_sync_loop() -> None:
        import interaction_tracker as _it
        GAPS_JSONL = os.getenv(
            "QUERY_GAPS_JSONL", "/var/log/nixos-ai-stack/query-gaps.jsonl"
        )
        while True:
            await asyncio.sleep(300)
            await _it.sync_query_gaps_to_jsonl(GAPS_JSONL)
            await _it.sync_feedback_corrections_to_gaps(GAPS_JSONL)

    asyncio.create_task(_gap_sync_loop())
    logger.info("✓ PRSI gap-sync loop started (interval=300s)")

    # Phase 56.5 — Drift-aware profile auto-activation (homeostasis loop)
    async def _drift_homeostasis_loop() -> None:
        """Every 60s: check drift score; auto-activate agent-ops profile when threshold exceeded."""
        import drift_analyzer as _da
        from agent import agent_service as _agent_svc
        _threshold = 0.7
        try:
            import json as _json
            _bp_path = os.path.join(os.path.dirname(__file__), "config", "runtime-budget-policy.json")
            with open(_bp_path) as _f:
                _threshold = float(_json.load(_f).get("drift_alert_threshold", 0.7))
        except Exception:
            pass
        while True:
            await asyncio.sleep(60)
            try:
                _analyzer = _da.get_analyzer()
                _result = await _analyzer.compute_drift(window=20)
                _score = _result.get("drift_score")
                _state = _agent_svc._agent_ops_state  # R2.8: module-level dict in agent_service
                if _score is not None:
                    if float(_score) >= _threshold and not _state.get("alert_active"):
                        _state["drift_score"] = _score
                        _state["profile_override"] = "agent-ops"
                        _state["alert_active"] = True
                        _state["since"] = __import__("time").strftime("%Y-%m-%dT%H:%M:%SZ", __import__("time").gmtime())
                        logger.warning("drift_homeostasis: score=%.3f >= %.2f → agent-ops profile active", float(_score), _threshold)
                    elif float(_score) < _threshold and _state.get("alert_active"):
                        _state["profile_override"] = None
                        _state["alert_active"] = False
                        _state["since"] = None
                        logger.info("drift_homeostasis: score=%.3f < %.2f → profile override cleared", float(_score), _threshold)
            except Exception as _exc:
                logger.debug("drift_homeostasis_loop_skip err=%s", _exc)

    asyncio.create_task(_drift_homeostasis_loop())
    logger.info("✓ Drift homeostasis loop started (interval=60s, threshold=%.2f)", 0.7)

    # Phase 54.2 — instantiate IntentClassifier
    import intent_classifier
    global _intent_classifier
    _intent_classifier = intent_classifier.get_classifier()

    # Phase 6.1 — wire extracted http_server module
    http_server.init(
        augment_query_fn=augment_query_with_context,
        route_search_fn=route_search,
        tree_search_fn=tree_search,
        store_memory_fn=memory_manager.store_agent_memory,
        recall_memory_fn=memory_manager.recall_agent_memory,
        run_harness_eval_fn=harness_eval.run_harness_evaluation,
        build_scorecard_fn=harness_eval.build_harness_scorecard,
        record_learning_feedback_fn=record_learning_feedback,
        record_simple_feedback_fn=record_simple_feedback,
        update_outcome_fn=update_interaction_outcome,
        get_variant_stats_fn=get_feedback_variant_stats,
        generate_dataset_fn=generate_fine_tuning_dataset,
        get_process_memory_fn=_get_process_memory_bytes,
        snapshot_stats_fn=snapshot_stats,
        error_payload_fn=error_payload,
        wait_for_model_fn=_wait_for_local_model,
        multi_turn_manager=multi_turn_manager,
        progressive_disclosure=progressive_disclosure,
        feedback_api=feedback_api,
        learning_pipeline=learning_pipeline,
        collections=COLLECTIONS,
        hybrid_stats=HYBRID_STATS,
        harness_stats=HARNESS_STATS,
        circuit_breakers=CIRCUIT_BREAKERS,
        service_name=SERVICE_NAME,
        local_llm_healthy_ref=lambda: model_loader._local_llm_healthy,
        local_llm_loading_ref=lambda: model_loader._local_llm_loading,
        queue_depth_ref=lambda: model_loader._model_loading_queue_depth,
        queue_max_ref=lambda: model_loader._MODEL_QUEUE_MAX,
        # Phase 21.3 — embedding cache reference for cache invalidation endpoint
        embedding_cache_ref=lambda: embedding_cache,
        postgres_client=postgres_client,
        intent_classifier=_intent_classifier,
        crystallizer_llm=crystallizer_llm,
    )

    # Phase 6.1 — wire model_loader (health check + loading queue)
    model_loader.init(llama_cpp_url=Config.LLAMA_CPP_URL)

    # Phase 6.1 — instantiate SemanticCache (backs augment_query_with_context)
    global _semantic_cache
    _semantic_cache = SemanticCache(
        qdrant_client=qdrant_client,
        embed_fn=embed_text,
        discovery_fn=capability_discovery.discover,
        format_context_fn=capability_discovery.format_context,
        record_telemetry_fn=record_telemetry_event,
        record_stats_fn=record_query_stats,
        tracer=TRACER,
        collections=COLLECTIONS,
    )

    # Phase 2.3 — optional semantic cache warm-up on startup.
    # Run in the background to avoid delaying service readiness/systemd startup.
    if os.getenv("AI_SEMANTIC_CACHE_WARM_ON_START", "true").strip().lower() == "true":
        warm_queries = None
        warm_queries_env = os.getenv("AI_SEMANTIC_CACHE_WARM_QUERIES", "").strip()
        if warm_queries_env:
            warm_queries = [q.strip() for q in warm_queries_env.split("|") if q.strip()]

        async def _run_semantic_warmup() -> None:
            try:
                warm_stats = await _semantic_cache.warm_cache(warm_queries)
                logger.info(
                    "semantic_cache_warmup_complete warmed=%s attempted=%s success_rate=%.2f",
                    warm_stats.get("queries_warmed"),
                    warm_stats.get("queries_attempted"),
                    float(warm_stats.get("success_rate", 0.0)),
                )
            except Exception as exc:
                logger.warning("semantic_cache_warmup_failed error=%s", exc)

        asyncio.create_task(_run_semantic_warmup())

    # Phase 6.1 — instantiate SearchRouter (backs hybrid_search, tree_search, select_llm_backend)
    global _search_router
    _search_router = SearchRouter(
        qdrant_client=qdrant_client,
        embed_fn=embed_text,
        call_breaker_fn=_call_with_breaker,
        check_local_health_fn=_check_local_llm_health,
        wait_for_model_fn=_wait_for_local_model,
        get_local_loading_fn=lambda: model_loader._local_llm_loading,
        routing_config=routing_config,
        record_telemetry_fn=record_telemetry_event,
        collections=COLLECTIONS,
        postgres_client=postgres_client,
    )

    # Phase 6.1 — wire extracted route_handler module
    route_handler.init(
        hybrid_search_fn=hybrid_search,
        tree_search_fn=tree_search,
        select_backend_fn=select_llm_backend,
        record_query_gap_fn=_record_query_gap,
        record_telemetry_fn=record_telemetry_event,
        summarize_fn=harness_eval._summarize_results,
        context_compressor_ref=lambda: context_compressor,
        llama_cpp_client_ref=lambda: llama_cpp_client,
        llama_cpp_reasoning_client_ref=lambda: llama_cpp_reasoning_client,
        switchboard_client_ref=lambda: switchboard_client,
        postgres_client_ref=lambda: postgres_client,
        aidb_client_ref=lambda: aidb_client,
        queue_depth_ref=lambda: model_loader._model_loading_queue_depth,
        intent_classifier=_intent_classifier,
        collections=COLLECTIONS,
    )
    
    # Wire route_handler into homeostasis_manager (L6 Active Loop)
    homeostasis_manager.get_manager() # ensure instance
    homeostasis_manager._route_handler = route_search

    # Phase 6.1 — wire extracted memory_manager module
    memory_manager.init(
        qdrant_client=qdrant_client,
        embed_fn=embed_text,
        record_telemetry_fn=record_telemetry_event,
        hybrid_search_fn=hybrid_search,
        tree_search_fn=tree_search,
        memory_collections=MEMORY_COLLECTIONS,
    )

    # Phase 6.1 — wire extracted harness_eval module
    harness_eval.init(
        route_search_fn=route_search,
        record_telemetry_fn=record_telemetry_event,
        harness_stats=HARNESS_STATS,
        hybrid_stats=HYBRID_STATS,
    )

    # Phase 6.1 — wire extracted mcp_handlers module
    mcp_handlers.init(
        augment_query_fn=augment_query_with_context,
        route_search_fn=route_search,
        hybrid_search_fn=hybrid_search,
        store_memory_fn=memory_manager.store_agent_memory,
        recall_memory_fn=memory_manager.recall_agent_memory,
        run_harness_eval_fn=harness_eval.run_harness_evaluation,
        record_learning_feedback_fn=record_learning_feedback,
        track_interaction_fn=track_interaction,
        update_outcome_fn=update_interaction_outcome,
        generate_dataset_fn=generate_fine_tuning_dataset,
        embed_fn=embed_text,
        qdrant_client=qdrant_client,
        harness_stats=HARNESS_STATS,
    )

    logger.info("✓ Hybrid Agent Coordinator initialized successfully")


# ============================================================================
# Main Entry Point
# ============================================================================


async def main():
    """Run the MCP server"""
    await initialize_server()

    # Check if running in HTTP mode (for container deployment)
    mode = _require_env("MCP_SERVER_MODE")

    if mode == "http":
        port = int(_require_env("MCP_SERVER_PORT"))
        logger.info("Starting HTTP server on port %d", port)
        await http_server.run_http_mode(port=port)
    else:
        # Run MCP server via stdin/stdout (for local MCP usage)
        from mcp.server.stdio import stdio_server

        async with stdio_server() as (read_stream, write_stream):
            await app.run(read_stream, write_stream, app.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
