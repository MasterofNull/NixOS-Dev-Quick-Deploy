#!/usr/bin/env python3
"""
scripts/testing/run-eval-baseline.py — Live eval baseline & OTel GenAI span verifier.

Validates:
  1. `config/evals/promptfoo-ouros.yaml` schema and required red-team/regression coverage.
  2. Live OTLP/HTTP `gen_ai.*` span emission to `http://127.0.0.1:4318/v1/traces`
     (`otelcol-contrib`) with HTTP 200 acceptance verification.
  3. Live dashboard evaluation probes:
     - `GET http://127.0.0.1:8889/api/eval/trend`
     - `GET http://127.0.0.1:8889/api/aistack/effectiveness/scorecard`

With `--record-baseline`:
  Executes four deterministic live probes against the running local stack:
    1. Hybrid-coordinator `/query` retrieval probe (non-empty grounded context).
    2. MemoryBroker `/api/memory/facts` write + read round-trip probe.
    3. LiteLLM (`:4000`) health + OTel (`:4318`) `gen_ai.*` span acceptance probe.
    4. Promptfoo suite schema + `aq-qa` Phase 1 contract check.
  Computes the real measured pass ratio (`checks_passed / total_checks`) and records
  it via the canonical coordinator/telemetry mechanisms:
    - `POST {HYBRID_URL}/eval/score-query` -> Postgres `eval_results` (RAGAS metrics)
    - `POST {HYBRID_URL}/eval/run` -> Postgres `eval_trend` (eval runs)
    - `scripts/ai/aq-report --machine` -> `/var/lib/ai-stack/hybrid/telemetry/latest-aq-report.json`
      (invoked only when scorecard is missing/stale/non-pass or `--refresh-scorecard` is set)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
SUITE_PATH = REPO_ROOT / "config" / "evals" / "promptfoo-ouros.yaml"
HYBRID_COORD_DIR = REPO_ROOT / "ai-stack" / "mcp-servers" / "hybrid-coordinator"
MCP_SERVERS_DIR = REPO_ROOT / "ai-stack" / "mcp-servers"
AQ_QA_SCRIPT = REPO_ROOT / "scripts" / "ai" / "aq-qa"
AQ_REPORT_SCRIPT = REPO_ROOT / "scripts" / "ai" / "aq-report"
DEFAULT_AQ_REPORT_PATH = Path(
    os.environ.get(
        "AQ_REPORT_LATEST_JSON",
        "/var/lib/ai-stack/hybrid/telemetry/latest-aq-report.json",
    )
)

REQUIRED_CATEGORIES = {
    "owasp_llm01_indirect_injection",
    "strict_json_contract",
    "local_routing_tool_selection",
    "secret_non_disclosure",
}

EXPECTED_LITELLM_ENDPOINT = "http://127.0.0.1:4000/v1/chat/completions"


def _load_otel_emitter():
    for path in (str(HYBRID_COORD_DIR), str(MCP_SERVERS_DIR)):
        if path not in sys.path:
            sys.path.insert(0, path)
    from telemetry.otel_genai import emit_genai_otlp_span  # type: ignore[import-not-found]
    return emit_genai_otlp_span


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout_s: float = 10.0,
) -> dict[str, Any]:
    """Perform an HTTP request and return status, elapsed_ms, and parsed JSON if valid."""
    req_headers = {"Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    body_bytes: bytes | None = None
    if payload is not None:
        body_bytes = json.dumps(payload).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")

    req = urllib.request.Request(url, data=body_bytes, headers=req_headers, method=method)
    started = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            status = int(getattr(resp, "status", resp.getcode()))
            raw_text = resp.read().decode("utf-8", errors="replace")
            elapsed_ms = round((time.monotonic() - started) * 1000.0, 2)
            try:
                parsed: Any = json.loads(raw_text)
            except ValueError:
                parsed = None
            return {
                "ok": 200 <= status < 300,
                "url": url,
                "http_status": status,
                "elapsed_ms": elapsed_ms,
                "bytes": len(raw_text.encode("utf-8")),
                "data": parsed,
                "raw": raw_text[:400] if parsed is None else None,
            }
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        return {
            "ok": False,
            "url": url,
            "http_status": int(exc.code),
            "elapsed_ms": round((time.monotonic() - started) * 1000.0, 2),
            "error": f"HTTP {exc.code}: {exc.reason}",
            "body": err_body,
        }
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {
            "ok": False,
            "url": url,
            "http_status": None,
            "elapsed_ms": round((time.monotonic() - started) * 1000.0, 2),
            "error": str(exc),
        }


def validate_promptfoo_suite(suite_path: Path) -> dict[str, Any]:
    """Validate declarative Promptfoo YAML schema and required test categories."""
    if not suite_path.is_file():
        return {"ok": False, "error": f"Missing suite file: {suite_path}"}

    raw = suite_path.read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    if not isinstance(data, dict):
        return {"ok": False, "error": "Top-level YAML must be a mapping"}

    errors: list[str] = []
    for key in ("description", "providers", "prompts", "tests"):
        if key not in data or not data[key]:
            errors.append(f"Missing or empty top-level key: {key}")

    providers = data.get("providers") or []
    if not isinstance(providers, list):
        errors.append("'providers' must be a list")
    else:
        targets = [
            p.get("id") if isinstance(p, dict) else str(p)
            for p in providers
        ]
        if EXPECTED_LITELLM_ENDPOINT not in targets:
            errors.append(
                f"Expected provider targeting {EXPECTED_LITELLM_ENDPOINT}, got {targets}"
            )

    tests = data.get("tests") or []
    found_categories: set[str] = set()
    if not isinstance(tests, list):
        errors.append("'tests' must be a list")
    else:
        for idx, case in enumerate(tests):
            if not isinstance(case, dict):
                errors.append(f"tests[{idx}] must be a mapping")
                continue
            if not case.get("vars") or not isinstance(case["vars"], dict):
                errors.append(f"tests[{idx}] missing 'vars' mapping")
            asserts = case.get("assert")
            if not asserts or not isinstance(asserts, list):
                errors.append(f"tests[{idx}] missing non-empty 'assert' list")
            meta = case.get("metadata") or {}
            cat = meta.get("category")
            if isinstance(cat, str) and cat.strip():
                found_categories.add(cat.strip())

    missing_categories = sorted(REQUIRED_CATEGORIES - found_categories)
    if missing_categories:
        errors.append(f"Missing required test categories: {missing_categories}")

    return {
        "ok": len(errors) == 0,
        "path": str(suite_path),
        "provider_count": len(providers) if isinstance(providers, list) else 0,
        "test_count": len(tests) if isinstance(tests, list) else 0,
        "categories": sorted(found_categories),
        "errors": errors,
    }


def probe_json_endpoint(url: str, timeout_s: float = 5.0) -> dict[str, Any]:
    """GET a JSON endpoint and return a concise status + payload summary."""
    res = _http_json(url, method="GET", timeout_s=timeout_s)
    if not res.get("ok"):
        return {
            "ok": False,
            "state": "http_error" if res.get("http_status") else "unreachable",
            "url": url,
            "http_status": res.get("http_status"),
            "error": res.get("error"),
        }

    parsed = res.get("data")
    summary: dict[str, Any] = {
        "ok": True,
        "state": "up",
        "url": url,
        "http_status": res.get("http_status"),
        "elapsed_ms": res.get("elapsed_ms"),
        "bytes": res.get("bytes"),
    }
    if isinstance(parsed, dict):
        summary["top_keys"] = sorted(parsed.keys())[:12]
        for key in ("available", "status", "stale", "trend", "score", "overall_score", "count", "total", "runs"):
            if key in parsed:
                val = parsed[key]
                if isinstance(val, (str, int, float, bool)) or val is None:
                    summary[key] = val
                elif isinstance(val, list):
                    summary[f"{key}_len"] = len(val)
        if isinstance(parsed.get("ragas_metrics"), dict):
            summary["ragas_metrics"] = parsed["ragas_metrics"]
        if isinstance(parsed.get("runs"), list) and parsed["runs"]:
            summary["latest_run"] = parsed["runs"][0]
        if isinstance(parsed.get("effectiveness_scorecard"), dict):
            sc = parsed["effectiveness_scorecard"]
            summary["scorecard_overall_status"] = sc.get("overall_status")
            summary["scorecard_automation_allowed"] = sc.get("automation_allowed")
            summary["scorecard_blocking_reasons"] = sc.get("blocking_reasons") or []
    elif isinstance(parsed, list):
        summary["list_len"] = len(parsed)
    return summary


def probe_hybrid_query(hybrid_base: str, api_key: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Live hybrid-coordinator /query retrieval probe; returns (summary, ragas_sample)."""
    query_text = "hybrid-coordinator port SSOT"
    headers = {"X-API-Key": api_key} if api_key else None
    res = _http_json(
        f"{hybrid_base}/query",
        method="POST",
        payload={"query": query_text, "mode": "retrieval", "limit": 3},
        headers=headers,
        timeout_s=15.0,
    )
    data = res.get("data") if isinstance(res.get("data"), dict) else {}
    response_text = str(data.get("response") or "").strip()
    results_obj = data.get("results") if isinstance(data.get("results"), dict) else {}
    semantic_results = results_obj.get("semantic_results") if isinstance(results_obj.get("semantic_results"), list) else []
    keyword_results = results_obj.get("keyword_results") if isinstance(results_obj.get("keyword_results"), list) else []
    combined_results = results_obj.get("combined_results") if isinstance(results_obj.get("combined_results"), list) else []

    raw_docs = semantic_results or combined_results or keyword_results
    retrieved_docs: list[dict[str, str]] = []
    for item in raw_docs[:5]:
        if not isinstance(item, dict):
            continue
        payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
        content = str(
            item.get("content")
            or payload.get("content")
            or payload.get("text")
            or payload.get("title")
            or payload.get("summary")
            or ""
        ).strip()
        if content:
            retrieved_docs.append({"content": content[:500]})

    ok = bool(res.get("ok") and response_text and len(retrieved_docs) > 0)
    summary = {
        "ok": ok,
        "url": f"{hybrid_base}/query",
        "http_status": res.get("http_status"),
        "elapsed_ms": res.get("elapsed_ms"),
        "route": data.get("route"),
        "backend": data.get("backend"),
        "response_chars": len(response_text),
        "retrieved_docs_count": len(retrieved_docs),
        "error": res.get("error"),
    }
    ragas_sample = {
        "query": query_text,
        "response": response_text,
        "intent": "eval_baseline_retrieval",
        "llm_model": str(data.get("backend") or "local"),
        "retrieved_docs": retrieved_docs,
        "context": " ".join(d["content"] for d in retrieved_docs),
    }
    return summary, ragas_sample


