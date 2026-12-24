"""
telemetry/otel_genai.py — Live OpenTelemetry GenAI (`gen_ai.*`) OTLP/HTTP span emitter.

Emits standards-compliant OTLP/HTTP JSON spans (`POST /v1/traces`) carrying
official OpenTelemetry GenAI Semantic Convention attributes so Tempo and
Grafana index LLM/agent telemetry without requiring the full OTel SDK in
lightweight callers.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_OTLP_TIMEOUT_SECONDS = 1.5
_OTEL_SCOPE_NAME = "ouros.telemetry.otel_genai"
_OTEL_SCOPE_VERSION = "1.0.0"


def _fallback_build_genai_span_attributes(
    *,
    system: str = "litellm",
    model: str = "local-default",
    agent_name: str = "ouros",
    conversation_id: str = "",
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    operation: str = "chat",
) -> dict[str, Any]:
    """Local fallback matching shared.llm_config.build_genai_span_attributes."""
    attrs: dict[str, Any] = {
        "gen_ai.system": (system or "").strip() or "litellm",
        "gen_ai.operation.name": (operation or "").strip() or "chat",
        "gen_ai.request.model": (model or "").strip() or "local-default",
    }
    clean_agent = (agent_name or "").strip()
    if clean_agent:
        attrs["gen_ai.agent.name"] = clean_agent
    clean_conv = (conversation_id or "").strip()
    if clean_conv:
        attrs["gen_ai.conversation.id"] = clean_conv
    if input_tokens is not None:
        attrs["gen_ai.usage.input_tokens"] = int(input_tokens)
    if output_tokens is not None:
        attrs["gen_ai.usage.output_tokens"] = int(output_tokens)
    return attrs


def _load_build_genai_span_attributes():
    try:
        from shared.llm_config import build_genai_span_attributes as fn  # type: ignore[import-not-found]
        return fn
    except ImportError:
        mcp_servers_root = str(Path(__file__).resolve().parents[2])
        if mcp_servers_root not in sys.path:
            sys.path.insert(0, mcp_servers_root)
        try:
            from shared.llm_config import build_genai_span_attributes as fn  # type: ignore[import-not-found]
            return fn
        except ImportError:
            return _fallback_build_genai_span_attributes


build_genai_span_attributes = _load_build_genai_span_attributes()


def resolve_otlp_traces_endpoint(otlp_endpoint: str | None = None) -> str:
    """Resolve the OTLP/HTTP traces URL from explicit arg or environment."""
    if otlp_endpoint and otlp_endpoint.strip():
        endpoint = otlp_endpoint.strip()
        return endpoint if endpoint.endswith("/v1/traces") else f"{endpoint.rstrip('/')}/v1/traces"

    traces_env = os.environ.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "").strip()
    if traces_env:
        return traces_env

    base_env = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    if base_env:
        return base_env if base_env.endswith("/v1/traces") else f"{base_env.rstrip('/')}/v1/traces"

    port = os.environ.get("OTEL_OTLP_HTTP_PORT", "4318").strip() or "4318"
    return f"http://127.0.0.1:{port}/v1/traces"


def _to_otlp_any_value(value: Any) -> dict[str, Any]:
    """Encode a Python scalar into an OTLP JSON AnyValue object."""
    if isinstance(value, bool):
        return {"boolValue": value}
    if isinstance(value, int):
        # OTLP protobuf-JSON encodes int64 values as decimal strings.
        return {"intValue": str(value)}
    if isinstance(value, float):
        return {"doubleValue": value}
    return {"stringValue": str(value)}


def _encode_attributes(attrs: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {"key": str(k), "value": _to_otlp_any_value(v)}
        for k, v in attrs.items()
        if v is not None
    ]


def _normalize_hex_id(value: str | None, num_bytes: int) -> str:
    expected_len = num_bytes * 2
    if value:
        cleaned = value.strip().lower().replace("-", "")
        if len(cleaned) == expected_len:
            try:
                if int(cleaned, 16) != 0:
                    return cleaned
            except ValueError:
                pass
    return secrets.token_hex(num_bytes)


def _encode_status(status: str | None) -> dict[str, Any]:
    clean = (status or "ok").strip()
    if clean.lower() in {"ok", "success", "passed", ""}:
        return {"code": 1}
    return {"code": 2, "message": clean}


def build_genai_otlp_payload(
    *,
    operation: str,
    model: str,
    agent_name: str,
    conversation_id: str,
    duration_ms: float,
    input_tokens: int | None,
    output_tokens: int | None,
    status: str = "ok",
    system: str = "litellm",
    service_name: str | None = None,
    trace_id: str | None = None,
    span_id: str | None = None,
    parent_span_id: str | None = None,
    extra_attributes: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], str, str]:
    """Construct an OTLP/HTTP JSON ExportTraceServiceRequest payload for a GenAI span."""
    attrs = build_genai_span_attributes(
        system=system,
        model=model,
        agent_name=agent_name,
        conversation_id=conversation_id,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        operation=operation,
    )
    if extra_attributes:
        for key, value in extra_attributes.items():
            if value is not None:
                attrs[key] = value

    tid = _normalize_hex_id(trace_id, 16)
    sid = _normalize_hex_id(span_id, 8)
    end_ns = time.time_ns()
    dur_ns = int(max(0.0, float(duration_ms)) * 1_000_000)
    start_ns = max(0, end_ns - dur_ns)

    svc = (
        service_name
        or os.environ.get("OTEL_SERVICE_NAME")
        or "hybrid-coordinator"
    ).strip() or "hybrid-coordinator"

    span: dict[str, Any] = {
        "traceId": tid,
        "spanId": sid,
        "name": f"gen_ai.{attrs['gen_ai.operation.name']}",
        "kind": 3,  # SPAN_KIND_CLIENT
        "startTimeUnixNano": str(start_ns),
        "endTimeUnixNano": str(end_ns),
        "attributes": _encode_attributes(attrs),
        "status": _encode_status(status),
    }
    if parent_span_id:
        span["parentSpanId"] = _normalize_hex_id(parent_span_id, 8)

    resource_attrs = {
        "service.name": svc,
        "telemetry.sdk.name": "ouros-otel-genai",
        "telemetry.sdk.language": "python",
    }

    payload: dict[str, Any] = {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": _encode_attributes(resource_attrs),
                },
                "scopeSpans": [
                    {
                        "scope": {
                            "name": _OTEL_SCOPE_NAME,
                            "version": _OTEL_SCOPE_VERSION,
                        },
                        "spans": [span],
                    }
                ],
            }
        ]
    }
    return payload, attrs, tid, sid


def emit_genai_otlp_span(
    *,
    operation: str,
    model: str,
    agent_name: str,
    conversation_id: str,
    duration_ms: float,
    input_tokens: int | None,
    output_tokens: int | None,
    status: str = "ok",
    otlp_endpoint: str | None = None,
    system: str = "litellm",
    service_name: str | None = None,
    trace_id: str | None = None,
    span_id: str | None = None,
    parent_span_id: str | None = None,
    timeout_s: float = DEFAULT_OTLP_TIMEOUT_SECONDS,
    extra_attributes: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Emit a standards-compliant OTLP/HTTP JSON span with `gen_ai.*` attributes.

    Fail-safe: bounded by `timeout_s` (default 1.5s) and catches all transport
    errors so telemetry never blocks or crashes the caller.
    """
    endpoint = resolve_otlp_traces_endpoint(otlp_endpoint)
    payload, attrs, tid, sid = build_genai_otlp_payload(
        operation=operation,
        model=model,
        agent_name=agent_name,
        conversation_id=conversation_id,
        duration_ms=duration_ms,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        status=status,
        system=system,
        service_name=service_name,
        trace_id=trace_id,
        span_id=span_id,
        parent_span_id=parent_span_id,
        extra_attributes=extra_attributes,
    )

    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            http_status = int(getattr(resp, "status", resp.getcode()))
            return {
                "ok": 200 <= http_status < 300,
                "http_status": http_status,
                "trace_id": tid,
                "span_id": sid,
                "endpoint": endpoint,
                "attributes": attrs,
                "error": None,
            }
    except urllib.error.HTTPError as exc:
        logger.debug("OTLP GenAI span HTTP error (%s) for %s: %s", exc.code, endpoint, exc.reason)
        return {
            "ok": False,
            "http_status": int(exc.code),
            "trace_id": tid,
            "span_id": sid,
            "endpoint": endpoint,
            "attributes": attrs,
            "error": f"HTTP {exc.code}: {exc.reason}",
        }
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        logger.debug("OTLP GenAI span transport failure for %s: %s", endpoint, exc)
        return {
            "ok": False,
            "http_status": None,
            "trace_id": tid,
            "span_id": sid,
            "endpoint": endpoint,
            "attributes": attrs,
            "error": str(exc),
        }
    except Exception as exc:  # pragma: no cover - defensive fail-safe boundary
        logger.debug("Unexpected OTLP GenAI span failure for %s: %s", endpoint, exc)
        return {
            "ok": False,
            "http_status": None,
            "trace_id": tid,
            "span_id": sid,
            "endpoint": endpoint,
            "attributes": attrs,
            "error": str(exc),
        }


