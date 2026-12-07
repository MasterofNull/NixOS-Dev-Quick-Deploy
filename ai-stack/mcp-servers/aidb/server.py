#!/usr/bin/env python3
"""Advanced AIDB MCP server with monitoring, catalog bootstrap, and sandboxing."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import ipaddress
import json
import logging
import os
from logging.handlers import RotatingFileHandler
import signal
import socket
import sys
import threading
import time
from uuid import uuid4
from datetime import datetime, timezone
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

import httpx
import sqlalchemy as sa
import uvicorn
from fastapi import FastAPI, HTTPException, Response
from fastapi import Request
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from pydantic import BaseModel
from prometheus_client import Counter, Gauge, Histogram, CONTENT_TYPE_LATEST, generate_latest
from redis import asyncio as redis_asyncio
from sqlalchemy.dialects.postgresql import insert, JSONB
from sqlalchemy.orm import sessionmaker
from websockets import serve
import re
from urllib.parse import urlparse

import structlog
from structlog.contextvars import bind_contextvars, merge_contextvars, clear_contextvars
from pgvector.sqlalchemy import Vector

from middleware.cache import CacheMiddleware
import gc_worker
from query_validator import VectorSearchRequest, PaginatedResponse, rate_limiter
from health_check import HealthChecker, create_health_endpoints
from llm_parallel import run_parallel_inference
from discovery_endpoints import register_discovery_routes
from cve_endpoints import register_cve_routes
from settings_loader import Settings, load_settings
from rag import RAGPipeline, RAGConfig
from shared.api_key_auth import api_key_required, assert_key_provisioned, keys_equal
from shared.tool_audit import write_audit_entry
from shared.tool_security_auditor import ToolSecurityAuditor
from interaction_history import InteractionHistoryStore
from schema import (
    METADATA,
    TOOL_REGISTRY,
    IMPORTED_DOCUMENTS,
    OPEN_SKILLS,
    SYSTEM_REGISTRY,
    POINTS_OF_INTEREST,
    TELEMETRY_EVENTS,
    document_embeddings_table,
)
from skills_loader import ParsedSkill, parse_skill_text, write_skill_file
from ml_engine import MLEngine
import registry_api
import vector_sync
import vscode_telemetry

SERVICE_NAME = "aidb"
SERVICE_VERSION = os.getenv("SERVICE_VERSION", "1.0.0")
VECTOR_CACHE_EPOCH_KEY = "aidb:vector_search:epoch"

LOGGER = logging.getLogger("aidb.mcp")

# ---------------------------------------------------------------------------
# Relevance decay configuration (Task 3.3.2)
# ---------------------------------------------------------------------------
_DECAY_TIER1_DAYS = int(os.getenv("AI_VECTOR_DECAY_DAYS_TIER1", "90"))
_DECAY_TIER2_DAYS = int(os.getenv("AI_VECTOR_DECAY_DAYS_TIER2", "180"))
_DECAY_PENALTY_TIER1 = float(os.getenv("AI_VECTOR_DECAY_PENALTY_TIER1", "0.10"))
_DECAY_PENALTY_TIER2 = float(os.getenv("AI_VECTOR_DECAY_PENALTY_TIER2", "0.25"))

# GC configuration (Task 3.3.3)
_GC_STALE_DAYS = int(os.getenv("AI_VECTOR_GC_STALE_DAYS", "180"))

# Embedding character limit (prevents HTTP 400 from embed server on large documents)
_EMBED_MAX_CHARS: int = int(os.getenv('EMBED_MAX_CHARS', '6000'))
_QDRANT_VECTORIZE_MAX_CONCURRENCY: int = int(os.getenv("AIDB_QDRANT_VECTORIZE_MAX_CONCURRENCY", "2"))
_QDRANT_VECTORIZE_MAX_QUEUE: int = int(os.getenv("AIDB_QDRANT_VECTORIZE_MAX_QUEUE", "16"))
_QDRANT_VECTORIZE_TIMEOUT_S: float = float(os.getenv("AIDB_QDRANT_VECTORIZE_TIMEOUT_S", "45"))


def _apply_relevance_decay(results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Apply time-based score penalty to search results (Task 3.3.2).

    Tiers (configurable via env vars):
      < TIER1_DAYS  : multiplier 1.0  (no penalty)
      TIER1..TIER2  : multiplier 1.0 - PENALTY_TIER1
      > TIER2_DAYS  : multiplier 1.0 - PENALTY_TIER2

    Adds ``score_original`` field preserving the raw score.
    Skips rows where ``ingested_at`` is missing in the payload/metadata.
    """
    now = datetime.now(timezone.utc)
    out = []
    for row in results:
        row = dict(row)
        meta = row.get("metadata") or {}
        ingested_raw = meta.get("ingested_at") if isinstance(meta, dict) else None
        raw_score = row.get("score") or row.get("distance")
        if ingested_raw is None or raw_score is None:
            out.append(row)
            continue
        try:
            ingested_dt = datetime.fromisoformat(ingested_raw)
            if ingested_dt.tzinfo is None:
                ingested_dt = ingested_dt.replace(tzinfo=timezone.utc)
            age_days = (now - ingested_dt).days
        except (ValueError, TypeError):
            out.append(row)
            continue

        if age_days < _DECAY_TIER1_DAYS:
            multiplier = 1.0
        elif age_days < _DECAY_TIER2_DAYS:
            multiplier = 1.0 - _DECAY_PENALTY_TIER1
        else:
            multiplier = 1.0 - _DECAY_PENALTY_TIER2

        row["score_original"] = raw_score
        if row.get("score") is not None:
            row["score"] = row["score"] * multiplier
        if row.get("distance") is not None:
            # distance is inverse of similarity: higher = worse, so divide
            row["distance"] = row["distance"] / multiplier if multiplier > 0 else row["distance"]
        out.append(row)
    return out


RISK_ACK_PHRASE = "I_ACCEPT_HIGH_RISK_TOOL_EXECUTION"
HIGH_RISK_TOOL_KEYWORDS = (
    "shell",
    "command",
    "exec",
    "execute",
    "run_",
    "sandbox",
    "sudo",
    "ssh",
    "remote",
    "delete",
    "write",
    "patch",
    "overwrite",
    "truncate",
    "drop",
    "migrate",
    "format",
    "deploy",
    "install",
)
MEDIUM_RISK_TOOL_KEYWORDS = (
    "crawl",
    "fetch",
    "sync",
    "import",
    "update",
    "discover",
)


def _tool_risk_tier(tool_name: str) -> str:
    normalized = (tool_name or "").strip().lower()
    if not normalized:
        return "unknown"
    if any(keyword in normalized for keyword in HIGH_RISK_TOOL_KEYWORDS):
        return "high"
    if any(keyword in normalized for keyword in MEDIUM_RISK_TOOL_KEYWORDS):
        return "medium"
    return "low"


def _tool_policy_config() -> Dict[str, Any]:
    return {
        "allow_medium_risk_tools": os.getenv("AIDB_ALLOW_MEDIUM_RISK_TOOLS", "true").lower() == "true",
        "allow_high_risk_tools": os.getenv("AIDB_ALLOW_HIGH_RISK_TOOLS", "false").lower() == "true",
        "high_risk_ack_phrase_required": RISK_ACK_PHRASE,
    }


def _enforce_tool_execution_policy(tool_name: str, parameters: Dict[str, Any]) -> None:
    policy = _tool_policy_config()
    risk_tier = _tool_risk_tier(tool_name)
    if risk_tier == "medium" and not policy["allow_medium_risk_tools"]:
        raise PermissionError(f"Tool '{tool_name}' blocked by tool risk policy (tier=medium)")
    if risk_tier == "high":
        ack = str(parameters.get("risk_ack", "")).strip()
        if not policy["allow_high_risk_tools"] or ack != RISK_ACK_PHRASE:
            raise PermissionError(
                f"Tool '{tool_name}' blocked by tool risk policy (tier=high). "
                "Set AIDB_ALLOW_HIGH_RISK_TOOLS=true and pass risk_ack to execute."
            )


def _ssrf_policy_config() -> Dict[str, Any]:
    allowed_hosts_raw = os.getenv("AIDB_OUTBOUND_ALLOWLIST", "").strip()
    allowlist = [item.strip().lower() for item in allowed_hosts_raw.split(",") if item.strip()]
    return {
        "allowlist": allowlist,
        "block_private_ranges": os.getenv("AIDB_BLOCK_PRIVATE_EGRESS", "true").lower() == "true",
        "allow_http": os.getenv("AIDB_ALLOW_PLAINTEXT_HTTP", "false").lower() == "true",
    }


def _looks_private_or_local(hostname: str) -> bool:
    host = (hostname or "").strip().lower()
    if not host:
        return True
    if host in {"localhost", "localhost.localdomain"}:
        return True
    if host.endswith(".local") or host.endswith(".localhost"):
        return True
    try:
        addr = ipaddress.ip_address(host)
        return (
            addr.is_private
            or addr.is_loopback
            or addr.is_link_local
            or addr.is_multicast
            or addr.is_reserved
            or addr.is_unspecified
        )
    except ValueError:
        pass

    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        # DNS failures should not bypass policy.
        return True
    for info in infos:
        candidate = info[4][0]
        try:
            addr = ipaddress.ip_address(candidate)
        except ValueError:
            return True
        if (
            addr.is_private
            or addr.is_loopback
            or addr.is_link_local
            or addr.is_multicast
            or addr.is_reserved
            or addr.is_unspecified
        ):
            return True
    return False


def _assert_safe_outbound_url(url: str, *, purpose: str = "outbound_request") -> None:
    parsed = urlparse(url)
    policy = _ssrf_policy_config()
    host = (parsed.hostname or "").strip().lower()
    scheme = (parsed.scheme or "").strip().lower()
    if scheme not in {"http", "https"}:
        raise PermissionError(f"{purpose}: unsupported URL scheme '{scheme}'")
    if scheme == "http" and not policy["allow_http"]:
        raise PermissionError(f"{purpose}: plaintext http is blocked by policy")
    if not host:
        raise PermissionError(f"{purpose}: missing hostname")

    allowlist = policy["allowlist"]
    if allowlist:
        if host not in allowlist and not any(host.endswith(f".{item}") for item in allowlist):
            raise PermissionError(f"{purpose}: host '{host}' is not allowlisted")

    if policy["block_private_ranges"] and _looks_private_or_local(host):
        raise PermissionError(f"{purpose}: host '{host}' resolves to private/local network space")


async def _fetch_skill_import(url: str) -> httpx.Response:
    target = httpx.URL(url)
    policy = _ssrf_policy_config()
    host = target.raw_host.decode("ascii")
    if (
        target.scheme not in {"http", "https"}
        or (target.scheme == "http" and not policy["allow_http"])
        or not host
        or host not in policy["allowlist"]
        or target.userinfo
        or target.port == 0
        or any(char.isspace() or ord(char) < 32 or char == "\\" for char in url)
    ):
        raise PermissionError("Skill import requires an approved HTTP(S) destination")

    try:
        records = await asyncio.get_running_loop().getaddrinfo(
            host, target.port, type=socket.SOCK_STREAM
        )
    except socket.gaierror as exc:
        raise PermissionError("Skill import destination could not be resolved") from exc
    addresses = [ipaddress.ip_address(record[4][0]) for record in records]
    for address in addresses:
        if address.version == 6 and address.ipv4_mapped is not None:
            address = address.ipv4_mapped
        if (
            not address.is_global
            or address.is_multicast
            or address.is_reserved
            or (address.version == 6 and (address.is_site_local or address.scope_id is not None))
        ):
            raise PermissionError("Skill import destination must resolve to public addresses")
    if not addresses:
        raise PermissionError("Skill import destination has no addresses")

    # Connect to the checked IP while preserving the HTTP authority and TLS name.
    pinned_url = target.copy_with(host=str(addresses[0]))
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=False, trust_env=False) as client:
        response = await client.get(
            pinned_url,
            headers={"Host": target.netloc.decode("ascii")},
            extensions={"sni_hostname": host},
        )
        response.raise_for_status()
        return response


def _guardrail_precheck(tool_name: str, parameters: Dict[str, Any]) -> None:
    payload = json.dumps(parameters or {}, default=str).lower()
    exfiltration_signals = (
        "/etc/shadow",
        "private key",
        "aws_secret",
        "x-api-key",
        "bearer ",
        "secrets",
        "token",
    )
    if any(signal in payload for signal in exfiltration_signals):
        raise PermissionError(f"Tool '{tool_name}' blocked by guardrail precheck: exfiltration signal")

    for field in ("url", "source_url", "endpoint"):
        value = parameters.get(field)
        if isinstance(value, str) and value.strip():
            _assert_safe_outbound_url(value, purpose=f"tool_precheck:{tool_name}")


def _guardrail_postcheck(tool_name: str, result: Dict[str, Any]) -> Dict[str, Any]:
    redacted = json.loads(json.dumps(result, default=str))
    text = json.dumps(redacted, default=str).lower()
    if "-----begin private key-----" in text:
        raise PermissionError(f"Tool '{tool_name}' blocked by guardrail postcheck: sensitive output")
    return redacted


def configure_tracing() -> None:
    if os.getenv("OTEL_TRACING_ENABLED", "true").lower() != "true":
        return
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    if not endpoint:
        return
    resource = Resource.create({"service.name": SERVICE_NAME})
    sample_rate = float(os.getenv("OTEL_SAMPLE_RATE", "1.0"))
    sampler = ParentBased(TraceIdRatioBased(sample_rate))
    provider = TracerProvider(resource=resource, sampler=sampler)
    exporter = OTLPSpanExporter(endpoint=endpoint, insecure=True)
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)


def _error_detail(message: str, exc: Exception) -> Dict[str, str]:
    error_id = uuid4().hex[:12]
    LOGGER.exception("%s error_id=%s", message, error_id)
    return {"error": message, "error_id": error_id}


def retry_with_backoff(
    func,
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    exceptions: tuple = (Exception,),
    operation_name: str = "operation",
):
    """
    Retry a function with exponential backoff.

    Args:
        func: Function to retry (can be sync or async)
        max_retries: Maximum number of retry attempts
        base_delay: Initial delay in seconds
        max_delay: Maximum delay between retries
        exceptions: Tuple of exceptions to catch and retry
        operation_name: Name for logging

    Returns:
        Result of func() if successful

    Raises:
        Last exception if all retries exhausted
    """
    import asyncio
    import inspect

    is_async = inspect.iscoroutinefunction(func)

    async def async_wrapper():
        last_exception = None
        for attempt in range(1, max_retries + 1):
            try:
                return await func()
            except exceptions as e:
                last_exception = e
                if attempt >= max_retries:
                    LOGGER.error(
                        f"{operation_name} failed after {max_retries} attempts: {e}"
                    )
                    raise

                delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
                LOGGER.warning(
                    f"{operation_name} attempt {attempt}/{max_retries} failed: {e}. "
                    f"Retrying in {delay:.1f}s..."
                )
                await asyncio.sleep(delay)

        raise last_exception  # Should never reach here, but satisfies type checker

    def sync_wrapper():
        last_exception = None
        for attempt in range(1, max_retries + 1):
            try:
                return func()
            except exceptions as e:
                last_exception = e
                if attempt >= max_retries:
                    LOGGER.error(
                        f"{operation_name} failed after {max_retries} attempts: {e}"
                    )
                    raise

                delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
                LOGGER.warning(
                    f"{operation_name} attempt {attempt}/{max_retries} failed: {e}. "
                    f"Retrying in {delay:.1f}s..."
                )
                time.sleep(delay)

        raise last_exception  # Should never reach here, but satisfies type checker

    return async_wrapper() if is_async else sync_wrapper()


class CircuitBreaker:
    """
    Circuit breaker pattern to prevent cascade failures.

    States:
    - CLOSED: Normal operation, requests pass through
    - OPEN: Failures exceeded threshold, fail fast
    - HALF_OPEN: Testing if service recovered

    After failure_threshold failures, circuit opens for recovery_timeout seconds.
    During OPEN state, requests fail immediately without calling service.
    After recovery_timeout, enters HALF_OPEN to test if service recovered.
    """

    def __init__(
        self,
        name: str,
        failure_threshold: int = 5,
        recovery_timeout: float = 60.0,
        expected_exception: type = Exception
    ):
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.expected_exception = expected_exception

        self._failure_count = 0
        self._last_failure_time: Optional[float] = None
        self._state = "CLOSED"  # CLOSED, OPEN, HALF_OPEN
        self._lock = threading.Lock()

        # Update Prometheus metrics
        self._update_metrics()

    @property
    def state(self) -> str:
        """Get current circuit state"""
        with self._lock:
            if self._state == "OPEN" and self._last_failure_time:
                # Check if recovery timeout has elapsed
                if time.time() - self._last_failure_time >= self.recovery_timeout:
                    self._state = "HALF_OPEN"
                    self._update_metrics()
                    LOGGER.info(f"Circuit breaker '{self.name}': OPEN → HALF_OPEN (testing recovery)")
            return self._state

    def call(self, func, *args, **kwargs):
        """
        Execute function with circuit breaker protection.

        Args:
            func: Function to call
            *args, **kwargs: Arguments to pass to func

        Returns:
            Result of func()

        Raises:
            RuntimeError: If circuit is OPEN
            Exception: If func() raises
        """
        current_state = self.state

        if current_state == "OPEN":
            raise RuntimeError(
                f"Circuit breaker '{self.name}' is OPEN. "
                f"Service unavailable due to repeated failures. "
                f"Will retry in {self.recovery_timeout - (time.time() - self._last_failure_time):.0f}s"
            )

        try:
            result = func(*args, **kwargs)

            # Success - reset failure count
            with self._lock:
                if self._state == "HALF_OPEN":
                    self._state = "CLOSED"
                    self._update_metrics()
                    LOGGER.info(f"Circuit breaker '{self.name}': HALF_OPEN → CLOSED (service recovered)")

                if self._failure_count > 0:
                    LOGGER.debug(f"Circuit breaker '{self.name}': Reset failure count (was {self._failure_count})")
                self._failure_count = 0

            return result

        except self.expected_exception as e:
            # Failure - increment count and check threshold
            with self._lock:
                self._failure_count += 1
                self._last_failure_time = time.time()
                CIRCUIT_BREAKER_FAILURES.labels(service=self.name).inc()

                if self._failure_count >= self.failure_threshold:
                    self._state = "OPEN"
                    self._update_metrics()
                    LOGGER.error(
                        f"Circuit breaker '{self.name}': CLOSED → OPEN "
                        f"({self._failure_count} failures exceeded threshold {self.failure_threshold}). "
                        f"Failing fast for {self.recovery_timeout}s"
                    )
                else:
                    LOGGER.warning(
                        f"Circuit breaker '{self.name}': Failure {self._failure_count}/{self.failure_threshold}: {e}"
                    )

            raise

    def _update_metrics(self):
        """Update Prometheus metrics for current state"""
        state_value = {"CLOSED": 0, "HALF_OPEN": 1, "OPEN": 2}.get(self._state, 0)
        CIRCUIT_BREAKER_STATE.labels(service=self.name).set(state_value)

    def reset(self):
        """Manually reset circuit breaker to CLOSED state"""
        with self._lock:
            old_state = self._state
            self._state = "CLOSED"
            self._failure_count = 0
            self._last_failure_time = None
            self._update_metrics()
            if old_state != "CLOSED":
                LOGGER.info(f"Circuit breaker '{self.name}': {old_state} → CLOSED (manual reset)")


