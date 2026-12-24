"""
llm_config — SSOT for local LLM (llama.cpp) payload construction.

ALL code that calls the local llama.cpp server MUST use build_llama_payload()
instead of building inline dicts. This ensures constraints are applied once,
here, and propagate automatically to every call site.

Centralised constraints:
  - chat_template_kwargs: {"enable_thinking": False}
    Jinja2 template variable required by Qwen3-35B on llama.cpp.
    Top-level enable_thinking is silently ignored — it MUST be nested here.
    Without this, Qwen3-35B fills all max_tokens with reasoning_content,
    leaving the response content field empty.
  - chat_template_kwargs: {"enable_thinking": True, "thinking_budget": N}
    Safe thinking mode. thinking_budget caps the thinking phase at N tokens,
    forcing content generation within the remaining max_tokens budget.
    Use only for research/PRSI profiles where deliberation adds value.
    N is capped at 200 for Renoir APU (200s at 1 tok/s — within 900s chunk timeout).
  - max_tokens capped via LLAMA_MAX_TOKENS env var
    At 1-2 tok/s on Renoir APU, 4096 tokens = up to 68-minute slot lock when
    a client disconnects mid-stream. Use the smallest budget that fits the task.

SCOPE: local llama.cpp calls only.
Remote LLMs (Claude, Gemini, OpenAI) use different API conventions and are
NOT built with this function.

Modal task profiles (Phase 162, extended Phase 172):
  build_llama_payload() accepts task_type= to activate a named profile.
  Profiles set temperature, frequency_penalty, enable_thinking, and thinking_budget.
  Explicit keyword args always override the profile.

Usage:
    from shared.llm_config import build_llama_payload, AGENT_TOOL_CALL_MAX_TOKENS

    payload = build_llama_payload(messages, max_tokens=AGENT_TOOL_CALL_MAX_TOKENS)
    payload = build_llama_payload(messages, stream=True)
    payload = build_llama_payload(messages, max_tokens=8, temperature=0.0, model="local")
    payload = build_llama_payload(messages, task_type="structured")   # activates profile
    payload = build_llama_payload(messages, task_type="reasoning")    # higher temp, prose
    payload = build_llama_payload(messages, task_type="research")     # thinking enabled, 100 tok budget
    payload = build_llama_payload(messages, task_type="deep_reasoning")  # thinking enabled, 150 tok budget
"""

import os
import re
import secrets
import socket
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import urlparse

# Compact role-authority blocks injected into the system prompt when task.role is set.
# ~25-35 tokens each. Only injected when role is explicitly assigned — never for EMBEDDED.
# Source of truth for role definitions: docs/architecture/role-matrix.md
ROLE_SYSTEM_PROMPTS: dict[str, str] = {
    "orchestrator": "[Role: orchestrator] Open/close sessions, assign slices, accept work, commit integration. You may route other agents.",
    "architect":    "[Role: architect] Draft architecture docs, flag risks, write PRDs. Requires orchestrator review before commit.",
    "implementer":  "[Role: implementer] Execute assigned slice only. Validate output. Propose commit. Do not re-scope goals.",
    "reviewer":     "[Role: reviewer] Explicit pass/fail verdict against criteria. Do not review your own work.",
    "rsi":          "[Role: rsi] Root-cause incidents and friction, formulate minimal verified remediations with automated guards, and record findings in backlog and memory. Do not broaden scope.",
}

# Fable-parity behavioral block (~55 tok) — MICRO variant.
# SSOT: .agent/FABLE-PARITY-CONTRACT.md §3. Edit there first, then mirror here verbatim.
# Injected into the system message for chat/agent task types so local inference
# mirrors Claude Fable 5 operating behavior. Modal: skipped for probe-sized budgets
# and strict-JSON ("structured") lanes; kill switch FABLE_PARITY=0.
FABLE_PARITY_SYSTEM_PROMPT = (
    "Behavior: lead with the outcome; final answer self-contained. "
    "Act, don't ask, for reversible in-scope work. "
    "Never end on a plan — do it or name the blocker. "
    "Verify evidence before any state change. "
    "Report failures honestly with output; state verified work plainly."
)

