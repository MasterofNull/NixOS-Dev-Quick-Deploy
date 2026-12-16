#!/usr/bin/env python3
"""Read-only status/log helper for the harness MCP systemd units.

Restart and deploy are owner acts (sudo/systemctl); this helper never does either.

Examples:
    python3 mcp_service.py --action status
    python3 mcp_service.py --action logs --unit ai-aidb --tail 200
"""

from __future__ import annotations

import argparse
import subprocess
import sys

# System units (not --user) that serve MCP traffic in this harness.
UNITS = ["ai-aidb", "ai-aider-wrapper", "ai-nixos-docs", "redis-mcp"]


def run(cmd: list[str]) -> int:
    try:
        return subprocess.run(cmd, check=False).returncode
    except FileNotFoundError as exc:
        print(f"Command not found: {exc}", file=sys.stderr)
        return 1


def status() -> int:
    return run(["systemctl", "status", *UNITS, "--no-pager"])


def logs(unit: str, lines: int) -> int:
    return run(["journalctl", "-u", unit, "-n", str(lines), "--no-pager"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect the harness MCP services (read-only)")
    parser.add_argument("--action", choices=["status", "logs"], default="status")
    parser.add_argument("--unit", choices=UNITS, default="ai-aidb", help="Unit for --action logs")
    parser.add_argument("--tail", type=int, default=100, help="Lines to show when --action logs")
    args = parser.parse_args(argv)

    if args.action == "logs":
        return logs(args.unit, args.tail)
    return status()


if __name__ == "__main__":
    raise SystemExit(main())
