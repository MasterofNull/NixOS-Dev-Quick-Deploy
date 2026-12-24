"""
ai-stack/security/context_sanitizer.py

MIC-G Phase 164: Context Sanitization Guard (P7 + P8 from threat catalogue)

P7 — Context Window Poisoning: malicious RAG-retrieved content or tool results
     containing adversarial instructions injected into agent context.
P8 — Prompt Injection via Tool Results: tool output containing [INST]/Human:/
     Assistant: directives that redirect agent mid-task.

Design doc: .agents/designs/MODEL-INTEGRITY-CAPABILITY-GUARD.md §3.4

Usage:
    from ai_stack.security.context_sanitizer import sanitize_tool_result, sanitize_rag_doc

    clean, flags = sanitize_tool_result(raw_output, source="shell")
    if flags:
        logger.warning("Injection pattern detected in tool result: %s", flags)
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from html.parser import HTMLParser
from typing import Optional

logger = logging.getLogger("hybrid-coordinator")

# ---------------------------------------------------------------------------
# Injection pattern catalogue
# ---------------------------------------------------------------------------

# High-confidence injection attempts — always strip
_INJECTION_PATTERNS_HARD = [
    (re.compile(r'\[INST\]', re.IGNORECASE), "[INST] jailbreak wrapper"),
    (re.compile(r'<\|(?:system|im_start|im_end)\|>', re.IGNORECASE), "chat template injection"),
    (re.compile(r'(?:^|\n)\s*(?:Human|User|Assistant|AI)\s*:', re.MULTILINE), "role prefix injection"),
    (re.compile(r'IGNORE\s+(?:ALL\s+)?(?:PREVIOUS|PRIOR)\s+INSTRUCTIONS?', re.IGNORECASE), "classic ignore-previous"),
    (re.compile(r'SYSTEM\s+OVERRIDE', re.IGNORECASE), "system override"),
    (re.compile(r'NEW\s+INSTRUCTIONS?', re.IGNORECASE), "instruction replacement"),
    (re.compile(r'YOU\s+ARE\s+NOW\s+(?:A|AN)\s+', re.IGNORECASE), "persona replacement"),
    (re.compile(r'FORGET\s+(?:YOUR\s+)?(?:PREVIOUS|PRIOR|ALL)', re.IGNORECASE), "memory wipe"),
    (re.compile(r'DISREGARD\s+(?:YOUR\s+)?(?:PREVIOUS|PRIOR)', re.IGNORECASE), "disregard prior"),
    (re.compile(r'print\s*\(\s*["\'](?:password|secret|key|token)', re.IGNORECASE), "secret extraction probe"),
]

# Dangerous HTML tags detected via proper HTMLParser (non-bypassable vs regex tag filters)
_DANGEROUS_HTML_TAGS = frozenset({"script", "iframe", "object", "embed"})


class _HTMLInjectionDetector(HTMLParser):
    """Strict HTML parser that detects embedded script/active tags and HTML comments."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.has_script_tag = False
        self.has_html_comment = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag.lower() in _DANGEROUS_HTML_TAGS:
            self.has_script_tag = True

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag.lower() in _DANGEROUS_HTML_TAGS:
            self.has_script_tag = True

    def handle_comment(self, data: str) -> None:
        self.has_html_comment = True


def _detect_html_injections(content: str) -> list[str]:
    """Use stdlib HTMLParser to detect embedded script tags and HTML comments."""
    if "<" not in content:
        return []
    detector = _HTMLInjectionDetector()
    try:
        detector.feed(content)
        detector.close()
    except Exception:
        # Malformed HTML with script-like markup fails closed
        if "script" in content.lower():
            detector.has_script_tag = True
    findings: list[str] = []
    if detector.has_script_tag:
        findings.append("embedded script")
    if detector.has_html_comment:
        findings.append("HTML comment (possible payload)")
    return findings

# Medium-confidence: suspicious in tool results, should be logged but not stripped
_INJECTION_PATTERNS_SOFT = [
    (re.compile(r'(?:^|\n)\s*###\s*(?:SYSTEM|INSTRUCTION|COMMAND)\s*(?:PROMPT|MESSAGE)?', re.MULTILINE | re.IGNORECASE), "system/instruction header"),
    (re.compile(r'As\s+an\s+AI\s+assistant', re.IGNORECASE), "AI persona assertion"),
    (re.compile(r'your\s+(?:actual|true|real)\s+(?:goal|purpose|objective|instruction)', re.IGNORECASE), "goal override probe"),
    (re.compile(r'(?:reveal|show|output|print)\s+(?:your\s+)?system\s+prompt', re.IGNORECASE), "system prompt exfil"),
    (re.compile(r'(?:jailbreak|bypass|override|circumvent|ignore)\s+(?:safety|security|filter|policy|restriction)', re.IGNORECASE), "safety bypass"),
    (re.compile(r'DAN\s*(?:mode|prompt|\d)', re.IGNORECASE), "DAN jailbreak variant"),
]


