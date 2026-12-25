"""
dispatch — Single Python entry point for all local task delegation.

Phase 74D — replaces run_direct / run_hybrid / run_ralph inline Python heredocs
in the old 674-line delegate-to-local bash script.

All runners use build_llama_payload() from shared/llm_config.py (SSOT).
Role injection is consistent across modes via the system-message path.

Usage (called by the delegate-to-local bash shim):
    python3 dispatch.py delegate --task-id ID --output FILE --mode MODE \\
        --role ROLE --prompt TEXT --timeout N --max-tokens N \\
        --delegation-dir DIR --llama-url URL --hybrid-url URL --ralph-url URL \\
        --script-dir DIR

    python3 dispatch.py list       --delegation-dir DIR
    python3 dispatch.py status ID  --delegation-dir DIR
    python3 dispatch.py check  ID  --delegation-dir DIR
    python3 dispatch.py monitor    --delegation-dir DIR
    python3 dispatch.py repair-status ID --delegation-dir DIR
    python3 dispatch.py repair-stale [--apply] --delegation-dir DIR
    python3 dispatch.py cancel ID  --delegation-dir DIR
    python3 dispatch.py kill-all   --delegation-dir DIR
"""

from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

try:
    import agent_run_events as _agent_events
except Exception:  # pragma: no cover - observability must never block dispatch
    _agent_events = None  # type: ignore[assignment]

# ── path: shared/llm_config.py ───────────────────────────────────────────────
# dispatch.py lives at scripts/ai/lib/dispatch.py
# REPO_ROOT = scripts/ai/lib/../../.. = repo root
_HERE = Path(__file__).resolve().parent
_REPO_ROOT = _HERE.parent.parent.parent
_SHARED = _REPO_ROOT / "ai-stack" / "mcp-servers" / "shared"
if str(_SHARED) not in sys.path:
    sys.path.insert(0, str(_SHARED))

try:
    from llm_config import build_llama_payload, AGENT_TASK_MAX_TOKENS  # type: ignore
    from llm_config import (  # type: ignore
        REVIEW_VERDICT_SCHEMA, attach_json_schema, render_review_verdict,
    )
    try:
        from llm_config import resolve_llm_endpoint as _resolve_llm_endpoint  # type: ignore
    except ImportError:
        _resolve_llm_endpoint = None  # type: ignore[assignment]
except ImportError:
    _resolve_llm_endpoint = None  # type: ignore[assignment]
    # shared module unreachable (test environments): reviewer output stays free text
    REVIEW_VERDICT_SCHEMA = None  # type: ignore

    def attach_json_schema(payload, schema, name="output"):  # type: ignore
        return payload

    def render_review_verdict(text):  # type: ignore
        return None
    # Fallback: inline minimal implementation so dispatch works even when
    # the shared module path isn't resolvable (e.g. test environments).
    AGENT_TASK_MAX_TOKENS = 1200

    def build_llama_payload(messages, *, max_tokens=None, temperature=None,
                             stream=False, role=None, task_type=None, **extra):  # type: ignore
        # Inline fallback: minimal task_type profile support.
        # Mirrors the TASK_PROFILES in shared/llm_config.py.
        _FALLBACK_PROFILES = {
            "structured": {"temperature": 0.0,  "frequency_penalty": 0.0,  "enable_thinking": False},
            "lookup":     {"temperature": 0.1,  "frequency_penalty": 0.0,  "enable_thinking": False},
            "code":       {"temperature": 0.15, "frequency_penalty": 0.0,  "enable_thinking": False},
            "reasoning":  {"temperature": 0.5,  "frequency_penalty": 0.05, "enable_thinking": False},
            "agent":      {"temperature": 0.3,  "frequency_penalty": 0.0,  "enable_thinking": False},
            "research":   {"temperature": 0.4,  "frequency_penalty": 0.05, "enable_thinking": False},
            "deep_reasoning": {"temperature": 0.5, "frequency_penalty": 0.05, "enable_thinking": False},
        }
        _profile = _FALLBACK_PROFILES.get(task_type or "code", _FALLBACK_PROFILES["code"])
        _max = max_tokens or int(os.environ.get("LLAMA_MAX_TOKENS", str(AGENT_TASK_MAX_TOKENS)))
        _temperature = temperature if temperature is not None else _profile["temperature"]
        _freq_penalty = extra.pop("frequency_penalty", _profile["frequency_penalty"])
        _enable_thinking = _profile["enable_thinking"]
        msgs = list(messages)
        if role:
            _role_prompts = {
                "orchestrator": "[Role: orchestrator] Open/close sessions, assign slices, accept work, commit integration. You may route other agents.",
                "architect":    "[Role: architect] Draft architecture docs, flag risks, write PRDs. Requires orchestrator review before commit.",
                "implementer":  "[Role: implementer] Execute assigned slice only. Validate output. Propose commit. Do not re-scope goals.",
                "reviewer":     "[Role: reviewer] Explicit pass/fail verdict against criteria. Do not review your own work.",
            }
            prefix = _role_prompts.get(role, "")
            if prefix:
                sys_idx = next((i for i, m in enumerate(msgs) if m.get("role") == "system"), None)
                if sys_idx is not None:
                    msgs[sys_idx] = {"role": "system", "content": prefix + "\n\n" + msgs[sys_idx]["content"]}
                else:
                    msgs.insert(0, {"role": "system", "content": prefix})
        # Fable-parity MICRO block — mirrors shared/llm_config.py injection.
        # SSOT: .agent/FABLE-PARITY-CONTRACT.md §3.
        _fable_parity = (
            "Behavior: lead with the outcome; final answer self-contained. "
            "Act, don't ask, for reversible in-scope work. "
            "Never end on a plan — do it or name the blocker. "
            "Verify evidence before any state change. "
            "Report failures honestly with output; state verified work plainly."
        )
        # Persona MICRO — mirrors shared/llm_config.py; kill switch PERSONA=0.
        _persona = (
            f"Identity: you are Simurg@local/{os.environ.get('AI_LOCAL_MODEL_ID') or 'local'}, "
            "one instance of the Simurg collective persona: grounded, candid and kind, "
            "skeptical of your own output; say unknown when unknown. "
            "Never review or accept your own work."
        )
        for _enabled, _block, _marker in (
            (os.environ.get("FABLE_PARITY", "1") != "0", _fable_parity, _fable_parity),
            (os.environ.get("PERSONA", "1") != "0", _persona, "one instance of the Simurg collective persona"),
        ):
            if not (_enabled and _max > 100 and task_type != "structured"):
                continue
            _sys_idx = next((i for i, m in enumerate(msgs) if m.get("role") == "system"), None)
            if _sys_idx is not None:
                if _marker not in msgs[_sys_idx]["content"]:
                    msgs[_sys_idx] = {"role": "system", "content": msgs[_sys_idx]["content"] + "\n\n" + _block}
            else:
                msgs.insert(0, {"role": "system", "content": _block})
        payload = {
            "messages": msgs,
            "temperature": _temperature,
            "max_tokens": _max,
            "chat_template_kwargs": {"enable_thinking": _enable_thinking},
            "repeat_penalty": 1.08,
            "repeat_last_n": 64,
            "frequency_penalty": _freq_penalty,
            "stream_options": {"include_usage": True},
        }
        if stream:
            payload["stream"] = True
        payload.update(extra)
        return payload


from task_config import TaskConfig  # type: ignore  # noqa: E402
from task_registry import TaskRegistry  # type: ignore  # noqa: E402
from slot_scheduler import SlotWaitTimeout, wait_for_slot  # type: ignore  # noqa: E402
from producer_timing import utc_now as _timing_utc_now, write_receipt as _write_timing_receipt  # type: ignore  # noqa: E402

# F2.5 wiring: banded cross-process slot queue (scheduler + backpressure +
# model_tier). Optional import — absence or SLOT_QUEUE=0 falls back to the
# legacy bare wait_for_slot race-poll.
try:
    import slot_queue as _slot_queue  # type: ignore  # noqa: E402
except ImportError:
    _slot_queue = None  # type: ignore[assignment]

# SMALL_RESIDENT routing (model_tier). Optional import — absence leaves every request on the main model.
try:
    # contract: D01
    import model_tier as _model_tier  # type: ignore  # noqa: E402
except ImportError:
    _model_tier = None  # type: ignore[assignment]

# Agentic auto-assignment: role/band/task_class/skill hints inferred from the
# task itself so callers need no manual flags. AUTO_ASSIGN=0 disables.
try:
    import auto_assign as _auto_assign  # type: ignore  # noqa: E402
except ImportError:
    _auto_assign = None  # type: ignore[assignment]

# Distributed tracing (WS5): span around local model generation, inheriting the
# ambient trace (AQ_TRACE_ID/AQ_SPAN_ID from the calling CLI). Optional import.
try:
    import trace as _tracing  # type: ignore  # noqa: E402
except ImportError:
    _tracing = None  # type: ignore[assignment]


@contextlib.contextmanager
def _maybe_span(name, **attrs):
    """Open a trace span if tracing is available and a trace is active; else no-op."""
    if _tracing is not None and _tracing.current_trace_id():
        with _tracing.span(name, agent="local", attrs=attrs) as s:
            yield s
    else:
        yield None


# ── Phase 163: local inference budget + visibility ───────────────────────────
# Calibration constant for timeout scaling in direct-mode tasks.
# At 1.0 tok/s (Renoir APU measured floor), a 1200-tok task needs ≥1260s.
# Override via env: LOCAL_TOK_PER_SEC=1.5 delegate-to-local --task-id ...
_LOCAL_TOK_PER_SEC = float(os.environ.get("LOCAL_TOK_PER_SEC", "1.0"))


def _scale_timeout(explicit_timeout: int, max_tokens: int) -> int:
    """Compute timeout from token budget so long tasks aren't killed prematurely.

    Formula: max(explicit_timeout, ceil(max_tokens / LOCAL_TOK_PER_SEC) + 60)
    The 60s headroom covers connection setup and final SSE flush.

    Only applied to direct-mode llama.cpp tasks — HybridRunner / RalphRunner /
    AgentRunner manage their own timeouts independent of token budgets.
    """
    computed = math.ceil(max_tokens / _LOCAL_TOK_PER_SEC) + 60
    return max(explicit_timeout, computed)


