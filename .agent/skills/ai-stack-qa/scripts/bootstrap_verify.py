#!/usr/bin/env python3
"""Verify the AI stack before delegating work (moved from the system_bootstrap skill).

Runs the declarative health check and `aq-qa 0`. The original
version called scripts/test_services.sh and scripts/test_real_world_workflows.sh,
which no longer exist (copies live only under archive/tests-deprecated/), so
those calls were dropped.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
HEALTH_SCRIPT = REPO_ROOT / "scripts" / "health" / "system-health-check.sh"
AQ_QA = REPO_ROOT / "scripts" / "ai" / "aq-qa"


def run(cmd: list[str], label: str) -> int:
    if not Path(cmd[0]).is_file():
        print(f"{label} script missing: {cmd[0]}", file=sys.stderr)
        return 1
    print(f"> {label}")
    return subprocess.run(cmd, cwd=REPO_ROOT, check=False).returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bootstrap verifier for the AI stack")
    parser.add_argument("--skip-health", action="store_true", help="Skip declarative unit/endpoint health check")
    parser.add_argument("--skip-qa", action="store_true", help="Skip aq-qa phase 0")
    args = parser.parse_args(argv)

    if not args.skip_health and run([str(HEALTH_SCRIPT)], "Service health") != 0:
        return 1
    if not args.skip_qa and run([str(AQ_QA), "0"], "aq-qa phase 0") != 0:
        return 1
    print("bootstrap verification complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
