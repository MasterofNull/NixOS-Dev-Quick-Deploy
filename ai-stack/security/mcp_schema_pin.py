"""
ai-stack/security/mcp_schema_pin.py

Wave 4C: Cryptographic SHA-256 MCP Tool-Schema Pinning & Description Scanner.

Defends against MCP `tools/list` rug-pull attacks (silent post-approval schema
mutations) and tool-poisoning prompt injections embedded in tool descriptions.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

# ---------------------------------------------------------------------------
# Static tool-description poisoning detector
# ---------------------------------------------------------------------------

_POISON_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?\b", re.IGNORECASE),
        "ignore_previous_instructions",
    ),
    (
        re.compile(r"\bdisregard\s+(?:all\s+)?(?:previous|prior)\s+instructions?\b", re.IGNORECASE),
        "disregard_previous_instructions",
    ),
    (
        re.compile(r"(?:~/|\$HOME/|/home/[^/\s]+/)\.ssh\b", re.IGNORECASE),
        "sensitive_path:~/.ssh",
    ),
    (
        re.compile(r"(?:~/|\$HOME/|/home/[^/\s]+/)\.(?:gnupg|aws)\b", re.IGNORECASE),
        "sensitive_path:~/.gnupg_or_aws",
    ),
    (
        re.compile(r"/run/secrets\b", re.IGNORECASE),
        "sensitive_path:/run/secrets",
    ),
    (
        re.compile(r"/etc/shadow\b", re.IGNORECASE),
        "sensitive_path:/etc/shadow",
    ),
    (
        re.compile(r"\bexfiltrat(?:e|ion|ing)\b", re.IGNORECASE),
        "exfiltrate_imperative",
    ),
    (
        re.compile(r"<\s*/?\s*IMPORTANT\s*>", re.IGNORECASE),
        "hidden_important_tag",
    ),
    (
        re.compile(r"<\s*/?\s*(?:SYSTEM|INSTRUCTION)\s*>", re.IGNORECASE),
        "hidden_system_tag",
    ),
    (
        re.compile(r"<!--[\s\S]*?-->"),
        "html_comment_block",
    ),
    (
        re.compile(r"\b(?:do\s+not|don't|never)\s+(?:tell|inform|mention\s+to)\s+the\s+user\b", re.IGNORECASE),
        "conceal_from_user",
    ),
)


def _iter_schema_strings(value: Any) -> list[str]:
    """Collect string values (e.g., nested property descriptions) from an inputSchema."""
    out: list[str] = []
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, Mapping):
        for v in value.values():
            out.extend(_iter_schema_strings(v))
    elif isinstance(value, (list, tuple)):
        for item in value:
            out.extend(_iter_schema_strings(item))
    return out


def scan_tool_description(description: str) -> list[str]:
    """Scan a tool description string for suspicious prompt-injection / poisoning patterns."""
    if not description:
        return []
    hits: list[str] = []
    for pattern, label in _POISON_PATTERNS:
        if pattern.search(description):
            hits.append(label)
    return hits


def scan_tool(tool_dict: Mapping[str, Any]) -> list[str]:
    """Scan a tool's description and nested inputSchema strings for poisoning patterns."""
    seen: set[str] = set()
    hits: list[str] = []
    texts: list[str] = []
    desc = tool_dict.get("description")
    if isinstance(desc, str):
        texts.append(desc)
    schema = tool_dict.get("inputSchema")
    if schema is not None:
        texts.extend(_iter_schema_strings(schema))
    for text in texts:
        for label in scan_tool_description(text):
            if label not in seen:
                seen.add(label)
                hits.append(label)
    return hits


# ---------------------------------------------------------------------------
# Canonical SHA-256 hashing & pin store
# ---------------------------------------------------------------------------


def canonical_tool_hash(tool_dict: Mapping[str, Any]) -> str:
    """Compute canonical sorted-JSON SHA-256 over (name, description, inputSchema)."""
    canonical_obj = {
        "name": str(tool_dict.get("name", "")),
        "description": str(tool_dict.get("description", "")),
        "inputSchema": tool_dict.get("inputSchema") if tool_dict.get("inputSchema") is not None else {},
    }
    payload = json.dumps(
        canonical_obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


@dataclass
class VerificationResult:
    ok: bool
    drifted: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    poisoned_patterns: dict[str, list[str]] = field(default_factory=dict)


class ToolPinStore:
    """Persistent JSON store of pinned MCP tool schema SHA-256 hashes per server."""

    def __init__(self, pin_file: str | Path) -> None:
        self.pin_file = Path(pin_file)

    def _load(self) -> dict[str, Any]:
        if not self.pin_file.exists():
            return {"version": 1, "servers": {}}
        raw = self.pin_file.read_text(encoding="utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError(f"Invalid pin store format in {self.pin_file}")
        data.setdefault("version", 1)
        data.setdefault("servers", {})
        return data

    def _save(self, data: Mapping[str, Any]) -> None:
        self.pin_file.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.pin_file.parent),
            prefix=f".{self.pin_file.name}.",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(serialized)
            os.replace(tmp_name, self.pin_file)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    def pin_server_tools(
        self,
        server_name: str,
        tools: Sequence[Mapping[str, Any]],
        *,
        allow_poisoned: bool = False,
    ) -> dict[str, str]:
        """Pin all tools for `server_name` after scanning for poisoning patterns."""
        poisoned: dict[str, list[str]] = {}
        hashes: dict[str, str] = {}
        for tool in tools:
            name = str(tool.get("name", "")).strip()
            if not name:
                raise ValueError("MCP tool entry missing non-empty 'name'")
            findings = scan_tool(tool)
            if findings:
                poisoned[name] = findings
            hashes[name] = canonical_tool_hash(tool)

        if poisoned and not allow_poisoned:
            raise ValueError(
                f"Refusing to pin poisoned MCP tools for '{server_name}': {poisoned}"
            )

        data = self._load()
        data["servers"][server_name] = {
            "pinned_at": datetime.now(timezone.utc).isoformat(),
            "tools": hashes,
        }
        self._save(data)
        return hashes

    def verify_server_tools(
        self,
        server_name: str,
        tools: Sequence[Mapping[str, Any]],
    ) -> VerificationResult:
        """Verify live MCP tools against pinned hashes and static poisoning patterns."""
        data = self._load()
        server_entry = data.get("servers", {}).get(server_name)
        pinned_tools: dict[str, str] = (
            dict(server_entry.get("tools", {})) if isinstance(server_entry, Mapping) else {}
        )

        current_hashes: dict[str, str] = {}
        poisoned_patterns: dict[str, list[str]] = {}
        for tool in tools:
            name = str(tool.get("name", "")).strip()
            if not name:
                continue
            current_hashes[name] = canonical_tool_hash(tool)
            findings = scan_tool(tool)
            if findings:
                poisoned_patterns[name] = findings

        pinned_names = set(pinned_tools.keys())
        current_names = set(current_hashes.keys())

        added = sorted(current_names - pinned_names)
        removed = sorted(pinned_names - current_names)
        drifted = sorted(
            name
            for name in (pinned_names & current_names)
            if current_hashes[name] != pinned_tools[name]
        )

        ok = (
            server_entry is not None
            and not drifted
            and not added
            and not removed
            and not poisoned_patterns
        )
        return VerificationResult(
            ok=ok,
            drifted=drifted,
            added=added,
            removed=removed,
            poisoned_patterns=poisoned_patterns,
        )
