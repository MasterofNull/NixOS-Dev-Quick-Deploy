#!/usr/bin/env python3
"""Runtime tool allowlist for a stdio MCP server.

Sits between the MCP client and the (sandboxed) server process and enforces the
capability-intake ``tool_allowlist``: ``tools/list`` results are filtered to the
allowlist and ``tools/call`` for any other name is answered with a JSON-RPC error
without reaching the server. Runs outside the sandbox so the server cannot alter it.

Prior art checked 2026-12-17: ToolHive (`thv run --tools`, Cedar authz) needs a
Docker/Podman runtime and cannot wrap a local command; sparfenyuk/mcp-proxy has no
tool filtering. MCP stdio framing is newline-delimited JSON-RPC (no batches since
protocol 2025-06-18), so a line filter is sufficient.

Usage: mcp_tool_filter.py --registry FILE --candidate ID -- server-cmd...
"""

from __future__ import annotations

import argparse
import contextlib
import json
import subprocess
import sys
import threading
from pathlib import Path
from typing import IO, Any

DENY_CODE = -32601  # "method not found": the tool does not exist from the client's view


class DuplicateKeyError(ValueError):
    pass


def _no_dup_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise DuplicateKeyError(key)
        out[key] = value
    return out


def strict_loads(line: str) -> Any:
    # Duplicate keys are ambiguous: the filter and the server could resolve them differently.
    return json.loads(line, object_pairs_hook=_no_dup_pairs)


def _dump(msg: Any) -> str:
    return json.dumps(msg, separators=(",", ":")) + "\n"


def load_allowlist(registry: Path, candidate_id: str) -> frozenset[str]:
    doc = json.loads(registry.read_text(encoding="utf-8"))
    cand = next((c for c in doc.get("candidates", []) if c.get("id") == candidate_id), None)
    if cand is None:
        raise SystemExit(f"[mcp-tool-filter] REJECT: candidate {candidate_id!r} not in registry")
    names = cand.get("tool_allowlist")
    if not isinstance(names, list) or not names or not all(isinstance(n, str) and n for n in names):
        raise SystemExit(f"[mcp-tool-filter] REJECT: {candidate_id!r} has no usable tool_allowlist")
    return frozenset(names)


class Filter:
    def __init__(self, allow: frozenset[str], out: IO[str], label: str) -> None:
        self.allow = allow
        self.out = out
        self.label = label
        self.lock = threading.Lock()
        self.denied = 0

    def emit(self, msg: Any) -> None:
        with self.lock:
            self.out.write(_dump(msg))
            self.out.flush()

    def log(self, text: str) -> None:
        print(f"[mcp-tool-filter:{self.label}] {text}", file=sys.stderr, flush=True)

    def from_client(self, line: str) -> str | None:
        """Return the line to forward to the server, or None if it was answered here.

        Only the re-serialized, validated message is forwarded, never the raw client bytes.
        """
        try:
            msg = strict_loads(line)
        except ValueError:  # JSONDecodeError and DuplicateKeyError
            self.emit({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            return None
        if not isinstance(msg, dict):
            # Batches would let a call hide inside an array; MCP stdio no longer uses them.
            self.emit({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "batch requests are not accepted"}})
            return None
        method = msg.get("method")
        if method == "tools/call":
            params = msg.get("params")
            name = params.get("name") if isinstance(params, dict) else None
            if not isinstance(name, str) or name not in self.allow:
                self.denied += 1
                self.log(f"DENY tools/call name={name!r} (not in tool_allowlist)")
                if "id" in msg:
                    self.emit({"jsonrpc": "2.0", "id": msg["id"],
                               "error": {"code": DENY_CODE, "message": f"tool not allowed: {name}"}})
                return None
        return _dump(msg)

    def from_server(self, line: str) -> str:
        # Any response carrying a tools list is filtered, independent of request-id matching,
        # so id spelling differences (1 vs 1.0) cannot skip the filter.
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            return line
        if not isinstance(msg, dict):
            return line
        result = msg.get("result")
        if not (isinstance(result, dict) and isinstance(result.get("tools"), list)):
            return line
        before = len(result["tools"])
        result["tools"] = [t for t in result["tools"] if isinstance(t, dict) and t.get("name") in self.allow]
        self.log(f"tools/list filtered {before} -> {len(result['tools'])}")
        return _dump(msg)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="mcp_tool_filter")
    ap.add_argument("--registry", required=True, type=Path)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)
    cmd = args.cmd[1:] if args.cmd[:1] == ["--"] else args.cmd
    if not cmd:
        ap.error("missing server command after --")

    filt = Filter(load_allowlist(args.registry, args.candidate), sys.stdout, args.candidate)
    child = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    if child.stdin is None or child.stdout is None:
        raise RuntimeError("server child started without stdio pipes")
    child_in = child.stdin

    def pump_client() -> None:
        try:
            for line in sys.stdin:
                try:
                    fwd = filt.from_client(line)
                except Exception as exc:  # fail closed per frame; keep the session alive
                    filt.log(f"DROP frame after internal error: {type(exc).__name__}")
                    filt.emit({"jsonrpc": "2.0", "id": None, "error": {"code": -32603, "message": "internal filter error"}})
                    continue
                if fwd is not None:
                    child_in.write(fwd if fwd.endswith("\n") else fwd + "\n")
                    child_in.flush()
        except (BrokenPipeError, ValueError):
            pass
        finally:
            with contextlib.suppress(BrokenPipeError):
                child_in.close()

    threading.Thread(target=pump_client, daemon=True).start()
    for line in child.stdout:
        with filt.lock:
            sys.stdout.write(filt.from_server(line))
            sys.stdout.flush()
    rc = child.wait()
    if filt.denied:
        filt.log(f"session denied {filt.denied} tools/call request(s)")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