# ---------------------------------------------------------------------------
# OpenLineage + Learning-Attribution Sink Gate & Per-Model Experience Yield
# ---------------------------------------------------------------------------

OPENLINEAGE_SCHEMA_URL = "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent"
OPENLINEAGE_PRODUCER = "https://github.com/NixOS-Dev-Quick-Deploy/ouros-otel-genai"

_ATTRIBUTION_CLASSES = frozenset({
    "agent_error",
    "infrastructure_error",
    "infeasible",
    "cancelled",
    "unknown",
})

_SECRET_REDACTION_PATTERNS = (
    (r"(?i)(password|passwd|secret|token|api[_-]?key)\s*[=:]\s*\S+", r"\1=[REDACTED]"),
    (r"Bearer\s+[A-Za-z0-9._\-+/=]+", "Bearer [REDACTED]"),
    (r"sk-[A-Za-z0-9_\-]{12,}", "sk-[REDACTED]"),
)


def _redact_text(text: str) -> str:
    import re
    out = text
    for pattern, repl in _SECRET_REDACTION_PATTERNS:
        out = re.sub(pattern, repl, out)
    return out


def normalize_learning_attribution(attribution: Any) -> str:
    """Normalize an attribution label to the closed eligibility enum."""
    return attribution if isinstance(attribution, str) and attribution in _ATTRIBUTION_CLASSES else "unknown"