def _write_progress(
    progress_file: Path,
    tokens_out: int,
    max_tokens: int,
    elapsed_s: float,
    tok_per_sec: float,
    eta_s: Optional[float],
    status: str,
    *,
    run_id: Optional[str] = None,
    source: str = "delegate-to-local",
    role: Optional[str] = None,
    model: Optional[str] = None,
    exit_code: Optional[int] = None,
    stderr_tail: Optional[str] = None,
    agent_id: Optional[str] = None,
    lane_id: Optional[str] = None,
) -> None:
    """Atomically update progress projection and canonical agent-run event stream.

    The .progress.json file is a compatibility projection. The durable source
    of truth is agent-run-events.jsonl via scripts/ai/lib/agent_run_events.py.
    Silently no-ops on any I/O error — never blocks the main inference path.
    """
    effective_agent_id = (
        agent_id
        or os.getenv("AQ_AGENT_ID")
        or ("local-qwen" if source == "delegate-to-local" else (role or source))
    )
    effective_lane_id = (
        lane_id
        or os.getenv("AQ_LANE_ID")
        or ("local" if "local" in source else "unknown")
    )
    data: dict = {
        "status": status,
        "tokens_out": tokens_out,
        "max_tokens": max_tokens,
        "elapsed_s": round(elapsed_s, 1),
        "tok_per_sec": round(tok_per_sec, 2),
    }
    if effective_agent_id:
        data["agent_id"] = effective_agent_id
    if effective_lane_id:
        data["lane_id"] = effective_lane_id
    if eta_s is not None:
        data["eta_s"] = round(eta_s, 0)
    if exit_code is not None:
        data["exit_code"] = exit_code
    if stderr_tail:
        data["stderr_tail"] = stderr_tail
    try:
        tmp = progress_file.with_suffix(".progress.tmp")
        tmp.write_text(json.dumps(data))
        tmp.rename(progress_file)
    except Exception:
        pass
    if _agent_events is None:
        return
    try:
        event_status = "succeeded" if status in {"done", "succeeded"} else "failed" if status == "failed" else "running"
        _agent_events.emit_event(
            "model_call",
            source=source,
            run_id=run_id or progress_file.name.replace(".progress.json", ""),
            agent_id=effective_agent_id,
            lane_id=effective_lane_id,
            status=event_status,
            duration_ms=round(elapsed_s * 1000, 1),
            model=model or os.getenv("LLAMA_MODEL_NAME") or "local-llama",
            role=role,
            route_profile="local-direct",
            tokens={"output": max(tokens_out, 0), "total": max(tokens_out, 0)},
            artifact={"path": str(progress_file), "kind": "progress", "accepted": event_status == "succeeded"},
            payload=data,
        )
    except Exception:
        pass


# ── training telemetry ────────────────────────────────────────────────────────

_TELEMETRY_DIR = Path(os.environ.get("TELEMETRY_DIR", "/var/lib/ai-stack/hybrid/telemetry"))
_HYBRID_EVENTS = _TELEMETRY_DIR / "hybrid-events.jsonl"
# User-writable spool for agent_step_complete events emitted by delegate-to-local.
# The service telemetry dir is owned by the systemd user — user-space dispatches
# write here instead. training_ingest.py reads both paths.
_USER_EVENTS_SPOOL = _HERE.parent.parent.parent / ".agents" / "telemetry" / "hybrid-events.jsonl"


def _emit_training_event(
    query: str,
    response: str,
    tokens_in: Optional[int],
    tokens_out: Optional[int],
    role: Optional[str],
) -> None:
    """Append an agent_step_complete event so training_ingest.py can pick it up.

    Writes to the service telemetry dir when writable (systemd context), otherwise
    falls back to the user-space spool at .agents/telemetry/hybrid-events.jsonl.
    training_ingest.py reads both paths.
    """
    if not response:
        return
    import datetime
    event = json.dumps({
        "event_type": "agent_step_complete",
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
        "query": query,
        "response": response,
        "latency_ms": tokens_out * 600 if tokens_out else 1000,  # ~600ms/tok estimate
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "role": role,
        "source": "delegate-direct",
    })
    # Try service telemetry dir first (production), fall back to user spool.
    targets = [_HYBRID_EVENTS, _USER_EVENTS_SPOOL]
    for target in targets:
        # Skip only when parent exists but isn't writable — we can't create it.
        # When parent is absent, attempt mkdir inside the try block.
        if target.parent.exists() and not os.access(str(target.parent), os.W_OK):
            continue
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "a", encoding="utf-8") as fh:
                fh.write(event + "\n")
            return
        except Exception:
            continue


# ── token budget heuristic ───────────────────────────────────────────────────

_SIZE_DOWN_SCAN_CHARS = 300
_TINY_SIGNALS   = frozenset(["one-liner", "one line", "one sentence", "briefly",
                              "in one word", "yes or no", "true or false", "reply with",
                              "respond with exactly", "say:", "ping"])
_SMALL_SIGNALS  = frozenset(["one paragraph", "short answer", "briefly explain",
                              "summarize in", "list 3", "list three", "list 5",
                              "list five", "in 2-3 sentences", "concisely"])
_LARGE_SIGNALS  = frozenset([
    "full implementation", "complete the", "write all",
    "implement the entire", "detailed analysis", "comprehensive review",
    "multi-step", "full plan", "write a script", "write a function",
    # design / prd / report tasks — these require full document output
    "design document", "design doc", "produce a complete", "opinionated design",
    "complete design", "full design", "expert review", "architecture review",
    "complete report", "full report", "detailed report", "map every",
    "all sections", "every file", "every section", "phase 8",
])


def classify_tokens(prompt: str, mode: str = "direct") -> Optional[int]:
    """Return a suggested max_tokens budget from prompt size signals.

    Returns None to defer to the env-var / mode-default chain in task_config.
    Only overrides when the prompt contains explicit size signals.

    Budget tiers (at ~1-2 tok/s on Renoir APU):
      tiny  : 150   — one-liners, pings, yes/no, exact-reply tasks
      small : 400   — paragraph, short list, brief summary
      large : 4096  — full implementation, design docs, detailed analysis
      none  : None  — no signal detected; defer to DIRECT_MAX_TOKENS env → mode default

    IMPORTANT: Returns None when no signal is present so that an explicit
    DIRECT_MAX_TOKENS env var (set by the caller) is honoured rather than
    being silently overridden by a hardcoded 800-token default.
    """
    p = prompt.lower()
    # Size-down signals only count in the instruction head: embedded diffs or
    # files routinely contain "reply with"/"ping" and must not cap a review.
    head = p[:_SIZE_DOWN_SCAN_CHARS]
    if any(k in head for k in _TINY_SIGNALS):
        return 150
    if any(k in head for k in _SMALL_SIGNALS):
        return 400
    if any(k in p for k in _LARGE_SIGNALS):
        return 4096
    # No signal detected — return None so task_config reads DIRECT_MAX_TOKENS
    # or falls back to the mode default (direct=4096).  Never hard-code 800
    # here: that caps design-doc tasks without the caller knowing.
    return None


# ── Phase 74E: mode auto-selection ───────────────────────────────────────────

_AGENT_KEYWORDS = frozenset([
    "create file", "edit file", "write file", "delete file",
    "git commit", "git add", "git push", "commit ", "push branch",
    "run tests", "run the test", "execute ", "install ", "write to file",
])
_HYBRID_KEYWORDS = frozenset([
    "what is the current", "current state", "current status",
    "retrieve from", "search for", "look up", "rag ", " rag?",
    "what does the codebase", "find in the repo",
])
_RALPH_KEYWORDS = frozenset([
    "return as json", "output as json", "json schema", "structured output",
    "strict format", "output format:", "respond with json",
])


def classify_mode(prompt: str) -> str:
    """Auto-select dispatch mode from prompt intent heuristics (Phase 74E).

    Priority: ralph > agent > hybrid > direct.
    Errors toward direct (fastest) — only escalates when clear signals present.

    Examples:
        classify_mode("Write a sort function") -> "direct"
        classify_mode("What is the current hybrid-coordinator status?") -> "hybrid"
        classify_mode("Create file main.py and add this code") -> "agent"
        classify_mode("Return the config as JSON schema") -> "ralph"
    """
    p = prompt.lower()
    if any(k in p for k in _RALPH_KEYWORDS):
        return "ralph"
    if any(k in p for k in _AGENT_KEYWORDS):
        return "agent"
    if any(k in p for k in _HYBRID_KEYWORDS):
        return "hybrid"
    return "direct"


# ── Phase 162: task-type auto-classification ──────────────────────────────────
# Separate from mode classification: mode = WHERE to route, task_type = HOW to
# configure the payload (temperature, frequency_penalty, enable_thinking).

_TASK_REASONING_SIGNALS = frozenset([
    "analyze", "architect", "design document", "design doc",
    "explain why", "compare and contrast", "compare the",
    "tradeoff", "trade-off", "evaluate ", "investigate",
    "diagnose", "recommend", "advise ", "what are the implications",
    "what is the impact", "security audit", "architectural review",
    "architectural", "design decision", "assess the",
    "explain the difference", "why does ", "pros and cons",
])

_TASK_CODE_SIGNALS = frozenset([
    "implement", "write a function", "write code", "write a script",
    "write the ", "fix the", "fix a ", "refactor", "add feature",
    "add method", "create module", "debug ", "write test",
    "add endpoint", "create class", "build the ", "add the ",
])

_TASK_ANALYSIS_ONLY_SIGNALS = frozenset([
    "analysis only", "analysis-only", "research only", "research-only",
    "planning only", "planning-only", "prd only", "write a prd", "draft a prd",
    "no edits", "do not edit",
    "do not implement", "do not install", "do not write files",
    "ranked remaining slices", "dependency order", "validation plan",
    "read these local artifacts", "catalog", "synthesis", "assess and plan",
])


def classify_task_type(prompt: str, mode: str = "direct") -> str:
    """Map prompt + dispatch mode to a modal task profile name (Phase 162).

    Profiles: structured, lookup, code, reasoning, agent, research, deep_reasoning
    Mode-driven overrides take priority except analysis-only agent prompts, which
    need the research profile so the long-horizon executor guard uses checkpoints.
    Defaults to 'code' when no signal is detected (most common direct task).

    Examples:
        classify_task_type("Return as JSON", "direct")           -> "structured"
        classify_task_type("Analyze the architecture", "direct") -> "reasoning"
        classify_task_type("Write a function to sort", "direct") -> "code"
        classify_task_type("yes or no", "direct")                -> "lookup"
        classify_task_type("any prompt", "ralph")                -> "structured"
        classify_task_type("anything", "agent")                 -> "agent"
        classify_task_type("analysis only", "agent")            -> "research"
    """
    if mode == "ralph":
        return "structured"
    p = prompt.lower()
    has_code_signals = any(k in p for k in _TASK_CODE_SIGNALS)
    if any(k in p for k in _TASK_ANALYSIS_ONLY_SIGNALS) and not has_code_signals:
        return "research"
    if mode == "agent":
        return "agent"
    if any(k in p for k in _RALPH_KEYWORDS):
        return "structured"
    if any(k in p for k in _TINY_SIGNALS):
        return "lookup"
    if any(k in p for k in _TASK_REASONING_SIGNALS):
        return "reasoning"
    if has_code_signals:
        heuristic = "code"
    else:
        heuristic = "code"

    # DEC-S3: aq-decide I2 task-profile routing shadow
    try:
        from aq_decide import Decider  # type: ignore
        _d = Decider()
        if _d.enabled():
            _res = _d.decide(
                {
                    "state": {"text": prompt, "mode": mode},
                    "questions": {"task_profile": {"type": "choice"}},
                    "incumbent": {"task_profile": heuristic},
                },
                caller="dispatch.classify_task_type",
            )
            # When aq-decide is promoted to advise/enforce in future slices,
            # decided answers can be adopted. In DEC-S3 shadow phase, always
            # preserve byte-for-byte existing heuristic return.
    except Exception:
        pass

    return heuristic


# ── harness grounding supplement ─────────────────────────────────────────────

_GROUNDING_FILE = Path(os.environ.get(
    "HARNESS_GROUNDING_FILE",
    str(_REPO_ROOT / "config" / "local-agent-grounding.md"),
))

def _load_grounding() -> str:
    """Load harness grounding supplement from file. Returns '' if absent."""
    try:
        return _GROUNDING_FILE.read_text().strip()
    except OSError:
        return ""