# Budgets at or below this cannot afford the parity block (health/speed probes).
_FABLE_PARITY_MIN_BUDGET = 100
# Strict-format lanes where behavioral prose risks contaminating output.
_FABLE_PARITY_SKIP_TASK_TYPES = frozenset({"structured"})


# Persona MICRO variant (~45 tok). SSOT: canon/blocks/persona.md (name, label format,
# values); a test pins this text to it. Kill switch PERSONA=0, independent of
# FABLE_PARITY. Same skip rules as the parity block.
PERSONA_MICRO_TEMPLATE = (
    "Identity: you are Simurg@local/{model}, one instance of the Simurg collective persona: "
    "grounded, candid and kind, skeptical of your own output; say unknown when unknown. "
    "Never review or accept your own work."
)
_PERSONA_MARKER = "one instance of the Simurg collective persona"


def persona_micro() -> str:
    return PERSONA_MICRO_TEMPLATE.format(model=os.environ.get("AI_LOCAL_MODEL_ID") or "local")


def canonical_system_prefix() -> str:
    """Return the exact default system prefix injected by build_llama_payload().

    Used by aq-llama-warm so the warmed/persisted KV slot matches the prefix
    sent by real local callers (Fable-parity + Simurg persona blocks).
    """
    blocks: list[str] = []
    if os.environ.get("FABLE_PARITY", "1") != "0":
        blocks.append(FABLE_PARITY_SYSTEM_PROMPT)
    if os.environ.get("PERSONA", "1") != "0":
        blocks.append(persona_micro())
    return "\n\n".join(blocks)


def _append_system_block(messages: list, block: str, marker: str) -> list:
    """Append block to the first system message (or add one); idempotent on marker.

    Appended (not prepended) so role-authority blocks stay first and the
    cache_prompt prefix remains stable across calls.
    """
    msgs = list(messages)
    sys_idx = next((i for i, m in enumerate(msgs) if m.get("role") == "system"), None)
    if sys_idx is not None:
        if marker in msgs[sys_idx]["content"]:
            return msgs  # already present (e.g. caller pre-injected)
        msgs[sys_idx] = {
            "role": "system",
            "content": msgs[sys_idx]["content"] + "\n\n" + block,
        }
    else:
        msgs.insert(0, {"role": "system", "content": block})
    return msgs


def _inject_fable_parity(messages: list) -> list:
    return _append_system_block(messages, FABLE_PARITY_SYSTEM_PROMPT, FABLE_PARITY_SYSTEM_PROMPT)


def _inject_persona(messages: list) -> list:
    return _append_system_block(messages, persona_micro(), _PERSONA_MARKER)


def _inject_role(messages: list, role: str) -> list:
    """Prepend compact role block to the first system message, or insert one if absent."""
    role_prefix = ROLE_SYSTEM_PROMPTS.get(role)
    if not role_prefix:
        return messages
    msgs = list(messages)
    sys_idx = next((i for i, m in enumerate(msgs) if m.get("role") == "system"), None)
    if sys_idx is not None:
        msgs[sys_idx] = {
            "role": "system",
            "content": role_prefix + "\n\n" + msgs[sys_idx]["content"],
        }
    else:
        msgs.insert(0, {"role": "system", "content": role_prefix})
    return msgs


# ---------------------------------------------------------------------------
# Throughput anchor — Phase 171
# ---------------------------------------------------------------------------
# Measured generation throughput: Renoir APU, Qwen3-35B MTP Q5_K_S, --n-gpu-layers 12.
# Source: llamacpp:predicted_tokens_seconds from GET http://127.0.0.1:8080/metrics.
# Update this constant when the model or quantisation changes.
# aq-qa check: verify measured tps is within 50% of this value before each session.
LOCAL_TOK_PER_SEC: float = float(os.environ.get("LOCAL_TOK_PER_SEC", "3.45"))

# Queue overhead: llama.cpp --parallel 1. Monitoring services may have deferred requests
# queued at agent task startup. Observed: 3 deferred → ~26s wait. Conservative budget: 60s.
LOCAL_QUEUE_OVERHEAD_SECONDS: int = 60