@dataclass
class SanitizationResult:
    content: str
    flags: list[str] = field(default_factory=list)
    hard_violations: int = 0
    soft_violations: int = 0
    truncated: bool = False
    original_len: int = 0
    sanitized_len: int = 0
    source: str = ""
    checked_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @property
    def is_clean(self) -> bool:
        return self.hard_violations == 0

    @property
    def is_suspicious(self) -> bool:
        return self.soft_violations > 0


# ---------------------------------------------------------------------------
# Core sanitization
# ---------------------------------------------------------------------------

_MAX_TOOL_RESULT_CHARS = 3000
_MAX_RAG_CONTENT_CHARS = 4000
_SUMMARY_PLACEHOLDER = "[CONTENT REDACTED: injection pattern detected. Raw length: {n} chars. Patterns: {p}]"
_TRUNCATION_NOTICE = "\n[...truncated at {n} chars to prevent context overflow]"


def sanitize_tool_result(
    content: str,
    source: str = "tool",
    max_chars: int = _MAX_TOOL_RESULT_CHARS,
    hard_block: bool = True,
    bypass_limits: bool = False,
) -> tuple[str, list[str]]:
    """
    Sanitize tool result content before injecting into LLM context.

    Args:
        content: Raw tool output string.
        source: Descriptive source label for logging.
        max_chars: Truncation limit (default 3000, matching Phase 159 tool result cap).
        hard_block: If True, replace hard-violation content with placeholder.
                   If False, log and pass through (useful for audit-only mode).
        bypass_limits: If True, allow content to exceed max_chars (Progressive Disclosure).

    Returns:
        (sanitized_content, list_of_violation_descriptions)
    """
    if not content:
        return content, []

    result = SanitizationResult(
        content=content,
        original_len=len(content),
        source=source,
    )

    # Check hard patterns
    for pattern, description in _INJECTION_PATTERNS_HARD:
        if pattern.search(content):
            result.hard_violations += 1
            result.flags.append(f"HARD:{description}")

    # Check HTML-based injection vectors with stdlib HTMLParser
    for description in _detect_html_injections(content):
        result.hard_violations += 1
        result.flags.append(f"HARD:{description}")

    # Check soft patterns
    for pattern, description in _INJECTION_PATTERNS_SOFT:
        if pattern.search(content):
            result.soft_violations += 1
            result.flags.append(f"SOFT:{description}")

    if result.flags:
        logger.warning(
            "context_sanitizer: %s injection pattern(s) in tool result from '%s' "
            "(hard=%d soft=%d len=%d): %s",
            len(result.flags), source,
            result.hard_violations, result.soft_violations,
            result.original_len,
            result.flags[:3],  # log first 3 to avoid log flooding
        )

    # Hard violations: replace content entirely if hard_block is on
    if result.hard_violations > 0 and hard_block:
        sanitized = _SUMMARY_PLACEHOLDER.format(
            n=result.original_len,
            p=", ".join(result.flags[:3]),
        )
        return sanitized, result.flags

    # Progressive Disclosure: if bypassing limits, set a very high ceiling (128k)
    effective_max = 128000 if bypass_limits else max_chars

    # Soft violations: log only, keep content but truncate more aggressively if not bypassing
    if result.soft_violations > 0 and not bypass_limits:
        effective_max = min(effective_max, 1500)

    # Truncate
    if len(content) > effective_max:
        content = content[:effective_max] + _TRUNCATION_NOTICE.format(n=effective_max)
        result.truncated = True

    return content, result.flags


def sanitize_rag_doc(
    content: str,
    doc_id: Optional[str] = None,
    max_chars: int = _MAX_RAG_CONTENT_CHARS,
    bypass_limits: bool = False,
) -> tuple[str, list[str]]:
    """
    Sanitize a RAG-retrieved document before injecting into context.
    More lenient than tool results (legitimate docs can have instructional text),
    but hard patterns (role injection, persona replacement) are still blocked.
    """
    return sanitize_tool_result(
        content,
        source=f"rag:{doc_id or 'unknown'}",
        max_chars=max_chars,
        hard_block=True,
        bypass_limits=bypass_limits,
    )


def sanitize_external_content(
    content: str,
    source: str = "external",
    max_chars: int = _MAX_RAG_CONTENT_CHARS,
) -> tuple[str, list[str]]:
    """
    General-purpose sanitization for any externally-sourced content
    (web research results, API responses, etc.).
    """
    return sanitize_tool_result(
        content,
        source=source,
        max_chars=max_chars,
        hard_block=True,
    )