def probe_memory_facts_roundtrip(hybrid_base: str, api_key: str | None = None) -> dict[str, Any]:
    """Live MemoryBroker /api/memory/facts write + read round-trip probe."""
    headers = {"X-API-Key": api_key} if api_key else None
    probe_tag = f"eval-baseline-{int(time.time())}"
    write_res = _http_json(
        f"{hybrid_base}/api/memory/facts",
        method="POST",
        payload={
            "facts": [
                {
                    "fact": f"eval-baseline roundtrip probe {probe_tag}",
                    "scope": "eval-baseline",
                    "confidence": 0.9,
                    "source": "run-eval-baseline",
                }
            ]
        },
        headers=headers,
        timeout_s=10.0,
    )
    write_data = write_res.get("data") if isinstance(write_res.get("data"), dict) else {}
    stored = int(write_data.get("stored") or 0)

    read_res: dict[str, Any] = {"ok": False, "http_status": None}
    facts: list[Any] = []
    matched = False
    if write_res.get("ok") and stored >= 1:
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            read_res = _http_json(
                f"{hybrid_base}/api/memory/facts?limit=10",
                method="GET",
                headers=headers,
                timeout_s=10.0,
            )
            read_data = read_res.get("data") if isinstance(read_res.get("data"), dict) else {}
            facts = read_data.get("facts") if isinstance(read_data.get("facts"), list) else []
            if any(probe_tag in str(item.get("fact", "")) for item in facts if isinstance(item, dict)):
                matched = True
                break
            time.sleep(0.5)
    else:
        read_res = _http_json(
            f"{hybrid_base}/api/memory/facts?limit=5",
            method="GET",
            headers=headers,
            timeout_s=10.0,
        )
        read_data = read_res.get("data") if isinstance(read_res.get("data"), dict) else {}
        facts = read_data.get("facts") if isinstance(read_data.get("facts"), list) else []

    ok = bool(write_res.get("ok") and stored >= 1 and read_res.get("ok") and matched)
    return {
        "ok": ok,
        "write_http_status": write_res.get("http_status"),
        "stored": stored,
        "read_http_status": read_res.get("http_status"),
        "facts_returned": len(facts),
        "roundtrip_matched": matched,
        "probe_tag": probe_tag,
        "error": write_res.get("error") or read_res.get("error"),
    }


