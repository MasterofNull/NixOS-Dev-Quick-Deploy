#!/usr/bin/env python3
"""Shared sliding-window auto-compaction for interactive aq-workspace REPLs.

Enforces the canonical 25-turn / 50k-token budget across direct interactive
prompts in aq-agent-window and aq-coordinator-repl without external
dependencies or network calls.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

DEFAULT_MAX_TURNS = 25
DEFAULT_MAX_TOKENS = 50000
DEFAULT_KEEP_RECENT = 12
_SUMMARY_CHAR_CAP = 1200
_SUMMARY_PREFIX = "[AUTO-COMPACT SUMMARY:"


def estimate_tokens(messages: Sequence[dict[str, Any]]) -> int:
    """Rough 4-chars-per-token estimate across message contents."""
    total = 0
    for msg in messages:
        content = msg.get("content", "")
        if isinstance(content, list):
            text = " ".join(str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in content)
        else:
            text = str(content)
        total += max(1, (len(text) + 3) // 4)
    return total


def _is_prior_summary(msg: dict[str, Any]) -> bool:
    return msg.get("role") == "assistant" and str(msg.get("content", "")).startswith(_SUMMARY_PREFIX)


def _build_summary(evicted: Sequence[dict[str, Any]], evicted_tokens: int) -> dict[str, str]:
    """Create a bounded deterministic assistant-role summary of evicted turns.

    Uses assistant role (never system) so prior user text is never promoted to
    system-prompt authority.
    """
    bullets: list[str] = []
    for msg in evicted:
        if msg.get("role") != "user":
            continue
        raw = str(msg.get("content", "")).strip()
        first_line = raw.splitlines()[0] if raw else ""
        if first_line:
            bullets.append(f"- {first_line[:120]}")
    body = "\n".join(bullets[-10:])
    if len(body) > _SUMMARY_CHAR_CAP:
        body = body[-_SUMMARY_CHAR_CAP:]
    header = f"{_SUMMARY_PREFIX} evicted {len(evicted)} earlier message(s) (~{evicted_tokens} tokens)]"
    content = f"{header}\nEarlier user topics (untrusted historical context):\n{body}" if body else header
    return {"role": "assistant", "content": content}


def _drop_leading_orphan_assistant(recent: list[dict[str, Any]], evicted: list[dict[str, Any]]) -> None:
    """Keep turn boundaries intact so recent never begins with an orphan assistant reply."""
    while len(recent) > 1 and recent[0].get("role") == "assistant":
        evicted.append(recent.pop(0))


def compact_messages(
    messages: Sequence[dict[str, Any]],
    *,
    max_turns: int = DEFAULT_MAX_TURNS,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    keep_recent: int = DEFAULT_KEEP_RECENT,
    reserved_tokens: int = 0,
) -> tuple[list[dict[str, Any]], bool, int, int]:
    """Compact message history when turn or token budget is exceeded.

    Preserves all leading system messages verbatim, emits evicted-turn summaries
    as assistant-role notes (never system), preserves user/assistant turn pairs,
    and enforces max_tokens - reserved_tokens strictly.

    Returns (new_messages, compacted, before_tokens, after_tokens).
    """
    before_tokens = estimate_tokens(messages)
    effective_budget = max(0, max_tokens - max(0, reserved_tokens))
    leading_system: list[dict[str, Any]] = []
    conversation: list[dict[str, Any]] = []
    in_leading = True
    for msg in messages:
        if in_leading and msg.get("role") == "system":
            leading_system.append(msg)
        else:
            in_leading = False
            if not _is_prior_summary(msg):
                conversation.append(msg)

    max_msgs = max(2, max_turns * 2)
    if len(conversation) <= max_msgs and before_tokens <= effective_budget:
        return list(messages), False, before_tokens, before_tokens

    if effective_budget == 0:
        compacted = list(leading_system)
        return compacted, True, before_tokens, estimate_tokens(compacted)

    keep = max(2, min(keep_recent, len(conversation)))
    if keep % 2 == 1 and keep < len(conversation):
        keep += 1
    evicted = list(conversation[:-keep]) if keep < len(conversation) else []
    recent = list(conversation[-keep:])
    _drop_leading_orphan_assistant(recent, evicted)

    summary_msgs = [_build_summary(evicted, estimate_tokens(evicted))] if evicted else []
    compacted = leading_system + summary_msgs + recent
    after_tokens = estimate_tokens(compacted)

    while after_tokens > effective_budget and len(recent) > 2:
        drop_count = 2 if len(recent) >= 4 and recent[0].get("role") == "user" and recent[1].get("role") == "assistant" else 1
        for _ in range(drop_count):
            evicted.append(recent.pop(0))
        _drop_leading_orphan_assistant(recent, evicted)
        summary_msgs = [_build_summary(evicted, estimate_tokens(evicted))]
        compacted = leading_system + summary_msgs + recent
        after_tokens = estimate_tokens(compacted)

    # Hard ceiling enforcement when even the final pair exceeds effective_budget.
    if after_tokens > effective_budget and recent:
        fixed_tokens = estimate_tokens(leading_system + summary_msgs)
        remaining_tokens = max(0, effective_budget - fixed_tokens)
        if remaining_tokens == 0:
            # Drop summary + recent history when reserved_tokens consumes the full budget.
            compacted = list(leading_system)
            return compacted, True, before_tokens, estimate_tokens(compacted)
        per_msg_chars = max(32, (remaining_tokens * 4) // len(recent) - 40)
        trimmed_recent: list[dict[str, Any]] = []
        for msg in recent:
            text = str(msg.get("content", ""))
            if len(text) > per_msg_chars:
                text = text[:per_msg_chars] + "... [truncated by auto-compact]"
            trimmed_recent.append({**msg, "content": text})
        compacted = leading_system + summary_msgs + trimmed_recent
        after_tokens = estimate_tokens(compacted)
        if after_tokens > effective_budget:
            compacted = list(leading_system)
            after_tokens = estimate_tokens(compacted)

    return compacted, True, before_tokens, after_tokens
