"""
Observability Stack & Distributed Trace API Routes.

Probes the live local observability/workflow plane (Grafana, Tempo, Temporal UI,
OTel Collector, LiteLLM, NATS JetStream) and normalizes recent Tempo traces for
the dashboard Observe tab.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

from fastapi import APIRouter, HTTPException, Query

from api.config.service_endpoints import (
    GRAFANA_URL,
    HYBRID_COORDINATOR_URL,
    OTEL_COLLECTOR_HEALTH_URL,
    QDRANT_URL,
)

logger = logging.getLogger(__name__)

router = APIRouter()

_PROBE_TIMEOUT_SECONDS = float(os.getenv("OBSERVABILITY_PROBE_TIMEOUT_SECONDS", "2.0"))
_TRACE_DETAIL_TIMEOUT_SECONDS = float(os.getenv("OBSERVABILITY_TRACE_TIMEOUT_SECONDS", "2.5"))
_HEX_TRACE_RE = re.compile(r"^[0-9a-fA-F]{16,64}$")
_STRICT_TRACE_ID_RE = re.compile(r"^[0-9a-fA-F]{16,32}$")
_SAFE_ATTR_EXACT = frozenset(
    {
        "http.method",
        "http.status_code",
        "http.target",
        "http.route",
        "http.url",
        "url.path",
        "url.scheme",
        "server.address",
        "server.port",
        "rpc.system",
        "rpc.method",
        "rpc.service",
        "db.system",
        "db.name",
        "db.operation",
        "messaging.system",
        "messaging.destination.name",
        "messaging.operation",
        "net.peer.name",
        "code.function",
        "otel.status_code",
        "error.type",
        "exception.type",
        "exception.message",
        "workflow.id",
        "workflow.run_id",
        "stage",
        "model",
        "provider",
    }
)
_SAFE_ATTR_PREFIXES = (
    "gen_ai.",
    "http.",
    "url.",
    "db.",
    "rpc.",
    "messaging.",
    "llm.",
    "agent.",
    "workflow.",
    "ai.",
)
_SENSITIVE_ATTR_TOKENS = (
    "authorization",
    "cookie",
    "token",
    "secret",
    "password",
    "api_key",
    "apikey",
    "credential",
    "bearer",
)


def _parse_port(env_key: str, default: int) -> int:
    raw = os.getenv(env_key, "").strip()
    if raw.isdigit():
        return int(raw)
    if raw:
        try:
            parsed = urlparse(raw)
            if parsed.port:
                return int(parsed.port)
        except ValueError:
            pass
        match = re.search(r":(\d+)$", raw)
        if match:
            return int(match.group(1))
    return default


def _obs_host() -> str:
    host = os.getenv("OBSERVABILITY_HOST", "").strip()
    if host:
        return host
    svc_host = os.getenv("SERVICE_HOST", "127.0.0.1").strip()
    return "127.0.0.1" if svc_host in {"", "localhost"} else svc_host


def _service_urls() -> dict[str, dict[str, str]]:
    host = _obs_host()
    grafana_base = os.getenv("GRAFANA_URL", GRAFANA_URL).rstrip("/")
    tempo_port = _parse_port("TEMPO_PORT", 3200)
    tempo_base = os.getenv("TEMPO_URL", f"http://{host}:{tempo_port}").rstrip("/")
    temporal_port = _parse_port("TEMPORAL_UI_PORT", 8233)
    temporal_base = os.getenv("TEMPORAL_UI_URL", f"http://{host}:{temporal_port}").rstrip("/")
    otel_base = os.getenv("OTEL_COLLECTOR_HEALTH_URL", OTEL_COLLECTOR_HEALTH_URL).rstrip("/")
    litellm_port = _parse_port("LITELLM_PORT", 4000)
    litellm_base = os.getenv("LITELLM_URL", f"http://{host}:{litellm_port}").rstrip("/")
    nats_port = _parse_port("NATS_MONITOR_PORT", 8222)
    nats_base = os.getenv("NATS_MONITOR_URL", f"http://{host}:{nats_port}").rstrip("/")

    return {
        "grafana": {
            "label": "Grafana",
            "url": grafana_base,
            "probe_url": f"{grafana_base}/api/health",
        },
        "tempo": {
            "label": "Tempo Traces",
            "url": f"{tempo_base}/api/search?limit=15",
            "base_url": tempo_base,
            "probe_url": f"{tempo_base}/ready",
        },
        "temporal_ui": {
            "label": "Temporal Workflows",
            "url": temporal_base,
            "probe_url": temporal_base,
        },
        "otel_collector": {
            "label": "OTel Collector",
            "url": otel_base,
            "probe_url": otel_base,
        },
        "litellm": {
            "label": "LiteLLM",
            "url": litellm_base,
            "probe_url": f"{litellm_base}/health/liveliness",
        },
        "nats": {
            "label": "NATS JetStream",
            "url": f"{nats_base}/varz",
            "probe_url": f"{nats_base}/varz",
        },
    }


def _ensure_http_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError(f"unsupported URL scheme: {parsed.scheme!r}")
    return url


def _probe_http_sync(service_id: str, meta: dict[str, str], timeout: float) -> dict[str, Any]:
    probe_url = _ensure_http_url(meta["probe_url"])
    started = time.perf_counter()
    http_status: int | None = None
    error: str | None = None
    status = "unavailable"

    try:
        req = Request(probe_url, method="GET", headers={"Accept": "application/json, text/plain, */*"})  # noqa: S310
        with urlopen(req, timeout=timeout) as resp:  # noqa: S310
            http_status = int(getattr(resp, "status", 200) or 200)
            status = "healthy" if 200 <= http_status < 400 else "degraded"
    except HTTPError as exc:
        http_status = int(exc.code)
        status = "degraded" if 400 <= http_status < 500 else "unavailable"
        error = f"HTTP {http_status}"
    except (URLError, TimeoutError, OSError) as exc:
        error = str(getattr(exc, "reason", exc))

    latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
    return {
        "id": service_id,
        "label": meta["label"],
        "status": status,
        "http_status": http_status,
        "latency_ms": latency_ms,
        "url": meta["url"],
        "probe_url": probe_url,
        "error": error,
    }


def _build_grafana_explore_url(grafana_base: str, trace_id: str) -> str:
    left_payload = json.dumps(
        {
            "queries": [
                {
                    "query": trace_id,
                    "queryType": "traceql",
                    "datasource": {"type": "tempo"},
                }
            ]
        },
        separators=(",", ":"),
    )
    return f"{grafana_base}/explore?left={quote(left_payload, safe='')}"


def _fetch_tempo_traces_sync(tempo_base: str, grafana_base: str, limit: int, timeout: float) -> dict[str, Any]:
    search_url = _ensure_http_url(f"{tempo_base}/api/search?limit={limit}")
    req = Request(search_url, method="GET", headers={"Accept": "application/json"})  # noqa: S310
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310
        payload = json.loads(resp.read().decode("utf-8"))

    raw_traces = payload.get("traces", []) if isinstance(payload, dict) else []
    normalized: list[dict[str, Any]] = []
    for item in raw_traces:
        if not isinstance(item, dict):
            continue
        trace_id = str(item.get("traceID") or item.get("trace_id") or "").strip()
        if not trace_id or not _HEX_TRACE_RE.match(trace_id):
            continue
        duration_raw = item.get("durationMs", item.get("duration_ms", 0))
        try:
            duration_ms = int(duration_raw) if duration_raw is not None else 0
        except (TypeError, ValueError):
            duration_ms = 0
        normalized.append(
            {
                "trace_id": trace_id,
                "root_service": str(item.get("rootServiceName") or item.get("root_service") or "unknown"),
                "root_name": str(item.get("rootTraceName") or item.get("root_name") or "unknown"),
                "duration_ms": duration_ms,
                "start_time_unix_nano": str(
                    item.get("startTimeUnixNano") or item.get("start_time_unix_nano") or ""
                ),
                "tempo_url": f"{tempo_base}/api/traces/{trace_id}",
                "grafana_explore_url": _build_grafana_explore_url(grafana_base, trace_id),
            }
        )

    return {
        "status": "ok",
        "source": "tempo",
        "tempo_url": tempo_base,
        "grafana_url": grafana_base,
        "count": len(normalized),
        "traces": normalized,
        "fetched_at": datetime.now(UTC).isoformat(),
    }


@router.get("/observability/stack")
async def get_observability_stack() -> dict[str, Any]:
    """Probe live status, latency, and clickable URLs for the observability & workflow stack."""
    urls = _service_urls()
    results = await asyncio.gather(
        *(
            asyncio.to_thread(_probe_http_sync, service_id, meta, _PROBE_TIMEOUT_SECONDS)
            for service_id, meta in urls.items()
        )
    )
    services = {item["id"]: item for item in results}
    healthy_count = sum(1 for item in results if item["status"] == "healthy")
    total_count = len(results)
    if healthy_count == total_count:
        overall = "healthy"
    elif healthy_count > 0:
        overall = "degraded"
    else:
        overall = "unavailable"

    return {
        "status": overall,
        "healthy_count": healthy_count,
        "total_count": total_count,
        "checked_at": datetime.now(UTC).isoformat(),
        "services": services,
    }


@router.get("/observability/traces")
async def get_recent_traces(
    limit: int = Query(default=15, ge=1, le=100),
) -> dict[str, Any]:
    """Query Grafana Tempo for recent distributed OTel traces with graceful fallback."""
    urls = _service_urls()
    tempo_base = urls["tempo"]["base_url"]
    grafana_base = urls["grafana"]["url"]
    try:
        return await asyncio.to_thread(
            _fetch_tempo_traces_sync,
            tempo_base,
            grafana_base,
            limit,
            _PROBE_TIMEOUT_SECONDS,
        )
    except Exception as exc:
        logger.warning("Tempo trace query failed (%s): %s", tempo_base, exc)
        return {
            "status": "unavailable",
            "source": "tempo",
            "tempo_url": tempo_base,
            "grafana_url": grafana_base,
            "count": 0,
            "traces": [],
            "error": "tempo_unavailable",
            "fetched_at": datetime.now(UTC).isoformat(),
        }


def _decode_otel_id(raw: Any, expected_hex_len: int = 16) -> str:
    """Decode an OTLP span/trace ID that may be either hex or base64-encoded."""
    if raw is None:
        return ""
    text = str(raw).strip()
    if not text:
        return ""
    if re.fullmatch(r"[0-9a-fA-F]+", text) and len(text) >= expected_hex_len:
        return text.lower()
    try:
        decoded = base64.b64decode(text, validate=True)
        if decoded:
            return decoded.hex()
    except ValueError as exc:
        logger.debug("OTel ID base64 decode fallback: %s", exc)
    cleaned = re.sub(r"[^0-9a-fA-F]", "", text)
    return cleaned.lower() if cleaned else text


def _extract_otel_value(val: Any) -> str | None:
    if not isinstance(val, dict):
        if val is None:
            return None
        return str(val)[:200]
    if "stringValue" in val:
        return str(val["stringValue"])[:200]
    if "intValue" in val:
        return str(val["intValue"])
    if "doubleValue" in val:
        return str(val["doubleValue"])
    if "boolValue" in val:
        return "true" if val["boolValue"] else "false"
    if "arrayValue" in val and isinstance(val["arrayValue"], dict):
        items = val["arrayValue"].get("values", [])
        if isinstance(items, list):
            parts = [p for p in (_extract_otel_value(item) for item in items[:6]) if p is not None]
            return ", ".join(parts)[:200]
    return None


def _is_safe_attr_key(key: str) -> bool:
    low = key.lower()
    if any(tok in low for tok in _SENSITIVE_ATTR_TOKENS):
        return False
    return low in _SAFE_ATTR_EXACT or low.startswith(_SAFE_ATTR_PREFIXES)


def _extract_safe_attributes(attrs: Any, limit: int = 16) -> dict[str, str]:
    result: dict[str, str] = {}
    if not isinstance(attrs, list):
        return result
    for entry in attrs:
        if len(result) >= limit:
            break
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("key") or "").strip()
        if not key or not _is_safe_attr_key(key):
            continue
        val = _extract_otel_value(entry.get("value"))
        if val is not None:
            result[key] = val
    return result


def _normalize_span_status(raw_status: Any, attrs: dict[str, str]) -> str:
    if isinstance(raw_status, dict):
        code = raw_status.get("code")
        if code in (2, "2", "STATUS_CODE_ERROR", "ERROR", "error"):
            return "error"
        if code in (1, "1", "STATUS_CODE_OK", "OK", "ok"):
            return "ok"
    http_code = attrs.get("http.status_code")
    if http_code and http_code.isdigit() and int(http_code) >= 500:
        return "error"
    return "unset"


def _parse_int_ns(raw: Any) -> int:
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return 0


def _parse_otlp_trace(payload: dict[str, Any], trace_id: str, tempo_base: str, grafana_base: str) -> dict[str, Any]:
    raw_spans: list[dict[str, Any]] = []
    batches = payload.get("batches", []) if isinstance(payload, dict) else []
    if not isinstance(batches, list):
        batches = []

    for batch in batches:
        if not isinstance(batch, dict):
            continue
        resource = batch.get("resource") if isinstance(batch.get("resource"), dict) else {}
        res_attrs = resource.get("attributes", []) if isinstance(resource, dict) else []
        service_name = "unknown"
        if isinstance(res_attrs, list):
            for entry in res_attrs:
                if isinstance(entry, dict) and entry.get("key") == "service.name":
                    val = _extract_otel_value(entry.get("value"))
                    if val:
                        service_name = val
                        break

        scope_list = batch.get("scopeSpans") or batch.get("instrumentationLibrarySpans") or []
        if not isinstance(scope_list, list):
            continue
        for scope in scope_list:
            if not isinstance(scope, dict):
                continue
            spans = scope.get("spans", [])
            if not isinstance(spans, list):
                continue
            for sp in spans:
                if not isinstance(sp, dict):
                    continue
                span_id = _decode_otel_id(sp.get("spanId"), expected_hex_len=16)
                parent_span_id = _decode_otel_id(sp.get("parentSpanId"), expected_hex_len=16)
                start_ns = _parse_int_ns(sp.get("startTimeUnixNano"))
                end_ns = _parse_int_ns(sp.get("endTimeUnixNano"))
                if end_ns < start_ns:
                    end_ns = start_ns
                safe_attrs = _extract_safe_attributes(sp.get("attributes"))
                raw_spans.append(
                    {
                        "span_id": span_id or f"span-{len(raw_spans)}",
                        "parent_span_id": parent_span_id,
                        "service": service_name,
                        "name": str(sp.get("name") or "unnamed")[:180],
                        "status": _normalize_span_status(sp.get("status"), safe_attrs),
                        "attributes": safe_attrs,
                        "_start_ns": start_ns,
                        "_end_ns": end_ns,
                    }
                )

    if not raw_spans:
        return {
            "status": "ok",
            "source": "tempo",
            "trace_id": trace_id,
            "trace_start_ns": 0,
            "total_duration_ms": 0.0,
            "span_count": 0,
            "services": [],
            "grafana_explore_url": _build_grafana_explore_url(grafana_base, trace_id),
            "tempo_url": f"{tempo_base}/api/traces/{trace_id}",
            "spans": [],
            "fetched_at": datetime.now(UTC).isoformat(),
        }

    valid_starts = [s["_start_ns"] for s in raw_spans if s["_start_ns"] > 0]
    trace_start_ns = min(valid_starts) if valid_starts else 0
    trace_end_ns = max(s["_end_ns"] for s in raw_spans)
    total_ns = max(trace_end_ns - trace_start_ns, 1)
    total_duration_ms = round(max(trace_end_ns - trace_start_ns, 0) / 1_000_000.0, 2)

    by_id: dict[str, dict[str, Any]] = {}
    children_map: dict[str, list[dict[str, Any]]] = {}
    for sp in raw_spans:
        by_id[sp["span_id"]] = sp

    roots: list[dict[str, Any]] = []
    for sp in raw_spans:
        pid = sp["parent_span_id"]
        if pid and pid in by_id and pid != sp["span_id"]:
            children_map.setdefault(pid, []).append(sp)
        else:
            roots.append(sp)

    roots.sort(key=lambda s: (s["_start_ns"], s["name"]))
    for ch_list in children_map.values():
        ch_list.sort(key=lambda s: (s["_start_ns"], s["name"]))

    ordered: list[dict[str, Any]] = []
    visited: set[str] = set()

    def _walk(node: dict[str, Any], depth: int) -> None:
        sid = node["span_id"]
        if sid in visited:
            return
        visited.add(sid)
        start_ns = node["_start_ns"]
        end_ns = node["_end_ns"]
        offset_ns = max(start_ns - trace_start_ns, 0) if trace_start_ns else 0
        dur_ns = max(end_ns - start_ns, 0)
        pct_left = round(max(0.0, min(100.0, (offset_ns / total_ns) * 100.0)), 2)
        raw_pct_width = (dur_ns / total_ns) * 100.0
        pct_width = round(max(0.8, min(100.0 - pct_left, raw_pct_width)), 2)

        ordered.append(
            {
                "span_id": sid,
                "parent_span_id": node["parent_span_id"],
                "depth": depth,
                "service": node["service"],
                "name": node["name"],
                "start_offset_ms": round(offset_ns / 1_000_000.0, 2),
                "duration_ms": round(dur_ns / 1_000_000.0, 2),
                "pct_left": pct_left,
                "pct_width": pct_width,
                "status": node["status"],
                "attributes": node["attributes"],
            }
        )
        for child in children_map.get(sid, []):
            _walk(child, depth + 1)

    for root in roots:
        _walk(root, 0)
    for sp in raw_spans:
        if sp["span_id"] not in visited:
            _walk(sp, 0)

    services = sorted({sp["service"] for sp in ordered})
    return {
        "status": "ok",
        "source": "tempo",
        "trace_id": trace_id,
        "trace_start_ns": trace_start_ns,
        "total_duration_ms": total_duration_ms,
        "span_count": len(ordered),
        "services": services,
        "grafana_explore_url": _build_grafana_explore_url(grafana_base, trace_id),
        "tempo_url": f"{tempo_base}/api/traces/{trace_id}",
        "spans": ordered,
        "fetched_at": datetime.now(UTC).isoformat(),
    }


def _fetch_tempo_trace_detail_sync(
    tempo_base: str, grafana_base: str, trace_id: str, timeout: float
) -> dict[str, Any]:
    url = _ensure_http_url(f"{tempo_base}/api/traces/{trace_id}")
    req = Request(url, method="GET", headers={"Accept": "application/json"})  # noqa: S310
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310
        payload = json.loads(resp.read().decode("utf-8"))
    return _parse_otlp_trace(payload, trace_id, tempo_base, grafana_base)


def _fetch_nats_varz_sync(nats_varz_url: str, timeout: float) -> dict[str, Any]:
    try:
        url = _ensure_http_url(nats_varz_url)
        req = Request(url, method="GET", headers={"Accept": "application/json"})  # noqa: S310
        with urlopen(req, timeout=timeout) as resp:  # noqa: S310
            data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("unexpected /varz payload")
        return {
            "status": "healthy",
            "in_msgs": int(data.get("in_msgs", 0) or 0),
            "out_msgs": int(data.get("out_msgs", 0) or 0),
            "in_bytes": int(data.get("in_bytes", 0) or 0),
            "out_bytes": int(data.get("out_bytes", 0) or 0),
            "connections": int(data.get("connections", 0) or 0),
            "subscriptions": int(data.get("subscriptions", 0) or 0),
            "uptime": str(data.get("uptime") or ""),
        }
    except Exception as exc:
        return {
            "status": "unavailable",
            "in_msgs": 0,
            "out_msgs": 0,
            "in_bytes": 0,
            "out_bytes": 0,
            "connections": 0,
            "subscriptions": 0,
            "uptime": "",
            "error": str(exc),
        }


def _derive_workflow_stages(root_service: str, root_name: str, duration_ms: int) -> list[dict[str, Any]]:
    svc = root_service.lower()
    op = root_name.lower()
    is_slow = duration_ms >= 2000

    hits_model = any(tok in svc or tok in op for tok in ("litellm", "llama", "model", "chat", "completion", "infer", "embed"))
    hits_storage = any(tok in svc or tok in op for tok in ("aidb", "qdrant", "redis", "postgres", "memory", "vector", "query", "search", "tool", "rag", "events"))
    hits_coord = any(tok in svc or tok in op for tok in ("hybrid", "coordinator", "temporal", "workflow", "agent", "switchboard")) or not (hits_model or hits_storage)

    ingress_ms = round(max(0.2, duration_ms * 0.08), 2)
    response_ms = round(max(0.2, duration_ms * 0.07), 2)
    remaining = max(0.0, duration_ms - ingress_ms - response_ms)

    active_middle = sum([1 if hits_coord else 0, 1 if hits_model else 0, 1 if hits_storage else 0]) or 1
    coord_ms = round(remaining * (0.55 if active_middle > 1 else 1.0), 2) if hits_coord else 0.0
    model_ms = round(remaining * (0.45 if hits_coord else 1.0), 2) if hits_model else 0.0
    storage_ms = round(max(0.0, remaining - coord_ms - model_ms), 2) if hits_storage else 0.0

    return [
        {
            "id": "ingress",
            "label": "Ingress",
            "status": "completed",
            "duration_ms": ingress_ms,
            "detail": root_name[:60],
        },
        {
            "id": "coordinator",
            "label": "Coordinator",
            "status": "slow" if (hits_coord and is_slow) else ("active" if hits_coord else "idle"),
            "duration_ms": coord_ms,
            "detail": root_service if hits_coord else "bypassed",
        },
        {
            "id": "model",
            "label": "LiteLLM / Model",
            "status": "slow" if (hits_model and is_slow) else ("active" if hits_model else "idle"),
            "duration_ms": model_ms,
            "detail": "inference" if hits_model else "no llm hop",
        },
        {
            "id": "storage",
            "label": "Storage / Tool",
            "status": "slow" if (hits_storage and is_slow) else ("active" if hits_storage else "idle"),
            "duration_ms": storage_ms,
            "detail": "aidb / qdrant / tool" if hits_storage else "no storage hop",
        },
        {
            "id": "response",
            "label": "Response",
            "status": "slow" if is_slow else "completed",
            "duration_ms": response_ms,
            "detail": f"{duration_ms}ms total",
        },
    ]


@router.get("/observability/traces/{trace_id}")
async def get_trace_detail(trace_id: str) -> dict[str, Any]:
    """Fetch and normalize a single OTLP trace from Tempo for the inline span waterfall."""
    clean_id = trace_id.strip()
    if not _STRICT_TRACE_ID_RE.fullmatch(clean_id):
        raise HTTPException(
            status_code=400,
            detail="Invalid trace_id format; expected 16-32 hexadecimal characters.",
        )

    urls = _service_urls()
    tempo_base = urls["tempo"]["base_url"]
    grafana_base = urls["grafana"]["url"]
    try:
        return await asyncio.to_thread(
            _fetch_tempo_trace_detail_sync,
            tempo_base,
            grafana_base,
            clean_id,
            _TRACE_DETAIL_TIMEOUT_SECONDS,
        )
    except HTTPError as exc:
        logger.warning("Tempo trace detail HTTP %s for %s", exc.code, clean_id)
        return {
            "status": "not_found" if exc.code == 404 else "unavailable",
            "source": "tempo",
            "trace_id": clean_id,
            "trace_start_ns": 0,
            "total_duration_ms": 0.0,
            "span_count": 0,
            "services": [],
            "grafana_explore_url": _build_grafana_explore_url(grafana_base, clean_id),
            "tempo_url": f"{tempo_base}/api/traces/{clean_id}",
            "spans": [],
            "error": f"Tempo returned HTTP {exc.code}",
            "fetched_at": datetime.now(UTC).isoformat(),
        }
    except Exception as exc:
        logger.warning("Tempo trace detail query failed (%s): %s", clean_id, exc)
        return {
            "status": "unavailable",
            "source": "tempo",
            "trace_id": clean_id,
            "trace_start_ns": 0,
            "total_duration_ms": 0.0,
            "span_count": 0,
            "services": [],
            "grafana_explore_url": _build_grafana_explore_url(grafana_base, clean_id),
            "tempo_url": f"{tempo_base}/api/traces/{clean_id}",
            "spans": [],
            "error": "tempo_unavailable",
            "fetched_at": datetime.now(UTC).isoformat(),
        }


@router.get("/observability/workflows/live")
async def get_live_workflow_traces() -> dict[str, Any]:
    """Combine recent Tempo traces, live NATS message counters, and workflow subsystem health."""
    urls = _service_urls()
    tempo_base = urls["tempo"]["base_url"]
    grafana_base = urls["grafana"]["url"]
    nats_varz_url = urls["nats"]["probe_url"]

    hybrid_base = os.getenv("HYBRID_COORDINATOR_URL", HYBRID_COORDINATOR_URL).rstrip("/")  # contract: D01
    qdrant_base = os.getenv("QDRANT_URL", QDRANT_URL).rstrip("/")

    subsystem_targets: dict[str, dict[str, str]] = {
        "hybrid-coordinator": {
            "label": "Hybrid Coordinator",
            "url": hybrid_base,
            "probe_url": f"{hybrid_base}/health",
        },
        "ai-litellm": urls["litellm"],
        "ai-temporal": urls["temporal_ui"],
        "qdrant": {
            "label": "Qdrant",
            "url": qdrant_base,
            "probe_url": f"{qdrant_base}/readyz",
        },
        "ai-otel-collector": urls["otel_collector"],
    }

    traces_task = asyncio.to_thread(
        _fetch_tempo_traces_sync, tempo_base, grafana_base, 12, _PROBE_TIMEOUT_SECONDS
    )
    nats_task = asyncio.to_thread(_fetch_nats_varz_sync, nats_varz_url, _PROBE_TIMEOUT_SECONDS)
    subsystem_tasks = [
        asyncio.to_thread(_probe_http_sync, sid, meta, _PROBE_TIMEOUT_SECONDS)
        for sid, meta in subsystem_targets.items()
    ]

    results = await asyncio.gather(
        traces_task, nats_task, *subsystem_tasks, return_exceptions=True
    )

    traces_raw = results[0]
    nats_info = (
        results[1]
        if isinstance(results[1], dict)
        else {"status": "unavailable", "in_msgs": 0, "out_msgs": 0, "error": str(results[1])}
    )

    subsystems: dict[str, dict[str, Any]] = {}
    for item in results[2:]:
        if isinstance(item, dict) and "id" in item:
            subsystems[item["id"]] = item

    trace_error: str | None = None
    raw_traces: list[dict[str, Any]] = []
    if isinstance(traces_raw, dict):
        raw_traces = traces_raw.get("traces", [])
    elif isinstance(traces_raw, Exception):
        trace_error = str(traces_raw)
        logger.warning("Live workflow trace search failed: %s", trace_error)

    runs: list[dict[str, Any]] = []
    stage_counters = {
        "ingress": 0,
        "coordinator": 0,
        "model": 0,
        "storage": 0,
        "response": 0,
    }

    for tr in raw_traces:
        trace_id = str(tr.get("trace_id") or "").strip()
        if not trace_id:
            continue
        root_service = str(tr.get("root_service") or "unknown")
        root_name = str(tr.get("root_name") or "unknown")
        duration_ms = int(tr.get("duration_ms") or 0)
        stages = _derive_workflow_stages(root_service, root_name, duration_ms)
        for st in stages:
            if st["status"] in ("active", "completed", "slow", "error"):
                stage_counters[st["id"]] = stage_counters.get(st["id"], 0) + 1
        runs.append(
            {
                "run_id": f"wf-{trace_id[:12]}",
                "trace_id": trace_id,
                "root_service": root_service,
                "root_name": root_name,
                "duration_ms": duration_ms,
                "start_time_unix_nano": str(tr.get("start_time_unix_nano") or ""),
                "status": "slow" if duration_ms >= 2000 else "ok",
                "stages": stages,
                "tempo_url": tr.get("tempo_url") or f"{tempo_base}/api/traces/{trace_id}",
                "grafana_explore_url": tr.get("grafana_explore_url")
                or _build_grafana_explore_url(grafana_base, trace_id),
            }
        )

    healthy_subsystems = sum(1 for s in subsystems.values() if s.get("status") == "healthy")
    if not trace_error and nats_info.get("status") == "healthy":
        overall = "ok"
    elif not trace_error or healthy_subsystems > 0:
        overall = "degraded"
    else:
        overall = "unavailable"

    return {
        "status": overall,
        "source": "tempo+nats",
        "fetched_at": datetime.now(UTC).isoformat(),
        "nats": nats_info,
        "subsystems": subsystems,
        "stage_counters": stage_counters,
        "count": len(runs),
        "runs": runs,
        "error": trace_error,
    }


def _is_nix_store_path(path: Path) -> bool:
    raw = str(path)
    return raw == "/nix/store" or raw.startswith("/nix/store/")


def _resolve_causal_repo_root() -> Path:
    """Resolve repo root for causal context packets, preferring REPO_ROOT over /nix/store."""
    env_root = os.environ.get("REPO_ROOT", "").strip()
    if env_root:
        env_path = Path(env_root).resolve()
        if env_path.is_dir() and not _is_nix_store_path(env_path):
            return env_path

    try:
        cwd = Path.cwd().resolve()
    except OSError:
        cwd = None
    if cwd is not None:
        for candidate in (cwd, *cwd.parents):
            if _is_nix_store_path(candidate):
                continue
            if (candidate / ".git").exists() or (candidate / "config" / "ci-checks.json").is_file():
                return candidate

    parents = Path(__file__).resolve().parents
    return parents[4] if len(parents) > 4 else parents[-1]


def _load_causal_context_module():
    repo_root = _resolve_causal_repo_root()
    fallback_parents = Path(__file__).resolve().parents
    fallback_root = fallback_parents[4] if len(fallback_parents) > 4 else fallback_parents[-1]
    for lib_dir in (repo_root / "scripts" / "ai" / "lib", fallback_root / "scripts" / "ai" / "lib"):
        if lib_dir.is_dir() and str(lib_dir) not in sys.path:
            sys.path.insert(0, str(lib_dir))
            break
    import causal_context  # type: ignore

    return causal_context, repo_root


@router.get("/observability/causal-packet")
async def get_causal_context_packet(
    task: str = Query(..., min_length=1, max_length=1000, description="Task description"),
    files: str | None = Query(
        default=None,
        max_length=2000,
        description="Comma-separated repo-relative file paths",
    ),
    max_tokens: int = Query(default=2000, ge=64, le=2000),
) -> dict[str, Any]:
    """Build a strictly token-bounded Unified Causal Context Packet (read-only)."""
    raw_files: list[str] = [p.strip() for p in files.split(",") if p.strip()] if files else []
    try:
        causal_context, repo_root = _load_causal_context_module()
        # Validate file paths before running packet assembly so traversal returns 400
        validated_files = causal_context.validate_repo_files(raw_files, repo_root)
    except ValueError as err:
        raise HTTPException(status_code=400, detail="Invalid file path parameter") from err
    except Exception as err:
        logger.exception("Failed to initialize causal context module")
        raise HTTPException(status_code=500, detail="Causal context service unavailable") from err

    try:
        packet = await asyncio.to_thread(
            causal_context.build_causal_context_packet,
            task,
            validated_files,
            max_tokens=max_tokens,
            repo_root=repo_root,
        )
    except ValueError as err:
        raise HTTPException(status_code=400, detail="Invalid causal context request") from err
    except Exception as err:
        logger.exception("Failed to assemble causal context packet")
        raise HTTPException(status_code=500, detail="Failed to assemble causal context packet") from err

    return packet