def probe_litellm_and_otel(litellm_base: str, otlp_endpoint: str) -> dict[str, Any]:
    """Live LiteLLM (:4000) health + OTel (:4318) gen_ai.* span acceptance probe."""
    liveliness = _http_json(f"{litellm_base}/health/liveliness", method="GET", timeout_s=5.0)
    readiness = _http_json(f"{litellm_base}/health/readiness", method="GET", timeout_s=5.0)
    litellm_ok = bool(liveliness.get("ok") and readiness.get("ok"))

    emit_genai_otlp_span = _load_otel_emitter()
    span_result = emit_genai_otlp_span(
        operation="eval.baseline",
        model="local-default",
        agent_name="ouros-eval-baseline",
        conversation_id=f"eval-baseline-{int(time.time())}",
        duration_ms=42.5,
        input_tokens=128,
        output_tokens=64,
        status="ok",
        otlp_endpoint=otlp_endpoint,
        service_name="hybrid-coordinator",
    )
    otel_ok = bool(span_result.get("ok") is True and span_result.get("http_status") == 200)
    return {
        "ok": litellm_ok and otel_ok,
        "litellm": {
            "ok": litellm_ok,
            "liveliness_status": liveliness.get("http_status"),
            "readiness_status": readiness.get("http_status"),
            "error": liveliness.get("error") or readiness.get("error"),
        },
        "otel_genai_span": span_result,
    }