def evaluate_learning_sink_gate(
    *,
    outcome: str | None,
    attribution: Any = None,
    attribution_supplied: bool = False,
    user_feedback: int = 0,
    verified: bool = True,
    poisoned: bool = False,
) -> dict[str, Any]:
    """Fail-closed learning-sink eligibility gate (LA-2 / LA-3).

    Blocks poisoned, unverified, non-agent (`infrastructure_error`, `infeasible`,
    `cancelled`), and `unknown` observations from contaminating learning sinks
    (scoring, procedural memory, pattern extraction, fine-tuning datasets).
    """
    norm_attr = normalize_learning_attribution(attribution)
    if poisoned:
        return {
            "positive": False,
            "negative": False,
            "learning_eligible": False,
            "attribution": norm_attr,
            "reason": "blocked_poisoned_output",
        }
    if not verified:
        return {
            "positive": False,
            "negative": False,
            "learning_eligible": False,
            "attribution": norm_attr,
            "reason": "blocked_unverified_output",
        }

    positive_outcome = outcome in {"success", "partial"}
    try:
        negative_feedback = int(user_feedback) < 0
    except (TypeError, ValueError):
        negative_feedback = False

    positive = (not attribution_supplied) and positive_outcome
    negative = (
        attribution_supplied
        and norm_attr == "agent_error"
        and not positive_outcome
        and (outcome == "failure" or negative_feedback)
    )
    eligible = positive or negative
    reason = "eligible_positive" if positive else ("eligible_negative_agent_error" if negative else f"blocked_{norm_attr}")
    return {
        "positive": positive,
        "negative": negative,
        "learning_eligible": eligible,
        "attribution": norm_attr,
        "reason": reason,
    }