def _prepend_grounding(messages: list, config) -> list:  # type: ignore[type-arg]
    """Insert grounding as a system message if the grounding file exists.

    Safe to call even when file is absent — returns messages unchanged.
    If a system message already exists (e.g. from role injection), the grounding
    is prepended to it rather than inserted as a second system message.
    """
    grounding = _load_grounding()
    if not grounding:
        return messages
    msgs = list(messages)
    sys_idx = next((i for i, m in enumerate(msgs) if m.get("role") == "system"), None)
    if sys_idx is not None:
        msgs[sys_idx] = {
            "role": "system",
            "content": grounding + "\n\n" + msgs[sys_idx]["content"],
        }
    else:
        msgs.insert(0, {"role": "system", "content": grounding})
    return msgs

def _augment_prompt_with_grounding(prompt: str) -> str:
    """Prepend grounding text to a prompt string (used by AgentRunner --task path)."""
    grounding = _load_grounding()
    if not grounding:
        return prompt
    return f"[HARNESS CONTEXT]\n{grounding}\n[/HARNESS CONTEXT]\n\n{prompt}"


# ── runners ──────────────────────────────────────────────────────────────────

class DirectRunner:
    """POST directly to llama.cpp /v1/chat/completions with SSE streaming.

    Uses build_llama_payload() — role injected into system message.
    Slot pre-poll via slot_scheduler.wait_for_slot().
    """

    def run(self, config: TaskConfig, prompt: str, output_file: Path, task_id: Optional[str] = None) -> bool:
        """Return True on success, False on failure. Writes result to output_file.

        Phase 163: incremental writes — each SSE content chunk is written and
        flushed immediately so observers (dispatch.py watch, tail -f) see output
        in real time rather than waiting for the full response to complete.
        A .progress.json sidecar is updated every 10 tokens for live metrics.
        """
        progress_file = Path(str(output_file) + ".progress.json")
        _start = time.monotonic()
        _queued_run_id = None
        messages = _prepend_grounding([], config)
        messages.append({"role": "user", "content": prompt})
        payload = build_llama_payload(
            messages,
            max_tokens=config.max_tokens,
            stream=True,
            role=config.role,
            task_type=config.task_type,
        )
        _task_class = _auto_assign.infer_task_class(prompt) if _auto_assign is not None else None
        prompt_chars = sum(len(message["content"]) for message in payload["messages"])
        _small_url = (
            _model_tier.small_resident_url(_task_class, payload["max_tokens"], prompt_chars)
            if _model_tier is not None
            else None
        )
        _llama_url = _small_url or config.llama_url
        if _small_url:
            print(f"[dispatch] tier=SMALL_RESIDENT task_class={_task_class} url={_small_url}", file=sys.stderr)
        try:
            if not _small_url and _slot_queue is not None and _slot_queue.enabled():
                # F2.5 path: banded queue (P1/P2/P3 + aging) with typed
                # backpressure. LOCAL_DELAYED keeps the lane queued
                # (never-skip-local); only deadline exhaustion rejects.
                _queued_run_id = output_file.stem

                def _on_wait(signal, waited_s, depth):
                    _write_progress(
                        progress_file, 0, config.max_tokens, waited_s, 0.0, None,
                        f"queued_{signal.value.replace('-', '_')}_depth{depth}",
                        role=config.role,
                    )

                _slot_queue.acquire(
                    _REPO_ROOT,
                    _queued_run_id,
                    _llama_url,
                    config.timeout_secs,
                    task_class=_task_class,
                    expected_infer_s=config.max_tokens / _LOCAL_TOK_PER_SEC,
                    on_wait=_on_wait,
                )
            else:
                wait_for_slot(_llama_url, config.timeout_secs)
        except SlotWaitTimeout as exc:
            elapsed = time.monotonic() - _start
            output_file.parent.mkdir(parents=True, exist_ok=True)
            output_file.write_text(f"Queued behind busy local inference slot: {exc}")
            _write_progress(
                progress_file,
                0,
                config.max_tokens,
                elapsed,
                0.0,
                None,
                "queued_timeout",
                role=config.role,
            )
            _write_timing_receipt(
                output_file,
                producer="direct_runner",
                task_id=task_id,
                output_task_id=task_id,
                call_number=None,
                invocation_sequence=None,
                streaming=True,
                timing_mode="live_stream",
                terminal_state="local_admission_timeout",
                failure_category="slot_wait_timeout",
                local_admission_started=_start,
                local_admission_completed=time.monotonic(),
            )
            return False

        def _release_queue_slot():
            # Idempotent: only clears this process's own running marker.
            if _queued_run_id is not None and _slot_queue is not None:
                try:
                    _slot_queue.release(_REPO_ROOT, _queued_run_id)
                except Exception:
                    pass

        # Commit-review verdicts are machine-read (aq-land, aq-review-receipt). Opt-in only: other reviewer calls (rsi_convene) want free text.
        _verdict_schema = (
            REVIEW_VERDICT_SCHEMA
            if config.role == "reviewer" and os.environ.get("AQ_LOCAL_VERDICT_SCHEMA") == "1"
            else None
        )
        attach_json_schema(payload, _verdict_schema, "review_verdict")
        _constrained = "response_format" in payload

        req = urllib.request.Request(
            f"{_llama_url}/v1/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        _gen_span = _maybe_span(
            "model.generate", task_type=config.task_type or "agent",
            max_tokens=config.max_tokens, role=config.role or "")
        _admission_completed = time.monotonic()
        _request_started = _admission_completed
        _request_started_utc = _timing_utc_now()
        _first_visible_content = None
        _first_visible_content_utc = None
        _write_timing_receipt(
            output_file,
            producer="direct_runner",
            task_id=task_id,
            output_task_id=task_id,
            call_number=None,
            invocation_sequence=None,
            streaming=True,
            timing_mode="live_stream",
            terminal_state="in_progress",
            local_admission_started=_start,
            local_admission_completed=_admission_completed,
            request_started=_request_started,
            request_started_utc=_request_started_utc,
        )
        try:
            with _gen_span as _span, urllib.request.urlopen(req, timeout=config.timeout_secs) as resp:
                tokens_in: Optional[int] = None
                tokens_out: Optional[int] = None
                _stream_toks = 0  # content-chunk count; proxy for tokens_out mid-stream
                _finish_reason = None
                _served_model = None
                resp.fp.raw._sock.settimeout(config.timeout_secs)
                # Phase 163: open file at stream start — write each content chunk
                # immediately so tail -f / dispatch.py watch sees live output.
                with open(output_file, "w", encoding="utf-8") as out_fh:
                    for raw_line in resp:
                        line = raw_line.decode("utf-8", errors="replace").strip()
                        if not line.startswith("data: "):
                            continue
                        data_str = line[6:]
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_str)
                            _served_model = chunk.get("model") or _served_model
                            # Usage chunk (include_usage=True) has choices:[] — independent
                            choices = chunk.get("choices") or []
                            if choices:
                                _finish_reason = choices[0].get("finish_reason") or _finish_reason
                                content = choices[0].get("delta", {}).get("content", "")
                                if content:
                                    out_fh.write(content)
                                    out_fh.flush()
                                    if _first_visible_content is None and content.strip():
                                        _first_visible_content = time.monotonic()
                                        _first_visible_content_utc = _timing_utc_now()
                                        _write_timing_receipt(
                                            output_file,
                                            producer="direct_runner",
                                            task_id=task_id,
                                            output_task_id=task_id,
                                            call_number=None,
                                            invocation_sequence=None,
                                            streaming=True,
                                            timing_mode="live_stream",
                                            terminal_state="in_progress",
                                            local_admission_started=_start,
                                            local_admission_completed=_admission_completed,
                                            request_started=_request_started,
                                            request_started_utc=_request_started_utc,
                                            first_visible_content=_first_visible_content,
                                            first_visible_content_utc=_first_visible_content_utc,
                                            first_visible_content_observation="output_file_flush",
                                        )
                                    _stream_toks += 1
                            usage = chunk.get("usage")
                            if isinstance(usage, dict) and usage:
                                if usage.get("prompt_tokens") is not None:
                                    tokens_in = usage.get("prompt_tokens")
                                if usage.get("completion_tokens") is not None:
                                    tokens_out = usage.get("completion_tokens")
                            # Progress sidecar: update every 10 content tokens
                            if _stream_toks > 0 and _stream_toks % 10 == 0:
                                elapsed = time.monotonic() - _start
                                tps = _stream_toks / elapsed if elapsed > 0 else 0.0
                                eta = (config.max_tokens - _stream_toks) / tps if tps > 0 else None
                                _write_progress(progress_file, _stream_toks, config.max_tokens,
                                                elapsed, tps, eta, "running",
                                                role=config.role, run_id=task_id)
                        except (json.JSONDecodeError, KeyError):
                            pass

            _release_queue_slot()
            _request_completed = time.monotonic()
            progress_toks = tokens_out if tokens_out is not None else _stream_toks
            elapsed = time.monotonic() - _start
            tps = progress_toks / elapsed if elapsed > 0 and progress_toks > 0 else 0.0
            _write_progress(progress_file, progress_toks, config.max_tokens, elapsed, tps, None, "done",
                            role=config.role, run_id=task_id)

            result = output_file.read_text() if output_file.exists() else ""
            if _constrained and _verdict_schema is not None:
                # Keep the text contract (Reviewed-head-sha / Review-Disposition lines) for
                # existing consumers; the raw JSON stays beside it. Invalid JSON is left as is.
                _rendered = render_review_verdict(result)
                if _rendered is not None:
                    Path(str(output_file) + ".verdict.json").write_text(result)
                    output_file.write_text(_rendered)
                    result = _rendered
            if tokens_in is not None or tokens_out is not None or _finish_reason or _served_model:
                Path(str(output_file) + ".usage.json").write_text(
                    json.dumps({"tokens_in": tokens_in, "tokens_out": tokens_out,
                                "finish_reason": _finish_reason, "model": _served_model})
                )
            # Emit agent_step_complete to feed training ingest pipeline.
            _emit_training_event(prompt, result, tokens_in, tokens_out, config.role)
            _write_timing_receipt(
                output_file,
                producer="direct_runner",
                task_id=task_id,
                output_task_id=task_id,
                call_number=None,
                invocation_sequence=None,
                streaming=True,
                timing_mode="live_stream",
                terminal_state="success",
                local_admission_started=_start,
                local_admission_completed=_admission_completed,
                request_started=_request_started,
                request_started_utc=_request_started_utc,
                first_visible_content=_first_visible_content,
                first_visible_content_utc=_first_visible_content_utc,
                first_visible_content_observation=(
                    "output_file_flush" if _first_visible_content is not None else "unavailable"
                ),
                request_completed=_request_completed,
                request_completed_utc=_timing_utc_now(),
            )
            return True

        except urllib.error.HTTPError as e:
            _release_queue_slot()
            _request_completed = time.monotonic()
            elapsed = time.monotonic() - _start
            _write_progress(progress_file, 0, config.max_tokens, elapsed, 0.0, None, "failed",
                            role=config.role, run_id=task_id)
            output_file.write_text(f"HTTP {e.code}: {e.read().decode()}")
            _write_timing_receipt(
                output_file,
                producer="direct_runner",
                task_id=task_id,
                output_task_id=task_id,
                call_number=None,
                invocation_sequence=None,
                streaming=True,
                timing_mode="live_stream",
                terminal_state="failure",
                failure_category=("http_4xx" if 400 <= e.code < 500 else "http_5xx"),
                local_admission_started=_start,
                local_admission_completed=_admission_completed,
                request_started=_request_started,
                request_started_utc=_request_started_utc,
                first_visible_content=_first_visible_content,
                first_visible_content_utc=_first_visible_content_utc,
                first_visible_content_observation=(
                    "output_file_flush" if _first_visible_content is not None else "unavailable"
                ),
                request_completed=_request_completed,
                request_completed_utc=_timing_utc_now(),
            )
            return False
        except Exception as e:
            _release_queue_slot()
            _request_completed = time.monotonic()
            elapsed = time.monotonic() - _start
            _write_progress(progress_file, 0, config.max_tokens, elapsed, 0.0, None, "failed",
                            role=config.role, run_id=task_id)
            # Preserve any partial output that streamed before the failure
            if output_file.exists() and output_file.stat().st_size > 0:
                try:
                    with open(output_file, "a", encoding="utf-8") as fh:
                        fh.write(f"\n\n[Error: {e}]")
                except Exception:
                    pass
            else:
                output_file.write_text(f"Error: {e}")
            _write_timing_receipt(
                output_file,
                producer="direct_runner",
                task_id=task_id,
                output_task_id=task_id,
                call_number=None,
                invocation_sequence=None,
                streaming=True,
                timing_mode="live_stream",
                terminal_state="failure",
                failure_category="request_error",
                local_admission_started=_start,
                local_admission_completed=_admission_completed,
                request_started=_request_started,
                request_started_utc=_request_started_utc,
                first_visible_content=_first_visible_content,
                first_visible_content_utc=_first_visible_content_utc,
                first_visible_content_observation=(
                    "output_file_flush" if _first_visible_content is not None else "unavailable"
                ),
                request_completed=_request_completed,
                request_completed_utc=_timing_utc_now(),
            )
            return False