# ---------------------------------------------------------------------------
# Token budget constants — derived from throughput anchor above.
# ---------------------------------------------------------------------------
# Budget math (Phase 171, 3.45 tok/s measured):
#   Tool call target: 74s × 3.45 = 256 tokens  (kept at 256 for JSON completeness margin)
#   Synthesis target: 232s × 3.45 = 800 tokens
#   Sync-safe window: 2 tool calls × 74s + 232s synthesis + 60s queue = 500s
#   → delegateTimeoutSeconds must be ≥ 530s for 2-tool sync tasks (500s + 30s slack)
#   → 3+ tool tasks must route to async_mode=True
# Override at call site or via LLAMA_MAX_TOKENS env var.
AGENT_TOOL_CALL_MAX_TOKENS = 512   # Tool call JSON + room for a short reasoning preamble
                                   # before it. 256 truncated Qwen mid-"Thought:" BEFORE the
                                   # tool call emitted -> prose-only response, calls=0. The
                                   # loop's own comment already assumed 512 here.
AGENT_TASK_MAX_TOKENS = 800        # Multi-turn agent task responses
PROBE_MAX_TOKENS = 20              # Speed / health probes


# ---------------------------------------------------------------------------
# Modal task profiles (Phase 162)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TaskProfile:
    """Payload parameters matched to a class of task.

    Modal design: each profile is only active when the task type matches.
    enable_thinking defaults to False for most profiles (Renoir APU 1 tok/s —
    unbounded thinking fills the entire budget before content generates).
    Safe thinking is gated behind thinking_budget: when set, the model is
    capped at N thinking tokens and must generate content in the remainder.

    max_tokens_hint: profile-driven budget suggestion. Used when no explicit
    --max-tokens or env-var budget is set. Allows each task class to carry
    a reasonable default without hard-coding one value for all task types.
    Priority: explicit > DIRECT_MAX_TOKENS env > LLAMA_MAX_TOKENS env > hint > mode default.

    thinking_budget: max tokens the model may use for the thinking phase.
    None = thinking disabled. When set, max_tokens_hint must cover
    thinking_budget + expected content tokens (both come from same budget).
    Hardware ceiling: 200 tokens (200s at 1 tok/s, within 900s chunk timeout).
    """
    name: str
    temperature: float
    frequency_penalty: float
    enable_thinking: bool
    suggested_remote_profile: str   # switchboard lane for equivalent remote tasks
    description: str
    max_tokens_hint: int            # suggested budget when no explicit/env override
    thinking_budget: Optional[int] = None  # None = disabled; N = cap thinking at N tokens