def build_openlineage_learning_event(
    *,
    run_id: str,
    job_name: str,
    model: str,
    model_version: str = "unknown",
    role: str = "implementer",
    outcome: str = "unknown",
    attribution: Any = None,
    attribution_supplied: bool = False,
    user_feedback: int = 0,
    verified: bool = True,
    poisoned: bool = False,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    author_run_ids: list[str] | None = None,
    reviewed_run_ids: list[str] | None = None,
    trace_id: str | None = None,
    span_id: str | None = None,
    namespace: str = "ouros.learning",
    target_sinks: list[str] | None = None,
) -> dict[str, Any]:
    """Build a standards-compliant OpenLineage RunEvent with GenAI attribution facets.

    When `evaluate_learning_sink_gate` denies eligibility, `outputs` is strictly empty (`[]`)
    so downstream consumers observe the raw run without admitting it to any learning sink.
    """
    import datetime

    gate = evaluate_learning_sink_gate(
        outcome=outcome,
        attribution=attribution,
        attribution_supplied=attribution_supplied,
        user_feedback=user_feedback,
        verified=verified,
        poisoned=poisoned,
    )
    event_type = "COMPLETE" if outcome in {"success", "partial"} else ("ABORT" if gate["attribution"] == "cancelled" else "FAIL")
    sinks = target_sinks or ["learning-feedback", "procedural-memory", "finetune-dataset"]
    outputs = (
        [{"namespace": namespace, "name": sink} for sink in sinks]
        if gate["learning_eligible"]
        else []
    )
    # Deduplicate author/reviewed run IDs while preserving order (EC-C2 receipt join).
    dedup_authors = list(dict.fromkeys(str(r) for r in (author_run_ids or []) if r))
    dedup_reviewers = list(dict.fromkeys(str(r) for r in (reviewed_run_ids or []) if r))

    return {
        "eventType": event_type,
        "eventTime": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds"),
        "producer": OPENLINEAGE_PRODUCER,
        "schemaURL": OPENLINEAGE_SCHEMA_URL,
        "run": {
            "runId": str(run_id),
            "facets": {
                "genai_attribution": {
                    "_producer": OPENLINEAGE_PRODUCER,
                    "_schemaURL": OPENLINEAGE_SCHEMA_URL,
                    "model": (model or "").strip() or "local-default",
                    "model_version": (model_version or "").strip() or "unknown",
                    "role": (role or "").strip() or "implementer",
                    "outcome": outcome,
                    "attribution": gate["attribution"],
                    "attribution_supplied": bool(attribution_supplied),
                    "learning_eligible": gate["learning_eligible"],
                    "sink_gate_decision": gate["reason"],
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "author_run_ids": dedup_authors,
                    "reviewed_run_ids": dedup_reviewers,
                    "trace_id": _normalize_hex_id(trace_id, 16),
                    "span_id": _normalize_hex_id(span_id, 8),
                }
            },
        },
        "job": {
            "namespace": namespace,
            "name": (job_name or "").strip() or "experience_capture",
        },
        "inputs": [{"namespace": namespace, "name": "interaction-history"}],
        "outputs": outputs,
    }