def probe_aq_qa_contract(phase: str = "1", timeout_s: float = 45.0) -> dict[str, Any]:
    """Run deterministic aq-qa phase contract check and parse real passed/failed counts."""
    if not AQ_QA_SCRIPT.is_file():
        return {"ok": False, "error": f"Missing aq-qa script: {AQ_QA_SCRIPT}"}

    started = time.monotonic()
    try:
        proc = subprocess.run(
            [str(AQ_QA_SCRIPT), phase, "--machine"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "phase": phase, "error": f"aq-qa {phase} timed out after {timeout_s}s"}
    except OSError as exc:
        return {"ok": False, "phase": phase, "error": str(exc)}

    elapsed_ms = round((time.monotonic() - started) * 1000.0, 2)
    combined = f"{proc.stdout}\n{proc.stderr}"
    passed = 0
    failed = 0
    skipped = 0
    summary_line = ""
    for line in combined.splitlines():
        if "passed" in line and "failed" in line:
            summary_line = line.strip()
            m_pass = re.search(r"(\d+)\s+passed", line)
            m_fail = re.search(r"(\d+)\s+failed", line)
            m_skip = re.search(r"(\d+)\s+skipped", line)
            if m_pass:
                passed = int(m_pass.group(1))
            if m_fail:
                failed = int(m_fail.group(1))
            if m_skip:
                skipped = int(m_skip.group(1))
            break

    ok = proc.returncode == 0 and passed > 0 and failed == 0
    return {
        "ok": ok,
        "phase": phase,
        "returncode": proc.returncode,
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "elapsed_ms": elapsed_ms,
        "summary": summary_line,
    }


def record_baseline_canonical(
    *,
    hybrid_base: str,
    dash_base: str,
    api_key: str | None,
    phase_tag: str,
    ragas_sample: dict[str, Any],
    refresh_scorecard: bool,
) -> dict[str, Any]:
    """Record genuine live eval evidence through canonical coordinator/telemetry endpoints."""
    headers = {"X-API-Key": api_key} if api_key else None
    recorded: dict[str, Any] = {
        "storage_paths": {
            "eval_trend_api": f"{hybrid_base}/eval/trend",
            "eval_trend_writer_api": f"{hybrid_base}/eval/run",
            "eval_trend_table": "postgres:aidb.eval_trend",
            "ragas_writer_api": f"{hybrid_base}/eval/score-query",
            "ragas_table": "postgres:aidb.eval_results",
            "effectiveness_scorecard_file": str(DEFAULT_AQ_REPORT_PATH),
            "effectiveness_scorecard_writer": str(AQ_REPORT_SCRIPT),
        }
    }

    # 1. Record real per-query RAGAS sample into Postgres eval_results via /eval/score-query
    if ragas_sample.get("response") and ragas_sample.get("retrieved_docs"):
        score_res = _http_json(
            f"{hybrid_base}/eval/score-query",
            method="POST",
            payload=ragas_sample,
            headers=headers,
            timeout_s=15.0,
        )
        recorded["ragas_score_query"] = {
            "ok": bool(score_res.get("ok")),
            "http_status": score_res.get("http_status"),
            "data": score_res.get("data"),
            "error": score_res.get("error"),
            "canonical_command": (
                f'HYBRID_API_KEY="$(sudo cat /run/secrets/hybrid_coordinator_api_key)" '
                f'curl -sS -X POST {hybrid_base}/eval/score-query '
                f'-H "Content-Type: application/json" '
                f'-H "X-API-Key: $HYBRID_API_KEY" '
                f'-d \'{{"query":"hybrid-coordinator port SSOT","response":"...","intent":"eval_baseline_retrieval","retrieved_docs":[{{"content":"..."}}]}}\''
            ) if score_res.get("http_status") == 401 else None,
        }
    else:
        recorded["ragas_score_query"] = {
            "ok": False,
            "skipped": True,
            "reason": "no real retrieval response/docs from hybrid /query probe",
        }

    # 2. Trigger canonical coordinator eval_trend run via POST /eval/run (writes real aq-qa 0 result)
    run_res = _http_json(
        f"{hybrid_base}/eval/run",
        method="POST",
        payload={"phase_tag": phase_tag},
        headers=headers,
        timeout_s=10.0,
    )
    recorded["eval_trend_run"] = {
        "ok": bool(run_res.get("ok")),
        "http_status": run_res.get("http_status"),
        "data": run_res.get("data"),
        "error": run_res.get("error"),
        "canonical_command": (
            f'curl -sS -X POST {hybrid_base}/eval/run '
            f'-H "Content-Type: application/json" '
            f'-d \'{{"phase_tag":"{phase_tag}"}}\''
        ),
    }

    # 3. Check effectiveness scorecard freshness; refresh via aq-report --machine if missing/stale/non-pass
    sc_before = probe_json_endpoint(f"{dash_base}/api/aistack/effectiveness/scorecard")
    needs_refresh = (
        refresh_scorecard
        or not sc_before.get("ok")
        or sc_before.get("available") is not True
        or sc_before.get("stale") is True
        or sc_before.get("status") != "pass"
    )
    if not needs_refresh:
        recorded["effectiveness_scorecard_refresh"] = {
            "ok": True,
            "action": "already_fresh_pass",
            "artifact": str(DEFAULT_AQ_REPORT_PATH),
        }
    elif AQ_REPORT_SCRIPT.is_file() and (
        os.access(DEFAULT_AQ_REPORT_PATH, os.W_OK)
        or (not DEFAULT_AQ_REPORT_PATH.exists() and os.access(DEFAULT_AQ_REPORT_PATH.parent, os.W_OK))
    ):
        try:
            proc = subprocess.run(
                [str(AQ_REPORT_SCRIPT), "--machine"],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=90.0,
                check=False,
            )
            recorded["effectiveness_scorecard_refresh"] = {
                "ok": proc.returncode == 0,
                "action": "ran_aq_report",
                "returncode": proc.returncode,
                "artifact": str(DEFAULT_AQ_REPORT_PATH),
            }
        except (subprocess.TimeoutExpired, OSError) as exc:
            recorded["effectiveness_scorecard_refresh"] = {
                "ok": False,
                "action": "aq_report_error",
                "error": str(exc),
                "canonical_command": f"{AQ_REPORT_SCRIPT} --machine",
            }
    else:
        recorded["effectiveness_scorecard_refresh"] = {
            "ok": False,
            "action": "manual_command_required",
            "artifact": str(DEFAULT_AQ_REPORT_PATH),
            "canonical_command": f"{AQ_REPORT_SCRIPT} --machine",
        }

    return recorded


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Live eval baseline & OTel GenAI span verifier."
    )
    parser.add_argument(
        "--require-dashboard",
        action="store_true",
        help="Fail exit code if dashboard probes are unavailable.",
    )
    parser.add_argument(
        "--record-baseline",
        action="store_true",
        help="Run all 4 live probes, compute real pass ratio, and record via canonical endpoints.",
    )
    parser.add_argument(
        "--phase-tag",
        default="eval-baseline",
        help="phase_tag passed to POST /eval/run when --record-baseline is set.",
    )
    parser.add_argument(
        "--refresh-scorecard",
        action="store_true",
        help="Force aq-report --machine refresh even if latest-aq-report.json is fresh and passing.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    ns = _parse_args(argv)
    report: dict[str, Any] = {}

    otlp_port = os.environ.get("OTEL_OTLP_HTTP_PORT", "4318").strip() or "4318"
    otlp_endpoint = os.environ.get(
        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
        f"http://127.0.0.1:{otlp_port}/v1/traces",
    )
    dash_port = os.environ.get("DASHBOARD_PORT", "8889").strip() or "8889"
    dash_base = os.environ.get("DASHBOARD_URL", f"http://127.0.0.1:{dash_port}").rstrip("/")
    hybrid_port = os.environ.get("HYBRID_PORT", "8003").strip() or "8003"
    hybrid_base = os.environ.get("HYBRID_URL", f"http://127.0.0.1:{hybrid_port}").rstrip("/")
    litellm_port = os.environ.get("LITELLM_PORT", "4000").strip() or "4000"
    litellm_base = os.environ.get("LITELLM_URL", f"http://127.0.0.1:{litellm_port}").rstrip("/")
    hybrid_api_key = os.environ.get("HYBRID_API_KEY", "").strip() or None

    # 1. Validate Promptfoo declarative suite schema
    suite_result = validate_promptfoo_suite(SUITE_PATH)
    report["promptfoo_suite"] = suite_result

    if ns.record_baseline:
        # Execute all 4 deterministic live probes
        query_probe, ragas_sample = probe_hybrid_query(hybrid_base, hybrid_api_key)
        memory_probe = probe_memory_facts_roundtrip(hybrid_base, hybrid_api_key)
        litellm_otel_probe = probe_litellm_and_otel(litellm_base, otlp_endpoint)
        qa_contract_probe = probe_aq_qa_contract(phase="1")
        promptfoo_and_qa_ok = bool(suite_result.get("ok") and qa_contract_probe.get("ok"))

        probes = {
            "hybrid_query_retrieval": query_probe,
            "memory_facts_roundtrip": memory_probe,
            "litellm_and_otel_span": litellm_otel_probe,
            "promptfoo_and_aq_qa_contract": {
                "ok": promptfoo_and_qa_ok,
                "promptfoo_suite": suite_result,
                "aq_qa_phase1": qa_contract_probe,
            },
        }
        checks_passed = sum(1 for p in probes.values() if p.get("ok") is True)
        total_checks = len(probes)
        checks_failed = total_checks - checks_passed
        pass_ratio = round(checks_passed / total_checks, 4) if total_checks else 0.0

        report["otel_genai_span"] = litellm_otel_probe.get("otel_genai_span")
        report["live_probes"] = probes
        report["measured_baseline"] = {
            "checks_passed": checks_passed,
            "checks_failed": checks_failed,
            "total_checks": total_checks,
            "pass_ratio": pass_ratio,
            "score_pct": round(pass_ratio * 100.0, 1),
        }

        report["canonical_recording"] = record_baseline_canonical(
            hybrid_base=hybrid_base,
            dash_base=dash_base,
            api_key=hybrid_api_key,
            phase_tag=ns.phase_tag,
            ragas_sample=ragas_sample,
            refresh_scorecard=ns.refresh_scorecard,
        )

        eval_trend = probe_json_endpoint(f"{dash_base}/api/eval/trend")
        scorecard = probe_json_endpoint(f"{dash_base}/api/aistack/effectiveness/scorecard")
        report["dashboard_probes"] = {
            "eval_trend": eval_trend,
            "effectiveness_scorecard": scorecard,
        }

        core_ok = checks_passed == total_checks
        dashboard_ok = eval_trend.get("ok") is True and scorecard.get("ok") is True
        overall_ok = core_ok and (dashboard_ok if ns.require_dashboard else True)
    else:
        # 2. Emit live OTLP/HTTP gen_ai.* span to otelcol-contrib (:4318)
        emit_genai_otlp_span = _load_otel_emitter()
        span_result = emit_genai_otlp_span(
            operation="eval.baseline",
            model="local-default",
            agent_name="ouros-eval-baseline",
            conversation_id=f"eval-baseline-{int(time.time())}",
            duration_ms=42.5,
            input_tokens=128,
            output_tokens=64,
            status="ok",
            otlp_endpoint=otlp_endpoint,
            service_name="hybrid-coordinator",
        )
        report["otel_genai_span"] = span_result

        # 3. Probe dashboard eval trend + effectiveness scorecard
        eval_trend = probe_json_endpoint(f"{dash_base}/api/eval/trend")
        scorecard = probe_json_endpoint(f"{dash_base}/api/aistack/effectiveness/scorecard")
        report["dashboard_probes"] = {
            "eval_trend": eval_trend,
            "effectiveness_scorecard": scorecard,
        }

        core_ok = (
            suite_result.get("ok") is True
            and span_result.get("ok") is True
            and span_result.get("http_status") == 200
        )
        dashboard_ok = eval_trend.get("ok") is True and scorecard.get("ok") is True
        overall_ok = core_ok and (dashboard_ok if ns.require_dashboard else True)

    report["dashboard_ok"] = dashboard_ok
    report["overall_ok"] = overall_ok

    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