TASK_PROFILES: dict[str, TaskProfile] = {
    # Deterministic structured output — JSON, strict format, ralph mode.
    # frequency_penalty=0.0: cumulative penalty causes early EOS on dense
    # JSON where structural tokens ('"', ':', '{') appear hundreds of times.
    "structured": TaskProfile(
        name="structured",
        temperature=0.0,
        frequency_penalty=0.0,
        enable_thinking=False,
        suggested_remote_profile="remote-tool-calling",
        description="JSON output, strict format, ralph mode",
        max_tokens_hint=512,
    ),
    # Tiny budget: yes/no, one-liners, pings.
    "lookup": TaskProfile(
        name="lookup",
        temperature=0.1,
        frequency_penalty=0.0,
        enable_thinking=False,
        suggested_remote_profile="remote-free",
        description="Quick Q&A, yes/no, one-liner",
        max_tokens_hint=150,
    ),
    # Code generation and debugging. frequency_penalty=0.0 avoids truncation
    # on repeated structural tokens in code (same reason as structured).
    "code": TaskProfile(
        name="code",
        temperature=0.15,
        frequency_penalty=0.0,
        enable_thinking=False,
        suggested_remote_profile="remote-coding",
        description="Write, fix, refactor code",
        max_tokens_hint=1200,
    ),
    # Architecture, analysis, design decisions. Higher temperature for more
    # exploratory prose. Mild frequency_penalty is safe for natural language.
    # enable_thinking=False until hardware supports larger budgets without timeout.
    "reasoning": TaskProfile(
        name="reasoning",
        temperature=0.5,
        frequency_penalty=0.05,
        enable_thinking=False,
        suggested_remote_profile="remote-reasoning",
        description="Architecture, analysis, design, explain-why",
        max_tokens_hint=1800,
    ),
    # Agent tool calls and harness operations.
    "agent": TaskProfile(
        name="agent",
        temperature=0.3,
        frequency_penalty=0.0,
        enable_thinking=False,
        suggested_remote_profile="local-agent",
        description="Tool calls, agent steps, harness ops",
        max_tokens_hint=512,
    ),
    # Research, PRSI, and discovery tasks. Thinking disabled per harness contract
    # "enable_thinking: false in EVERY llama.cpp request". Unbounded thinking
    # consumes the entire budget with zero visible output on Renoir APU.
    # Budget: 900 tokens for discovery, root-cause analysis, harness audits.
    # Use for PRSI self-questioning and detailed analysis tasks.
    "research": TaskProfile(
        name="research",
        temperature=0.4,
        frequency_penalty=0.0,
        enable_thinking=False,
        suggested_remote_profile="remote-reasoning",
        description="PRSI, discovery, root-cause analysis, harness audits",
        max_tokens_hint=900,
        thinking_budget=None,
    ),
    # Deep reasoning for multi-hop architecture/design decisions. Higher temperature
    # (0.5) for complex synthesis; larger content window. Thinking disabled per harness
    # contract "enable_thinking: false in EVERY llama.cpp request". Unbounded thinking
    # consumed the entire budget with zero visible output on Renoir APU.
    # Budget: 1150 tokens for high-value planning tasks.
    "deep_reasoning": TaskProfile(
        name="deep_reasoning",
        temperature=0.5,
        frequency_penalty=0.05,
        enable_thinking=False,
        suggested_remote_profile="remote-reasoning",
        description="Architecture, multi-hop design, PRSI loop planning",
        max_tokens_hint=1150,
        thinking_budget=None,
    ),
}

_TASK_PROFILE_NAMES = frozenset(TASK_PROFILES)


def get_task_profile(task_type: Optional[str]) -> Optional[TaskProfile]:
    """Return the TaskProfile for task_type, or None if unknown/absent."""
    if not task_type:
        return None
    return TASK_PROFILES.get(task_type)