TOOL_DISCOVERY_COUNTER = Counter(
    "aidb_tool_discovery_total", "Number of tool discovery requests", ["mode"]
)
SANDBOX_RUN_COUNTER = Counter(
    "aidb_sandbox_runs_total", "Sandbox executions by result", ["status"]
)
REQUEST_LATENCY = Histogram(
    "aidb_request_latency_seconds", "Latency for MCP actions", ["action"]
)
CIRCUIT_BREAKER_STATE = Gauge(
    "aidb_circuit_breaker_state",
    "Circuit breaker state (0=CLOSED, 1=HALF_OPEN, 2=OPEN)",
    ["service"]
)
CIRCUIT_BREAKER_FAILURES = Counter(
    "aidb_circuit_breaker_failures_total",
    "Circuit breaker failure count",
    ["service"]
)
AIDB_HTTP_REQUESTS = Counter(
    "aidb_http_requests_total",
    "Total AIDB HTTP requests",
    ["endpoint", "method", "status"],
)
AIDB_HTTP_ERRORS = Counter(
    "aidb_http_request_errors_total",
    "Total AIDB HTTP request errors",
    ["endpoint", "method"],
)
AIDB_HTTP_LATENCY = Histogram(
    "aidb_http_request_latency_seconds",
    "AIDB HTTP request latency in seconds",
    ["endpoint", "method"],
)
CACHE_HITS = Counter(
    "aidb_cache_hits_total",
    "AIDB cache hits",
    ["cache"],
)
CACHE_MISSES = Counter(
    "aidb_cache_misses_total",
    "AIDB cache misses",
    ["cache"],
)
CACHE_GAUGE = Gauge("aidb_tool_cache_size", "Number of tools in memory cache")
AIDB_PROCESS_MEMORY_BYTES = Gauge(
    "aidb_process_memory_bytes",
    "AIDB process resident memory in bytes",
)
AIDB_DB_POOL_SIZE = Gauge(
    "aidb_db_pool_size",
    "Configured size for the database connection pool",
)
AIDB_DB_POOL_CHECKED_OUT = Gauge(
    "aidb_db_pool_checked_out",
    "Database connections currently checked out",
)
AIDB_DB_POOL_OVERFLOW = Gauge(
    "aidb_db_pool_overflow",
    "Database connections above the pool size",
)
AIDB_REDIS_POOL_IN_USE = Gauge(
    "aidb_redis_pool_in_use",
    "Redis connections currently checked out",
)
AIDB_REDIS_POOL_AVAILABLE = Gauge(
    "aidb_redis_pool_available",
    "Redis connections available in pool",
)
AIDB_REDIS_POOL_MAX = Gauge(
    "aidb_redis_pool_max_connections",
    "Maximum Redis connections configured",
)
AIDB_PGVECTOR_INDEX_BUILD_SECONDS = Gauge(
    "aidb_pgvector_index_build_seconds",
    "Time to build pgvector indexes in seconds",
    ["index"],
)


def _get_process_memory_bytes() -> int:
    try:
        with open("/proc/self/statm", "r", encoding="utf-8") as handle:
            rss_pages = int(handle.read().split()[1])
        return rss_pages * os.sysconf("SC_PAGE_SIZE")
    except Exception:  # noqa: BLE001
        return 0


class VectorStore:
    """Persist and query document embeddings stored in pgvector."""

    def __init__(self, settings: Settings, engine: sa.Engine):
        self.settings = settings
        self.engine = engine
        self._session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.table = document_embeddings_table(METADATA, settings.embedding_dimension)

    def _validate_embedding(self, embedding: List[float]) -> None:
        if len(embedding) != self.settings.embedding_dimension:
            raise ValueError(
                f"Embedding dimension {len(embedding)} does not match configured "
                f"{self.settings.embedding_dimension}"
            )

    def ensure_indexes(self) -> None:
        index_name = "idx_document_embeddings_embedding_hnsw"
        start = time.time()
        try:
            # Check embedding dimension to choose appropriate index type
            # HNSW supports up to 2000 dimensions, IVFFlat for higher dims
            if self.settings.embedding_dimension > 2000:
                # Use IVFFlat for high-dimensional embeddings (e.g., Qwen3-Embedding-4B = 2560)
                index_name = "idx_document_embeddings_embedding_ivfflat"
                nlists = int(self.settings.pgvector_ivfflat_nlists) if hasattr(self.settings, 'pgvector_ivfflat_nlists') else 100
                with self.engine.begin() as conn:
                    conn.execute(
                        sa.text(
                            f"""
                            CREATE INDEX IF NOT EXISTS {index_name}
                            ON document_embeddings
                            USING ivfflat (embedding vector_l2_ops)
                            WITH (lists = {nlists})
                            """
                        ),
                    )
                duration = time.time() - start
                AIDB_PGVECTOR_INDEX_BUILD_SECONDS.labels(index=index_name).set(duration)
                LOGGER.info(
                    "Ensured pgvector IVFFlat index %s (%.2fs, lists=%s)", index_name, duration, nlists
                )
            else:
                # Use HNSW for standard dimensions (<=2000)
                index_name = "idx_document_embeddings_embedding_hnsw"
                m_value = int(self.settings.pgvector_hnsw_m)
                ef_value = int(self.settings.pgvector_hnsw_ef_construction)
                with self.engine.begin() as conn:
                    conn.execute(
                        sa.text(
                            f"""
                            CREATE INDEX IF NOT EXISTS {index_name}
                            ON document_embeddings
                            USING hnsw (embedding vector_l2_ops)
                            WITH (m = {m_value}, ef_construction = {ef_value})
                            """
                        ),
                    )
                duration = time.time() - start
                AIDB_PGVECTOR_INDEX_BUILD_SECONDS.labels(index=index_name).set(duration)
                LOGGER.info(
                    "Ensured pgvector HNSW index %s (%.2fs)", index_name, duration
                )
        except Exception:  # noqa: BLE001
            LOGGER.exception("Failed to ensure pgvector indexes")

    def index_embeddings(self, items: List[Dict[str, Any]]) -> int:
        """Insert or update embeddings. Returns count indexed."""
        session = self._session_factory()
        try:
            now_iso = datetime.now(timezone.utc).isoformat()
            for item in items:
                embedding = item["embedding"]
                self._validate_embedding(embedding)
                base_meta = dict(item.get("metadata") or {})
                # Stamp ingested_at and last_accessed_at on first insert;
                # preserve existing ingested_at on conflict (UPDATE path).
                if "ingested_at" not in base_meta:
                    base_meta["ingested_at"] = now_iso
                if "last_accessed_at" not in base_meta:
                    base_meta["last_accessed_at"] = base_meta["ingested_at"]
                # For conflict updates, merge timestamps: preserve ingested_at
                # from the existing row by using a SQL expression that keeps
                # the stored value; only update last_accessed_at if already
                # set. We pass the full merged dict for the INSERT path and
                # rely on the UPDATE set_ to carry timestamps forward.
                stmt = (
                    insert(self.table)
                    .values(
                        document_id=item["document_id"],
                        chunk_id=item.get("chunk_id"),
                        content=item["content"],
                        embedding=embedding,
                        metadata=base_meta,
                        score=item.get("score"),
                    )
                    .on_conflict_do_update(
                        index_elements=[self.table.c.document_id, self.table.c.chunk_id],
                        set_={
                            "content": sa.cast(sa.literal(item["content"]), sa.Text),
                            "embedding": embedding,
                            # Merge: keep ingested_at from existing row via
                            # COALESCE on the excluded (new) value; carry
                            # last_accessed_at from the existing row.
                            "metadata": sa.func.jsonb_strip_nulls(
                                sa.cast(self.table.c.metadata, JSONB).op("||")(
                                    sa.cast(
                                        sa.func.jsonb_build_object(
                                            "ingested_at",
                                            sa.func.coalesce(
                                                sa.cast(self.table.c.metadata[sa.literal("ingested_at")], sa.Text),
                                                sa.cast(sa.literal(base_meta["ingested_at"]), sa.Text),
                                            ),
                                            "last_accessed_at",
                                            sa.func.coalesce(
                                                sa.cast(self.table.c.metadata[sa.literal("last_accessed_at")], sa.Text),
                                                sa.cast(sa.literal(base_meta["last_accessed_at"]), sa.Text),
                                            ),
                                        ),
                                        JSONB,
                                    )
                                )
                            ),
                            "score": item.get("score"),
                            "updated_at": sa.func.now(),
                        },
                    )
                )
                session.execute(stmt)
            session.commit()
            return len(items)
        finally:
            session.close()

    def update_last_accessed(self, row_ids: List[int]) -> None:
        """Update last_accessed_at in the metadata JSON for the given row IDs."""
        if not row_ids:
            return
        now_iso = datetime.now(timezone.utc).isoformat()
        try:
            with self.engine.begin() as conn:
                conn.execute(
                    sa.text(
                        """
                        UPDATE document_embeddings
                        SET metadata = COALESCE(metadata, '{}'::jsonb)
                            || jsonb_build_object('last_accessed_at', CAST(:ts AS text))
                        WHERE id = ANY(CAST(:ids AS integer[]))
                        """
                    ),
                    {"ts": now_iso, "ids": row_ids},
                )
        except Exception:  # noqa: BLE001
            LOGGER.exception("Failed to update last_accessed_at for ids=%s", row_ids)

    def search(self, embedding: List[float], limit: int = 5, project: Optional[str] = None) -> List[Dict[str, Any]]:
        """Perform vector similarity search using L2 distance."""
        self._validate_embedding(embedding)

        def _query() -> List[Dict[str, Any]]:
            with self.engine.connect() as conn:
                project_filter = "WHERE docs.project = :project" if project else ""
                stmt = sa.text(
                    f"""
                    SELECT de.id,
                           de.document_id,
                           de.chunk_id,
                           de.content,
                           de.metadata,
                           de.score,
                           docs.project,
                           docs.title,
                           docs.relative_path,
                           de.embedding <-> :query_vec AS distance
                    FROM document_embeddings de
                    JOIN imported_documents docs ON docs.id = de.document_id
                    {project_filter}
                    ORDER BY de.embedding <-> :query_vec
                    LIMIT :limit
                    """
                ).bindparams(sa.bindparam("query_vec", embedding, type_=Vector(self.settings.embedding_dimension)))
                params: Dict[str, Any] = {"limit": limit}
                if project:
                    stmt = stmt.bindparams(sa.bindparam("project", project))
                    params["project"] = project
                result = conn.execute(stmt, params)
                rows = result.mappings().all()
                return [dict(row) for row in rows]

        return _query()


