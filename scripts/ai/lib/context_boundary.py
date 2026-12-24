#!/usr/bin/env python3
"""Small, local context-boundary meter for post-tool and drop events.

The meter stores only numeric estimates and metadata.  It is advisory: the
parent model runtime owns native compaction, while this module prepares a
fresh-session handoff before that limit is reached.
"""
from __future__ import annotations

import json
import math
import os
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_NATIVE_LIMIT = 50_000
DEFAULT_SAFE_RATIO = 0.80
DEFAULT_HARD_RATIO = 0.90


def estimate_tokens(chars: int) -> int:
    """Estimate tokens conservatively from UTF-8 character count."""
    return max(0, math.ceil(max(0, int(chars)) / 4))


def _atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2)
            handle.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _session_id(value: str | None) -> str:
    return value or uuid.uuid4().hex


def _handoff(repo_root: Path, task: str, state: dict, source: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = repo_root / ".agent" / "collaboration" / f"HANDOFF-CONTEXT-{stamp}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    body = f"""# Context Boundary Handoff ({stamp})

Task: {task}
Trigger: {source}
Session: {state['session_id']}

The boundary meter estimates {state['estimated_tokens']:,} tokens across
{state['event_count']} boundary events.  Native limit: {state['native_limit']:,};
safe threshold: {state['safe_threshold']:,}; hard threshold: {state['hard_threshold']:,}.
Payload contents were intentionally not retained.

Resume with:

```bash
aq-context-manage summary --task {task!r} --json
aq-context-bootstrap --task {('resume ' + task)!r} --scope context-offload --format json
aq-context-card --card context-offload --level standard
```
"""
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(body)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return str(path)


def record_boundary(
    repo_root: str | Path,
    source: str,
    chars: int,
    *,
    tokens: int | None = None,
    task: str = "resume context work",
    session_id: str | None = None,
    native_limit: int = DEFAULT_NATIVE_LIMIT,
    safe_ratio: float = DEFAULT_SAFE_RATIO,
    hard_ratio: float = DEFAULT_HARD_RATIO,
    reset: bool = False,
    force: bool = False,
) -> dict:
    """Record one boundary event and return a compact status payload."""
    root = Path(repo_root)
    state_path = root / ".agent" / "collaboration" / "CONTEXT-BOUNDARY.json"
    previous = {}
    if state_path.exists() and not reset:
        try:
            previous = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            previous = {}
    sid = session_id or previous.get("session_id") or _session_id(None)
    if previous.get("session_id") != sid:
        previous = {}

    estimated = max(0, int(tokens)) if tokens is not None else estimate_tokens(chars)
    native_limit = max(1, int(native_limit))
    safe_threshold = max(1, int(native_limit * float(safe_ratio)))
    hard_threshold = max(safe_threshold, int(native_limit * float(hard_ratio)))
    total = int(previous.get("estimated_tokens", 0)) + estimated
    prior_status = previous.get("status", "ok")
    status = "ok"
    if force or total >= hard_threshold:
        status = "hard_limit"
    elif total >= safe_threshold:
        status = "handoff_recommended"

    state = {
        "session_id": sid,
        "estimated_tokens": total,
        "event_count": int(previous.get("event_count", 0)) + 1,
        "last_source": source,
        "native_limit": native_limit,
        "safe_threshold": safe_threshold,
        "hard_threshold": hard_threshold,
        "status": status,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    handoff = previous.get("handoff")
    if status != "ok" and prior_status == "ok":
        handoff = _handoff(root, task, state, source)
    if handoff:
        state["handoff"] = handoff
    _atomic_json(state_path, state)
    return {
        "status": status,
        "source": source,
        "chars": max(0, int(chars)),
        "estimated_tokens": estimated,
        "cumulative_tokens": total,
        "event_count": state["event_count"],
        "safe_threshold": safe_threshold,
        "hard_threshold": hard_threshold,
        "handoff": handoff,
        "state_path": str(state_path),
    }


# ── Athena A3: Dual-threshold loop budget helpers (stdlib-only) ──────────────

_PHASE_ORDER = {"ok": 0, "soft": 1, "hard": 2}


def _env_float_opt(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        val = float(raw)
        if not math.isfinite(val):
            return default
        return val
    except ValueError:
        return default


def _env_int_opt(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def load_budget_config() -> dict:
    """Load Athena A3 dual-threshold budget config from env with safe fallbacks."""
    cassette_mode = os.environ.get("AQ_LLM_CASSETTE_MODE", "").strip().lower()
    signal_raw = os.environ.get("AQ_AGENT_BUDGET_SIGNAL", "1").strip().lower()
    enabled = signal_raw not in ("0", "false", "off", "no") and cassette_mode in ("", "off", "none")

    soft = _env_float_opt("AQ_AGENT_BUDGET_SOFT_RATIO", 0.80)
    hard = _env_float_opt("AQ_AGENT_BUDGET_HARD_RATIO", 0.95)
    if not (0.0 < soft < hard <= 1.0):
        soft, hard = 0.80, 0.95

    reserve_calls = max(0, _env_int_opt("AQ_AGENT_BUDGET_RESERVE_CALLS", 2))
    reserve_s = max(0.0, _env_float_opt("AQ_AGENT_BUDGET_RESERVE_S", 300.0))
    context_budget = max(1, _env_int_opt("AQ_AGENT_CONTEXT_TOKEN_BUDGET", 50_000))
    return {
        "enabled": enabled,
        "soft_ratio": soft,
        "hard_ratio": hard,
        "reserve_calls": reserve_calls,
        "reserve_s": reserve_s,
        "context_budget": context_budget,
    }


def compute_budget_phase(
    *,
    tool_calls: int,
    max_tool_calls: int,
    elapsed_s: float = 0.0,
    wall_budget_s: float = 0.0,
    prompt_tokens: int = 0,
    context_token_budget: int = 0,
    config: dict | None = None,
) -> dict:
    """Compute per-dimension and overall budget phase (`ok` | `soft` | `hard`)."""
    cfg = config if config is not None else load_budget_config()
    if not cfg.get("enabled", True):
        return {"phase": "ok", "dimensions": {"calls": "ok", "wall": "ok", "context": "ok"}, "triggered": []}

    soft = float(cfg["soft_ratio"])
    hard = float(cfg["hard_ratio"])
    reserve_calls = int(cfg["reserve_calls"])
    reserve_s = float(cfg["reserve_s"])

    # 1. calls dimension
    calls_phase = "ok"
    L = int(max_tool_calls)
    if L == 2:
        if tool_calls >= 1:
            calls_phase = "hard"
    elif L >= 3:
        hard_at = max(2, min(math.ceil(hard * L), L - reserve_calls, L - 1))
        soft_at = max(1, min(math.ceil(soft * L), hard_at - 1))
        if tool_calls >= hard_at:
            calls_phase = "hard"
        elif tool_calls >= soft_at:
            calls_phase = "soft"

    # 2. wall dimension
    wall_phase = "ok"
    W = float(wall_budget_s)
    if W > 0.0:
        r = min(reserve_s, W * (1.0 - soft) / 2.0)
        hard_at_w = min(hard * W, W - r)
        soft_at_w = soft * W
        if elapsed_s >= hard_at_w:
            wall_phase = "hard"
        elif elapsed_s >= soft_at_w:
            wall_phase = "soft"

    # 3. context dimension
    context_phase = "ok"
    B = int(context_token_budget)
    if B > 0 and prompt_tokens > 0:
        ratio = prompt_tokens / float(B)
        if ratio >= hard:
            context_phase = "hard"
        elif ratio >= soft:
            context_phase = "soft"

    dims = {"calls": calls_phase, "wall": wall_phase, "context": context_phase}
    overall = max(dims.values(), key=lambda p: _PHASE_ORDER[p])
    triggered = sorted(k for k, v in dims.items() if v == overall and v != "ok")
    return {"phase": overall, "dimensions": dims, "triggered": triggered}


def apply_budget_notice(messages: list[dict], phase: str, triggered: list[str]) -> list[dict]:
    """Return a per-call copy of messages with a constant budget notice appended to the last message.

    Persisted history (`messages`) is never mutated. Notice depends only on phase and dimension names.
    """
    if phase not in ("soft", "hard") or not messages:
        return messages
    dims_label = ",".join(sorted(triggered)) if triggered else "budget"
    if phase == "hard":
        notice = (
            f"\n\n[BUDGET FINALIZE ({dims_label})] Hard budget threshold reached. "
            "Stop calling tools and return your final concise answer now."
        )
    else:
        notice = (
            f"\n\n[BUDGET WRAP-UP ({dims_label})] Soft budget threshold reached. "
            "Begin wrapping up remaining work and prepare a concise final answer."
        )
    copied = list(messages)
    last = copied[-1]
    content = last.get("content", "")
    if isinstance(content, str):
        copied[-1] = {**last, "content": content + notice}
    return copied