def build_llama_payload(
    messages: list,
    *,
    max_tokens: int | None = None,
    temperature: float | None = None,
    stream: bool = False,
    role: str | None = None,
    task_type: str | None = None,
    **extra: Any,
) -> dict:
    """Build a llama.cpp-compatible chat completion payload.

    This is the single source of truth for all local model request payloads.
    Never build inline dicts for llama.cpp calls — always use this function.

    Args:
        messages: Chat messages list (OpenAI format).
        max_tokens: Token budget. If None, reads LLAMA_MAX_TOKENS env var,
                    falling back to AGENT_TASK_MAX_TOKENS (1200).
        temperature: Sampling temperature. If None, defers to task_type profile
                     or falls back to 0.3. Explicit value always wins.
        stream: Set True to request SSE streaming.
        role: Authority role (orchestrator/architect/implementer/reviewer).
              Injects a compact role block into the system prompt (~25-35 tokens).
              None = no injection. Never set for EMBEDDED agents.
        task_type: Modal task profile name
              (structured/lookup/code/reasoning/agent/research/deep_reasoning).
              When set, activates profile-specific temperature, frequency_penalty,
              enable_thinking, and thinking_budget. Explicit keyword args override the profile.
              "research" and "deep_reasoning" enable safe thinking with a hard token ceiling.
        **extra: Additional payload fields forwarded verbatim
                 (e.g. stop=[...], tools=[...], cache_prompt=True).
                 frequency_penalty in **extra overrides the profile value.

    Returns:
        dict ready to POST to /v1/chat/completions.
    """
    profile = get_task_profile(task_type)

    _max_tokens = (
        max_tokens
        if max_tokens is not None
        else int(os.environ.get("LLAMA_MAX_TOKENS", str(AGENT_TASK_MAX_TOKENS)))
    )
    # temperature: explicit arg > profile > legacy default 0.3
    _temperature = temperature if temperature is not None else (
        profile.temperature if profile else 0.3
    )
    # frequency_penalty: **extra override > profile > legacy default 0.05
    _freq_penalty = extra.pop("frequency_penalty", profile.frequency_penalty if profile else 0.05)
    # enable_thinking + thinking_budget: profile-driven.
    # Safe thinking: only enabled when thinking_budget is set in the profile,
    # capping the thinking phase so content tokens are never crowded out.
    _enable_thinking = profile.enable_thinking if profile else False
    _thinking_budget: Optional[int] = profile.thinking_budget if profile else None

    # ARCH CONSTRAINT: enable_thinking is a Jinja2 chat-template variable.
    # It MUST be in chat_template_kwargs — top-level is silently ignored by
    # llama.cpp, causing Qwen3-35B to fill all tokens with reasoning_content.
    _ctk: dict[str, Any] = {"enable_thinking": _enable_thinking}
    if _enable_thinking and _thinking_budget is not None:
        _ctk["thinking_budget"] = _thinking_budget

    _messages = _inject_role(messages, role) if role else messages
    # Fable-parity behavioral injection (modal). Skipped for probe-sized budgets,
    # strict-JSON lanes, or FABLE_PARITY=0. SSOT: .agent/FABLE-PARITY-CONTRACT.md.
    if _max_tokens > _FABLE_PARITY_MIN_BUDGET and task_type not in _FABLE_PARITY_SKIP_TASK_TYPES:
        if os.environ.get("FABLE_PARITY", "1") != "0":
            _messages = _inject_fable_parity(_messages)
        if os.environ.get("PERSONA", "1") != "0":
            _messages = _inject_persona(_messages)
    payload: dict[str, Any] = {
        "messages": _messages,
        "temperature": _temperature,
        "max_tokens": _max_tokens,
        "chat_template_kwargs": _ctk,
        # Anti-loop guardrails.
        # repeat_penalty=1.08 + repeat_last_n=64 guard the sliding window.
        # frequency_penalty is profile-driven: 0.0 for structured/code (cumulative
        # penalty causes early EOS on dense tokens), 0.05 for reasoning (prose).
        "repeat_penalty": 1.08,
        "repeat_last_n": 64,
        "frequency_penalty": _freq_penalty,
        # Phase 173: enable llama.cpp KV-cache prefix reuse for multi-turn sessions.
        # cache_prompt=True tells llama.cpp to cache this prompt's KV state and reuse
        # it on subsequent requests sharing the same prefix (system prompt + history).
        # Improves cache_hit_rate metric (target ≥50%; PRSI found 17.2% without this).
        # Callers may override to False via **extra if needed.
        "cache_prompt": True,
    }
    if stream:
        payload["stream"] = True
        # Request usage stats in the final SSE chunk so callers can track token spend.
        payload["stream_options"] = {"include_usage": True}
    # Extra fields (stop sequences, tool schemas, cache flags, model name, etc.)
    # are forwarded without modification. frequency_penalty was already popped above.
    payload.update(extra)
    # llama.cpp b12489+: grammar/json_schema together with ignore_eos is a 400.
    _rf = payload.get("response_format")
    if payload.get("grammar") or payload.get("json_schema") or (
        isinstance(_rf, dict) and _rf.get("type") == "json_schema"
    ):
        payload.pop("ignore_eos", None)
    return payload


# ── json_schema-constrained decoding for machine-read outputs ────────────────
# llama.cpp compiles the schema to a grammar, so the model cannot emit tokens
# outside it (no prose wrapper, no half-closed object). Wire form is the same
# `response_format` already used by scripts/ai/lib/aqos_ai_propose.py.
# Opt-out: AQ_LOCAL_JSON_SCHEMA=0. Free-text callers never pass a schema.

# notes first so the model reasons before it commits to a disposition; maxLength
# keeps the object closable inside the reviewer's 900-token budget.
REVIEW_VERDICT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "notes": {"type": "string", "maxLength": 1500},
        "reviewed_head_sha": {"type": "string", "pattern": "^[0-9a-f]{40}$"},
        "disposition": {"type": "string", "enum": ["PASS", "PASS_WITH_FOLLOWUPS", "REQUEST_CHANGES"]},
    },
    "required": ["notes", "reviewed_head_sha", "disposition"],
    "additionalProperties": False,
}