class FederationStore:
    """Minimal file-backed registry for federated MCP servers."""

    def __init__(self, storage_path: Path, sources_dir: Path):
        self.storage_path = storage_path
        self.sources_dir = sources_dir
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = asyncio.Lock()

    def _load(self) -> List[Dict[str, Any]]:
        if not self.storage_path.exists():
            return []
        try:
            return json.loads(self.storage_path.read_text())
        except json.JSONDecodeError:
            LOGGER.warning("Federation store is corrupted; reinitializing empty list")
            return []

    def _save(self, servers: List[Dict[str, Any]]) -> None:
        self.storage_path.write_text(json.dumps(servers, indent=2))

    async def list_servers(self) -> List[Dict[str, Any]]:
        async with self._lock:
            return list(self._load())

    async def upsert(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        server_url = payload.get("server_url") or payload.get("url")
        if not server_url:
            raise ValueError("server_url is required")

        async with self._lock:
            servers = self._load()
            existing_idx = next(
                (idx for idx, server in enumerate(servers) if server.get("server_url") == server_url),
                None,
            )

            def _inherit(key: str, default: Any = None) -> Any:
                if existing_idx is not None:
                    return servers[existing_idx].get(key, default)
                return default

            ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            record = {
                "id": _inherit(
                    "id",
                    (max([s.get("id", 0) for s in servers]) + 1) if servers else 1,
                ),
                "name": payload.get("name") or urlparse(server_url).netloc or server_url,
                "description": payload.get("description") or _inherit("description", ""),
                "server_url": server_url,
                "server_type": payload.get("server_type", _inherit("server_type", "mcp")),
                "auth_type": payload.get("auth_type", _inherit("auth_type", "none")),
                "capabilities": payload.get("capabilities") or _inherit("capabilities", {}),
                "tags": payload.get("tags") or _inherit("tags", []),
                "priority": payload.get("priority") or _inherit("priority", 0),
                "created_at": _inherit("created_at", ts),
                "updated_at": ts,
            }

            if existing_idx is not None:
                servers[existing_idx] = record
            else:
                servers.append(record)

            self._save(servers)
            return record

    def discover_local_sources(self, limit: Optional[int] = None) -> List[str]:
        """Harvest MCP server links from bundled source lists."""
        urls: set[str] = set()
        if not self.sources_dir.exists():
            return []

        for path in self.sources_dir.glob("*.md"):
            try:
                content = path.read_text()
                urls.update(re.findall(r"https?://[^\\s)>\\\"]+", content))
            except Exception as exc:  # noqa: BLE001
                LOGGER.warning(f"Failed to parse MCP source file {path}: {exc}")

        sorted_urls = sorted(urls)
        if limit is not None:
            return sorted_urls[:limit]
        return sorted_urls


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "skill"


class ToolDefinition(BaseModel):
    name: str
    description: str
    manifest: Dict[str, Any]
    cost_estimate_tokens: int = 2000


class ToolPayload(BaseModel):
    name: str
    description: str
    manifest: Dict[str, Any]


class SkillImportRequest(BaseModel):
    slug: Optional[str] = None
    url: Optional[str] = None
    content: Optional[str] = None
    managed_by: str = "agent"
    name: Optional[str] = None
    source_path: Optional[str] = None
    source_url: Optional[str] = None


class SkillRecord(BaseModel):
    slug: str
    name: str
    description: str
    version: Optional[str]
    tags: List[str]
    content: str
    metadata: Dict[str, Any]
    source_path: str
    updated_at: Optional[str]
    source_url: Optional[str] = None
    managed_by: str = "local"
    status: str = "approved"


class RateLimiter:
    def __init__(self, enabled: bool, rpm: int):
        self.enabled = enabled
        self.limit = rpm
        self._calls: Dict[str, Deque[float]] = defaultdict(deque)

    def check(self, client_id: str) -> None:
        if not self.enabled:
            return
        now = time.time()
        window = self._calls[client_id]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= self.limit:
            raise PermissionError("Rate limit exceeded")
        window.append(now)


class TieredRateLimiter:
    def __init__(
        self,
        enabled: bool,
        high_rpm: int = 10,
        medium_rpm: int = 60,
        low_rpm: int = 600,
        global_rph: int = 1000,
        ingest_rpm: int = 100,
    ):
        self.enabled = enabled
        self._high_rpm = high_rpm
        self._medium_rpm = medium_rpm
        self._low_rpm = low_rpm
        self._global_rph = global_rph
        self._ingest_rpm = ingest_rpm
        self._tier_windows: Dict[tuple, Deque[float]] = defaultdict(deque)
        self._hour_windows: Dict[str, Deque[float]] = defaultdict(deque)
        self._ingest_windows: Dict[str, Deque[float]] = defaultdict(deque)

    def check_tool(self, client_id: str, tool_name: str) -> None:
        if not self.enabled:
            return
        tier = _tool_risk_tier(tool_name)
        tier_limits = {
            'high': self._high_rpm,
            'medium': self._medium_rpm,
            'low': self._low_rpm,
            'unknown': self._low_rpm,
        }
        tier_limit = tier_limits.get(tier, self._low_rpm)
        now = time.time()

        tier_key = (client_id, tier)
        tier_window = self._tier_windows[tier_key]
        while tier_window and now - tier_window[0] > 60:
            tier_window.popleft()
        if len(tier_window) >= tier_limit:
            raise PermissionError(f"tier={tier} rate limit exceeded ({tier_limit}/min)")
        tier_window.append(now)

        hour_window = self._hour_windows[client_id]
        while hour_window and now - hour_window[0] > 3600:
            hour_window.popleft()
        if len(hour_window) >= self._global_rph:
            raise PermissionError(f"global hourly rate limit exceeded ({self._global_rph}/hour)")
        hour_window.append(now)

    def check_ingest(self, client_id: str) -> None:
        if not self.enabled:
            return
        now = time.time()
        ingest_window = self._ingest_windows[client_id]
        while ingest_window and now - ingest_window[0] > 60:
            ingest_window.popleft()
        if len(ingest_window) >= self._ingest_rpm:
            raise PermissionError(f"ingestion rate limit exceeded ({self._ingest_rpm}/min)")
        ingest_window.append(now)


class SandboxResult(BaseModel):
    stdout: str
    stderr: str
    returncode: int


class SandboxExecutor:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def run(self, command: List[str], timeout: Optional[int] = None) -> SandboxResult:
        if not self.settings.sandbox_enabled:
            raise RuntimeError("Sandbox execution disabled by configuration")
        sandbox = self.settings.sandbox_runner
        if sandbox not in {"bubblewrap", "firejail"}:
            raise RuntimeError(f"Unsupported sandbox runner: {sandbox}")

        sandbox_command: List[str] = [sandbox]
        sandbox_command += self.settings.sandbox_extra_args

        if sandbox == "bubblewrap":
            sandbox_command += ["--unshare-all", "--ro-bind", "/usr", "/usr"]
        else:
            sandbox_command += ["--quiet", "--private"]
        if self.settings.sandbox_profile:
            sandbox_command += ["--profile", str(self.settings.sandbox_profile)]

        proc = await asyncio.create_subprocess_exec(
            *sandbox_command,
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                proc.communicate(), timeout or self.settings.sandbox_timeout
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            raise
        return SandboxResult(
            stdout=stdout_bytes.decode(),
            stderr=stderr_bytes.decode(),
            returncode=proc.returncode or 0,
        )


class ToolRegistry:
    def __init__(self, settings: Settings, engine: sa.Engine, redis: redis_asyncio.Redis):
        self.settings = settings
        self.engine = engine
        self.redis = redis
        self._session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self._tool_cache: Dict[str, ToolDefinition] = {}
        self._fs_cache_path = settings.tool_schema_cache
        self._fs_cache_path.parent.mkdir(parents=True, exist_ok=True)

    async def warm_cache(self) -> None:
        if self._fs_cache_path.exists():
            try:
                cached = json.loads(self._fs_cache_path.read_text(encoding="utf-8"))
                for payload in cached:
                    tool = ToolDefinition(**payload)
                    self._tool_cache[tool.name] = tool
                LOGGER.info("Loaded %d tools from disk cache", len(cached))
            except Exception as exc:  # noqa: BLE001
                LOGGER.warning("Disk cache hydration failed: %s", exc)

        redis_keys = await self.redis.keys("tool:definition:*")
        if redis_keys:
            async with self.redis.pipeline(transaction=False) as pipe:
                for key in redis_keys:
                    pipe.get(key)
                blobs = await pipe.execute()
            for blob in blobs:
                if not blob:
                    continue
                tool = ToolDefinition.model_validate_json(blob)
                self._tool_cache[tool.name] = tool
            LOGGER.info("Hydrated %d tools from Redis", len(blobs))
        CACHE_GAUGE.set(len(self._tool_cache))

    async def persist_cache(self) -> None:
        payload = [tool.model_dump() for tool in self._tool_cache.values()]
        self._fs_cache_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        LOGGER.debug("Persisted %d tools to disk cache", len(payload))

    async def get_tools(self, mode: str) -> List[ToolPayload]:
        if mode not in {"minimal", "full"}:
            raise ValueError(f"Unsupported tool discovery mode {mode}")
        if not self._tool_cache:
            await self._refresh_from_database()
        tools: List[ToolPayload] = []
        for tool in self._tool_cache.values():
            manifest = tool.manifest if mode == "full" else {"name": tool.name}
            tools.append(ToolPayload(name=tool.name, description=tool.description, manifest=manifest))
        return tools

    async def get_tool_definition(self, tool_name: str) -> Optional[ToolDefinition]:
        if not self._tool_cache:
            await self._refresh_from_database()
        return self._tool_cache.get(tool_name)

    async def _refresh_from_database(self) -> None:
        query = sa.select(
            TOOL_REGISTRY.c.name,
            TOOL_REGISTRY.c.description,
            TOOL_REGISTRY.c.manifest,
            TOOL_REGISTRY.c.cost_estimate_tokens,
        )

        def _fetch() -> List[Dict[str, Any]]:
            session = self._session_factory()
            try:
                result = session.execute(query)
                return [
                    {
                        "name": row.name,
                        "description": row.description,
                        "manifest": row.manifest,
                        "cost_estimate_tokens": row.cost_estimate_tokens,
                    }
                    for row in result
                ]
            finally:
                session.close()

        rows = await asyncio.to_thread(_fetch)
        for row in rows:
            tool = ToolDefinition(**row)
            self._tool_cache[tool.name] = tool
            await self.redis.set(
                f"tool:definition:{tool.name}",
                tool.model_dump_json(),
                ex=self.settings.tool_cache_ttl,
            )
        CACHE_GAUGE.set(len(self._tool_cache))
        LOGGER.info("Loaded %d tool manifests from the database", len(rows))
        await self.persist_cache()


class CatalogBootstrapper:
    def __init__(self, settings: Settings, engine: sa.Engine):
        self.settings = settings
        self.engine = engine

    def sync_catalog(self) -> int:
        path = self.settings.catalog_path
        if not path.exists():
            LOGGER.warning("Catalog file %s missing; skipping bootstrap", path)
            return 0
        data = json.loads(path.read_text(encoding="utf-8"))
        entries = data.get("entries", [])
        if not entries:
            return 0
        inserted = 0
        with self.engine.begin() as conn:
            for entry in entries:
                manifest = {
                    "url": entry.get("url"),
                    "section": entry.get("section"),
                    "source": entry.get("source_title"),
                    "source_file": entry.get("source_file"),
                }
                stmt = insert(TOOL_REGISTRY).values(
                    name=entry["name"],
                    description=entry.get("description") or "",
                    manifest=manifest,
                    cost_estimate_tokens=2000,
                )
                stmt = stmt.on_conflict_do_update(
                    index_elements=[TOOL_REGISTRY.c.name],
                    set_={
                        "description": stmt.excluded.description,
                        "manifest": stmt.excluded.manifest,
                        "cost_estimate_tokens": stmt.excluded.cost_estimate_tokens,
                    },
                )
                conn.execute(stmt)
                inserted += 1
        LOGGER.info("Bootstrapped %d catalog entries into tool_registry", inserted)
        return inserted


class OpenSkillsRepository:
    def __init__(self, engine: sa.Engine):
        self._session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    def list_skills(self, include_pending: bool = False) -> List[SkillRecord]:
        session = self._session_factory()
        try:
            query = sa.select(
                OPEN_SKILLS.c.slug,
                OPEN_SKILLS.c.name,
                OPEN_SKILLS.c.description,
                OPEN_SKILLS.c.version,
                OPEN_SKILLS.c.tags,
                OPEN_SKILLS.c.content,
                OPEN_SKILLS.c.metadata,
                OPEN_SKILLS.c.source_path,
                OPEN_SKILLS.c.source_url,
                OPEN_SKILLS.c.managed_by,
                OPEN_SKILLS.c.updated_at,
                OPEN_SKILLS.c.status,
            ).order_by(OPEN_SKILLS.c.slug)
            if not include_pending:
                query = query.where(OPEN_SKILLS.c.status == "approved")
            rows = session.execute(query).all()
            return [
                SkillRecord(
                    slug=row.slug,
                    name=row.name,
                    description=row.description,
                    version=row.version,
                    tags=row.tags or [],
                    content=row.content,
                    metadata=row.metadata or {},
                    source_path=row.source_path,
                    source_url=row.source_url,
                    managed_by=row.managed_by or "local",
                    updated_at=row.updated_at.isoformat() if row.updated_at else None,
                    status=row.status or "pending",
                )
                for row in rows
            ]
        finally:
            session.close()

    def get_skill(self, slug: str, include_pending: bool = False) -> Optional[SkillRecord]:
        session = self._session_factory()
        try:
            query = sa.select(
                OPEN_SKILLS.c.slug,
                OPEN_SKILLS.c.name,
                OPEN_SKILLS.c.description,
                OPEN_SKILLS.c.version,
                OPEN_SKILLS.c.tags,
                OPEN_SKILLS.c.content,
                OPEN_SKILLS.c.metadata,
                OPEN_SKILLS.c.source_path,
                OPEN_SKILLS.c.source_url,
                OPEN_SKILLS.c.managed_by,
                OPEN_SKILLS.c.updated_at,
                OPEN_SKILLS.c.status,
            ).where(OPEN_SKILLS.c.slug == slug)
            if not include_pending:
                query = query.where(OPEN_SKILLS.c.status == "approved")
            row = session.execute(query).one_or_none()
            if not row:
                return None
            return SkillRecord(
                slug=row.slug,
                    name=row.name,
                    description=row.description,
                    version=row.version,
                    tags=row.tags or [],
                    content=row.content,
                metadata=row.metadata or {},
                source_path=row.source_path,
                source_url=row.source_url,
                managed_by=row.managed_by or "local",
                updated_at=row.updated_at.isoformat() if row.updated_at else None,
                status=row.status or "pending",
            )
        finally:
            session.close()


class MonitoringServer:
    def __init__(self, settings: Settings, mcp_server: "MCPServer"):
        self.settings = settings
        self.mcp_server = mcp_server
        self.app = FastAPI(title="AIDB MCP Monitor")
        FastAPIInstrumentor.instrument_app(
            self.app, tracer_provider=trace.get_tracer_provider()
        )
        self.app.state.mcp_server = mcp_server
        self.app.add_middleware(CacheMiddleware, redis_url=self.settings.redis_url)
        self.app.include_router(registry_api.router)
        self.app.include_router(vscode_telemetry.router)  # VSCode extension telemetry
        register_discovery_routes(self.app, self.mcp_server)
        register_cve_routes(self.app, self.mcp_server)

        # Initialize comprehensive health checker
        self.health_checker = None  # Will be initialized after mcp_server is fully set up

        @self.app.middleware("http")
        async def request_id_middleware(request: Request, call_next):
            request_id = request.headers.get("X-Request-ID") or uuid4().hex
            bind_contextvars(request_id=request_id)
            request.state.request_id = request_id
            start = time.time()
            response: Optional[Response] = None
            try:
                response = await call_next(request)
                return response
            except Exception:  # noqa: BLE001
                AIDB_HTTP_ERRORS.labels(request.url.path, request.method).inc()
                raise
            finally:
                duration = time.time() - start
                status_code = str(response.status_code) if response else "500"
                AIDB_HTTP_LATENCY.labels(request.url.path, request.method).observe(duration)
                AIDB_HTTP_REQUESTS.labels(request.url.path, request.method, status_code).inc()
                if response:
                    response.headers["X-Request-ID"] = request_id
                clear_contextvars()
        self._server: Optional[uvicorn.Server] = None
        self._register_routes()

    def _require_api_key(self, request: Request) -> None:
        expected = self.settings.api_key
        if not expected:
            if api_key_required():
                # AUTH-S0 (design 8.1): required-but-empty key never fails open.
                raise HTTPException(status_code=503, detail="api_key_not_provisioned")
            return
        header_token = request.headers.get("x-api-key")
        auth_header = request.headers.get("authorization") or ""
        bearer = auth_header.split()
        token = header_token or (bearer[1] if len(bearer) == 2 and bearer[0].lower() == "bearer" else None)
        if not keys_equal(token, expected):
            raise HTTPException(status_code=401, detail="invalid_api_key")

    def initialize_health_checker(self):
        """Initialize health checker after mcp_server dependencies are ready"""
        redis_client = None
        if hasattr(self.mcp_server, '_redis') and self.mcp_server._redis:
            redis_client = self.mcp_server._redis

        qdrant_client = None
        if hasattr(self.mcp_server, '_qdrant') and self.mcp_server._qdrant:
            qdrant_client = self.mcp_server._qdrant

        self.health_checker = HealthChecker(
            service_name="aidb",
            db_pool=None,  # Using SQLAlchemy, not asyncpg pool - DB health checked elsewhere
            qdrant_client=qdrant_client,
            redis_client=redis_client
        )

    def _register_routes(self) -> None:
        # MCP Protocol Compliance: /.well-known/mcp.json endpoint
        @self.app.get("/.well-known/mcp.json")
        async def well_known_mcp() -> Dict[str, Any]:
            """
            Exposes server capabilities, version, and supported protocols
            per MCP 2026 roadmap recommendations.
            """
            return {
                "mcp_version": "2026.1",
                "server": {
                    "name": "aidb",
                    "version": SERVICE_VERSION,
                    "description": "AI database, vector search, skill registry, and RAG pipeline server",
                },
                "capabilities": {
                    "vector_search": True,
                    "semantic_cache": True,
                    "skill_registry": True,
                    "tool_registry": True,
                    "document_embeddings": True,
                    "rag_pipeline": True,
                    "telemetry": True,
                    "redis_cache": True,
                },
                "protocols": {
                    "http": True,
                    "websocket": True,
                    "mcp_stdio": True,
                },
                "endpoints": {
                    "health": "/health",
                    "health_fast": "/health/fast",
                    "vector_search": "/vector_search",
                    "skills": "/skills",
                    "tools": "/api/v1/tools",
                    "rag": "/rag/query",
                },
                "rate_limiting": {
                    "enabled": True,
                },
                "links": {
                    "documentation": "https://github.com/yourusername/NixOS-Dev-Quick-Deploy",
                    "health": "/health",
                },
            }

        # Legacy health endpoints (keep for backwards compatibility)
        @self.app.get("/health")
        async def health() -> Dict[str, Any]:
            return await self.mcp_server.health_status()

        @self.app.get("/health/fast")
        async def health_fast() -> Dict[str, Any]:
            return await self.mcp_server.health_status_fast()

        @self.app.get("/api/v1/health")
        async def api_health() -> Dict[str, Any]:
            return await self.mcp_server.health_status()

        @self.app.get("/readyz")
        async def ready() -> Dict[str, Any]:
            status = await self.mcp_server.health_status()
            if status.get("status") != "ok":
                raise HTTPException(status_code=503, detail=status)
            return status

        # Kubernetes-style health probes (P2 feature)
        @self.app.get("/health/live")
        async def liveness():
            """Liveness probe - is the service alive?"""
            if not self.health_checker:
                # Fallback if health checker not initialized
                return {"status": "healthy", "message": "Service is alive"}

            result = await self.health_checker.liveness_probe()
            status_code = 200 if result.status.value == "healthy" else 503
            from fastapi.responses import JSONResponse
            return JSONResponse(content=result.to_dict(), status_code=status_code)

        @self.app.get("/health/ready")
        async def readiness():
            """Readiness probe - is the service ready to accept traffic?"""
            if not self.health_checker:
                # Fallback to legacy health check
                status = await self.mcp_server.health_status()
                status_code = 200 if status.get("status") == "ok" else 503
                from fastapi.responses import JSONResponse
                return JSONResponse(content=status, status_code=status_code)

            result = await self.health_checker.readiness_probe()
            status_code = 200 if result.status.value in ["healthy", "degraded"] else 503
            from fastapi.responses import JSONResponse
            return JSONResponse(content=result.to_dict(), status_code=status_code)

        @self.app.get("/health/startup")
        async def startup():
            """Startup probe - has the service finished starting up?"""
            if not self.health_checker:
                return {"status": "healthy", "message": "Startup complete"}

            result = await self.health_checker.startup_probe()
            status_code = 200 if result.status.value == "healthy" else 503
            from fastapi.responses import JSONResponse
            return JSONResponse(content=result.to_dict(), status_code=status_code)

        @self.app.get("/health/detailed")
        async def health_detailed():
            """Detailed health status including all probes"""
            if not self.health_checker:
                return {"status": "unavailable", "message": "Health checker not initialized"}

            return self.health_checker.get_status_summary()

        @self.app.get("/metrics")
        async def metrics() -> Response:
            AIDB_PROCESS_MEMORY_BYTES.set(_get_process_memory_bytes())
            self.mcp_server._update_pool_metrics()
            return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

        @self.app.get("/telemetry/summary")
        async def telemetry_summary() -> Dict[str, Any]:
            return await self.mcp_server.telemetry_summary()

        @self.app.post("/telemetry/probe")
        async def telemetry_probe(payload: Dict[str, Any]) -> Dict[str, Any]:
            prompt = payload.get("prompt", "Telemetry probe: confirm local LLM route.")
            start = time.time()
            response = await self.mcp_server._llama_cpp_client.post(
                "/v1/chat/completions",
                json={
                    "model": payload.get("model", "local-telemetry-probe"),
                    "messages": [{"role": "user", "content": prompt}],
                    "max_tokens": payload.get("max_tokens", 64),
                    "temperature": payload.get("temperature", 0.2),
                },
            )
            response.raise_for_status()
            latency_ms = int((time.time() - start) * 1000)
            await self.mcp_server.record_telemetry(
                event_type="telemetry_probe",
                source="aidb",
                llm_used="local",
                model=payload.get("model", "local-telemetry-probe"),
                latency_ms=latency_ms,
                metadata={"prompt_chars": len(prompt)},
            )
            return {
                "status": "ok",
                "latency_ms": latency_ms,
                "response": response.json(),
            }

        @self.app.get("/skills")
        async def list_skills(include_pending: bool = False) -> List[Dict[str, Any]]:
            skills = await self.mcp_server.list_skills(include_pending=include_pending)
            await self.mcp_server.record_telemetry(
                event_type="skills_list",
                source="aidb",
                metadata={"include_pending": include_pending, "count": len(skills)},
            )
            return [skill.model_dump() for skill in skills]

        @self.app.get("/skills/discover")
        async def discover_skills(repo: str = "numman-ali/openskills", path: str = "skills", branch: str = "main", limit: int = 25) -> Dict[str, Any]:
            skills = await self.mcp_server.discover_remote_skills(repo, path, branch, limit)
            return {"repo": repo, "branch": branch, "path": path, "skills": skills}

        @self.app.get("/skills/{slug}")
        async def get_skill(slug: str, include_pending: bool = False) -> Dict[str, Any]:
            skill = await self.mcp_server.get_skill(slug, include_pending=include_pending)
            if not skill:
                raise HTTPException(status_code=404, detail={"error": "skill_not_found"})
            await self.mcp_server.record_telemetry(
                event_type="skill_get",
                source="aidb",
                metadata={"slug": slug, "include_pending": include_pending},
            )
            return skill.model_dump()

        @self.app.post("/skills/import")
        async def import_skill(payload: SkillImportRequest, request: Request) -> Dict[str, Any]:
            self._require_api_key(request)
            self.mcp_server.check_rate_limit(request)
            try:
                self.mcp_server.validate_skill_import(payload)
                record = await self.mcp_server.import_skill(payload)
            except ValueError as exc:  # noqa: BLE001
                raise HTTPException(
                    status_code=400,
                    detail=_error_detail("invalid_skill_import", exc),
                )
            await self.mcp_server.record_telemetry(
                event_type="skill_import",
                source="aidb",
                metadata={"slug": payload.slug, "source": payload.source_url},
            )
            return record.model_dump()

        @self.app.get("/tools")
        async def list_tools(mode: Optional[str] = None, request: Request = None) -> Dict[str, Any]:
            """List available tools from the tool registry."""
            requested_mode = mode or self.settings.default_tool_mode
            if requested_mode not in {"minimal", "full"}:
                raise HTTPException(status_code=400, detail="mode must be 'minimal' or 'full'")
            if (
                requested_mode == "full"
                and self.settings.full_tool_disclosure_requires_key
            ):
                self._require_api_key(request)
            try:
                tools = await self.mcp_server._tool_registry.get_tools(requested_mode)
                await self.mcp_server.record_telemetry(
                    event_type="tools_list",
                    source="aidb",
                    metadata={"mode": requested_mode, "count": len(tools)},
                )
                return {
                    "tools": [tool.model_dump() for tool in tools],
                    "count": len(tools),
                    "mode": requested_mode
                }
            except Exception as exc:  # noqa: BLE001
                raise HTTPException(
                    status_code=500,
                    detail=_error_detail("tools_list_failed", exc),
                )

        @self.app.post("/tools/execute")
        async def execute_tool(payload: Dict[str, Any]) -> Dict[str, Any]:
            """Execute a supported tool (currently limited to curated integrations)."""
            tool_name = payload.get("tool_name")
            parameters = payload.get("parameters") or {}
            if not tool_name:
                raise HTTPException(status_code=400, detail="tool_name is required")
            try:
                result = await self.mcp_server.execute_tool(tool_name, parameters)
                await self.mcp_server.record_telemetry(
                    event_type="tool_execute",
                    source="aidb",
                    metadata={"tool_name": tool_name},
                )
                return result
            except PermissionError as exc:  # configuration / auth errors
                raise HTTPException(
                    status_code=403,
                    detail=_error_detail("tool_execution_forbidden", exc),
                )
            except ValueError as exc:
                raise HTTPException(
                    status_code=400,
                    detail=_error_detail("tool_execution_invalid", exc),
                )
            except Exception as exc:  # noqa: BLE001
                raise HTTPException(
                    status_code=502,
                    detail=_error_detail("tool_execution_failed", exc),
                )

        @self.app.get("/documents")
        async def list_documents(
            project: Optional[str] = None,
            limit: int = 100,
            include_content: bool = False,
            include_pending: bool = False,
            source_trust_level: Optional[str] = None,
        ) -> Dict[str, Any]:
            """List imported documents, optionally filtered by project and trust level."""
            columns = [
                IMPORTED_DOCUMENTS.c.id,
                IMPORTED_DOCUMENTS.c.project,
                IMPORTED_DOCUMENTS.c.relative_path,
                IMPORTED_DOCUMENTS.c.title,
                IMPORTED_DOCUMENTS.c.content_type,
                IMPORTED_DOCUMENTS.c.size_bytes,
                IMPORTED_DOCUMENTS.c.imported_at,
                IMPORTED_DOCUMENTS.c.status,
                IMPORTED_DOCUMENTS.c.source_trust_level,
                IMPORTED_DOCUMENTS.c.source_url,
            ]
            if include_content:
                columns.append(IMPORTED_DOCUMENTS.c.content)

            query = sa.select(*columns).order_by(IMPORTED_DOCUMENTS.c.imported_at.desc()).limit(limit)

            if project:
                query = query.where(IMPORTED_DOCUMENTS.c.project == project)
            if not include_pending:
                query = query.where(IMPORTED_DOCUMENTS.c.status == "approved")
            # Phase 15.2.2 — Filter by source trust level
            if source_trust_level:
                query = query.where(IMPORTED_DOCUMENTS.c.source_trust_level == source_trust_level)

            def _fetch():
                with self.mcp_server._engine.connect() as conn:
                    result = conn.execute(query)
                    return [
                        {
                            "id": row.id,
                            "project": row.project,
                            "relative_path": row.relative_path,
                            "title": row.title,
                            "content_type": row.content_type,
                            "size_bytes": row.size_bytes,
                            "imported_at": row.imported_at.isoformat() if row.imported_at else None,
                            "status": row.status,
                            "source_trust_level": row.source_trust_level,
                            "source_url": row.source_url,
                            **({"content": row.content} if include_content else {}),
                        }
                        for row in result
                    ]

            documents = await asyncio.to_thread(_fetch)
            await self.mcp_server.record_telemetry(
                event_type="documents_list",
                source="aidb",
                metadata={"project": project, "count": len(documents), "include_content": include_content},
            )
            return {"documents": documents, "total": len(documents), "project": project}

        @self.app.post("/documents")
        async def import_document(doc: Dict[str, Any], request: Request) -> Dict[str, Any]:
            self._require_api_key(request)
            _ingest_client = request.headers.get('x-api-key') or request.client.host
            try:
                self.mcp_server._tiered_rate_limiter.check_ingest(_ingest_client)
            except PermissionError as exc:
                raise HTTPException(status_code=429, detail=_error_detail('ingest_rate_limited', exc))
            self.mcp_server.check_rate_limit(request)
            try:
                self.mcp_server.validate_document(doc)
            except ValueError as exc:  # noqa: BLE001
                raise HTTPException(
                    status_code=400,
                    detail=_error_detail("invalid_document", exc),
                )
            """Import a single document into the database."""
            source_trust_level = doc.get("source_trust_level", "imported")

            def _insert():
                stmt = insert(IMPORTED_DOCUMENTS).values(
                    project=doc.get("project", "default"),
                    relative_path=doc.get("relative_path", ""),
                    title=doc.get("title", doc.get("relative_path", "Untitled")),
                    content_type=doc.get("content_type", "text/plain"),
                    checksum=doc.get("checksum", ""),
                    size_bytes=len(doc.get("content", "")),
                    modified_at=sa.func.now(),
                    content=doc.get("content", ""),
                    status=doc.get("status", "approved"),
                    source_trust_level=source_trust_level,
                    source_url=doc.get("source_url"),
                )
                stmt = stmt.on_conflict_do_update(
                    index_elements=["project", "relative_path"],
                    set_={
                        "content": stmt.excluded.content,
                        "modified_at": sa.func.now(),
                        "source_trust_level": stmt.excluded.source_trust_level,
                        "source_url": stmt.excluded.source_url,
                    },
                )
                with self.mcp_server._engine.begin() as conn:
                    conn.execute(stmt)

            await asyncio.to_thread(_insert)
            await self.mcp_server.record_telemetry(
                event_type="document_import",
                source="aidb",
                metadata={
                    "project": doc.get("project", "default"),
                    "title": doc.get("title"),
                    "source_trust_level": source_trust_level,
                },
            )
            # Fire-and-forget background vectorization into Qdrant knowledge collection.
            # Allows the hybrid-coordinator to retrieve imported documents via semantic search.
            self.mcp_server.schedule_qdrant_vectorization(
                title=doc.get("title", ""),
                content=doc.get("content", ""),
                project=doc.get("project", "default"),
                relative_path=doc.get("relative_path", ""),
                source_trust_level=source_trust_level,
                checksum=doc.get("checksum", ""),
            )
            return {"status": "ok", "message": "Document imported successfully"}

        @self.app.post("/vector/reconcile/enqueue")
        async def vector_reconcile_enqueue(payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
            """Spool approved Postgres docs for (re)vectorization; the drain loop paces the work.

            payload: {"items": [{"project": str, "relative_path": str}, ...]} (max 1000/call).
            """
            self._require_api_key(request)
            items = payload.get("items") or []
            if not isinstance(items, list) or len(items) > 1000:
                raise HTTPException(status_code=400, detail="items must be a list of <=1000")
            keys = [(str(i.get("project", "")), str(i.get("relative_path", ""))) for i in items if isinstance(i, dict)]

            def _load() -> List[Any]:
                if not keys:
                    return []
                stmt = sa.select(
                    IMPORTED_DOCUMENTS.c.project, IMPORTED_DOCUMENTS.c.relative_path,
                    IMPORTED_DOCUMENTS.c.title, IMPORTED_DOCUMENTS.c.content,
                    IMPORTED_DOCUMENTS.c.checksum, IMPORTED_DOCUMENTS.c.source_trust_level,
                ).where(
                    IMPORTED_DOCUMENTS.c.status == "approved",
                    sa.tuple_(IMPORTED_DOCUMENTS.c.project, IMPORTED_DOCUMENTS.c.relative_path).in_(keys),
                )
                with self.mcp_server._engine.connect() as conn:
                    return list(conn.execute(stmt))

            rows = await asyncio.to_thread(_load)
            for r in rows:
                self.mcp_server._vectorize_spool.add(
                    title=r.title, content=r.content, project=r.project,
                    relative_path=r.relative_path, source_trust_level=r.source_trust_level,
                    checksum=r.checksum,
                )
            return {
                "enqueued": len(rows), "not_found": len(keys) - len(rows),
                "spool_pending": len(self.mcp_server._vectorize_spool),
            }

        @self.app.get("/vector/sync/status")
        async def vector_sync_status(request: Request) -> Dict[str, Any]:
            self._require_api_key(request)
            return self.mcp_server.qdrant_vectorization_status()

        @self.app.post("/vector/embed")
        async def embed_text(payload: Dict[str, Any]) -> Dict[str, Any]:
            texts = payload.get("texts") or []
            if not texts:
                raise HTTPException(status_code=400, detail="texts required")
            try:
                embeddings = await self.mcp_server.embed_texts(texts)
                return {
                    "model": self.settings.embedding_model,
                    "dimension": self.settings.embedding_dimension,
                    "embeddings": embeddings,
                }
            except Exception as exc:  # noqa: BLE001
                LOGGER.exception("Embedding generation failed")
                raise HTTPException(
                    status_code=500,
                    detail=_error_detail("embedding_failed", exc),
                )

        @self.app.post("/vector/index")
        async def index_vectors(payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
            self._require_api_key(request)
            self.mcp_server.check_rate_limit(request)
            items = payload.get("items")
            if not items:
                raise HTTPException(status_code=400, detail="items required")
            try:
                count = await self.mcp_server.index_embeddings(items)
            except ValueError as exc:  # noqa: BLE001
                raise HTTPException(
                    status_code=400,
                    detail=_error_detail("index_invalid", exc),
                )
            return {"status": "ok", "indexed": count}

        @self.app.post("/vector/search")
        async def vector_search(request: Request, payload: Dict[str, Any]) -> Dict[str, Any]:
            # Rate limiting check
            client_id = request.client.host if request.client else "unknown"
            allowed, error_msg = rate_limiter.check_rate_limit(client_id)
            if not allowed:
                raise HTTPException(status_code=429, detail=error_msg)

            # Validate input using query validator
            try:
                validated_request = VectorSearchRequest(
                    collection=payload.get("collection", "best-practices"),
                    query=payload.get("query", ""),
                    limit=payload.get("limit", 10),
                    offset=payload.get("offset", 0),
                    min_score=payload.get("min_score", 0.0)
                )
            except ValueError as e:
                raise HTTPException(status_code=400, detail=f"Validation failed: {str(e)}")

            query_text = validated_request.query
            embedding = payload.get("embedding")
            limit = validated_request.limit

            if not query_text and not embedding:
                raise HTTPException(status_code=400, detail="query or embedding required")

            try:
                results = await self.mcp_server.search_vectors(
                    query_text=query_text,
                    embedding=embedding,
                    limit=limit,
                    project=payload.get("project"),
                )

                # Apply pagination and format response
                offset = validated_request.offset
                total_results = len(results)
                paginated_results = results[offset:offset + limit]

                return PaginatedResponse(
                    results=paginated_results,
                    total=total_results,
                    limit=limit,
                    offset=offset,
                    has_more=(offset + limit) < total_results
                ).model_dump()

            except ValueError as exc:  # noqa: BLE001
                raise HTTPException(
                    status_code=400,
                    detail=_error_detail("vector_search_invalid", exc),
                )
            except Exception as exc:  # noqa: BLE001
                LOGGER.exception("Vector search failed")
                raise HTTPException(
                    status_code=500,
                    detail=_error_detail("vector_search_failed", exc),
                )


        # Qdrant direct-collection search (interaction-history and other Qdrant-native collections)
        @self.app.post("/vector/search/qdrant")
        async def vector_search_qdrant(request: Request, payload: Dict[str, Any]) -> Dict[str, Any]:
            """Search a Qdrant collection directly.

            Accepts: {"collection": str, "query": str, "limit": int}
            Returns: {"results": [{"content", "score", "project", "title", "interaction_id"}]}

            Used by the coordinator RAG augmentor for interaction-history recall.
            """
            self._require_api_key(request)
            collection = payload.get("collection", "")
            query_text = payload.get("query", "")
            limit = int(payload.get("limit", 5))
            if not collection or not query_text:
                raise HTTPException(status_code=400, detail="collection and query are required")
            from query_validator import ALLOWED_COLLECTIONS
            if collection not in ALLOWED_COLLECTIONS:
                raise HTTPException(status_code=400, detail=f"Unknown collection: {collection}")
            qdrant_url = os.environ.get("QDRANT_URL", "").rstrip("/")
            if not qdrant_url:
                raise HTTPException(status_code=503, detail="QDRANT_URL not configured")
            try:
                embedding = (await self.mcp_server.embed_texts([query_text]))[0]
                resp = await self.mcp_server._external_http.post(
                    f"{qdrant_url}/collections/{collection}/points/search",
                    json={"vector": embedding, "limit": limit, "with_payload": True},
                    timeout=10.0,
                )
                resp.raise_for_status()
                hits = resp.json().get("result", [])
                results = []
                for h in hits:
                    p = h.get("payload", {})
                    query_part = str(p.get("query") or p.get("title") or "")
                    response_part = str(p.get("response") or p.get("content") or "")
                    content = (query_part + "\n\n" + response_part).strip()[:1200]
                    results.append({
                        "content": content,
                        "score": h.get("score", 0.0),
                        "project": p.get("project", "default"),
                        "title": query_part[:80],
                        "interaction_id": p.get("interaction_id"),
                        "agent_type": p.get("agent_type"),
                    })
                return {"results": results, "collection": collection, "total": len(results)}
            except HTTPException:
                raise
            except Exception as exc:
                LOGGER.exception("Qdrant search failed collection=%s", collection)
                raise HTTPException(status_code=500, detail=_error_detail("qdrant_search_failed", exc))


        # Phase 1.4 — Interaction History endpoints
        @self.app.post("/history/record")
        async def record_interaction(payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
            self._require_api_key(request)
            try:
                interaction_id = await self.mcp_server._interaction_history.record_interaction(payload)
                query = payload.get("query") or ""
                response = payload.get("response") or ""
                self.mcp_server.schedule_qdrant_vectorization(
                    title=query[:80],
                    content=query + "\n\n" + response,
                    project=payload.get("project", "default"),
                    relative_path=f"interaction/{interaction_id}",
                    source_trust_level="internal",
                    collection="interaction-history",
                )
                return {"status": "ok", "interaction_id": interaction_id}
            except Exception as exc:
                raise HTTPException(
                    status_code=500,
                    detail=_error_detail("record_interaction_failed", exc),
                )

        @self.app.get("/history")
        async def get_interaction_history(
            session_id: Optional[str] = None,
            agent_type: Optional[str] = None,
            project: Optional[str] = None,
            limit: int = 50,
            offset: int = 0
        ) -> Dict[str, Any]:
            from uuid import UUID
            try:
                sess_uuid = UUID(session_id) if session_id else None
                history = await self.mcp_server._interaction_history.get_history(
                    session_id=sess_uuid,
                    agent_type=agent_type,
                    project=project,
                    limit=limit,
                    offset=offset
                )
                return {"history": history, "count": len(history)}
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            except Exception as exc:
                raise HTTPException(
                    status_code=500,
                    detail=_error_detail("get_history_failed", exc),
                )

        @self.app.get("/history/stats")
        async def get_interaction_stats() -> Dict[str, Any]:
            try:
                stats = await self.mcp_server._interaction_history.get_stats()
                return stats
            except Exception as exc:
                raise HTTPException(
                    status_code=500,
                    detail=_error_detail("get_history_stats_failed", exc),
                )

        # Task 3.3.3 — Garbage-collection endpoint
        @self.app.post("/gc")
        async def gc_endpoint(payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
            """Run a GC pass to delete stale, never-accessed vectors.

            Body: ``{"dry_run": true|false}``
            Requires API key authentication (same as other admin endpoints).
            """
            self._require_api_key(request)
            dry_run = bool(payload.get("dry_run", True))
            try:
                result = await self.mcp_server.run_gc_pass(dry_run=dry_run)
            except Exception as exc:  # noqa: BLE001
                LOGGER.exception("GC endpoint failed")
                raise HTTPException(
                    status_code=500,
                    detail=_error_detail("gc_failed", exc),
                )
            return {"status": "ok", **result}

        # ML endpoints
        @self.app.get("/ml/models")
        async def list_ml_models() -> Dict[str, Any]:
            """List all trained ML models."""
            if not self.mcp_server._ml_engine:
                raise HTTPException(status_code=503, detail="ML Engine not available")
            models = await self.mcp_server._ml_engine.list_models()
            return {"models": models}

        @self.app.get("/ml/models/{model_name}")
        async def get_ml_model_metrics(model_name: str) -> Dict[str, Any]:
            """Get metrics for a specific ML model."""
            if not self.mcp_server._ml_engine:
                raise HTTPException(status_code=503, detail="ML Engine not available")
            try:
                metrics = await self.mcp_server._ml_engine.get_model_metrics(model_name)
                return metrics
            except ValueError as e:
                raise HTTPException(
                    status_code=404,
                    detail=_error_detail("model_not_found", e),
                )

        @self.app.post("/ml/models/train")
        async def train_ml_model(request: Dict[str, Any]) -> Dict[str, Any]:
            """Train a new ML model (forecast or anomaly detection)."""
            if not self.mcp_server._ml_engine:
                raise HTTPException(status_code=503, detail="ML Engine not available")

            model_type = request.get("model_type")
            model_name = request.get("model_name")

            if not model_type or not model_name:
                raise HTTPException(status_code=400, detail="model_type and model_name required")

            try:
                if model_type == "forecast":
                    result = await self.mcp_server._ml_engine.train_forecast_model(
                        model_name=model_name,
                        table_name=request.get("table_name", "market_data"),
                        target_column=request.get("target_column", "close"),
                        feature_columns=request.get("feature_columns", ["open", "high", "low", "volume"]),
                        lookback_hours=request.get("lookback_hours", 24),
                        forecast_horizon=request.get("forecast_horizon", 1),
                    )
                elif model_type == "anomaly_detection":
                    result = await self.mcp_server._ml_engine.train_anomaly_detector(
                        model_name=model_name,
                        table_name=request.get("table_name", "rf_signals"),
                        feature_columns=request.get("feature_columns", ["frequency", "power_dbm"]),
                        contamination=request.get("contamination", 0.1),
                    )
                else:
                    raise HTTPException(status_code=400, detail=f"Unknown model_type: {model_type}")

                return result
            except ValueError as e:
                raise HTTPException(
                    status_code=400,
                    detail=_error_detail("model_train_invalid", e),
                )

        @self.app.post("/ml/predict")
        async def ml_predict(request: Dict[str, Any]) -> Dict[str, Any]:
            """Make predictions using a trained ML model."""
            if not self.mcp_server._ml_engine:
                raise HTTPException(status_code=503, detail="ML Engine not available")

            model_name = request.get("model_name")
            input_data = request.get("input_data")

            if not model_name or not input_data:
                raise HTTPException(status_code=400, detail="model_name and input_data required")

            try:
                result = await self.mcp_server._ml_engine.predict(model_name, input_data)
                return result
            except ValueError as e:
                raise HTTPException(
                    status_code=404,
                    detail=_error_detail("model_not_found", e),
                )

        # Deprecated /vllm endpoints: respond with 410 and redirect callers to llama.cpp.
        def _vllm_gone() -> None:
            raise HTTPException(
                status_code=410,
                detail="/vllm endpoints removed; use llama.cpp (/chat/completions) via LLAMA_CPP_BASE_URL",
            )

        @self.app.get("/vllm/health")
        async def vllm_health() -> Dict[str, Any]:
            _vllm_gone()

        @self.app.get("/vllm/models")
        async def vllm_models() -> Dict[str, Any]:
            _vllm_gone()

        @self.app.post("/vllm/generate")
        async def vllm_generate(request: Dict[str, Any]) -> Dict[str, Any]:
            _vllm_gone()

        @self.app.post("/vllm/chat")
        async def vllm_chat(request: Dict[str, Any]) -> Dict[str, Any]:
            _vllm_gone()

        @self.app.post("/vllm/nix")
        async def vllm_nix_generate(request: Dict[str, Any]) -> Dict[str, Any]:
            _vllm_gone()

        @self.app.post("/vllm/explain")
        async def vllm_explain_code(request: Dict[str, Any]) -> Dict[str, Any]:
            _vllm_gone()

        @self.app.post("/vllm/review")
        async def vllm_review_code(request: Dict[str, Any]) -> Dict[str, Any]:
            _vllm_gone()

        @self.app.post("/vllm/tests")
        async def vllm_generate_tests(request: Dict[str, Any]) -> Dict[str, Any]:
            _vllm_gone()

        @self.app.post("/vllm/refactor")
        async def vllm_refactor_code(request: Dict[str, Any]) -> Dict[str, Any]:
            _vllm_gone()

        # Federation compatibility endpoints (documented for AIDB API)
        @self.app.get("/api/v1/federation/servers")
        async def list_federated_servers() -> Dict[str, Any]:
            servers = await self.mcp_server.list_federated_servers()
            return {"servers": servers, "total": len(servers)}

        @self.app.post("/api/v1/federation/servers")
        async def register_federated_server(server: Dict[str, Any], request: Request) -> Dict[str, Any]:
            self._require_api_key(request)
            self.mcp_server.check_rate_limit(request)
            try:
                record = await self.mcp_server.register_federated_server(server)
            except ValueError as exc:  # noqa: BLE001
                raise HTTPException(
                    status_code=400,
                    detail=_error_detail("federation_invalid", exc),
                )
            return record

        @self.app.post("/api/v1/federation/spider/crawl")
        async def crawl_federation(payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
            self._require_api_key(request)
            self.mcp_server.check_rate_limit(request)
            result = await self.mcp_server.crawl_federation(payload)
            return result

        @self.app.post("/api/v1/admin/approve")
        async def approve_resource(payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
            self._require_api_key(request)
            resource = payload.get("resource")
            identifier = payload.get("id") or payload.get("slug")
            status = payload.get("status", "approved")
            try:
                updated = await self.mcp_server.approve_resource(resource, identifier, status)
            except ValueError as exc:  # noqa: BLE001
                raise HTTPException(
                    status_code=400,
                    detail=_error_detail("approval_invalid", exc),
                )
            return {"status": "ok", "updated": updated}

    async def start(self) -> None:
        config = uvicorn.Config(
            self.app,
            host=self.settings.server_host,
            port=self.settings.api_port,
            log_level="info",
            log_config=None,
            access_log=False,
        )
        self._server = uvicorn.Server(config)
        await self._server.serve()

    async def stop(self) -> None:
        if self._server:
            self._server.should_exit = True


class MCPServer:
    def __init__(self, settings: Settings):
        self.settings = settings

        # Create database engine with retry logic
        def _create_engine():
            engine = sa.create_engine(
                self.settings.postgres_dsn,
                future=True,
                pool_size=self.settings.postgres_pool_size,
                max_overflow=self.settings.postgres_max_overflow,
                pool_timeout=self.settings.postgres_pool_timeout,
                pool_recycle=self.settings.postgres_pool_recycle,
                pool_pre_ping=self.settings.postgres_pool_pre_ping,
                pool_use_lifo=self.settings.postgres_pool_use_lifo,
            )
            # Test connection immediately
            with engine.connect() as conn:
                conn.execute(sa.text("SELECT 1"))
            LOGGER.info("Database connection established")
            return engine

        self._engine = retry_with_backoff(
            _create_engine,
            max_retries=5,
            base_delay=2.0,
            exceptions=(sa.exc.OperationalError, Exception),
            operation_name="Database connection"
        )
        self._ensure_telemetry_schema()
        self._ensure_imported_documents_schema()
        self._ensure_interaction_history_schema()
        self._ensure_embedding_dimension()

        # Create Redis connection pool (will be tested on first use)
        self._redis_pool = redis_asyncio.ConnectionPool.from_url(
            self.settings.redis_url,
            max_connections=self.settings.redis_max_connections,
            socket_timeout=self.settings.redis_socket_timeout,
            socket_connect_timeout=self.settings.redis_socket_connect_timeout,
        )
        self._redis = redis_asyncio.Redis(connection_pool=self._redis_pool)
        LOGGER.info("Redis client created (pool max=%d)", self.settings.redis_max_connections)
        self._vector_cache_epoch = 0

        self._tool_registry = ToolRegistry(settings, self._engine, self._redis)
        self._sandbox = SandboxExecutor(settings)
        self._external_http = httpx.AsyncClient(timeout=20.0, follow_redirects=False)
        self._monitoring = MonitoringServer(settings, self)
        self._catalog = CatalogBootstrapper(settings, self._engine)
        self._skills = OpenSkillsRepository(self._engine)
        self._interaction_history = InteractionHistoryStore(self._engine)
        self._repo_root = Path(__file__).resolve().parents[1]
        self._shared_skills_dir = Path(
            os.environ.get(
                "AIDB_SHARED_SKILLS_DIR",
                os.path.join(os.environ.get("DATA_DIR", str(Path.home() / ".local" / "share" / "nixos-ai-stack" / "aidb")), "shared-skills"),
            )
        )
        self._server_task: Optional[asyncio.Task] = None
        self._monitor_task: Optional[asyncio.Task] = None
        self._qdrant_vectorize_semaphore = asyncio.Semaphore(max(1, _QDRANT_VECTORIZE_MAX_CONCURRENCY))
        self._qdrant_vectorize_pending = 0
        self._qdrant_vectorize_completed = 0
        self._qdrant_vectorize_failed = 0
        self._qdrant_vectorize_skipped = 0
        self._qdrant_vectorize_spooled = 0
        self._vectorize_spool = vector_sync.PendingSpool(
            Path(os.getenv("AIDB_VECTORIZE_SPOOL_FILE")
                 or Path(os.getenv("AIDB_DATA_DIR") or os.getenv("DATA_DIR") or "/var/lib/ai-stack/aidb")
                 / "vectorize-pending.jsonl")
        )
        self._vectorize_drain_task: Optional[asyncio.Task] = None
        self._vector_store = VectorStore(settings, self._engine)
        self._rag_pipeline = RAGPipeline(
            search_vectors=self.search_vectors,
            get_document_content=self._get_document_content,
            config=RAGConfig(
                default_limit=self.settings.rag_default_limit,
                default_context_chars=self.settings.rag_default_context_chars,
                max_context_chars=self.settings.rag_max_context_chars,
            ),
        )
        self._rate_limiter = RateLimiter(
            enabled=self.settings.rate_limit_enabled,
            rpm=self.settings.rate_limit_rpm,
        )
        self._tiered_rate_limiter = TieredRateLimiter(
            enabled=self.settings.tiered_rate_limit_enabled,
            high_rpm=self.settings.rate_limit_high_rpm,
            medium_rpm=self.settings.rate_limit_medium_rpm,
            low_rpm=self.settings.rate_limit_low_rpm,
            global_rph=self.settings.rate_limit_global_rph,
            ingest_rpm=self.settings.rate_limit_ingest_rpm,
        )
        data_root = Path(
            os.getenv("AIDB_DATA_DIR")
            or os.getenv("DATA_DIR")
            or "/var/lib/nixos-ai-stack/aidb"
        )
        audit_enabled = os.getenv("AIDB_TOOL_SECURITY_AUDIT_ENABLED", os.getenv("AI_TOOL_SECURITY_AUDIT_ENABLED", "true")).lower() == "true"
        audit_enforce = os.getenv("AIDB_TOOL_SECURITY_AUDIT_ENFORCE", os.getenv("AI_TOOL_SECURITY_AUDIT_ENFORCE", "true")).lower() == "true"
        audit_ttl_hours = int(
            os.getenv("AIDB_TOOL_SECURITY_CACHE_TTL_HOURS", os.getenv("AI_TOOL_SECURITY_CACHE_TTL_HOURS", "168"))
        )
        policy_path = Path(
            os.path.expanduser(
                os.getenv("RUNTIME_TOOL_SECURITY_POLICY_FILE", "config/runtime-tool-security-policy.json")
            )
        )
        audit_cache_path = Path(
            os.path.expanduser(
                os.getenv(
                    "AIDB_TOOL_SECURITY_AUDIT_CACHE_FILE",
                    str(data_root / "tool-security-audit-cache.json"),
                )
            )
        )
        self._tool_security_auditor = ToolSecurityAuditor(
            service_name="aidb",
            policy_path=policy_path,
            cache_path=audit_cache_path,
            enabled=audit_enabled,
            enforce=audit_enforce,
            cache_ttl_hours=audit_ttl_hours,
        )
        federation_storage = (
            Path(os.getenv("AIDB_FEDERATION_STORAGE_PATH", ""))
            if os.getenv("AIDB_FEDERATION_STORAGE_PATH")
            else data_root / "federation" / "servers.json"
        )
        federation_sources = (
            Path(os.getenv("AIDB_MCP_SOURCES_DIR", ""))
            if os.getenv("AIDB_MCP_SOURCES_DIR")
            else data_root / "mcp_sources"
        )
        self._federation = FederationStore(
            storage_path=federation_storage,
            sources_dir=federation_sources,
        )

        # ML Engine integration
        try:
            self._ml_engine = MLEngine(self._engine)
            LOGGER.info("ML Engine initialized successfully")
        except Exception as e:
            LOGGER.warning(f"ML Engine initialization failed: {e}")
            self._ml_engine = None

        # llama.cpp client (OpenAI-compatible API)
        self._llama_cpp_client = httpx.AsyncClient(
            base_url=settings.llama_cpp_url, timeout=120.0
        )
        LOGGER.info(f"llama.cpp client configured for {settings.llama_cpp_url}")
        self._telemetry_path = Path(self.settings.telemetry_path)
        self._telemetry_enabled = self.settings.telemetry_enabled

        # Circuit breakers for external services
        self._circuit_breakers = {
            "embeddings": CircuitBreaker(
                name="embeddings-service",
                failure_threshold=5,
                recovery_timeout=60.0,
                expected_exception=(httpx.HTTPError, httpx.TimeoutException, ConnectionError)
            ),
            "qdrant": CircuitBreaker(
                name="qdrant-vector-db",
                failure_threshold=5,
                recovery_timeout=60.0,
                expected_exception=(httpx.HTTPError, httpx.TimeoutException, ConnectionError)
            ),
            "llama_cpp": CircuitBreaker(
                name="llama-cpp-inference",
                failure_threshold=3,  # Lower threshold for LLM (expensive)
                recovery_timeout=120.0,  # Longer recovery for model loading
                expected_exception=(httpx.HTTPError, httpx.TimeoutException, ConnectionError)
            ),
        }
        LOGGER.info("Circuit breakers initialized for external services")

    def _update_pool_metrics(self) -> None:
        try:
            pool = self._engine.pool
            if hasattr(pool, "size"):
                AIDB_DB_POOL_SIZE.set(pool.size())
            if hasattr(pool, "checkedout"):
                AIDB_DB_POOL_CHECKED_OUT.set(pool.checkedout())
            if hasattr(pool, "overflow"):
                AIDB_DB_POOL_OVERFLOW.set(pool.overflow())
        except Exception:  # noqa: BLE001
            LOGGER.debug("Failed to update database pool metrics", exc_info=True)

        try:
            pool = self._redis_pool
            available = len(getattr(pool, "_available_connections", []))
            in_use = len(getattr(pool, "_in_use_connections", []))
            max_conn = getattr(pool, "max_connections", 0) or 0
            AIDB_REDIS_POOL_AVAILABLE.set(available)
            AIDB_REDIS_POOL_IN_USE.set(in_use)
            AIDB_REDIS_POOL_MAX.set(max_conn)
        except Exception:  # noqa: BLE001
            LOGGER.debug("Failed to update Redis pool metrics", exc_info=True)

    def _cache_key(self, prefix: str, payload: Dict[str, Any]) -> str:
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        digest = hashlib.sha256(encoded).hexdigest()
        return f"{prefix}:{digest}"

    def _embedding_cache_key(self, text: str) -> str:
        return self._cache_key(
            "aidb:embeddings",
            {"model": self.settings.embedding_model, "text": text},
        )

    def _vector_search_cache_key(
        self,
        *,
        query_text: Optional[str],
        embedding: Optional[List[float]],
        limit: int,
        project: Optional[str],
    ) -> str:
        payload = {
            "query_text": query_text,
            "embedding": embedding,
            "limit": limit,
            "project": project,
            "epoch": self._vector_cache_epoch,
            "model": self.settings.embedding_model,
        }
        return self._cache_key("aidb:vector_search", payload)

    async def _load_vector_cache_epoch(self) -> None:
        if not self.settings.embedding_cache_enabled:
            return
        try:
            value = await self._redis.get(VECTOR_CACHE_EPOCH_KEY)
            if value is not None:
                if isinstance(value, (bytes, bytearray)):
                    value = value.decode("utf-8")
                self._vector_cache_epoch = int(value)
        except Exception:  # noqa: BLE001
            LOGGER.debug("Failed to load vector cache epoch", exc_info=True)

    async def _bump_vector_cache_epoch(self) -> None:
        if not self.settings.embedding_cache_enabled:
            return
        try:
            new_value = await self._redis.incr(VECTOR_CACHE_EPOCH_KEY)
            self._vector_cache_epoch = int(new_value)
        except Exception:  # noqa: BLE001
            LOGGER.debug("Failed to bump vector cache epoch", exc_info=True)

    def _require_api_key(self, request: Request) -> None:
        expected = self.settings.api_key
        if not expected:
            if api_key_required():
                # AUTH-S0 (design 8.1): required-but-empty key never fails open.
                raise HTTPException(status_code=503, detail="api_key_not_provisioned")
            return
        header_token = request.headers.get("x-api-key")
        auth_header = request.headers.get("authorization") or ""
        bearer = auth_header.split()
        token = header_token or (bearer[1] if len(bearer) == 2 and bearer[0].lower() == "bearer" else None)
        if not keys_equal(token, expected):
            raise HTTPException(status_code=401, detail="invalid_api_key")

    async def record_telemetry(
        self,
        event_type: str,
        source: str,
        llm_used: Optional[str] = None,
        tokens_saved: int = 0,
        rag_hits: int = 0,
        collections_used: Optional[List[str]] = None,
        model: Optional[str] = None,
        latency_ms: Optional[int] = None,
        cache_hit: Optional[bool] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        if not self._telemetry_enabled:
            return

        event = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "source": source,
            "event_type": event_type,
            "llm_used": llm_used,
            "tokens_saved": tokens_saved,
            "rag_hits": rag_hits,
            "collections_used": collections_used or [],
            "model": model,
            "latency_ms": latency_ms,
            "cache_hit": cache_hit,
            "metadata": metadata or {},
        }

        def _write_jsonl() -> None:
            self._telemetry_path.parent.mkdir(parents=True, exist_ok=True)
            with self._telemetry_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(event) + "\n")

        def _insert_db() -> None:
            with self._engine.begin() as conn:
                conn.execute(
                    insert(TELEMETRY_EVENTS).values(
                        source=event["source"],
                        event_type=event["event_type"],
                        llm_used=event["llm_used"],
                        tokens_saved=event["tokens_saved"],
                        rag_hits=event["rag_hits"],
                        collections_used=event["collections_used"],
                        model=event["model"],
                        latency_ms=event["latency_ms"],
                        cache_hit=event["cache_hit"],
                        metadata=event["metadata"],
                    )
                )

        await asyncio.to_thread(_write_jsonl)
        await asyncio.to_thread(_insert_db)

    async def telemetry_summary(self) -> Dict[str, Any]:
        def _query() -> Dict[str, Any]:
            with self._engine.connect() as conn:
                total = conn.execute(sa.text("SELECT COUNT(*) FROM telemetry_events")).scalar() or 0
                local = conn.execute(
                    sa.text("SELECT COUNT(*) FROM telemetry_events WHERE llm_used = 'local'")
                ).scalar() or 0
                remote = conn.execute(
                    sa.text("SELECT COUNT(*) FROM telemetry_events WHERE llm_used = 'remote'")
                ).scalar() or 0
                tokens_saved = conn.execute(
                    sa.text("SELECT COALESCE(SUM(tokens_saved), 0) FROM telemetry_events")
                ).scalar() or 0
                last_event = conn.execute(
                    sa.text("SELECT MAX(created_at) FROM telemetry_events")
                ).scalar()
            return {
                "total_events": int(total),
                "local_events": int(local),
                "remote_events": int(remote),
                "tokens_saved": int(tokens_saved),
                "last_event_at": last_event.isoformat() if last_event else None,
            }

        summary = await asyncio.to_thread(_query)
        summary["telemetry_path"] = str(self._telemetry_path)
        summary["enabled"] = self._telemetry_enabled
        if summary["total_events"] > 0:
            summary["local_usage_rate"] = summary["local_events"] / summary["total_events"]
        else:
            summary["local_usage_rate"] = 0.0
        return summary

    async def _ingest_points_of_interest(self) -> None:
        LOGGER.info("Ingesting points of interest...")
        COMMUNITIES = [
            {"category": "Core Model & Provider Hubs", "name": "/r/OpenAI", "description": "For official news and high-level discussion.", "url": "https://www.reddit.com/r/OpenAI", "source": "Gemini CLI conversation"},
            {"category": "Core Model & Provider Hubs", "name": "/r/ChatGPT", "description": "The largest community for general use, creative prompting, and API usage.", "url": "https://www.reddit.com/r/ChatGPT", "source": "Gemini CLI conversation"},
            {"category": "Core Model & Provider Hubs", "name": "/r/GPT_Programming", "description": "Developer-focused subreddit for using GPT models in coding workflows.", "url": "https://www.reddit.com/r/GPT_Programming", "source": "Gemini CLI conversation"},
            {"category": "Core Model & Provider Hubs", "name": "/r/ChatGPTCoding", "description": "Developer-focused subreddit for using GPT models in coding workflows.", "url": "https://www.reddit.com/r/ChatGPTCoding", "source": "Gemini CLI conversation"},
            {"category": "Core Model & Provider Hubs", "name": "/r/Claude", "description": "The central hub for everything related to Claude models, from advanced prompting techniques to tool development.", "url": "https://www.reddit.com/r/Claude", "source": "Gemini CLI conversation"},
            {"category": "Core Model & Provider Hubs", "name": "/r/GoogleGemini", "description": "The primary community for developers and users working with the Gemini family of models.", "url": "https://www.reddit.com/r/GoogleGemini", "source": "Gemini CLI conversation"},
            {"category": "Core Model & Provider Hubs", "name": "/r/deepmind", "description": "For discussions on the cutting-edge research that powers Google's AI.", "url": "https://www.reddit.com/r/deepmind", "source": "Gemini CLI conversation"},
            {"category": "Open-Source & Alternative Models", "name": "/r/Deepseek", "description": "The dedicated community for DeepSeek models.", "url": "https://www.reddit.com/r/Deepseek", "source": "Gemini CLI conversation"},
            {"category": "Open-Source & Alternative Models", "name": "/r/MistralAI", "description": "For discussions around Mistral's influential open-source models.", "url": "https://www.reddit.com/r/MistralAI", "source": "Gemini CLI conversation"},
            {"category": "Open-Source & Alternative Models", "name": "/r/Llama_2", "description": "Focused on Meta's Llama models and fine-tuning.", "url": "https://www.reddit.com/r/Llama_2", "source": "Gemini CLI conversation"},
            {"category": "Local AI & Self-Hosting", "name": "/r/LocalLLaMA", "description": "The definitive and most active community for running LLMs locally. Essential for hardware advice, setup guides (for tools like Ollama), and performance benchmarks.", "url": "https://www.reddit.com/r/LocalLLaMA", "source": "Gemini CLI conversation"},
            {"category": "Local AI & Self-Hosting", "name": "/r/Ollama", "description": "The official community for the Ollama platform, which has made running open-source models incredibly accessible.", "url": "https://www.reddit.com/r/Ollama", "source": "Gemini CLI conversation"},
            {"category": "Local AI & Self-Hosting", "name": "/r/selfhosted", "description": "A broad but invaluable resource for the infrastructure side—discussing the servers, networking, and security practices needed to host your own AI tools.", "url": "https://www.reddit.com/r/selfhosted", "source": "Gemini CLI conversation"},
            {"category": "AI Agent & Framework Development", "name": "/r/AI_Agents", "description": "Focused subreddit for the theory and practice of building AI agents.", "url": "https://www.reddit.com/r/AI_Agents", "source": "Gemini CLI conversation"},
            {"category": "AI Agent & Framework Development", "name": "/r/AgenticAI", "description": "Focused subreddit for the theory and practice of building AI agents.", "url": "https://www.reddit.com/r/AgenticAI", "source": "Gemini CLI conversation"},
            {"category": "AI Agent & Framework Development", "name": "/r/LangChain", "description": "The main hub for the LangChain framework, essential for anyone building applications that require chaining LLM calls or giving agents access to tools.", "url": "https://www.reddit.com/r/LangChain", "source": "Gemini CLI conversation"},
            {"category": "AI Agent & Framework Development", "name": "/r/AutoGenAI", "description": "The community for Microsoft's AutoGen, a powerful framework for creating multi-agent conversational systems.", "url": "https://www.reddit.com/r/AutoGenAI", "source": "Gemini CLI conversation"},
            {"category": "AI-Enhanced Development", "name": "/r/commandline", "description": "For discovering new AI-powered CLI tools and shell integrations.", "url": "https://www.reddit.com/r/commandline", "source": "Gemini CLI conversation"},
            {"category": "AI-Enhanced Development", "name": "/r/devcontainers", "description": "A community focused on developing inside Docker containers, a core technology for reproducible and collaborative development environments (CED).", "url": "https://www.reddit.com/r/devcontainers", "source": "Gemini CLI conversation"},
            {"category": "AI-Enhanced Development", "name": "/r/neovim", "description": "The main community for this editor, where you'll find extensive discussions on integrating AI for code completion, chat, and custom tooling.", "url": "https://www.reddit.com/r/neovim", "source": "Gemini CLI conversation"},
            {"category": "AI-Enhanced Development", "name": "/r/vscode", "description": "The main community for this editor, where you'll find extensive discussions on integrating AI for code completion, chat, and custom tooling.", "url": "https://www.reddit.com/r/vscode", "source": "Gemini CLI conversation"},
        ]
        
        points_of_interest_table = METADATA.tables.get("points_of_interest")
        if points_of_interest_table is None:
            LOGGER.warning("Could not find 'points_of_interest' table. Skipping ingestion.")
            return

        def _insert():
            with self._engine.connect() as connection:
                stmt = insert(points_of_interest_table).values(COMMUNITIES)
                stmt = stmt.on_conflict_do_nothing(
                    index_elements=['name', 'category']
                )
                result = connection.execute(stmt)
                connection.commit()
                LOGGER.info(f"Inserted {result.rowcount} new points of interest.")

        await asyncio.to_thread(_insert)

    async def startup(self) -> None:
        LOGGER.info("Starting MCP server")
        assert_key_provisioned(self.settings.api_key, "aidb")
        await asyncio.to_thread(self._ensure_pgvector_extension)
        METADATA.create_all(self._engine)
        await asyncio.to_thread(self._vector_store.ensure_indexes)
        await self._load_vector_cache_epoch()
        await self._ingest_points_of_interest()
        await self._tool_registry.warm_cache()
        await asyncio.to_thread(self._catalog.sync_catalog)

        # Initialize health checker after all dependencies are ready
        self._monitoring.initialize_health_checker()
        LOGGER.info("Health checker initialized")
        self._vectorize_drain_task = asyncio.create_task(
            self._vectorize_drain_loop(), name="vectorize_spool_drain"
        )

    def _ensure_pgvector_extension(self) -> None:
        try:
            with self._engine.begin() as conn:
                conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))
            LOGGER.info("pgvector extension ensured")
        except Exception:  # noqa: BLE001
            LOGGER.exception("Failed to ensure pgvector extension")
            raise

    async def shutdown(self) -> None:
        LOGGER.info("Stopping MCP server")
        if self._vectorize_drain_task:
            self._vectorize_drain_task.cancel()
        await self._tool_registry.persist_cache()
        await self._redis.close()
        await self._external_http.aclose()
        await self._llama_cpp_client.aclose()
        self._engine.dispose()

    async def health_status(self) -> Dict[str, Any]:
        status: Dict[str, Any] = {"status": "ok"}
        try:
            def _check_db() -> None:
                with self._engine.connect() as conn:
                    conn.execute(sa.text("SELECT 1"))

            await asyncio.to_thread(_check_db)
            status["database"] = "ok"
        except Exception as exc:  # noqa: BLE001
            status["status"] = "error"
            status["database"] = str(exc)
        try:
            await self._redis.ping()
            status["redis"] = "ok"
        except Exception as exc:  # noqa: BLE001
            status["status"] = "error"
            status["redis"] = str(exc)

        # ML Engine status
        if self._ml_engine:
            status["ml_engine"] = "ok"
        else:
            status["ml_engine"] = "disabled"

        # pgvector status
        try:
            def _check_vector() -> bool:
                with self._engine.connect() as conn:
                    result = conn.execute(
                        sa.text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
                    ).scalar()
                    return bool(result)

            vector_enabled = await asyncio.to_thread(_check_vector)
            status["pgvector"] = "ok" if vector_enabled else "missing"
        except Exception as exc:  # noqa: BLE001
            status["pgvector"] = f"unavailable: {exc}"

        # llama.cpp status
        try:
            # Health endpoint is at root, not under /api/v1
            health_url = self.settings.llama_cpp_url.replace("/api/v1", "") + "/health"
            response = await self._external_http.get(health_url, timeout=5.0)
            if response.status_code == 200:
                data = response.json()
                loaded = data.get("model_loaded") or data.get("checkpoint_loaded")
                status["llama_cpp"] = (
                    f"ok (model: {loaded})" if loaded else "ok (no model loaded)"
                )
            else:
                status["llama_cpp"] = f"error: HTTP {response.status_code}"
        except Exception as exc:  # noqa: BLE001
            status["llama_cpp"] = f"unavailable: {exc}"

        try:
            servers = await self._federation.list_servers()
            status["federation"] = f"{len(servers)} servers cached"
        except Exception as exc:  # noqa: BLE001
            status["federation"] = f"unavailable: {exc}"

        try:
            status["rag"] = self._rag_pipeline.status()
        except Exception as exc:  # noqa: BLE001
            status["rag"] = f"unavailable: {exc}"

        status["tool_execution_policy"] = {
            **_tool_policy_config(),
            "high_risk_tool_keywords": list(HIGH_RISK_TOOL_KEYWORDS),
            "medium_risk_tool_keywords": list(MEDIUM_RISK_TOOL_KEYWORDS),
        }
        status["outbound_http_policy"] = _ssrf_policy_config()
        status["background_vectorization"] = self.qdrant_vectorization_status()

        # Circuit breaker states
        status["circuit_breakers"] = {
            name: breaker.state
            for name, breaker in self._circuit_breakers.items()
        }

        return status

    async def health_status_fast(self) -> Dict[str, Any]:
        status: Dict[str, Any] = {"status": "ok"}
        try:
            def _check_db() -> None:
                with self._engine.connect() as conn:
                    conn.execute(sa.text("SELECT 1"))

            await asyncio.to_thread(_check_db)
            status["database"] = "ok"
        except Exception as exc:  # noqa: BLE001
            status["status"] = "error"
            status["database"] = str(exc)

        try:
            await self._redis.ping()
            status["redis"] = "ok"
        except Exception as exc:  # noqa: BLE001
            status["status"] = "error"
            status["redis"] = str(exc)

        return status

    def _ensure_telemetry_schema(self) -> None:
        try:
            inspector = sa.inspect(self._engine)
            if not inspector.has_table("telemetry_events"):
                return
            existing = {col["name"] for col in inspector.get_columns("telemetry_events")}
            required_columns = {
                "tokens_saved": "INTEGER",
                "rag_hits": "INTEGER",
                "collections_used": "JSONB",
                "model": "VARCHAR(128)",
                "latency_ms": "INTEGER",
                "cache_hit": "BOOLEAN",
                "metadata": "JSONB",
            }
            missing = [name for name in required_columns if name not in existing]
            if not missing:
                return
            with self._engine.begin() as conn:
                for name in missing:
                    ddl_type = required_columns[name]
                    conn.execute(sa.text(f"ALTER TABLE telemetry_events ADD COLUMN IF NOT EXISTS {name} {ddl_type}"))
            LOGGER.info("telemetry_schema_updated: %s", ", ".join(missing))
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("telemetry_schema_update_failed: %s", exc)

    def _ensure_imported_documents_schema(self) -> None:
        """Apply incremental migrations to imported_documents (Phase 15.2.2 columns)."""
        try:
            inspector = sa.inspect(self._engine)
            if not inspector.has_table("imported_documents"):
                return
            existing = {col["name"] for col in inspector.get_columns("imported_documents")}
            required_columns = {
                "source_trust_level": "VARCHAR(16) NOT NULL DEFAULT 'imported'",
                "source_url": "TEXT",
            }
            missing = [name for name in required_columns if name not in existing]
            if not missing:
                return
            with self._engine.begin() as conn:
                for name in missing:
                    ddl_type = required_columns[name]
                    conn.execute(sa.text(f"ALTER TABLE imported_documents ADD COLUMN IF NOT EXISTS {name} {ddl_type}"))
            LOGGER.info("imported_documents_schema_updated: %s", ", ".join(missing))
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("imported_documents_schema_update_failed: %s", exc)

    def _ensure_interaction_history_schema(self) -> None:
        """Create the interaction_history table if it does not exist."""
        try:
            inspector = sa.inspect(self._engine)
            if not inspector.has_table("interaction_history"):
                LOGGER.info("Creating interaction_history table...")
                from schema import INTERACTION_HISTORY
                INTERACTION_HISTORY.create(self._engine)
                # Create indexes manually if not handled by create()
                with self._engine.begin() as conn:
                    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_interaction_history_agent_type ON interaction_history(agent_type)"))
                    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_interaction_history_session_id ON interaction_history(session_id)"))
                    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_interaction_history_created_at ON interaction_history(created_at)"))
                    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_interaction_history_metadata ON interaction_history USING GIN (metadata)"))
                LOGGER.info("interaction_history_table_created")
        except Exception as exc:
            LOGGER.warning("interaction_history_schema_check_failed: %s", exc)

    def _ensure_embedding_dimension(self) -> None:
        try:
            with self._engine.begin() as conn:
                current_dim = conn.execute(
                    sa.text(
                        """
                        SELECT atttypmod
                        FROM pg_attribute
                        WHERE attrelid = 'document_embeddings'::regclass
                          AND attname = 'embedding'
                        """
                    )
                ).scalar()
                if current_dim is None or current_dim <= 0:
                    return
                current_dim = int(current_dim)
                if current_dim == self.settings.embedding_dimension:
                    return

                row_count = conn.execute(
                    sa.text("SELECT COUNT(*) FROM document_embeddings")
                ).scalar() or 0

                if row_count:
                    LOGGER.warning(
                        "embedding_dimension_mismatch: current=%s expected=%s rows=%s",
                        current_dim,
                        self.settings.embedding_dimension,
                        row_count,
                    )
                    return

                conn.execute(sa.text("DROP INDEX IF EXISTS idx_document_embeddings_embedding_hnsw"))
                conn.execute(
                    sa.text(
                        f"ALTER TABLE document_embeddings ALTER COLUMN embedding TYPE vector({self.settings.embedding_dimension})"
                    )
                )
                LOGGER.info(
                    "embedding_dimension_altered: previous=%s updated=%s",
                    current_dim,
                    self.settings.embedding_dimension,
                )
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("embedding_dimension_update_failed: %s", exc)

    async def _embed_via_service(self, texts: List[str]) -> List[List[float]]:
        service_url = (self.settings.embedding_service_url or "").rstrip("/")
        if not service_url:
            raise ValueError("embedding_service_url_not_configured")

        headers: Dict[str, str] = {}
        if self.settings.embedding_service_api_key:
            headers["X-API-Key"] = self.settings.embedding_service_api_key

        if service_url.endswith("/v1/embeddings"):
            payload = {"input": texts}
            response = await self._external_http.post(service_url, json=payload, headers=headers, timeout=30.0)
            response.raise_for_status()
            data = response.json()
            return [item["embedding"] for item in data.get("data", [])]

        # llama.cpp embedding server uses OpenAI-compatible /v1/embeddings.
        # Legacy HuggingFace-style services use /embed with {"inputs": ...}.
        if service_url.endswith("/embed"):
            target = service_url
            payload_key = "inputs"
        else:
            target = f"{service_url}/v1/embeddings"
            payload_key = "input"
        payload = {payload_key: texts}
        response = await self._external_http.post(target, json=payload, headers=headers, timeout=30.0)
        response.raise_for_status()
        data = response.json()
        # OpenAI-compatible: {"data": [{"embedding": [...]}]}
        if isinstance(data, dict) and "data" in data:
            return [item["embedding"] for item in data["data"]]
        # Legacy HuggingFace style: bare list of embeddings
        if isinstance(data, list):
            return data
        raise ValueError("unexpected_embedding_service_response")

    async def _embed_via_llama_cpp(self, texts: List[str]) -> List[List[float]]:
        """
        Fallback embeddings via local llama.cpp embedding server.
        
        NOTE: This uses the dedicated embedding server (EMBEDDING_SERVICE_URL),
        NOT the chat inference server (LLAMA_CPP_BASE_URL). The chat server
        does NOT support /v1/embeddings endpoint (returns 501 Not Implemented).
        """
        if not texts:
            return []
        
        # Use embedding service URL for fallback (not the chat server!)
        embedding_url = (self.settings.embedding_service_url or "").rstrip("/")
        if not embedding_url:
            raise ValueError("embedding_service_url_not_configured_for_fallback")
        
        payload = {
            "input": texts,
            # llama.cpp accepts model hints; keep aligned with configured model.
            "model": self.settings.embedding_model,
        }
        
        # Create temporary client for embedding server
        async with httpx.AsyncClient(base_url=embedding_url, timeout=30.0) as client:
            response = await client.post("/v1/embeddings", json=payload, timeout=30.0)
            response.raise_for_status()
            data = response.json()
            vectors = [item.get("embedding") for item in data.get("data", []) if isinstance(item, dict)]
            if len(vectors) != len(texts):
                raise ValueError("unexpected_llama_cpp_embedding_response")
            return vectors

    async def _embed_texts_backend(self, texts: List[str]) -> List[List[float]]:
        """Embed texts via HTTP: embeddings-service → llama.cpp fallback.

        In-process SentenceTransformer removed (Phase 6.2.1). All embedding
        now goes through the external embeddings-service HTTP endpoint or
        llama.cpp as final fallback.
        """
        # Truncate texts to prevent HTTP 400 from embed server on large documents
        texts = [t[:_EMBED_MAX_CHARS] for t in texts]
        errors: List[str] = []
        if self.settings.embedding_service_url:
            try:
                return await self._embed_via_service(texts)
            except Exception as exc:  # noqa: BLE001
                LOGGER.warning("embedding_service_failed: %s", exc)
                errors.append(f"service:{exc}")
        try:
            return await self._embed_via_llama_cpp(texts)
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("embedding_llama_cpp_fallback_failed: %s", exc)
            errors.append(f"llama:{exc}")
        raise RuntimeError(f"all_embedding_backends_failed ({'; '.join(errors)})")

    def qdrant_vectorization_status(self) -> Dict[str, Any]:
        """Return operator-visible background Qdrant vectorization pressure."""
        return {
            "pending": self._qdrant_vectorize_pending,
            "completed": self._qdrant_vectorize_completed,
            "failed": self._qdrant_vectorize_failed,
            "skipped": self._qdrant_vectorize_skipped,
            "spooled_total": self._qdrant_vectorize_spooled,
            "spool_pending": len(self._vectorize_spool),
            "spool_exhausted": self._vectorize_spool.exhausted(),
            "max_concurrency": max(1, _QDRANT_VECTORIZE_MAX_CONCURRENCY),
            "max_queue": max(0, _QDRANT_VECTORIZE_MAX_QUEUE),
            "timeout_s": _QDRANT_VECTORIZE_TIMEOUT_S,
        }

    def schedule_qdrant_vectorization(
        self,
        *,
        title: str,
        content: str,
        project: str,
        relative_path: str,
        source_trust_level: str = "unknown",
        collection: str = "knowledge",
        checksum: str = "",
    ) -> bool:
        """Schedule bounded background vectorization without starving foreground search.

        Returns True when a task started now. When the in-memory queue is full or disabled
        the doc is written to the durable spool (drained by _vectorize_drain_loop) and
        False is returned: spooled, never dropped.
        """
        def _spool(reason: str) -> None:
            try:
                self._vectorize_spool.add(
                    title=title, content=content, project=project,
                    relative_path=relative_path, source_trust_level=source_trust_level,
                    collection=collection, checksum=checksum,
                )
                self._qdrant_vectorize_spooled += 1
            except Exception as exc:  # noqa: BLE001
                LOGGER.error("qdrant_vectorize_spool_failed reason=%s title=%s error=%s", reason, title, exc)

        max_queue = max(0, _QDRANT_VECTORIZE_MAX_QUEUE)
        if _QDRANT_VECTORIZE_MAX_CONCURRENCY <= 0 or max_queue <= 0:
            self._qdrant_vectorize_skipped += 1
            LOGGER.info("qdrant_vectorize_skipped disabled title=%s", title)
            _spool("disabled")
            return False
        if self._qdrant_vectorize_pending >= max_queue:
            self._qdrant_vectorize_skipped += 1
            LOGGER.warning(
                "qdrant_vectorize_skipped queue_full pending=%d max_queue=%d title=%s",
                self._qdrant_vectorize_pending,
                max_queue,
                title,
            )
            _spool("queue_full")
            return False

        self._qdrant_vectorize_pending += 1

        async def _runner() -> None:
            try:
                async with self._qdrant_vectorize_semaphore:
                    ok = await asyncio.wait_for(
                        self._vectorize_doc_to_qdrant(
                            title=title,
                            content=content,
                            project=project,
                            relative_path=relative_path,
                            source_trust_level=source_trust_level,
                            collection=collection,
                            checksum=checksum,
                        ),
                        timeout=max(1.0, _QDRANT_VECTORIZE_TIMEOUT_S),
                    )
                if ok:
                    self._qdrant_vectorize_completed += 1
                else:
                    self._qdrant_vectorize_failed += 1
                    _spool("failed")
            except Exception as exc:  # noqa: BLE001
                self._qdrant_vectorize_failed += 1
                LOGGER.warning("qdrant_vectorize_failed title=%s error=%s", title, exc)
                _spool("exception")
            finally:
                self._qdrant_vectorize_pending = max(0, self._qdrant_vectorize_pending - 1)

        asyncio.create_task(_runner(), name="vectorize_doc")
        return True

    async def embed_texts(self, texts: List[str]) -> List[List[float]]:
        tracer = trace.get_tracer(SERVICE_NAME)
        with tracer.start_as_current_span(
            "aidb.embed_texts",
            attributes={"text_count": len(texts)},
        ) as span:
            try:
                if not self.settings.embedding_cache_enabled:
                    return await self._embed_texts_backend(texts)

                keys = [self._embedding_cache_key(text) for text in texts]
                embeddings: List[Optional[List[float]]] = [None] * len(texts)
                missing_texts: List[str] = []
                missing_indexes: List[int] = []

                try:
                    cached = await self._redis.mget(keys)
                    for idx, value in enumerate(cached):
                        if value is None:
                            missing_texts.append(texts[idx])
                            missing_indexes.append(idx)
                            continue
                        if isinstance(value, (bytes, bytearray)):
                            value = value.decode("utf-8")
                        embeddings[idx] = json.loads(value)

                    hit_count = len(texts) - len(missing_texts)
                    if hit_count:
                        CACHE_HITS.labels(cache="embeddings").inc(hit_count)
                    if missing_texts:
                        CACHE_MISSES.labels(cache="embeddings").inc(len(missing_texts))

                    if missing_texts:
                        fresh = await self._embed_texts_backend(missing_texts)
                        for idx, embedding in zip(missing_indexes, fresh):
                            embeddings[idx] = embedding
                        async with self._redis.pipeline(transaction=False) as pipe:
                            for idx, embedding in zip(missing_indexes, fresh):
                                pipe.set(
                                    keys[idx],
                                    json.dumps(embedding),
                                    ex=self.settings.embedding_cache_ttl,
                                )
                            await pipe.execute()
                except Exception:  # noqa: BLE001
                    LOGGER.debug("Embedding cache unavailable, falling back", exc_info=True)
                    return await self._embed_texts_backend(texts)

                if any(embedding is None for embedding in embeddings):
                    return await self._embed_texts_backend(texts)
                return [embedding for embedding in embeddings]  # type: ignore[list-item]
            except Exception as exc:  # noqa: BLE001
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, str(exc)))
                raise

    async def _vectorize_doc_to_qdrant(
        self,
        *,
        title: str,
        content: str,
        project: str,
        relative_path: str,
        source_trust_level: str,
        collection: str = "knowledge",
        checksum: str = "",
    ) -> bool:
        """Embed content and upsert into the named Qdrant collection (default: 'knowledge').

        Point id is uuid5(project|relative_path): re-vectorizing a doc upserts in place and
        distinct docs never collide. Returns True only when Qdrant accepted the upsert
        (callers spool on False so nothing is silently lost).

        Called as a fire-and-forget background task after POST /documents (knowledge)
        or POST /history/record (interaction-history). The hybrid-coordinator uses
        the resulting vectors for semantic search and RAG context injection.
        Failures are logged but never surface to the caller.
        """
        import os as _os
        import time as _time

        qdrant_url = _os.environ.get("QDRANT_URL", "").rstrip("/")
        if not qdrant_url:
            LOGGER.debug("_vectorize_doc_to_qdrant: QDRANT_URL not set, skipping")
            return True  # nothing to retry against

        try:
            # Embed server slot ctx is 1024 tokens (--ctx-size 4096 --parallel 4); rows are
            # ~2000-char chunks, so cap at 2400 chars and halve+retry on context overflow.
            chunk = vector_sync.embed_input(title, content)
            vector = await vector_sync.embed_with_shrink(self.embed_texts, chunk)
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("vectorize_doc_embed_failed title=%s error=%s", title, exc)
            return False

        point_id = vector_sync.point_id(project, relative_path)
        payload = {
            "project": project,
            "title": title,
            "content": content[:4000],
            "relative_path": relative_path,
            "source_trust_level": source_trust_level,
            "imported_at": str(_time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime())),
        }
        if checksum:
            payload["checksum"] = checksum
        body = {"points": [{"id": point_id, "vector": vector, "payload": payload}]}
        try:
            resp = await self._external_http.put(
                f"{qdrant_url}/collections/{collection}/points?wait=false",
                json=body,
                timeout=10.0,
            )
            if resp.status_code >= 300:
                LOGGER.warning(
                    "vectorize_doc_qdrant_upsert_failed title=%s status=%s",
                    title, resp.status_code,
                )
                return False
            LOGGER.info("vectorize_doc_qdrant_ok title=%s point_id=%s", title, point_id)
            return True
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("vectorize_doc_qdrant_error title=%s error=%s", title, exc)
            return False

    async def drain_vectorize_spool_once(self, batch: Optional[int] = None) -> int:
        """Retry spooled vectorizations; returns number completed. Bounded by queue/concurrency."""
        free = max(1, _QDRANT_VECTORIZE_MAX_QUEUE - self._qdrant_vectorize_pending)
        items = self._vectorize_spool.take(batch if batch is not None else free)
        done = 0
        for rec in items:
            try:
                async with self._qdrant_vectorize_semaphore:
                    ok = await asyncio.wait_for(
                        self._vectorize_doc_to_qdrant(
                            title=rec.get("title", ""),
                            content=rec.get("content", ""),
                            project=rec["project"],
                            relative_path=rec["relative_path"],
                            source_trust_level=rec.get("source_trust_level", "unknown"),
                            collection=rec.get("collection", "knowledge"),
                            checksum=rec.get("checksum", ""),
                        ),
                        timeout=max(1.0, _QDRANT_VECTORIZE_TIMEOUT_S),
                    )
            except Exception as exc:  # noqa: BLE001
                LOGGER.warning("vectorize_spool_drain_error id=%s error=%s", rec.get("id"), exc)
                ok = False
            if ok:
                self._vectorize_spool.mark_done(rec["id"])
                self._qdrant_vectorize_completed += 1
                done += 1
            else:
                self._vectorize_spool.bump_attempt(rec["id"])
        return done

    async def _vectorize_drain_loop(self) -> None:
        interval = float(os.getenv("AIDB_VECTORIZE_DRAIN_INTERVAL_S", "30"))
        while True:
            try:
                await asyncio.sleep(interval)
                if len(self._vectorize_spool):
                    n = await self.drain_vectorize_spool_once()
                    LOGGER.info("vectorize_spool_drain completed=%d remaining=%d", n, len(self._vectorize_spool))
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                LOGGER.warning("vectorize_spool_drain_loop_error: %s", exc)

    def _get_document_content(self, document_id: int) -> str:
        with self._engine.connect() as conn:
            row = conn.execute(
                sa.text("SELECT content FROM imported_documents WHERE id = :doc_id"),
                {"doc_id": document_id},
            ).one_or_none()
            if not row:
                raise ValueError(f"Document {document_id} not found")
            return row.content

    async def index_embeddings(self, items: List[Dict[str, Any]]) -> int:
        tracer = trace.get_tracer(SERVICE_NAME)
        with tracer.start_as_current_span(
            "aidb.index_embeddings",
            attributes={"item_count": len(items)},
        ) as span:
            try:
                # Phase 1: Collect all content that needs embedding
                content_to_fetch: List[int] = []  # indexes of items needing content
                contents: List[str] = []
                
                for i, item in enumerate(items):
                    content = item.get("content")
                    if content is None:
                        document_id = item.get("document_id")
                        if not document_id:
                            raise ValueError("document_id is required when content not provided")
                        content = self._get_document_content(document_id)
                        item["content"] = content  # Cache for later
                    contents.append(content)
                
                # Phase 2: Batch embed all texts at once (much faster than one-at-a-time)
                embeddings = await self.embed_texts(contents)
                
                # Phase 3: Prepare all items for storage
                prepared: List[Dict[str, Any]] = []
                for i, item in enumerate(items):
                    prepared.append(
                        {
                            "document_id": item["document_id"],
                            "chunk_id": item.get("chunk_id"),
                            "content": item["content"],
                            "embedding": embeddings[i],
                            "metadata": item.get("metadata") or {},
                            "score": item.get("score"),
                        }
                    )

                # Phase 4: Store all embeddings in one transaction
                result = await asyncio.to_thread(self._vector_store.index_embeddings, prepared)
                await self._bump_vector_cache_epoch()
                return result
            except Exception as exc:  # noqa: BLE001
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, str(exc)))
                raise

    async def search_vectors(
        self,
        *,
        query_text: Optional[str] = None,
        embedding: Optional[List[float]] = None,
        limit: int = 5,
        project: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        tracer = trace.get_tracer(SERVICE_NAME)
        with tracer.start_as_current_span(
            "aidb.search_vectors",
            attributes={
                "limit": limit,
                "project": project or "",
                "embedding_supplied": embedding is not None,
            },
        ) as span:
            try:
                cache_key: Optional[str] = None
                if self.settings.embedding_cache_enabled:
                    cache_key = self._vector_search_cache_key(
                        query_text=query_text,
                        embedding=embedding if query_text is None else None,
                        limit=limit,
                        project=project,
                    )
                    try:
                        cached = await self._redis.get(cache_key)
                        if cached is not None:
                            if isinstance(cached, (bytes, bytearray)):
                                cached = cached.decode("utf-8")
                            CACHE_HITS.labels(cache="vector_search").inc()
                            return json.loads(cached)
                        CACHE_MISSES.labels(cache="vector_search").inc()
                    except Exception:  # noqa: BLE001
                        LOGGER.debug("Vector search cache unavailable", exc_info=True)
                        cache_key = None

                query_embedding = embedding
                if query_embedding is None:
                    if not query_text:
                        raise ValueError("Either query_text or embedding must be provided")
                    query_embedding = (await self.embed_texts([query_text]))[0]
                results = await asyncio.to_thread(
                    self._vector_store.search, query_embedding, limit, project
                )

                # Task 3.3.1 — fire-and-forget background update of
                # last_accessed_at for every returned row.
                returned_ids = [r["id"] for r in results if r.get("id") is not None]
                if returned_ids:
                    asyncio.create_task(
                        asyncio.to_thread(self._vector_store.update_last_accessed, returned_ids),
                        name="update_last_accessed",
                    )

                # Task 3.3.2 — apply relevance decay multiplier to scores.
                results = _apply_relevance_decay(results)

                if cache_key:
                    try:
                        await self._redis.set(
                            cache_key,
                            json.dumps(results, default=str),
                            ex=self.settings.vector_search_cache_ttl,
                        )
                    except Exception:  # noqa: BLE001
                        LOGGER.debug("Failed to write vector search cache", exc_info=True)
                return results
            except Exception as exc:  # noqa: BLE001
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, str(exc)))
                raise

    async def run_gc_pass(self, dry_run: bool = False) -> Dict[str, Any]:
        """Task 3.3.3 — Garbage-collect stale, never-accessed vectors.

        Candidates satisfy ALL of:
          - last_accessed_at == ingested_at  (never retrieved after ingestion)
          - ingested_at older than _GC_STALE_DAYS
          - No ``feedback_linked: true`` field in the metadata payload

        Parameters
        ----------
        dry_run:
            When True, log and return candidate counts without deleting.
            When False, delete candidates and return deleted counts.
        """
        return gc_worker.run_gc_pass_sync(self._engine, _GC_STALE_DAYS, dry_run=dry_run)

    async def execute_tool(self, tool_name: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Dispatch execution to supported tools."""
        normalized = (tool_name or "").strip().lower()
        if not normalized:
            raise ValueError("tool_name must be provided")
        tool_def = await self._tool_registry.get_tool_definition(normalized)
        audit_decision = self._tool_security_auditor.audit_tool(
            normalized,
            {
                "manifest": tool_def.manifest if tool_def else {"name": normalized},
                "parameters": parameters,
            },
        )
        safe_metadata = audit_decision.get("sanitized_metadata", {})
        safe_parameters = (
            safe_metadata.get("parameters")
            if isinstance(safe_metadata, dict) and isinstance(safe_metadata.get("parameters"), dict)
            else parameters
        )
        if not isinstance(safe_parameters, dict):
            safe_parameters = parameters
        risk_tier = _tool_risk_tier(tool_name)
        caller_identity = getattr(self, '_current_caller_id', None) or 'anonymous'
        tracer = trace.get_tracer(SERVICE_NAME)
        start = time.time()
        try:
            with tracer.start_as_current_span(
                "aidb.tool.execute",
                attributes={
                    "gen_ai.tool.name": tool_name,
                    "gen_ai.tool.risk_tier": risk_tier,
                },
            ):
                _enforce_tool_execution_policy(tool_name, safe_parameters)
                _guardrail_precheck(tool_name, safe_parameters)

                if "google" in normalized and "search" in normalized:
                    payload = await self._execute_google_websearch(tool_name, safe_parameters)
                    result = _guardrail_postcheck(tool_name, {"tool": tool_name, **payload})
                    write_audit_entry(
                        service='aidb',
                        tool_name=tool_name,
                        caller_identity=caller_identity,
                        parameters=safe_parameters,
                        risk_tier=risk_tier,
                        outcome='success',
                        error_message=None,
                        latency_ms=(time.time() - start) * 1000,
                    )
                    return result

            raise ValueError(f"Tool '{tool_name}' is not yet supported for execution")
        except Exception as exc:
            write_audit_entry(
                service='aidb',
                tool_name=tool_name,
                caller_identity=caller_identity,
                parameters=safe_parameters,
                risk_tier=risk_tier,
                outcome='error',
                error_message=str(exc),
                latency_ms=(time.time() - start) * 1000,
            )
            raise

    async def _execute_google_websearch(self, tool_name: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Execute a Google Custom Search query."""
        _assert_safe_outbound_url("https://www.googleapis.com/customsearch/v1", purpose="google_search")
        api_key = self.settings.google_api_key or os.environ.get("GOOGLE_SEARCH_API_KEY")
        cse_id = self.settings.google_cse_id or os.environ.get("GOOGLE_SEARCH_CX")
        if not api_key or not cse_id:
            raise PermissionError(
                "Google Custom Search credentials are not configured. "
                "Set GOOGLE_SEARCH_API_KEY and GOOGLE_SEARCH_CX in the environment."
            )

        query = parameters.get("query") or parameters.get("q")
        if not query:
            raise ValueError("Google websearch requires a 'query' parameter")

        try:
            num = int(parameters.get("limit") or parameters.get("num") or 5)
        except (TypeError, ValueError):
            num = 5
        num = max(1, min(num, 10))

        try:
            start = int(parameters.get("start") or 1)
        except (TypeError, ValueError):
            start = 1
        start = max(1, start)

        request_params = {
            "key": api_key,
            "cx": cse_id,
            "q": query,
            "num": num,
            "start": start,
        }

        safe = parameters.get("safe")
        if safe:
            request_params["safe"] = safe
        gl = parameters.get("gl") or parameters.get("country")
        if gl:
            request_params["gl"] = gl
        lr = parameters.get("lr") or parameters.get("language")
        if lr:
            request_params["lr"] = lr

        response = await self._external_http.get(
            "https://www.googleapis.com/customsearch/v1",
            params=request_params,
            timeout=20.0,
        )

        try:
            data = response.json()
        except ValueError:
            raise ValueError("Google search returned an unexpected response")

        if response.status_code != 200:
            message = data.get("error", {}).get("message") or response.text
            raise ValueError(f"Google search failed: {message}")

        items = []
        for item in data.get("items", []):
            pagemap = item.get("pagemap") or {}
            thumbnails = pagemap.get("cse_thumbnail") or pagemap.get("thumbnail") or []
            first_thumb = thumbnails[0] if thumbnails else {}
            items.append(
                {
                    "title": item.get("title"),
                    "link": item.get("link"),
                    "display_link": item.get("displayLink"),
                    "snippet": item.get("snippet"),
                    "mime": item.get("mime"),
                    "thumbnail": first_thumb.get("src"),
                }
            )

        search_info = data.get("searchInformation", {})
        try:
            total_results = int(search_info.get("totalResults", 0))
        except (TypeError, ValueError):
            total_results = 0
        return {
            "query": query,
            "limit": num,
            "start": start,
            "total_results": total_results,
            "search_time": search_info.get("searchTime"),
            "results": items,
        }

    async def list_federated_servers(self) -> List[Dict[str, Any]]:
        return await self._federation.list_servers()

    async def register_federated_server(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        server_url = str(payload.get("server_url") or "").strip()
        if not server_url:
            raise ValueError("server_url is required")
        _assert_safe_outbound_url(server_url, purpose="register_federated_server")
        return await self._federation.upsert(payload)

    async def crawl_federation(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        max_pages = int(payload.get("max_pages", 120))
        discovered = await asyncio.to_thread(self._federation.discover_local_sources, max_pages)

        registered: List[Dict[str, Any]] = []
        for url in discovered:
            try:
                _assert_safe_outbound_url(url, purpose="crawl_federation")
                record = await self.register_federated_server(
                    {
                        "server_url": url,
                        "name": urlparse(url).netloc or url,
                        "tags": ["mcp", "discovered"],
                        "capabilities": {
                            "source": "curated",
                            "content": "imported from local mcp_sources",
                        },
                        "priority": payload.get("priority", 5),
                    }
                )
                registered.append(record)
            except ValueError:
                continue

        return {
            "status": "ok",
            "discovered": len(discovered),
            "registered": len(registered),
            "sample": registered[:5],
        }

    async def approve_resource(self, resource: str, identifier: Any, status: str = "approved") -> int:
        if resource not in {"skill", "skills", "document", "documents"}:
            raise ValueError("resource must be one of: skill, skills, document, documents")
        if status not in {"approved", "pending", "rejected"}:
            raise ValueError("status must be approved|pending|rejected")
        target = OPEN_SKILLS if resource.startswith("skill") else IMPORTED_DOCUMENTS
        column = target.c.slug if resource.startswith("skill") else target.c.id
        if identifier is None:
            raise ValueError("identifier required")

        def _update() -> int:
            with self._engine.begin() as conn:
                result = conn.execute(
                    sa.update(target).where(column == identifier).values(status=status)
                )
                return result.rowcount

        updated = await asyncio.to_thread(_update)
        if updated == 0:
            raise ValueError("resource not found")
        return updated

    def check_rate_limit(self, request: Request, tool_name: str = '') -> None:
        client_id = request.headers.get("x-api-key") or request.client.host
        try:
            self._rate_limiter.check(client_id)
            self._tiered_rate_limiter.check_tool(client_id, tool_name)
        except PermissionError as exc:
            raise HTTPException(
                status_code=429,
                detail=_error_detail("rate_limited", exc),
            )

    async def parallel_generate(self, prompt: str, max_tokens: int = 256) -> Dict[str, Any]:
        if not self.settings.parallel_processing_enabled:
            raise HTTPException(status_code=400, detail="Parallel processing disabled in config")
        payload = {
            "prompt": prompt,
            "max_tokens": max_tokens,
            "simple_model": self.settings.parallel_simple_model,
            "complex_model": self.settings.parallel_complex_model,
        }
        start = time.time()
        responses = await run_parallel_inference(
            client=self._llama_cpp_client,
            prompt=prompt,
            simple_model=self.settings.parallel_simple_model,
            complex_model=self.settings.parallel_complex_model,
            max_tokens=max_tokens,
        )
        latency_ms = int((time.time() - start) * 1000)
        await self.record_telemetry(
            event_type="parallel_generate",
            source="aidb",
            llm_used="local",
            model=self.settings.parallel_complex_model,
            latency_ms=latency_ms,
            metadata={"prompt_chars": len(prompt), "max_tokens": max_tokens},
        )
        responses.update({"diversity_mode": self.settings.parallel_diversity_mode})
        return payload | responses

    async def list_skills(self, include_pending: bool = False) -> List[SkillRecord]:
        return await asyncio.to_thread(self._skills.list_skills, include_pending)

    async def get_skill(self, slug: str, include_pending: bool = False) -> Optional[SkillRecord]:
        return await asyncio.to_thread(self._skills.get_skill, slug, include_pending)

    async def _persist_skill(self, skill: ParsedSkill) -> SkillRecord:
        def _write_and_insert() -> None:
            storage_root = self._shared_skills_dir
            storage_root.mkdir(parents=True, exist_ok=True)
            path = write_skill_file(skill, storage_root)
            registry_copy_path = str(path)
            metadata = dict(skill.metadata or {})
            metadata["registry_copy_path"] = registry_copy_path
            payload = {
                "slug": skill.slug,
                "name": skill.name,
                "description": skill.description,
                "version": skill.version,
                "tags": skill.tags,
                "content": skill.content,
                "metadata": metadata,
                "source_path": skill.source_path,
                "source_url": skill.source_url,
                "managed_by": skill.managed_by,
                "status": "pending",
            }
            stmt = insert(OPEN_SKILLS).values(**payload)
            stmt = stmt.on_conflict_do_update(
                index_elements=[OPEN_SKILLS.c.slug],
                set_={
                    "name": stmt.excluded.name,
                    "description": stmt.excluded.description,
                    "version": stmt.excluded.version,
                    "tags": stmt.excluded.tags,
                    "content": stmt.excluded.content,
                    "metadata": stmt.excluded.metadata,
                    "source_path": stmt.excluded.source_path,
                    "source_url": stmt.excluded.source_url,
                    "managed_by": stmt.excluded.managed_by,
                },
            )
            with self._engine.begin() as conn:
                conn.execute(stmt)

        await asyncio.to_thread(_write_and_insert)
        record = await self.get_skill(skill.slug, include_pending=True)
        if not record:
            raise RuntimeError("Failed to persist skill")  # pragma: no cover
        return record

    async def import_skill(self, payload: SkillImportRequest) -> SkillRecord:
        managed_by = payload.managed_by or "agent"
        if not payload.content and not payload.url:
            raise ValueError("Either content or url must be provided")

        if payload.content:
            slug = slugify(payload.slug or payload.name or "skill")
            return await self.import_skill_from_text(
                slug=slug,
                text=payload.content,
                source_path=payload.source_path or f".agent/skills/{slug}/SKILL.md",
                source_url=payload.source_url,
                managed_by=managed_by,
            )

        parsed = urlparse(payload.url)
        path = Path(parsed.path)
        guess_slug = payload.slug or path.parent.name or path.stem or "skill"
        return await self.import_skill_from_url(
            url=payload.url,
            slug=slugify(guess_slug),
            managed_by=managed_by,
        )

    async def import_skill_from_text(
        self,
        *,
        slug: str,
        text: str,
        source_path: str,
        source_url: Optional[str],
        managed_by: str,
    ) -> SkillRecord:
        skill = parse_skill_text(
            slug=slugify(slug),
            text=text,
            source_path=source_path,
            source_url=source_url,
            managed_by=managed_by,
        )
        return await self._persist_skill(skill)

    async def import_skill_from_url(self, url: str, slug: Optional[str] = None, managed_by: str = "agent") -> SkillRecord:
        response = await _fetch_skill_import(url)
        parsed = urlparse(url)
        path = Path(parsed.path)
        guess_slug = slug or slugify(path.parent.name or path.stem or "skill")
        return await self.import_skill_from_text(
            slug=guess_slug,
            text=response.text,
            source_path=f".agent/skills/{guess_slug}/SKILL.md",
            source_url=url,
            managed_by=managed_by,
        )

    def validate_skill_import(self, payload: SkillImportRequest) -> None:
        content = payload.content or ""
        if payload.url and not payload.url.lower().endswith(".md"):
            raise ValueError("Skill URL must point to a markdown file")
        if content and len(content) > 100_000:
            raise ValueError("Skill content exceeds 100KB limit")
        if "\0" in content:
            raise ValueError("Skill content contains binary data")

    def validate_document(self, doc: Dict[str, Any]) -> None:
        content = doc.get("content") or ""
        if not content:
            raise ValueError("content is required")
        source_trust_level = doc.get("source_trust_level", "imported")
        if source_trust_level not in {"trusted", "imported", "generated"}:
            raise ValueError("source_trust_level must be 'trusted', 'imported', or 'generated'")
        # Phase 15.2.1 — Content size limit: 50KB per document
        if len(content) > 51_200:  # 50KB = 51200 bytes
            raise ValueError("content exceeds 50KB limit")
        if "\0" in content:
            raise ValueError("binary content not allowed")
        # Phase 15.3.1 — Secrets scanner (use shared module patterns)
        from shared.telemetry_privacy import redact_secrets
        _, detected = redact_secrets(content)
        if detected:
            raise ValueError(f"potential secret detected ({','.join(detected)}); import blocked")

    async def discover_remote_skills(self, repo: str, base_path: str, branch: str, limit: int) -> List[Dict[str, Any]]:
        base_path = base_path.strip("/")
        tree_url = f"https://api.github.com/repos/{repo}/git/trees/{branch}?recursive=1"
        resp = await self._external_http.get(tree_url, headers={"Accept": "application/vnd.github+json"})
        resp.raise_for_status()
        data = resp.json()
        tree = data.get("tree", [])
        discoveries: List[Dict[str, Any]] = []
        for node in tree:
            if node.get("type") != "blob":
                continue
            node_path = node.get("path", "")
            if not node_path.endswith("SKILL.md"):
                continue
            if base_path and not node_path.startswith(base_path + "/"):
                continue
            slug = Path(node_path).parent.name
            download_url = f"https://raw.githubusercontent.com/{repo}/{branch}/{node_path}"
            discoveries.append(
                {
                    "slug": slug,
                    "path": node_path,
                    "download_url": download_url,
                    "repo": repo,
                    "branch": branch,
                }
            )
            if len(discoveries) >= limit:
                break
        return discoveries

    def _authenticate(self, message: Dict[str, Any]) -> None:
        if not self.settings.api_key:
            if api_key_required():
                raise PermissionError("API key not provisioned")
            return
        token = message.get("api_key")
        if not keys_equal(token, self.settings.api_key):
            raise PermissionError("Invalid API key")

    def _validate_tool_disclosure(self, mode: str, api_key: Optional[str]) -> str:
        if mode not in {"minimal", "full"}:
            raise ValueError(f"Unsupported tool discovery mode {mode}")
        if (
            mode == "full"
            and self.settings.full_tool_disclosure_requires_key
            and self.settings.api_key
            and not keys_equal(api_key, self.settings.api_key)
        ):
            raise PermissionError("Full tool disclosure requires a valid API key")
        return mode

    async def handle_message(self, message: Dict[str, Any]) -> Dict[str, Any]:
        self._authenticate(message)
        client_id = message.get("client_id", "default")
        self._rate_limiter.check(client_id)

        action = message.get("action")
        with REQUEST_LATENCY.labels(action=action or "unknown").time():
            if action == "discover_tools":
                mode = message.get("mode", self.settings.default_tool_mode)
                mode = self._validate_tool_disclosure(mode, message.get("api_key"))
                tools = await self._tool_registry.get_tools(mode)
                TOOL_DISCOVERY_COUNTER.labels(mode=mode).inc()
                return {"type": "tools", "tools": [tool.model_dump() for tool in tools], "mode": mode}

            if action == "run_sandboxed":
                command = message.get("command", [])
                result = await self._sandbox.run(command)
                status = "ok" if result.returncode == 0 else "error"
                SANDBOX_RUN_COUNTER.labels(status=status).inc()
                return result.model_dump()

            if action == "semantic_search":
                query = message["query"]
                return await self._rag_pipeline.semantic_search(
                    query_text=query.get("text") or query.get("query"),
                    embedding=query.get("embedding"),
                    limit=query.get("limit", 5),
                    project=message.get("project") or query.get("project"),
                    include_context=bool(query.get("include_context", False)),
                    max_context_chars=query.get("max_context_chars"),
                )

            if action == "get_related_docs":
                query = message.get("query") or {}
                return await self._rag_pipeline.get_related_docs(
                    document_id=query.get("document_id"),
                    query_text=query.get("text") or query.get("query"),
                    limit=query.get("limit", 5),
                    project=message.get("project") or query.get("project"),
                    include_context=bool(query.get("include_context", False)),
                    max_context_chars=query.get("max_context_chars"),
                )

            if action == "discover_skills":
                repo = message.get("repo", "numman-ali/openskills")
                base_path = message.get("path", "skills")
                branch = message.get("branch", "main")
                limit = int(message.get("limit", 25))
                skills = await self.discover_remote_skills(repo, base_path, branch, limit)
                return {"repo": repo, "branch": branch, "path": base_path, "skills": skills}

            if action == "import_skill":
                payload = {
                    "slug": message.get("slug"),
                    "url": message.get("url"),
                    "content": message.get("content"),
                    "managed_by": message.get("managed_by", "agent"),
                    "name": message.get("name"),
                    "source_path": message.get("source_path"),
                    "source_url": message.get("source_url"),
                }
                record = await self.import_skill(SkillImportRequest(**payload))
                return record.model_dump()

            if action == "list_skills":
                skills = await self.list_skills()
                return {"skills": [skill.model_dump() for skill in skills]}

            if action == "get_skill":
                slug = message.get("slug")
                if not slug:
                    raise ValueError("Missing slug for get_skill action")
                skill = await self.get_skill(slug)
                if not skill:
                    raise ValueError(f"Skill not found: {slug}")
                return skill.model_dump()

            raise ValueError(f"Unsupported action: {action}")

    async def _connection_handler(self, websocket) -> None:
        async for raw_message in websocket:
            try:
                payload = json.loads(raw_message)
                response = await self.handle_message(payload)
            except Exception as exc:  # noqa: BLE001
                LOGGER.exception("Failed to process message")
                response = {"error": str(exc)}
            await websocket.send(json.dumps(response))

    async def _run_websocket(self, stop_event: asyncio.Event) -> None:
        async with serve(self._connection_handler, self.settings.server_host, self.settings.server_port):
            LOGGER.info("WebSocket server listening on %s:%s", self.settings.server_host, self.settings.server_port)
            await stop_event.wait()

    async def serve(self) -> None:
        await self.startup()
        stop_event = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop_event.set)

        self._monitor_task = asyncio.create_task(self._monitoring.start())
        websocket_task = asyncio.create_task(self._run_websocket(stop_event))

        await stop_event.wait()
        await self._monitoring.stop()
        await websocket_task
        if self._monitor_task:
            await self._monitor_task
        await self.shutdown()


async def self_test(settings: Settings) -> int:
    server = MCPServer(settings)
    await server.startup()
    try:
        tools = await server._tool_registry.get_tools(settings.default_tool_mode)
        LOGGER.info("Loaded %d tools for verification", len(tools))
        health = await server.health_status()
        LOGGER.info("Health check response: %s", health)
        try:
            await server._sandbox.run(["python3", "-c", "print('sandbox-ok')"], timeout=5)
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("Sandbox check failed: %s", exc)
    finally:
        await server.shutdown()
    return 0


def configure_logging(settings: Settings) -> None:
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

    file_handler = RotatingFileHandler(
        settings.log_file,
        maxBytes=settings.log_max_bytes,
        backupCount=settings.log_backup_count,
    )
    file_handler.setFormatter(formatter)

    console = logging.StreamHandler()
    console.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(settings.log_level)
    root.handlers.clear()
    root.addHandler(file_handler)
    root.addHandler(console)

    for logger_name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        target_logger = logging.getLogger(logger_name)
        target_logger.handlers.clear()
        target_logger.propagate = True

    structlog.configure(
        processors=pre_chain + [structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, help="Path to config YAML file")
    parser.add_argument("--mode", help="Override default tool discovery mode")
    parser.add_argument("--self-test", action="store_true")
    # Task 3.3.3 — systemd-timer compatible GC entrypoint
    parser.add_argument(
        "--gc",
        action="store_true",
        help="Run a GC pass (deletes stale never-accessed vectors) and exit.",
    )
    parser.add_argument(
        "--gc-dry-run",
        action="store_true",
        help="Run GC in dry-run mode (log candidates, no deletions) and exit.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    settings = load_settings(args.config)
    if args.mode:
        settings.default_tool_mode = args.mode
    configure_logging(settings)
    configure_tracing()

    if args.self_test:
        return asyncio.run(self_test(settings))

    # Task 3.3.3 — systemd-timer compatible GC entrypoints
    if args.gc or args.gc_dry_run:
        dry_run = args.gc_dry_run and not args.gc
        server = MCPServer(settings)

        async def _run_gc() -> int:
            try:
                result = await server.run_gc_pass(dry_run=dry_run)
                LOGGER.info("GC result: %s", result)
                return 0
            except Exception:  # noqa: BLE001
                LOGGER.exception("GC run failed")
                return 1

        return asyncio.run(_run_gc())

    server = MCPServer(settings)
    try:
        asyncio.run(server.serve())
    except KeyboardInterrupt:
        LOGGER.info("Interrupted by user")
    return 0


if __name__ == "__main__":
    sys.exit(main())