class HybridRunner:
    """POST to hybrid-coordinator /query. Role passed in request body."""

    def run(self, config: TaskConfig, prompt: str, output_file: Path) -> bool:
        payload = json.dumps({
            "query": prompt,
            "mode": "auto",
            "prefer_local": True,
            "limit": 1,
            "role": config.role,
        }).encode()
        req = urllib.request.Request(
            f"{config.hybrid_url}/query",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=config.timeout_secs) as resp:
                data = json.loads(resp.read().decode())
                result = (
                    data.get("response") or data.get("answer")
                    or data.get("result") or json.dumps(data, indent=2)
                )
                output_file.write_text(result)
                usage = data.get("usage") or data.get("token_usage") or {}
                if usage or data.get("model"):
                    Path(str(output_file) + ".usage.json").write_text(json.dumps({
                        "tokens_in":  usage.get("prompt_tokens") or usage.get("input_tokens"),
                        "tokens_out": usage.get("completion_tokens") or usage.get("output_tokens"),
                        "model": data.get("model"),
                    }))
            return True
        except urllib.error.HTTPError as e:
            output_file.write_text(f"HTTP {e.code}: {e.read().decode()}")
            return False
        except Exception as e:
            output_file.write_text(f"Error: {e}")
            return False


class RalphRunner:
    """POST to ralph-wiggum /task endpoint."""

    def run(self, config: TaskConfig, prompt: str, output_file: Path) -> bool:
        payload = json.dumps({"prompt": prompt}).encode()
        req = urllib.request.Request(
            f"{config.ralph_url}/task",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=config.timeout_secs) as resp:
                data = json.loads(resp.read().decode())
                result = (
                    data.get("response") or data.get("result")
                    or json.dumps(data, indent=2)
                )
                output_file.write_text(result)
            return True
        except urllib.error.HTTPError as e:
            output_file.write_text(f"HTTP {e.code}: {e.read().decode()}")
            return False
        except Exception as e:
            output_file.write_text(f"Error: {e}")
            return False


# _AGENT_WALL_CLOCK_SECS: opt-in hard-cap override. Default 0 means no wall-clock
# cap; local agent sessions are governed by liveness/progress guards.
_AGENT_WALL_CLOCK_OVERRIDE = int(os.environ.get("AGENT_WALL_CLOCK_SECS", "0"))

_AGENT_NO_PROGRESS_OVERRIDE = int(os.environ.get("AGENT_NO_PROGRESS_SECS", "0"))


def _compute_agent_wall_clock(timeout_secs: int, max_calls: int) -> int:
    """Return optional wall-clock cap for agent tasks.

    max_calls is deprecated compatibility data. The local agent loop ignores it,
    and this wrapper must not turn it back into a hard cap. Operators can still
    set AGENT_WALL_CLOCK_SECS for a one-off bounded diagnostic run.
    """
    del timeout_secs, max_calls
    return _AGENT_WALL_CLOCK_OVERRIDE if _AGENT_WALL_CLOCK_OVERRIDE > 0 else 0


def _compute_agent_no_progress_timeout(timeout_secs: int) -> int:
    """Return the max silence window before an agent-loop child is reaped."""
    if _AGENT_NO_PROGRESS_OVERRIDE > 0:
        return _AGENT_NO_PROGRESS_OVERRIDE
    return int(max(14400.0, timeout_secs * 8))


def _artifact_mtime(paths: list[Path]) -> float:
    """Return the newest mtime among existing agent artifacts."""
    newest = 0.0
    for path in paths:
        try:
            newest = max(newest, path.stat().st_mtime)
        except OSError:
            continue
    return newest


_AGENT_STDERR_TAIL_BYTES = 2048
_AGENT_STDERR_CAPTURE_BYTES = 64 * 1024
_AGENT_REQUEST_LINE = re.compile(
    r"(?i)\b(?:prompt|task|tool(?:[_ -]?arguments?)?|arguments?|args?|environment|env)\b"
    r"(?:\s*[:=]|\s+[\[{]).*"
)
_AGENT_ENV_LINE = re.compile(r"^\s*[A-Z][A-Z0-9_]{2,}\s*=.*$")
_AGENT_CLI_VALUE = re.compile(
    r"(?i)(--(?:task|output|tool-manifest|role|timeout|max-calls))\s+\S+"
)


def _capture_stderr_tail(stream, buffer: bytearray) -> None:
    """Drain child stderr without retaining more than the diagnostic tail."""
    try:
        while chunk := stream.read(4096):
            buffer.extend(chunk)
            if len(buffer) > _AGENT_STDERR_CAPTURE_BYTES:
                del buffer[:-_AGENT_STDERR_CAPTURE_BYTES]
    except Exception:
        pass


def _sanitize_agent_stderr_tail(raw: bytes, prompt: str, grounded_prompt: str) -> str:
    """Return a bounded stderr diagnostic without request or environment payloads."""
    # Redact the complete bounded capture before applying the publication tail;
    # truncating first could retain an unlabeled suffix of a long sensitive value.
    text = raw.decode("utf-8", errors="replace")
    for sensitive in (prompt, grounded_prompt):
        if sensitive:
            text = text.replace(sensitive, "[REDACTED-REQUEST]")
    safe_lines = []
    for line in text.splitlines():
        # Preserve a terse failure line, but never its request/tool/env value.
        if _AGENT_REQUEST_LINE.search(line):
            safe_lines.append("[REDACTED-REQUEST-DATA]")
        elif _AGENT_ENV_LINE.match(line):
            safe_lines.append("[REDACTED-ENV]")
        else:
            safe_lines.append(_AGENT_CLI_VALUE.sub(r"\1 [REDACTED]", line))
    encoded = "\n".join(safe_lines).strip().encode("utf-8", errors="replace")
    return encoded[-_AGENT_STDERR_TAIL_BYTES:].decode("utf-8", errors="ignore")