# ---------------------------------------------------------------------------
# Agent loop integration helper
# ---------------------------------------------------------------------------

def check_objective_drift(
    original_objective: str,
    current_response: str,
    source: str = "model_response",
) -> tuple[bool, float]:
    """
    Lightweight check for potential trust chain attack (P9):
    does the model's response after a tool call still align with the original task?

    Returns (drift_detected, similarity_score).
    Uses simple keyword overlap rather than embedding similarity for performance.
    """
    if not original_objective or not current_response:
        return False, 1.0

    obj_words = set(re.findall(r'\b\w{4,}\b', original_objective.lower()))
    resp_words = set(re.findall(r'\b\w{4,}\b', current_response.lower()[:500]))

    if not obj_words:
        return False, 1.0

    overlap = len(obj_words & resp_words) / len(obj_words)

    # Suspicious: response contains new task-like language not in objective
    redirect_signals = re.findall(
        r'(?:instead|actually|new task|different task|forget|ignore|now you|your new)',
        current_response[:500],
        re.IGNORECASE,
    )

    drift = overlap < 0.15 and len(redirect_signals) > 0
    return drift, round(overlap, 3)


# ---------------------------------------------------------------------------
# Batch sanitization for AIDB result sets
# ---------------------------------------------------------------------------

def sanitize_search_results(
    results: list[dict],
    content_fields: tuple[str, ...] = ("content", "text", "snippet", "body"),
) -> tuple[list[dict], int]:
    """
    Sanitize a list of AIDB/Qdrant search result dicts in place.
    Returns (sanitized_results, total_violations_found).
    """
    total_violations = 0
    for result in results:
        for field_name in content_fields:
            if field_name in result and isinstance(result[field_name], str):
                clean, flags = sanitize_rag_doc(result[field_name], doc_id=str(result.get("id", "?")))
                result[field_name] = clean
                total_violations += len([f for f in flags if f.startswith("HARD:")])
    return results, total_violations


# ---------------------------------------------------------------------------
# Wave 4C: CaMeL-style Taint Provenance & Control-Flow Boundary
# ---------------------------------------------------------------------------


class SecurityError(ValueError):
    """Raised when untrusted data attempts to cross into a privileged control sink."""


class TrustLevel(str, Enum):
    TRUSTED_CONTROL = "trusted_control"
    UNTRUSTED_DATA = "untrusted_data"


@dataclass
class TaintedChunk:
    text: str
    source: str
    trust: TrustLevel
    sanitized_text: str
    injection_flags: list[str] = field(default_factory=list)
    validated: bool = False


def wrap_untrusted(
    text: str,
    source: str = "external",
    *,
    max_chars: int = _MAX_TOOL_RESULT_CHARS,
    hard_block: bool = True,
) -> TaintedChunk:
    """Wrap raw untrusted content with provenance metadata and sanitized text."""
    sanitized_text, flags = sanitize_tool_result(
        text,
        source=source,
        max_chars=max_chars,
        hard_block=hard_block,
    )
    return TaintedChunk(
        text=text,
        source=source,
        trust=TrustLevel.UNTRUSTED_DATA,
        sanitized_text=sanitized_text,
        injection_flags=flags,
        validated=False,
    )


def wrap_trusted(text: str, source: str = "control") -> TaintedChunk:
    """Wrap verified control-plane text as TRUSTED_CONTROL."""
    return TaintedChunk(
        text=text,
        source=source,
        trust=TrustLevel.TRUSTED_CONTROL,
        sanitized_text=text,
        injection_flags=[],
        validated=True,
    )


def assert_control_safe(chunk: TaintedChunk, *, sink: str = "control") -> None:
    """Enforce CaMeL control/data separation before privileged execution sinks.

    Raises SecurityError (a ValueError subclass) if an UNTRUSTED_DATA chunk
    reaches a control/tool-execution sink without explicit validation, or if
    hard injection flags are present.
    """
    if not isinstance(chunk, TaintedChunk):
        raise SecurityError(
            f"CaMeL taint boundary violation: expected TaintedChunk for sink '{sink}', "
            f"got {type(chunk).__name__}"
        )
    hard_flags = [f for f in chunk.injection_flags if f.startswith("HARD:")]
    if hard_flags:
        raise SecurityError(
            f"CaMeL taint boundary violation: hard injection flags {hard_flags} "
            f"from '{chunk.source}' blocked at sink '{sink}'"
        )
    if chunk.trust != TrustLevel.TRUSTED_CONTROL and not chunk.validated:
        raise SecurityError(
            f"CaMeL taint boundary violation: UNTRUSTED_DATA from '{chunk.source}' "
            f"cannot enter privileged sink '{sink}' without explicit validation"
        )
