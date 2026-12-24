from extensions import mcp_handlers as _ext_mcp_handlers
from extensions.mcp_handlers import *  # noqa: F401,F403
from extensions.mcp_handlers import _QA_PHASE_ALIASES, _build_qa_exec_env, _normalize_qa_phase, _resolve_bash_binary, _resolve_python3_binary  # noqa: F401

import logging as _logging
import os as _os
import sys as _sys
from pathlib import Path as _Path
from typing import Any as _Any, Dict as _Dict, List as _List, Optional as _Optional

# ---------------------------------------------------------------------------
# MCP tool-schema pinning gate (Wave 4C). Fail-closed: a tool whose description
# or schema matches a poisoning pattern, or whose canonical hash drifted from
# config/mcp-tool-pins.json (rug-pull), is removed from TOOL_DEFINITIONS in place
# so server.py's list_tools never advertises it.
# ---------------------------------------------------------------------------
_pin_logger = _logging.getLogger("hybrid-coordinator")
_REPO = _ext_mcp_handlers._REPO_ROOT
_SECURITY_PATH = str(_ext_mcp_handlers._CODE_ROOT / "ai-stack" / "security")
if _SECURITY_PATH not in _sys.path:
    _sys.path.insert(0, _SECURITY_PATH)

from mcp_schema_pin import ToolPinStore as _ToolPinStore, VerificationResult as _VerificationResult  # noqa: E402

PIN_SERVER_NAME = "hybrid-coordinator"
TOOL_PIN_FILE = _Path(_os.environ.get("MCP_TOOL_PINS_FILE") or (_REPO / "config" / "mcp-tool-pins.json"))
# MCP_TOOL_PIN_STRICT=1 also blocks clean tools that are not pinned (added).
_PIN_STRICT = _os.environ.get("MCP_TOOL_PIN_STRICT", "0") == "1"


def tool_to_pin_dict(tool: _Any) -> _Dict[str, _Any]:
    return {
        "name": getattr(tool, "name", ""),
        "description": getattr(tool, "description", "") or "",
        "inputSchema": getattr(tool, "inputSchema", None) or {},
    }


def verify_tool_pins(tools: _Optional[_List[_Any]] = None, pin_file: _Optional[_Path] = None) -> _VerificationResult:
    """Verify tools (default: live TOOL_DEFINITIONS) against the pin file."""
    store = _ToolPinStore(pin_file or TOOL_PIN_FILE)
    items = [tool_to_pin_dict(t) for t in (TOOL_DEFINITIONS if tools is None else tools)]
    return store.verify_server_tools(PIN_SERVER_NAME, items)


def enforce_tool_pin_gate(pin_file: _Optional[_Path] = None) -> _Dict[str, _List[str]]:
    """Remove poisoned/drifted tools from TOOL_DEFINITIONS in place; return blocked report."""
    path = pin_file or TOOL_PIN_FILE
    pinned = _Path(path).exists()
    try:
        result = verify_tool_pins(pin_file=path)
    except Exception as exc:  # unreadable/corrupt pin store -> fail closed on drift check
        _pin_logger.error("MCP tool pin store unreadable (%s): blocking all tools", exc)
        blocked_all = [t.name for t in TOOL_DEFINITIONS]
        TOOL_DEFINITIONS[:] = []
        return {"error": blocked_all}

    blocked: _Dict[str, _List[str]] = {}
    for name, labels in result.poisoned_patterns.items():
        blocked[name] = [f"poisoned:{label}" for label in labels]
    if pinned:
        for name in result.drifted:
            blocked.setdefault(name, []).append("schema_drift")
        if _PIN_STRICT:
            for name in result.added:
                blocked.setdefault(name, []).append("unpinned")
        elif result.added:
            _pin_logger.warning("MCP tools not in pin file (allowed, non-strict): %s", result.added)
        if result.removed:
            _pin_logger.warning("Pinned MCP tools no longer exposed: %s", result.removed)
    else:
        _pin_logger.warning("MCP tool pin file missing (%s): poisoning scan only", path)

    if blocked:
        TOOL_DEFINITIONS[:] = [t for t in TOOL_DEFINITIONS if t.name not in blocked]
        for name, reasons in sorted(blocked.items()):
            _pin_logger.error("MCP tool BLOCKED by pin gate: %s -> %s", name, reasons)
    return blocked


_ext_init = _ext_mcp_handlers.init


def init(*args: _Any, **kwargs: _Any) -> None:
    """Wrap extensions init: run the pin gate after local tools are bridged in."""
    _ext_init(*args, **kwargs)
    enforce_tool_pin_gate()


enforce_tool_pin_gate()