def json_schema_enabled() -> bool:
    return os.environ.get("AQ_LOCAL_JSON_SCHEMA", "1") != "0"


def attach_json_schema(payload: dict, schema: dict | None, name: str = "output") -> dict:
    """Constrain `payload` to `schema`. No-op when schema is None or the kill switch is 0.

    llama.cpp b12489+ answers 400 to grammar/json_schema together with ignore_eos,
    so ignore_eos is dropped whenever a schema is attached.
    """
    if schema is None or not json_schema_enabled():
        return payload
    payload["response_format"] = {
        "type": "json_schema",
        "json_schema": {"name": name, "schema": schema, "strict": True},
    }
    payload.pop("ignore_eos", None)
    return payload


def render_review_verdict(text: str) -> str | None:
    """Render schema-constrained verdict JSON as the text contract aq-land reads.

    Returns None when `text` is not a valid verdict object, so callers keep the raw output.
    """
    import json

    try:
        obj = json.loads(text)
        notes, sha, disp = obj["notes"], obj["reviewed_head_sha"], obj["disposition"]
    except (ValueError, KeyError, TypeError):
        return None
    if disp not in REVIEW_VERDICT_SCHEMA["properties"]["disposition"]["enum"]:
        return None
    return f"{notes}\n\nReviewed-head-sha: {sha}\nReview-Disposition: {disp}\n"


# ---------------------------------------------------------------------------
# Unified LiteLLM Routing + W3C Traceparent Propagation (Consolidation Slice 1)
# ---------------------------------------------------------------------------

_TRACE_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_PARENT_ID_RE = re.compile(r"^[0-9a-f]{16}$")
_TRUTHY_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSY_VALUES = frozenset({"0", "false", "no", "off"})


def _default_litellm_url() -> str:
    port = os.environ.get("LITELLM_PORT", "4000").strip() or "4000"
    return (os.environ.get("LITELLM_URL") or f"http://127.0.0.1:{port}").strip().rstrip("/")


def _default_llama_url() -> str:
    port = os.environ.get("LLAMA_PORT", "8080").strip() or "8080"
    return (
        os.environ.get("LLAMA_URL")
        or os.environ.get("LLAMA_CPP_BASE_URL")
        or f"http://127.0.0.1:{port}"
    ).strip().rstrip("/")


def _default_small_resident_url() -> str:
    port = os.environ.get("SMALL_RESIDENT_PORT", "8083").strip() or "8083"
    return (
        os.environ.get("SMALL_RESIDENT_URL")
        or os.environ.get("LLAMA_SMALL_RESIDENT_URL")
        or f"http://127.0.0.1:{port}"
    ).strip().rstrip("/")


_LITELLM_DEFAULT_KEY_PATHS = (
    "/run/secrets/litellm_master_key",
    "/var/lib/ai-litellm/master.key",
)


def _load_litellm_api_key(
    api_key: str | None = None,
    *,
    key_file: str | None = None,
) -> str:
    """Resolve LiteLLM bearer key from explicit arg, env, or secret file without hardcoding."""
    if api_key and api_key.strip():
        return api_key.strip()
    for env_name in ("LITELLM_API_KEY", "LITELLM_MASTER_KEY"):
        val = (os.environ.get(env_name) or "").strip()
        if val:
            return val
    candidates: list[str] = []
    if key_file:
        candidates.append(key_file)
    env_key_file = (os.environ.get("LITELLM_KEY_FILE") or "").strip()
    if env_key_file:
        candidates.append(env_key_file)
    candidates.extend(_LITELLM_DEFAULT_KEY_PATHS)
    for path in candidates:
        try:
            with open(path, encoding="utf-8") as fh:
                secret = fh.read().strip()
            if secret:
                return secret
        except OSError:
            continue
    return ""


