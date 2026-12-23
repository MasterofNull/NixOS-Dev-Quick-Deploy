#!/usr/bin/env python3
"""Shared sliding-window auto-compaction for interactive aq-workspace REPLs.

Enforces the canonical 25-turn / 50k-token budget across direct interactive
prompts in aq-chat, aq-agent-window, and aq-coordinator-repl without external
dependencies or network calls.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

DEFAULT_MAX_TURNS = 25
DEFAULT_MAX_TOKENS = 50000
DEFAULT_KEEP_RECENT = 12
_SUMMARY_CHAR_CAP = 1200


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


def _build_summary(evicted: Sequence[dict[str, Any]], evicted_tokens: int) -> dict[str, str]:
    """Create a bounded deterministic summary of evicted turns."""
    bullets: list[str] = []
    for msg in evicted:
        if msg.get("role") != "user":
            continue
        first_line = str(msg.get("content", "")).strip().splitlines()[0] if str(msg.get("content", "")).strip() else ""
        if first_line:
            bullets.append(f"- {first_line[:120]}")
    body = "\n".join(bullets[-10:])
    if len(body) > _SUMMARY_CHAR_CAP:
        body = body[-_SUMMARY_CHAR_CAP:]
    header = f"[AUTO-COMPACT SUMMARY: evicted {len(evicted)} earlier message(s) (~{evicted_tokens} tokens)]"
    content = f"{header}\nRecent earlier topics:\n{body}" if body else header
    return {"role": "system", "content": content}


def compact_messages(
    messages: Sequence[dict[str, Any]],
    *,
    max_turns: int = DEFAULT_MAX_TURNS,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    keep_recent: int = DEFAULT_KEEP_RECENT,
) -> tuple[list[dict[str, Any]], bool, int, int]:
    """Compact message history when turn or token budget is exceeded.

    Preserves leading system messages (excluding prior auto-compact summaries)
    and replaces evicted older turns with a bounded deterministic summary.

    Returns (new_messages, compacted, before_tokens, after_tokens).
    """
    before_tokens = estimate_tokens(messages)
    leading_system: list[dict[str, Any]] = []
    conversation: list[dict[str, Any]] = []
    in_leading = True
    for msg in messages:
        is_summary = msg.get("role") == "system" and str(msg.get("content", "")).startswith("[AUTO-COMPACT SUMMARY:")
        if in_leading and msg.get("role") == "system" and not is_summary:
            leading_system.append(msg)
        else:
            in_leading = False
            if not is_summary:
                conversation.append(msg)

    max_msgs = max(2, max_turns * 2)
    if len(conversation) <= max_msgs and before_tokens <= max_tokens:
        return list(messages), False, before_tokens, before_tokens

    keep = max(2, min(keep_recent, len(conversation)))
    evicted = conversation[:-keep] if keep < len(conversation) else []
    recent = list(conversation[-keep:])

    summary_msgs = [_build_summary(evicted, estimate_tokens(evicted))] if evicted else []
    compacted = leading_system + summary_msgs + recent
    after_tokens = estimate_tokens(compacted)

    while after_tokens > max_tokens and len(recent) > 2:
        dropped = recent.pop(0)
        evicted.append(dropped)
        summary_msgs = [_build_summary(evicted, estimate_tokens(evicted))]
        compacted = leading_system + summary_msgs + recent
        after_tokens = estimate_tokens(compacted)

    return compacted, True, before_tokens, after_tokens