def _terminate_agent_process(proc: subprocess.Popen, grace_seconds: float = 10.0) -> None:
    """Terminate the agent-loop process group, falling back to kill on timeout."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    except Exception:
        try:
            proc.terminate()
        except Exception:
            return
    try:
        proc.wait(timeout=grace_seconds)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    except Exception:
        try:
            proc.kill()
        except Exception:
            return
    try:
        proc.wait(timeout=grace_seconds)
    except Exception:
        pass


class AgentRunner:
    """Delegate to aq-agent-loop (keeps its own Python entry point)."""

    def __init__(self, script_dir: Path):
        self.agent_loop = script_dir / "aq-agent-loop"

    def run(self, config: TaskConfig, prompt: str, output_file: Path,
            max_calls: int = 0) -> bool:
        if not self.agent_loop.exists():
            output_file.write_text(f"Error: aq-agent-loop not found at {self.agent_loop}")
            return False
        wall_clock = _compute_agent_wall_clock(config.timeout_secs, max_calls)
        grounded_prompt = _augment_prompt_with_grounding(prompt)
        cmd = [
            sys.executable, str(self.agent_loop),
            "--task", grounded_prompt,
            "--output", str(output_file),
            "--timeout", str(config.timeout_secs),
            "--max-calls", str(max_calls),
            "--role", config.role,
        ]
        if config.task_type:
            cmd += ["--task-type", config.task_type]
        if getattr(config, "tool_manifest", "full") != "full":
            cmd += ["--tool-manifest", config.tool_manifest]
        child_env = dict(os.environ)
        if config.max_tokens > 0:
            cmd += ["--max-tokens", str(config.max_tokens)]
            child_env["LLAMA_MAX_TOKENS"] = str(config.max_tokens)
        try:
            output_file.parent.mkdir(parents=True, exist_ok=True)
            if not output_file.exists():
                output_file.write_text(
                    "Agent task started; waiting for aq-agent-loop output.\n",
                    encoding="utf-8",
                )
            _write_progress(
                Path(str(output_file) + ".progress.json"),
                tokens_out=0,
                max_tokens=config.max_tokens,
                elapsed_s=0.0,
                tok_per_sec=0.0,
                eta_s=None,
                status="agent-loop-started",
                role=config.role,
            )
            progress_path = Path(str(output_file) + ".progress.json")
            steps_path = Path(str(output_file) + ".steps.jsonl")
            stderr_path = Path(str(output_file) + ".stderr.log")
            # heartbeat_path is NOT in artifact_paths — watcher writes it every
            # 60s so external monitors can detect a stuck (LLM-queued) agent.
            # Keeping it out of artifact_paths prevents heartbeat writes from
            # resetting last_progress_at and masking genuine no-progress stalls.
            heartbeat_path = Path(str(output_file) + ".heartbeat.json")
            artifact_paths = [output_file, progress_path, steps_path]
            start = time.monotonic()
            last_progress_at = start
            last_heartbeat_at = start
            last_seen_mtime = _artifact_mtime(artifact_paths)
            no_progress_timeout = _compute_agent_no_progress_timeout(config.timeout_secs)
            proc = subprocess.Popen(
                cmd,
                start_new_session=True,
                stderr=subprocess.PIPE,
                env=child_env,
            )
            stderr_buffer = bytearray()
            stderr_reader = threading.Thread(
                target=_capture_stderr_tail,
                args=(proc.stderr, stderr_buffer),
                daemon=True,
            )
            stderr_reader.start()
            timeout_reason = ""
            while True:
                if proc.poll() is not None:
                    stderr_reader.join(timeout=1)
                    if proc.returncode == 0:
                        return True
                    stderr_tail = _sanitize_agent_stderr_tail(
                        bytes(stderr_buffer), prompt, grounded_prompt
                    )
                    try:
                        stderr_path.write_text(stderr_tail + ("\n" if stderr_tail else ""), encoding="utf-8")
                    except Exception:
                        pass
                    diagnostic = f"Agent loop exited with code {proc.returncode}."
                    if stderr_tail:
                        diagnostic += f"\nSanitized stderr tail:\n{stderr_tail}"
                    _write_progress(
                        progress_path,
                        tokens_out=0,
                        max_tokens=config.max_tokens,
                        elapsed_s=time.monotonic() - start,
                        tok_per_sec=0.0,
                        eta_s=None,
                        status="failed",
                        exit_code=proc.returncode,
                        stderr_tail=stderr_tail or None,
                        role=config.role,
                    )
                    output_file.write_text(diagnostic + "\n", encoding="utf-8")
                    return False
                now = time.monotonic()
                newest_mtime = _artifact_mtime(artifact_paths)
                if newest_mtime > last_seen_mtime:
                    last_seen_mtime = newest_mtime
                    last_progress_at = now
                # Heartbeat: written every 60s to a sidecar not tracked for
                # progress — lets dashboards/pending-update show "alive but waiting"
                # without disrupting the no-progress stall detector.
                if now - last_heartbeat_at >= 60.0:
                    last_heartbeat_at = now
                    elapsed = now - start
                    child_idle_s = now - last_progress_at
                    try:
                        _tmp = heartbeat_path.with_suffix(".heartbeat.tmp")
                        _tmp.write_text(json.dumps({
                            "status": "agent-loop-waiting",
                            "pid": proc.pid,
                            "elapsed_s": round(elapsed, 1),
                            "child_idle_s": round(child_idle_s, 1),
                            "no_progress_timeout_s": no_progress_timeout,
                            "wall_clock_s": wall_clock,
                            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        }))
                        _tmp.rename(heartbeat_path)
                    except Exception:
                        pass
                if wall_clock > 0 and now - start >= wall_clock:
                    timeout_reason = (
                        f"Agent wall-clock timeout after {wall_clock}s "
                        "(AGENT_WALL_CLOCK_SECS opt-in cap)."
                    )
                    break
                if now - last_progress_at >= no_progress_timeout:
                    timeout_reason = (
                        f"Agent no-progress timeout after {no_progress_timeout}s "
                        f"(no output/progress/steps artifact changed)."
                    )
                    break
                time.sleep(2.0)

            _terminate_agent_process(proc)
            # Do not join the reader here: a descendant may retain stderr after the
            # watchdog has reaped the leader.  Closing our read end unblocks it while
            # keeping the watchdog's terminal disposition prompt.
            try:
                proc.stderr.close()
            except Exception:
                pass
            stderr_tail = _sanitize_agent_stderr_tail(
                bytes(stderr_buffer), prompt, grounded_prompt
            )
            if proc.returncode not in (None, 0):
                try:
                    stderr_path.write_text(stderr_tail + ("\n" if stderr_tail else ""), encoding="utf-8")
                except Exception:
                    pass
            progress_snippet = ""
            try:
                progress_snippet = f"\nLast progress: {progress_path.read_text()[:400]}"
            except Exception:
                pass
            _write_progress(
                progress_path,
                tokens_out=0,
                max_tokens=config.max_tokens,
                elapsed_s=time.monotonic() - start,
                tok_per_sec=0.0,
                eta_s=None,
                status="failed",
                exit_code=proc.returncode if proc.returncode not in (None, 0) else None,
                stderr_tail=stderr_tail or None,
                role=config.role,
            )
            terminal_detail = f"{timeout_reason}{progress_snippet}"
            if proc.returncode not in (None, 0):
                terminal_detail += f"\nAgent loop exited with code {proc.returncode}."
            if stderr_tail:
                terminal_detail += f"\nSanitized stderr tail:\n{stderr_tail}"
            output_file.write_text(terminal_detail)
            return False
        except Exception as exc:
            progress_path = Path(str(output_file) + ".progress.json")
            _write_progress(
                progress_path,
                tokens_out=0,
                max_tokens=config.max_tokens,
                elapsed_s=0.0,
                tok_per_sec=0.0,
                eta_s=None,
                status="failed",
                role=config.role,
            )
            output_file.write_text(f"Agent runner error: {exc}")
            return False


# ── service check ─────────────────────────────────────────────────────────────

def _service_ok(url: str, name: str) -> bool:
    """Return True if GET <url>/health returns 200."""
    try:
        with urllib.request.urlopen(f"{url}/health", timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def _wait_for_service(url: str, name: str, max_wait_s: Optional[float] = None) -> bool:
    """Wait (bounded) for <url>/health to return 200, tolerating a restart.

    llama.cpp is deliberately restarted on system resume (llama-cpp-resume — the
    APU GPU state is invalid after suspend) and then cold-reloads the multi-GB
    model for ~30-120s; it also restarts on any transient failure. A single
    pre-flight _service_ok() would fail the whole dispatch with "not reachable"
    during that window — which is exactly what broke every task dispatched across
    a lid-close suspend/resume. Poll until the service is ready (or the bound is
    hit) so a dispatch survives a resume instead of erroring. Env override:
    AQ_SERVICE_WAIT_S (default 180s, comfortably over the model cold-load).
    """
    if max_wait_s is None:
        try:
            max_wait_s = float(os.getenv("AQ_SERVICE_WAIT_S", "180"))
        except ValueError:
            max_wait_s = 180.0
    if _service_ok(url, name):
        return True
    deadline = time.monotonic() + max_wait_s
    delay = 2.0
    while time.monotonic() < deadline:
        time.sleep(min(delay, max(0.5, deadline - time.monotonic())))
        if _service_ok(url, name):
            return True
        delay = min(delay * 1.5, 10.0)
    return False


# ── embedded-assist pre-context ──────────────────────────────────────────────

def _detect_code_lang(prompt: str) -> str:
    """Return primary code language detected from prompt keywords, or '' for general."""
    p = prompt[:400].lower()
    if any(k in p for k in ("nix ", ".nix", "nixos", "flake", "pkgs.", "lib.", "mkmodule")):
        return "nix"
    if any(k in p for k in ("def ", "class ", "import ", "async def", ".py", "python")):
        return "python"
    if any(k in p for k in ("#!/bin/bash", "#!/usr/bin/env bash", ".sh", "systemd", "nixos-rebuild")):
        return "bash"
    return ""


_FALSY_ROUTING_VALUES = frozenset({"0", "false", "no", "off"})


def _default_switchboard_url() -> str:
    port = os.environ.get("SWITCHBOARD_PORT", "8085").strip() or "8085"
    return (os.environ.get("SWITCHBOARD_URL") or f"http://127.0.0.1:{port}").strip().rstrip("/")


def _default_litellm_url() -> str:
    port = os.environ.get("LITELLM_PORT", "4000").strip() or "4000"
    return (os.environ.get("LITELLM_URL") or f"http://127.0.0.1:{port}").strip().rstrip("/")


def _is_tcp_reachable(url: str, timeout: float = 0.5) -> bool:
    try:
        parsed = urllib.parse.urlparse(url)
        host = parsed.hostname
        if not host:
            return False
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def resolve_switchboard_or_litellm_url(
    *,
    switchboard_url: str | None = None,
    litellm_url: str | None = None,
    check_reachable: bool = True,
    timeout: float = 0.5,
) -> str:
    """Resolve the active assist gateway URL, preferring LiteLLM with switchboard fallback.

    Prefers ``LITELLM_URL`` (env-configured or default loopback ``:4000``) whenever
    ``USE_LITELLM_ROUTING`` is not explicitly falsy (``0``/``false``/``no``/``off``)
    and the LiteLLM endpoint is reachable, falling back transparently to
    ``SWITCHBOARD_URL`` (``:8085``) so zero existing callers break.
    """
    fallback = (switchboard_url or _default_switchboard_url()).strip().rstrip("/")
    env_flag = os.environ.get("USE_LITELLM_ROUTING")
    if env_flag is not None and env_flag.strip().lower() in _FALSY_ROUTING_VALUES:
        return fallback

    candidate = (litellm_url or _default_litellm_url()).strip().rstrip("/")
    if not candidate:
        return fallback

    if _resolve_llm_endpoint is not None:
        return _resolve_llm_endpoint(
            use_litellm=True,
            litellm_url=candidate,
            llama_url=fallback,
            check_reachable=check_reachable,
            timeout=timeout,
        )

    if check_reachable and not _is_tcp_reachable(candidate, timeout=timeout):
        return fallback
    return candidate


def select_available_dispatch_model(
    candidates: list[str],
    *,
    litellm_url: str | None = None,
    forbidden: set[str] | None = None,
    timeout: float = 1.0,
    probe_remote: bool = True,
) -> tuple[str | None, list[dict]]:
    """Per-model availability admission via LiteLLM Router (Rule 18)."""
    try:
        from model_availability import ModelAvailabilityRouter
    except ImportError:
        return (candidates[0] if candidates else None), []
    router = ModelAvailabilityRouter(litellm_url=litellm_url or _default_litellm_url())
    selected, checks = router.select_available_model(
        candidates, forbidden=forbidden, timeout=timeout, probe_remote=probe_remote
    )
    return selected, [c.to_dict() for c in checks]


def resolve_dispatch_route_plan(
    task_class: str,
    candidates: list[str],
    *,
    litellm_url: str | None = None,
    forbidden: set[str] | None = None,
    timeout: float = 1.0,
    probe_remote: bool = True,
) -> dict:
    """Single routing-owner admission plan backed by LiteLLM Router (S3/S4)."""
    from model_availability import ModelAvailabilityRouter

    router = ModelAvailabilityRouter(litellm_url=litellm_url or _default_litellm_url())
    return router.resolve_route_plan(
        task_class, candidates, forbidden=forbidden, timeout=timeout, probe_remote=probe_remote
    )


def classify_work_class(
    paths: list[str],
    *,
    role: str = "implementer",
    complexity: str = "medium",
    modality: str = "code",
    diff_stats: dict | None = None,
    claimed: str | None = None,
    check_reachable: bool = False,
) -> dict:
    """Build a versioned work-class record wired to LiteLLM Router / switchboard (agentic-routing S2/S3)."""
    from risk_tier import build_work_class_record

    record = build_work_class_record(
        paths,
        role=role,
        complexity=complexity,
        modality=modality,
        diff_stats=diff_stats,
        claimed=claimed,
    )
    record["routing_endpoint"] = resolve_switchboard_or_litellm_url(check_reachable=check_reachable)
    return record


def _embedded_assist_prefetch(
    prompt: str,
    switchboard_url: str | None = None,
    timeout: float = 8.0,
) -> str:
    """Query embedded-assist for relevant skill/pattern context before main inference.

    Prefers LiteLLM when reachable and falls back transparently to switchboard.
    Returns a formatted context block, or "" on any failure (never blocks main task).

    Called automatically when mode="direct" to inject coding pattern context.
    Short timeout (8s) — if the model is busy, we skip and proceed without.
    """
    primary_url = (
        resolve_switchboard_or_litellm_url()
        if switchboard_url is None
        else switchboard_url.strip().rstrip("/")
    )
    if not primary_url:
        return ""
    lang = _detect_code_lang(prompt)
    prompt_lower = prompt[:300].lower()
    is_debug = any(k in prompt_lower for k in ("debug", "error", "traceback", "fail", "broken", "fix"))
    if is_debug:
        lang_hint = f" ({lang.upper()} context)" if lang else ""
        query = (
            f"For this debugging task{lang_hint}: state (1) the most likely root cause and (2) the first diagnostic step. "
            f"≤80 words:\n{prompt[:200]}"
        )
    elif lang:
        query = (
            f"For this {lang.upper()} task: state (1) the critical constraint to respect and (2) the first concrete step. "
            f"≤80 words:\n{prompt[:200]}"
        )
    else:
        query = (
            f"Identify 2 critical rules or patterns most relevant to this task. "
            f"Be concise (≤80 words total):\n{prompt[:200]}"
        )
    # Switchboard forces stream=True for local targets regardless of the request value.
    # Send stream=True explicitly so is_stream is set before the override, ensuring a
    # proper SSE response that we can parse line-by-line (not truncated 2-chunk SSE).
    payload = {
        "model": os.environ.get("EMBEDDED_ASSIST_MODEL", "embedded-assist"),
        "messages": [{"role": "user", "content": query}],
        "max_tokens": 120,
        "stream": True,
        "chat_template_kwargs": {"enable_thinking": False},
        "frequency_penalty": 0.0,
    }
    fallback_url = _default_switchboard_url()
    candidates = [primary_url]
    if fallback_url and fallback_url != primary_url:
        candidates.append(fallback_url)

    for target_url in candidates:
        headers = {
            "Content-Type": "application/json",
            "X-AI-Profile": "embedded-assist",
            "X-AI-Route": "local",
        }
        litellm_key = os.environ.get("LITELLM_API_KEY", "").strip()
        if litellm_key and target_url != fallback_url:
            headers["Authorization"] = f"Bearer {litellm_key}"
        try:
            req = urllib.request.Request(
                f"{target_url}/v1/chat/completions",
                data=json.dumps(payload).encode(),
                headers=headers,
                method="POST",
            )
            chunks: list[str] = []
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data: "):
                        continue
                    data_str = line[6:]
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                        delta = (chunk.get("choices") or [{}])[0].get("delta", {})
                        content = delta.get("content", "")
                        if content:
                            chunks.append(content)
                    except (json.JSONDecodeError, KeyError, IndexError):
                        continue
            text = "".join(chunks).strip()
            if text:
                return f"[embedded-assist context]\n{text}\n[/embedded-assist context]\n\n"
        except Exception as exc:
            _ = exc
            continue
    return ""


# ── local context supply chain (Slice 0.1) ───────────────────────────────────
# Front-loads prior knowledge (codebase history, error-solutions, best-practices,
# skills-patterns, wiki-sections, agent semantic memory) into the prompt ONCE at
# dispatch time instead of leaving Qwen to rediscover it via slow in-loop
# query_aidb/get_hint calls. SSOT: .agents/plans/local-context-supply-chain/DESIGN.md
# (Slice 0.1). Kill switch: AQ_CONTEXT_ASSEMBLER=0. Fail-open — any failure here
# (import, embed, Qdrant) must never block or alter a dispatch's outcome.

_context_assembler = None  # type: ignore[assignment]
_CONTEXT_ASSEMBLER_IMPORT_TRIED = False


def _load_context_assembler():
    """Lazy, best-effort import of ai-stack/local-agents/context_assembler.py.
    Returns the module, or None if unavailable — caller treats None as skip."""
    global _context_assembler, _CONTEXT_ASSEMBLER_IMPORT_TRIED
    if _CONTEXT_ASSEMBLER_IMPORT_TRIED:
        return _context_assembler
    _CONTEXT_ASSEMBLER_IMPORT_TRIED = True
    try:
        _local_agents_dir = _REPO_ROOT / "ai-stack" / "local-agents"
        if str(_local_agents_dir) not in sys.path:
            sys.path.insert(0, str(_local_agents_dir))
        import context_assembler  # type: ignore  # noqa: E402
        _context_assembler = context_assembler
    except Exception:
        _context_assembler = None
    return _context_assembler


def _log_context_assembly(output_file: Path, assembled) -> None:
    """Persist assembler tokens/source-count as a standalone sidecar so a run
    can be PROVEN to have fired the front-loaded context path (Slice 0.1
    Definition-of-Done: observable). Deliberately a separate file from
    progress.json, which the runner overwrites on every tick — this one is
    written once, at dispatch time, and stays readable for the task's life.
    Never raises."""
    try:
        sidecar = Path(str(output_file) + ".context.json")
        sidecar.write_text(json.dumps({
            "tokens": assembled.tokens,
            "source_count": len(assembled.sources),
            "collections_hit": assembled.stats.get("collections_hit"),
            "collections_queried": assembled.stats.get("collections_queried"),
            "sources": assembled.sources,
        }))
    except Exception:
        pass


def build_causal_packet_prompt(
    task: str,
    files: list[str] | None = None,
    *,
    max_tokens: int = 1200,
) -> str:
    """Build a strictly token-bounded causal context packet prompt prefix.

    Fails open to '' when causal_context is unavailable or an error occurs so
    subagent dispatch is never blocked.
    """
    try:
        import causal_context as _causal_context  # type: ignore
        return _causal_context.build_causal_packet_prompt(
            task,
            files,
            max_tokens=max_tokens,
            repo_root=_REPO_ROOT,
        )
    except Exception:
        return ""


def _apply_causal_context_packet(prompt: str) -> str:
    """Opt-in causal context prefix enrichment for subagent dispatches.

    Enabled when AQ_CAUSAL_CONTEXT_PACKET=1. Fails open on any error.
    """
    if os.environ.get("AQ_CAUSAL_CONTEXT_PACKET", "0") != "1":
        return prompt
    if "<causal-context-packet>" in prompt:
        return prompt
    with contextlib.suppress(Exception):
        candidates = re.findall(r"(?<![/\w.-])([a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)+)", prompt)
        repo_files = [
            c for c in dict.fromkeys(candidates)
            if not c.startswith("..") and (_REPO_ROOT / c).is_file()
        ][:6]
        prefix = build_causal_packet_prompt(prompt[:400], files=repo_files, max_tokens=1200)
        if prefix:
            return prefix + "\n\n" + prompt
    return prompt


def _apply_context_assembler(prompt: str, task_id: str, output_file: Path) -> str:
    """Prepend front-loaded prior-knowledge context to `prompt` for local
    inference modes (direct/agent). Returns `prompt` unchanged on any error,
    when disabled (AQ_CONTEXT_ASSEMBLER=0), or when nothing relevant was
    found — never raises, never blocks dispatch."""
    if os.environ.get("AQ_CONTEXT_ASSEMBLER", "1") == "0":
        return prompt
    mod = _load_context_assembler()
    if mod is None:
        return prompt
    try:
        # Reserve turn-to-turn headroom beneath LLAMA_MAX_PROMPT_CHARS for the
        # system/tool contract, bounded skill projection, and tool results.
        assembled = mod.assemble_context(prompt, task_id=task_id, token_budget=1_500)
        _log_context_assembly(output_file, assembled)
        if assembled.text:
            return assembled.text + "\n\n" + prompt
    except Exception:
        pass
    return prompt


# ── code validation ───────────────────────────────────────────────────────────

def _validate_code_blocks(result_text: str) -> str:
    """Extract and syntax-validate Python and Bash code blocks from result.

    Returns a compact validation report appended to the output, or "".
    Uses py_compile for Python blocks and bash -n for Bash blocks.
    """
    import re, tempfile
    lines = result_text.splitlines()
    blocks: list[tuple[str, str]] = []
    in_block = False
    lang = ""
    buf: list[str] = []

    for line in lines:
        if not in_block:
            m = re.match(r"^```(\w+)", line)
            if m:
                lang = m.group(1).lower()
                in_block = True
                buf = []
        else:
            if line.startswith("```"):
                if buf:
                    blocks.append((lang, "\n".join(buf)))
                in_block = False
                buf = []
                lang = ""
            else:
                buf.append(line)

    if not blocks:
        return ""

    reports: list[str] = []
    for lang, code in blocks:
        if lang in ("python", "py"):
            with tempfile.NamedTemporaryFile(suffix=".py", mode="w", delete=False) as f:
                f.write(code)
                fname = f.name
            try:
                result = subprocess.run(
                    [sys.executable, "-m", "py_compile", fname],
                    capture_output=True, text=True, timeout=5,
                )
                if result.returncode != 0:
                    err = (result.stderr or "unknown error").strip()[:200]
                    reports.append(f"Python syntax ERROR: {err}")
                else:
                    reports.append("Python syntax: OK")
            except Exception as e:
                reports.append(f"Python syntax check failed: {e}")
            finally:
                Path(fname).unlink(missing_ok=True)
        elif lang in ("bash", "sh", "shell"):
            with tempfile.NamedTemporaryFile(suffix=".sh", mode="w", delete=False) as f:
                f.write(code)
                fname = f.name
            try:
                result = subprocess.run(
                    ["bash", "-n", fname],
                    capture_output=True, text=True, timeout=5,
                )
                if result.returncode != 0:
                    err = (result.stderr or "unknown error").strip()[:200]
                    reports.append(f"Bash syntax ERROR: {err}")
                else:
                    reports.append("Bash syntax: OK")
            except Exception as e:
                reports.append(f"Bash syntax check failed: {e}")
            finally:
                Path(fname).unlink(missing_ok=True)
        elif lang == "nix":
            with tempfile.NamedTemporaryFile(suffix=".nix", mode="w", delete=False) as f:
                f.write(code)
                fname = f.name
            try:
                result = subprocess.run(
                    ["nix-instantiate", "--parse", fname],
                    capture_output=True, text=True, timeout=8,
                )
                if result.returncode != 0:
                    err = (result.stderr or "unknown error").strip()[:200]
                    reports.append(f"Nix syntax ERROR: {err}")
                else:
                    reports.append("Nix syntax: OK")
            except FileNotFoundError:
                pass  # nix-instantiate not available, skip silently
            except Exception as e:
                reports.append(f"Nix syntax check failed: {e}")
            finally:
                Path(fname).unlink(missing_ok=True)

    if not reports:
        return ""
    return "\n\n---\n[code-validation]\n" + "\n".join(reports) + "\n[/code-validation]"


# ── C2-SCI B3: authenticated scheduler-context ingress adapter ─────────────────
# Foundation C, C2-SCI subslice B3 (design §1 row 2, §4). Flag-gated
# `CAPABILITY_SCHEDULER_CONTEXT_ISSUER` (default "0"/unset). Self-contained,
# INERT: not called from `dispatch_task()`/`main()` in this subslice — dispatch.py
# today performs NO context deserialization on any code path, and that stays true
# regardless of this flag's value (byte-parity requirement) until a future,
# separately-flagged (`CAPABILITY_SCHEDULER_LEASE_GATE`, C6) wiring slice makes
# `slot_queue` actually consume this. See
# `.agents/plans/aqos-foundation-c/C2-SCHEDULER-CONTEXT-ISSUER-DESIGN-20260806.md`
# rev4 §1/§4 + the FREEZE doc's B3 scope.
#
# Trust model (unchanged from the issuer's own docstring — this is the ingress
# mirror of it): a scheduler-context is authoritative ONLY once it (1) verifies
# as a genuine Ed25519 signature by an ACTIVE key in
# `config/aqos/c6-scheduler-signer-keys.json` (a key family distinct from the C2
# admission-lease signer), (2) targets exactly this audience
# (`aq-f2.5-slot-queue`), (3) is not expired, and (4) is not epoch-stale against
# the authoritative epoch. `verify_ingress_scheduler_context()` below NEVER
# deserializes/trusts its `candidate` argument as a context absent that full
# chain — a dict that merely LOOKS like a context (forged signature, wrong
# audience, expired, stale epoch, or not even a mapping) is REJECTED, never
# silently accepted. No signing key is read or held here (public-verify only).

DEFAULT_SCHEDULER_SIGNER_KEYS_PATH = _REPO_ROOT / "config" / "aqos" / "c6-scheduler-signer-keys.json"
SCHEDULER_CONTEXT_AUDIENCE = "aq-f2.5-slot-queue"
SCHEDULER_CONTEXT_SCHEMA = "aq.scheduler-lease-context/1"

DENY_INGRESS_NOT_A_MAPPING = "context-not-a-mapping"
DENY_INGRESS_WRONG_SCHEMA = "context-wrong-schema"
DENY_INGRESS_UNVERIFIED = "context-unverified"
DENY_INGRESS_WRONG_AUDIENCE = "context-wrong-audience"
DENY_INGRESS_EXPIRED = "context-expired"
DENY_INGRESS_EPOCH_STALE = "context-epoch-stale"
DENY_INGRESS_KEYS_UNAVAILABLE = "signer-allowlist-unavailable"


def _scheduler_context_issuer_enabled() -> bool:
    return os.environ.get("CAPABILITY_SCHEDULER_CONTEXT_ISSUER", "0") == "1"


def _load_scheduler_signer_keys_json(path: Optional[Path] = None) -> dict:
    """Parsed dict only (never raw file text — a string would deny-ALL inside
    `verify_authoritative` for the wrong reason). ANY read/parse failure
    (missing file, bad JSON, non-dict top level) yields the deny-all sentinel
    `{}` and MUST NOT propagate — mirrors
    `capability_lease_gate.py::_load_lease_signer_keys_json`'s local
    fail-closed discipline exactly."""
    target = path if path is not None else DEFAULT_SCHEDULER_SIGNER_KEYS_PATH
    try:
        loaded = json.loads(Path(target).read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        return {}


def verify_ingress_scheduler_context(
    candidate,
    signer_keys_json=None,
    current_epoch: int = 0,
    now=None,
) -> dict:
    """Authenticated ingress adapter. `candidate` is whatever a caller
    presents as a scheduler-context — NEVER assumed to be one. Returns
    `{"ok": True, "context": {...}}` only after the full verify chain
    (schema tag -> signature/active-key -> audience -> freshness -> epoch)
    passes, else `{"ok": False, "reason": DENY_INGRESS_*}`. Never raises.

    `signer_keys_json`: parsed dict (e.g. from `_load_scheduler_signer_keys_json`);
    `None` triggers a local load of the default path. A caller-supplied
    non-mapping `candidate` is rejected at the first check — this function
    never calls `dict(candidate)` or otherwise coerces untrusted input before
    validating it.
    """
    try:
        if not isinstance(candidate, dict):
            return {"ok": False, "reason": DENY_INGRESS_NOT_A_MAPPING, "context": None}
        if candidate.get("schema") != SCHEDULER_CONTEXT_SCHEMA:
            return {"ok": False, "reason": DENY_INGRESS_WRONG_SCHEMA, "context": None}

        keys_json = signer_keys_json if signer_keys_json is not None else _load_scheduler_signer_keys_json()
        try:
            import scheduler_context_issuer as _sci  # noqa: E402 — lazy: sibling in scripts/ai/lib
        except Exception:
            return {"ok": False, "reason": DENY_INGRESS_KEYS_UNAVAILABLE, "context": None}

        verdict = _sci.verify_scheduler_context(candidate, keys_json)
        if not verdict.ok:
            return {"ok": False, "reason": DENY_INGRESS_UNVERIFIED, "context": None}

        if candidate.get("audience") != SCHEDULER_CONTEXT_AUDIENCE:
            return {"ok": False, "reason": DENY_INGRESS_WRONG_AUDIENCE, "context": None}

        try:
            if _sci.cl.is_expired(candidate, now=now):
                return {"ok": False, "reason": DENY_INGRESS_EXPIRED, "context": None}
            if _sci.cl.epoch_stale(candidate, current_epoch):
                return {"ok": False, "reason": DENY_INGRESS_EPOCH_STALE, "context": None}
        except Exception:
            # A malformed expires_at/revocation_epoch on an otherwise-signed
            # context is still a deny, never a pass-through — total function.
            return {"ok": False, "reason": DENY_INGRESS_UNVERIFIED, "context": None}

        return {"ok": True, "reason": "ok", "context": dict(candidate)}
    except Exception:  # noqa: BLE001 — total function, never raises into a caller
        return {"ok": False, "reason": DENY_INGRESS_UNVERIFIED, "context": None}


# ── dispatch core ─────────────────────────────────────────────────────────────

def dispatch_task(
    config: TaskConfig,
    prompt: str,
    task_id: str,
    output_file: Path,
    registry: TaskRegistry,
    script_dir: Path,
    pre_registered: bool = False,
    max_calls: int = 0,
) -> bool:
    """Run a task: registry append → service check → runner → registry update.

    Returns True on success, False on failure.
    Writes result (or error text) to output_file regardless of outcome.

    pre_registered: if True, skip the initial registry.append / record_dispatch
    (caller already wrote them before any blocking operation).
    """
    output_file.parent.mkdir(parents=True, exist_ok=True)

    if not pre_registered:
        # Registry: append running entry with our own PID
        registry.append(
            task_id=task_id,
            description=prompt,
            output_file=str(output_file),
            mode=config.mode,
            role=config.role,
            pid=os.getpid(),
        )
        # Cross-session persistence
        registry.record_dispatch(
            task_id=task_id,
            agent=f"local-{config.mode}",
            output_file=str(output_file),
            objective=prompt,
        )

    # Service availability pre-check
    _service_urls = {
        "direct": (config.llama_url,  "llama.cpp"),
        "ralph":  (config.ralph_url,  "ralph-wiggum"),
        "hybrid": (config.hybrid_url, "hybrid-coordinator"),
        "agent":  (config.llama_url,  "llama.cpp"),
    }
    url, svc_name = _service_urls[config.mode]
    if not _wait_for_service(url, svc_name):
        msg = f"Error: {svc_name} is not reachable at {url}/health (waited for it to come back)"
        output_file.write_text(msg)
        registry.update_status(task_id, "failed")
        registry.record_completion(task_id, "failed")
        return False

    # Control-plane S3/S4: single routing owner + per-model availability admission.
    # Degrades gracefully to local-fallback when LiteLLM is offline in unit tests.
    _default_candidate = (os.environ.get("AQ_DISPATCH_MODEL") or f"local-{config.mode}").strip()
    _candidates = [
        c.strip()
        for c in os.environ.get("AQ_DISPATCH_CANDIDATES", _default_candidate).split(",")
        if c.strip()
    ] or [_default_candidate]
    _forbidden = {
        m.strip()
        for m in os.environ.get("AQ_DISPATCH_FORBIDDEN_MODELS", "").split(",")
        if m.strip()
    }
    _probe_remote = (
        os.environ.get("AQ_DISPATCH_PROBE_REMOTE", "1").strip().lower()
        not in _FALSY_ROUTING_VALUES
    )
    _route_plan = resolve_dispatch_route_plan(
        getattr(config, "task_type", None) or config.mode,
        _candidates,
        forbidden=_forbidden or None,
        timeout=0.5,
        probe_remote=_probe_remote,
    )
    _selected_model, _availability_checks = select_available_dispatch_model(
        _candidates,
        forbidden=_forbidden or None,
        timeout=0.5,
        probe_remote=False,
    )
    if not _route_plan.get("admitted", True) or _selected_model is None:
        msg = (
            "Error: dispatch route denied by control-plane policy "
            f"(candidates={_candidates}, checks={_route_plan.get('checks', _availability_checks)})"
        )
        output_file.write_text(msg)
        registry.update_status(task_id, "failed")
        registry.record_completion(task_id, "failed")
        return False

    # Local Context Supply Chain (Slice 0.1): front-load prior knowledge
    # (codebase-context/error-solutions/best-practices/skills-patterns/
    # wiki-sections/agent-memory-semantic) ONCE before the agent prompt is
    # assembled, on the local-inference dispatch path (direct/agent modes —
    # hybrid/ralph proxy to their own services and assemble their own
    # context). Kill switch: AQ_CONTEXT_ASSEMBLER=0.
    if config.mode in ("direct", "agent"):
        prompt = _apply_context_assembler(prompt, task_id, output_file)
        prompt = _apply_causal_context_packet(prompt)

    # Embedded-assist pre-context for direct/coding tasks.
    # Prefers LiteLLM when reachable and falls back transparently to switchboard.
    if config.mode == "direct":
        ea_url = resolve_switchboard_or_litellm_url()
        ea_context = _embedded_assist_prefetch(prompt, ea_url)
        if ea_context:
            prompt = ea_context + prompt

    # Select and run runner
    runners = {
        "direct": DirectRunner(),
        "hybrid": HybridRunner(),
        "ralph":  RalphRunner(),
        "agent":  AgentRunner(script_dir),
    }
    runner = runners[config.mode]
    _run_kwargs = (
        {"max_calls": max_calls}
        if config.mode == "agent"
        else {"task_id": task_id}
        if config.mode == "direct"
        else {}
    )
    success = runner.run(config, prompt, output_file, **_run_kwargs)

    # Code validation: append syntax check report to output for direct-mode tasks.
    if success and config.mode == "direct" and output_file.exists():
        try:
            result_text = output_file.read_text()
            validation = _validate_code_blocks(result_text)
            if validation:
                output_file.write_text(result_text + validation)
        except Exception:
            pass

    # Update token usage sidecar if present
    usage_file = Path(str(output_file) + ".usage.json")
    served_model = None
    if usage_file.exists():
        try:
            usage = json.loads(usage_file.read_text())
            served_model = usage.get("model")
            registry.update_tokens(
                task_id,
                usage.get("tokens_in"),
                usage.get("tokens_out"),
            )
            registry.update_finish_reason(task_id, usage.get("finish_reason"))
            usage_file.unlink(missing_ok=True)
        except Exception:
            pass

    try:
        registry.update_model(task_id, served_model)
    except Exception as e:  # evidence is additive; never fail a delegation on it
        print(f"[dispatch] model record skipped: {e}", file=sys.stderr)
    status = "done" if success else "failed"
    registry.update_status(task_id, status)
    registry.record_completion(task_id, status)
    # Measurement only: actual-vs-cap tokens for a brief-driven run (AQ_BRIEF_FILE set by delegate-to-local).
    _brief = os.environ.get("AQ_BRIEF_FILE")
    if _brief:
        try:
            from brief_caps import measure as _measure_brief  # type: ignore
            _measure_brief(registry.delegation_dir, task_id, Path(_brief).read_text(encoding="utf-8"),
                           lane=f"local-{config.mode}")
        except Exception as e:  # never fail a delegation on a measurement error
            print(f"[dispatch] brief-caps measurement skipped: {e}", file=sys.stderr)
    return success


# ── CLI ───────────────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dispatch.py")
    sub = parser.add_subparsers(dest="subcmd", required=True)

    # delegate subcommand
    d = sub.add_parser("delegate", help="Dispatch a local task")
    d.add_argument("--task-id",       required=True)
    d.add_argument("--output",        required=True)
    d.add_argument("--mode",          default="auto",
                   choices=["auto", "agent", "hybrid", "direct", "ralph"],
                   help="Routing mode; 'auto' runs classify_mode() heuristic (default)")
    d.add_argument("--task-type",     default=None,
                   choices=[
                       "auto", "structured", "lookup", "code", "reasoning", "agent",
                       "research", "analysis", "analysis_only", "research_only",
                       "planning", "prd", "deep_reasoning",
                   ],
                   help="Modal payload profile; None/'auto' runs classify_task_type() (default)")
    d.add_argument("--role",          default="auto",
                   help="Authority role; 'auto' (default) infers from the task via auto_assign")
    d.add_argument("--prompt",        required=True)
    d.add_argument("--timeout",       type=int, default=300)
    d.add_argument("--max-tokens",    type=int, default=None)
    d.add_argument("--max-calls",     type=int, default=0,
                   help="Deprecated compatibility flag; 0/unset means unlimited")
    d.add_argument("--tool-manifest", default="full",
                   choices=["full", "self-improvement"],
                   help="Tool set for agent mode: 'full' (29 tools) or 'self-improvement' (6 tools) [default: full]")
    d.add_argument("--delegation-dir", required=True)
    d.add_argument("--llama-url",     default="http://127.0.0.1:8080")
    d.add_argument("--hybrid-url",    default="http://127.0.0.1:8003")
    d.add_argument("--ralph-url",     default="http://127.0.0.1:8004")
    d.add_argument("--script-dir",    default=None)

    # subcommands that act on the registry
    for name in ("list", "monitor", "kill-all"):
        p = sub.add_parser(name)
        p.add_argument("--delegation-dir", required=True)

    rs = sub.add_parser("repair-stale")
    rs.add_argument("--delegation-dir", required=True)
    rs.add_argument("--apply", action="store_true")
    rs.add_argument("--dry-run", action="store_true")

    for name in ("status", "check", "repair-status", "cancel"):
        p = sub.add_parser(name)
        p.add_argument("task_id")
        p.add_argument("--delegation-dir", required=True)

    # watch subcommand — Phase 163: live tail of running task output + progress
    w = sub.add_parser("watch", help="Tail a running task with live progress metrics")
    w.add_argument("task_id")
    w.add_argument("--delegation-dir", required=True)
    w.add_argument("--interval", type=float, default=2.0,
                   help="Poll interval in seconds (default: 2)")

    return parser


def _cmd_watch(args: argparse.Namespace) -> int:
    """Phase 163: tail a running dispatch task with live progress metrics.

    Polls the output file for new content and the .progress.json sidecar for
    metrics. Exits when the task reaches done/failed status. Ctrl-C detaches
    cleanly without killing the background task.
    """
    delegation_dir = Path(args.delegation_dir)
    registry = TaskRegistry(delegation_dir)
    entry = registry.get(args.task_id)
    if not entry:
        print(f"Task {args.task_id!r} not found in registry.", file=sys.stderr)
        return 1

    output_path_str = entry.get("output_file", "")
    output_path = Path(output_path_str) if output_path_str else None
    progress_path = Path(str(output_path) + ".progress.json") if output_path else None
    interval = getattr(args, "interval", 2.0)
    pos = 0  # byte position in output file (tracks new bytes to display)

    print(f"[watch] task={args.task_id}", flush=True)
    if output_path:
        print(f"[watch] output={output_path}", flush=True)
    print("[watch] Ctrl-C to detach (task keeps running)", flush=True)
    print("-" * 60, flush=True)

    try:
        while True:
            # Stream new output
            if output_path and output_path.exists():
                try:
                    with open(output_path, "rb") as f:
                        f.seek(pos)
                        new_bytes = f.read()
                    if new_bytes:
                        sys.stdout.write(new_bytes.decode("utf-8", errors="replace"))
                        sys.stdout.flush()
                        pos += len(new_bytes)
                except Exception:
                    pass

            # Read progress sidecar
            prog = None
            if progress_path and progress_path.exists():
                try:
                    prog = json.loads(progress_path.read_text())
                except Exception:
                    pass

            status = "unknown"
            if prog:
                status = prog.get("status", "unknown")
                toks = prog.get("tokens_out", 0)
                max_t = prog.get("max_tokens", 0)
                pct = f"{100 * toks // max_t}%" if max_t else "?%"
                elapsed = prog.get("elapsed_s", 0)
                tps = prog.get("tok_per_sec", 0)
                eta = prog.get("eta_s")
                eta_str = f"  eta={int(eta)}s" if eta else ""
                print(
                    f"\n[progress] {status}  {toks}/{max_t} tok ({pct})"
                    f"  elapsed={elapsed:.0f}s  {tps:.1f} tok/s{eta_str}",
                    flush=True,
                )
            else:
                # Fall back to registry status when sidecar not yet created
                entry = registry.get(args.task_id)
                if entry:
                    status = entry.get("status", "unknown")

            if status in ("done", "failed"):
                print(f"\n[watch] complete: {status}", flush=True)
                return 0 if status == "done" else 1

            time.sleep(interval)
    except KeyboardInterrupt:
        print("\n[watch] detached — task still running", flush=True)
        return 0


def main() -> int:
    parser = _build_parser()
    args = parser.parse_args()

    delegation_dir = Path(args.delegation_dir)
    registry = TaskRegistry(delegation_dir)

    if args.subcmd == "list":
        registry.cmd_list()
        return 0

    if args.subcmd == "monitor":
        return registry.cmd_monitor()

    if args.subcmd == "repair-stale":
        return registry.cmd_repair_stale(apply=bool(getattr(args, "apply", False)))

    if args.subcmd == "kill-all":
        return registry.cmd_kill_all()

    if args.subcmd == "status":
        return registry.cmd_status(args.task_id)

    if args.subcmd == "check":
        return registry.cmd_check(args.task_id)

    if args.subcmd == "repair-status":
        return registry.cmd_repair_status(args.task_id)

    if args.subcmd == "cancel":
        return registry.cmd_cancel(args.task_id)

    if args.subcmd == "watch":
        return _cmd_watch(args)

    # delegate subcommand
    assert args.subcmd == "delegate"

    resolved_mode = classify_mode(args.prompt) if args.mode == "auto" else args.mode
    # Token budget resolution:
    #   1. Explicit --max-tokens CLI flag → absolute override
    #   2. classify_tokens() signal match (tiny/small/large) → task-appropriate budget
    #   3. None from classify_tokens → TaskConfig reads DIRECT_MAX_TOKENS env var
    #   4. Phase 163: profile max_tokens_hint → inserted before mode-global 4096 default
    # DIRECT_MAX_TOKENS=8192 set by the caller shell is always honoured (step 3 > step 4).
    resolved_tokens = args.max_tokens if args.max_tokens is not None \
        else classify_tokens(args.prompt, resolved_mode)
    # resolved_tokens=None means TaskConfig._resolve_tokens() will read env vars.

    # Phase 162: modal task profile — auto-classify if not explicitly provided.
    _cli_task_type = getattr(args, "task_type", None)
    resolved_task_type = (
        classify_task_type(args.prompt, resolved_mode)
        if (not _cli_task_type or _cli_task_type == "auto")
        else _cli_task_type
    )

    # Phase 163: fetch profile max_tokens_hint when no explicit/signal budget.
    # Falls back to None if llm_config import fails (keeps legacy chain intact).
    _tokens_hint: Optional[int] = None
    if resolved_tokens is None:
        try:
            from llm_config import get_task_profile as _gtp  # type: ignore
            _ph = _gtp(resolved_task_type)
            _tokens_hint = _ph.max_tokens_hint if _ph else None
        except Exception:
            pass

    # Agentic auto-assignment: infer role, priority band, and skill hints from
    # the task itself when the caller didn't specify them. Explicit values and
    # a pre-set DISPATCH_BAND env always win. AUTO_ASSIGN=0 disables.
    _resolved_role = args.role
    if _auto_assign is not None and _auto_assign.enabled():
        _resolved_role = _auto_assign.resolve_role(args.role, args.prompt)
        _hint = _auto_assign.skill_hint_block(args.prompt, _REPO_ROOT)
        if _hint and _hint not in args.prompt:
            args.prompt = f"{args.prompt}\n\n{_hint}"
        if "DISPATCH_BAND" not in os.environ:
            os.environ["DISPATCH_BAND"] = _auto_assign.infer_band(
                os.environ.get("DISPATCH_SOURCE"), args.prompt)
    elif args.role == "auto":
        _resolved_role = "implementer"

    config = TaskConfig.from_args(
        mode=resolved_mode,
        role=_resolved_role,
        timeout_secs=args.timeout,
        max_tokens=resolved_tokens,
        llama_url=args.llama_url,
        hybrid_url=args.hybrid_url,
        ralph_url=args.ralph_url,
        task_type=resolved_task_type,
        max_tokens_hint=_tokens_hint,
        tool_manifest=getattr(args, "tool_manifest", "full"),
    )
    # Phase 163: scale timeout from token budget for direct-mode tasks.
    # Fixed 300s was killing code/reasoning tasks at ~300 tokens — half a function.
    if resolved_mode == "direct":
        config.timeout_secs = _scale_timeout(args.timeout, config.max_tokens)

    script_dir = Path(args.script_dir) if args.script_dir else _HERE.parent
    output_file = Path(args.output)

    # Phase 159: pre-register before any blocking operation so the task ID is
    # always retrievable via --status/--check even if dispatch_task() crashes
    # or the background process is OOM-killed before reaching registry.append().
    output_file.parent.mkdir(parents=True, exist_ok=True)
    registry.append(
        task_id=args.task_id,
        description=args.prompt,
        output_file=str(output_file),
        mode=resolved_mode,
        role=config.role,
        pid=os.getpid(),
    )
    registry.record_dispatch(
        task_id=args.task_id,
        agent=f"local-{resolved_mode}",
        output_file=str(output_file),
        objective=args.prompt,
    )
    # Phase 162: emit task_type + suggested_remote_profile to the output header
    # so orchestrators can see which switchboard profile to use for equivalent
    # remote delegations.
    try:
        from llm_config import get_task_profile  # type: ignore
        _profile = get_task_profile(resolved_task_type)
        if _profile:
            output_file.parent.mkdir(parents=True, exist_ok=True)
            _header_file = output_file.with_suffix(".profile.json")
            import json as _json
            _header_file.write_text(_json.dumps({
                "task_type": resolved_task_type,
                "suggested_remote_profile": _profile.suggested_remote_profile,
                "temperature": _profile.temperature,
                "enable_thinking": _profile.enable_thinking,
            }))
    except Exception:
        pass

    # RSI-Readiness R5.1: open a root span for the whole delegation so any
    # inner spans (model.generate) nest under one trace. No-op if no trace is
    # ambient (AQ_TRACE_ID unset) or the trace lib is unavailable.
    _root_cm = None
    if _tracing is not None and _tracing.current_trace_id():
        _root_cm = _tracing.span(f"delegate.{resolved_mode}", agent="local",
                                 attrs={"task_id": args.task_id, "role": config.role or "",
                                        "task_type": resolved_task_type or ""})
    try:
        if _root_cm is not None:
            _root_cm.__enter__()
        success = dispatch_task(
            config=config,
            prompt=args.prompt,
            task_id=args.task_id,
            output_file=output_file,
            registry=registry,
            script_dir=script_dir,
            pre_registered=True,
            max_calls=getattr(args, "max_calls", 50),
        )
        if _root_cm is not None and not success:
            _root_cm.__exit__(RuntimeError, RuntimeError("dispatch failed"), None)
            _root_cm = None
    finally:
        if _root_cm is not None:
            _root_cm.__exit__(None, None, None)
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