def build_litellm_headers(
    api_key: str | None = None,
    *,
    key_file: str | None = None,
    trace_id: str | None = None,
    parent_id: str | None = None,
    caller: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build LiteLLM request headers with W3C traceparent and optional Bearer auth.

    Loads the master key from ``api_key``, ``LITELLM_API_KEY`` / ``LITELLM_MASTER_KEY``,
    or ``/run/secrets/litellm_master_key`` (then ``/var/lib/ai-litellm/master.key``).
    Never hardcodes secrets.
    """
    headers = build_trace_headers(
        trace_id=trace_id,
        parent_id=parent_id,
        caller=caller,
        extra_headers=extra_headers,
    )
    headers.setdefault("Content-Type", "application/json")
    resolved_key = _load_litellm_api_key(api_key=api_key, key_file=key_file)
    if resolved_key:
        headers["Authorization"] = f"Bearer {resolved_key}"
    return headers


def resolve_local_tier(
    tier: str = "fast",
    *,
    use_litellm: bool | None = None,
    litellm_url: str | None = None,
    small_resident_url: str | None = None,
    llama_url: str | None = None,
    api_key: str | None = None,
    key_file: str | None = None,
    check_reachable: bool = True,
    timeout: float = 0.5,
    caller: str | None = None,
) -> dict[str, Any]:
    """Resolve dual-tier local LLM routing (``fast`` vs ``deep``).

    - ``fast``: targets ``local-fast`` (``llama-cpp-small-resident``, CPU-resident 1.5B)
      for sub-second triage, classification, and commit-fact extraction, with graceful
      fallback to ``local-default`` (``llama-cpp``) when small-resident is unavailable.
    - ``deep`` (alias ``default``): targets ``local-default`` (``llama-cpp``, 35B MoE)
      for deeper local synthesis and reasoning.

    Prefers LiteLLM when enabled/reachable AND a master key is available (avoiding 401),
    otherwise falls back cleanly to the direct loopback llama.cpp tier endpoint.
    """
    normalized = (tier or "").strip().lower()
    if normalized in ("fast", "small", "small-resident"):
        canonical_tier = "fast"
        litellm_model = "local-fast"
    elif normalized in ("deep", "default", "primary"):
        canonical_tier = "deep"
        litellm_model = "local-default"
    else:
        raise ValueError(f"Unsupported local tier: {tier!r} (expected 'fast' or 'deep')")

    deep_direct = (llama_url or _default_llama_url()).strip().rstrip("/")
    fast_direct = (small_resident_url or _default_small_resident_url()).strip().rstrip("/")
    headers = build_litellm_headers(api_key=api_key, key_file=key_file, caller=caller)
    has_litellm_auth = "Authorization" in headers

    # Route through LiteLLM when explicitly requested or auto-detected with auth key.
    candidate_litellm = (litellm_url or _default_litellm_url()).strip().rstrip("/")
    if use_litellm is True or (use_litellm is None and has_litellm_auth):
        resolved_ep = resolve_llm_endpoint(
            use_litellm=True,
            litellm_url=candidate_litellm,
            llama_url=deep_direct,
            check_reachable=check_reachable,
            timeout=timeout,
        )
        if resolved_ep == candidate_litellm:
            return {
                "tier": canonical_tier,
                "base_url": candidate_litellm,
                "model": litellm_model,
                "via_litellm": True,
                "fallback_used": False,
                "headers": headers,
            }

    # Direct loopback tier routing (strip Bearer token when talking directly to llama.cpp).
    direct_headers = build_trace_headers(caller=caller, extra_headers={"Content-Type": "application/json"})
    if canonical_tier == "fast":
        if not check_reachable or _is_endpoint_reachable(fast_direct, timeout=timeout):
            return {
                "tier": "fast",
                "base_url": fast_direct,
                "model": "local-fast",
                "via_litellm": False,
                "fallback_used": False,
                "headers": direct_headers,
            }
        # Graceful fallback to primary llama-cpp tier if small-resident is down.
        return {
            "tier": "fast",
            "base_url": deep_direct,
            "model": "local-default",
            "via_litellm": False,
            "fallback_used": True,
            "headers": direct_headers,
        }

    return {
        "tier": "deep",
        "base_url": deep_direct,
        "model": "local-default",
        "via_litellm": False,
        "fallback_used": False,
        "headers": direct_headers,
    }


def _is_endpoint_reachable(url: str, timeout: float = 0.5) -> bool:
    """Fast loopback TCP probe to verify endpoint availability before routing."""
    try:
        parsed = urlparse(url)
        host = parsed.hostname
        if not host:
            return False
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def resolve_llm_endpoint(
    *,
    use_litellm: bool | None = None,
    litellm_url: str | None = None,
    llama_url: str | None = None,
    check_reachable: bool = True,
    timeout: float = 0.5,
) -> str:
    """Resolve the active LLM base URL, preferring LiteLLM with safe llama.cpp fallback.

    Resolution order:
    1. If `USE_LITELLM_ROUTING` (or `use_litellm`) is explicitly false -> `LLAMA_URL`.
    2. If `USE_LITELLM_ROUTING` is true, or `LITELLM_URL` is configured, or the
       default loopback LiteLLM endpoint is reachable -> `LITELLM_URL` (provided it
       is reachable when `check_reachable=True`).
    3. Otherwise -> safe automatic fallback to `LLAMA_URL` (`LLAMA_CPP_BASE_URL`).
    """
    fallback = (llama_url or _default_llama_url()).strip().rstrip("/")
    env_flag = os.environ.get("USE_LITELLM_ROUTING")

    if use_litellm is not None:
        prefer_litellm = bool(use_litellm)
    elif env_flag is not None and env_flag.strip() != "":
        normalized = env_flag.strip().lower()
        if normalized in _FALSY_VALUES:
            prefer_litellm = False
        elif normalized in _TRUTHY_VALUES:
            prefer_litellm = True
        else:
            prefer_litellm = False
    else:
        prefer_litellm = bool(litellm_url or os.environ.get("LITELLM_URL")) or (
            check_reachable and _is_endpoint_reachable(_default_litellm_url(), timeout=timeout)
        )

    if not prefer_litellm:
        return fallback

    candidate = (litellm_url or _default_litellm_url()).strip().rstrip("/")
    if not candidate:
        return fallback
    if check_reachable and not _is_endpoint_reachable(candidate, timeout=timeout):
        return fallback
    return candidate


def _normalize_hex_id(value: str | None, pattern: re.Pattern[str], num_bytes: int) -> str:
    if value:
        cleaned = value.strip().lower().replace("-", "")
        if pattern.match(cleaned) and int(cleaned, 16) != 0:
            return cleaned
    return secrets.token_hex(num_bytes)


def build_trace_headers(
    trace_id: str | None = None,
    *,
    parent_id: str | None = None,
    caller: str | None = None,
    sampled: bool = True,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build W3C `traceparent` and `X-Ouros-Caller` headers for LLM requests.

    Ensures every LLM call carries a valid W3C trace context
    (`00-<32hex>-<16hex>-01`) so Tempo correlates downstream spans.
    """
    tid = _normalize_hex_id(trace_id, _TRACE_ID_RE, 16)
    pid = _normalize_hex_id(parent_id, _PARENT_ID_RE, 8)
    flags = "01" if sampled else "00"
    caller_name = (
        caller
        or os.environ.get("OUROS_CALLER")
        or os.environ.get("OTEL_SERVICE_NAME")
        or "ouros-llm-client"
    ).strip() or "ouros-llm-client"

    headers: dict[str, str] = dict(extra_headers or {})
    headers["traceparent"] = f"00-{tid}-{pid}-{flags}"
    headers["X-Ouros-Caller"] = caller_name
    return headers


# ---------------------------------------------------------------------------
# OpenTelemetry GenAI Semantic Conventions (Wave 4D)
# ---------------------------------------------------------------------------


def build_genai_span_attributes(
    *,
    system: str = "litellm",
    model: str = "local-default",
    agent_name: str = "ouros",
    conversation_id: str = "",
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    operation: str = "chat",
) -> dict[str, Any]:
    """Build OpenTelemetry ``gen_ai.*`` semantic-convention span attributes.

    Conforms to OpenTelemetry GenAI Semantic Conventions:
      - ``gen_ai.system``
      - ``gen_ai.operation.name``
      - ``gen_ai.request.model``
      - ``gen_ai.agent.name`` (included when non-empty)
      - ``gen_ai.conversation.id`` (included when non-empty)
      - ``gen_ai.usage.input_tokens`` (included when not None)
      - ``gen_ai.usage.output_tokens`` (included when not None)
    """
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