def emit_experience_yield_span(
    *,
    run_id: str,
    model: str,
    model_version: str,
    role: str,
    outcome: str,
    duration_ms: float,
    input_tokens: int | None,
    output_tokens: int | None,
    attribution: Any = None,
    attribution_supplied: bool = False,
    user_feedback: int = 0,
    verified: bool = True,
    poisoned: bool = False,
    author_run_ids: list[str] | None = None,
    reviewed_run_ids: list[str] | None = None,
    spool_path: str | Path | None = None,
    otlp_endpoint: str | None = None,
    send_otlp: bool = False,
    note: str = "",
) -> dict[str, Any]:
    """Emit OTel GenAI span + OpenLineage learning event for per-model/version yield (EC-C1/C2/M3)."""
    lineage = build_openlineage_learning_event(
        run_id=run_id,
        job_name=f"experience.{role}",
        model=model,
        model_version=model_version,
        role=role,
        outcome=outcome,
        attribution=attribution,
        attribution_supplied=attribution_supplied,
        user_feedback=user_feedback,
        verified=verified,
        poisoned=poisoned,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        author_run_ids=author_run_ids,
        reviewed_run_ids=reviewed_run_ids,
    )
    facet = lineage["run"]["facets"]["genai_attribution"]
    extra_attrs: dict[str, Any] = {
        "gen_ai.response.model": model,
        "aq.experience.model_version": model_version,
        "aq.experience.role": role,
        "aq.experience.author_run_ids": ",".join(facet["author_run_ids"]),
        "aq.experience.reviewed_run_ids": ",".join(facet["reviewed_run_ids"]),
        "aq.learning.eligible": facet["learning_eligible"],
        "aq.learning.attribution": facet["attribution"],
        "aq.learning.sink_gate": facet["sink_gate_decision"],
    }
    if note:
        extra_attrs["aq.experience.note"] = _redact_text(note)

    if send_otlp:
        span_result = emit_genai_otlp_span(
            operation="experience_capture",
            model=model,
            agent_name=role,
            conversation_id=run_id,
            duration_ms=duration_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            status="ok" if outcome in {"success", "partial"} else outcome,
            otlp_endpoint=otlp_endpoint,
            trace_id=facet["trace_id"],
            span_id=facet["span_id"],
            extra_attributes=extra_attrs,
        )
    else:
        payload, attrs, tid, sid = build_genai_otlp_payload(
            operation="experience_capture",
            model=model,
            agent_name=role,
            conversation_id=run_id,
            duration_ms=duration_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            status="ok" if outcome in {"success", "partial"} else outcome,
            trace_id=facet["trace_id"],
            span_id=facet["span_id"],
            extra_attributes=extra_attrs,
        )
        span_result = {
            "ok": True,
            "payload": payload,
            "attributes": attrs,
            "trace_id": tid,
            "span_id": sid,
        }

    if spool_path is not None:
        sp = Path(spool_path)
        sp.parent.mkdir(parents=True, exist_ok=True)
        record = {"openlineage": lineage, "otel_attributes": span_result["attributes"]}
        line = _redact_text(json.dumps(record, separators=(",", ":"), default=str)) + "\n"
        fd = os.open(str(sp), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.fchmod(fd, 0o600)
            os.write(fd, line.encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)

    return {"openlineage": lineage, "otel": span_result}


def compute_experience_yield_card(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Aggregate per-(model, model_version, role) yield cards from OpenLineage events (EC-M3).

    Ineligible/unknown/poisoned events are counted in `ignored_ineligible` and NEVER alter
    `passed`, `failed`, `yield_ratio`, or `tokens_per_pass`.
    """
    cards: dict[str, dict[str, Any]] = {}
    for ev in events:
        ol = ev.get("openlineage", ev)
        facet = ((ol.get("run") or {}).get("facets") or {}).get("genai_attribution")
        if not isinstance(facet, dict):
            continue
        key = f"{facet.get('model', 'unknown')}@{facet.get('model_version', 'unknown')}:{facet.get('role', 'unknown')}"
        card = cards.setdefault(
            key,
            {
                "model": facet.get("model", "unknown"),
                "model_version": facet.get("model_version", "unknown"),
                "role": facet.get("role", "unknown"),
                "eligible_runs": 0,
                "passed_runs": 0,
                "failed_runs": 0,
                "ignored_ineligible": 0,
                "total_tokens": 0,
                "yield_ratio": None,
                "tokens_per_pass": None,
            },
        )
        if not facet.get("learning_eligible"):
            card["ignored_ineligible"] += 1
            continue
        card["eligible_runs"] += 1
        toks = int(facet.get("input_tokens") or 0) + int(facet.get("output_tokens") or 0)
        card["total_tokens"] += toks
        if facet.get("outcome") in {"success", "partial"}:
            card["passed_runs"] += 1
        else:
            card["failed_runs"] += 1

    for card in cards.values():
        if card["eligible_runs"] > 0:
            card["yield_ratio"] = round(card["passed_runs"] / card["eligible_runs"], 4)
        if card["passed_runs"] > 0:
            card["tokens_per_pass"] = round(card["total_tokens"] / card["passed_runs"], 2)
    return cards
