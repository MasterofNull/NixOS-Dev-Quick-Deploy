#!/usr/bin/env python3
"""Wrapper around scripts/sync_docs_to_ai.sh that pushes docs into the AIDB catalog.

Writes to AIDB: run with --dry-run first (it runs the sync script with --help, so a broken
script or endpoint config fails the dry run too). The AIDB URL is taken from --base-url or
the AIDB_BASE_URL environment variable; otherwise the sync script uses
config/service-endpoints.sh (the SSOT). No port is hard-coded here.

Examples:
    python3 sync_docs.py --dry-run
    python3 sync_docs.py --docs docs --project NixOS-Dev-Quick-Deploy
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

# <repo>/.agent/skills/project-import/scripts/sync_docs.py -> repo root is parents[4]
REPO_ROOT = Path(__file__).resolve().parents[4]
SYNC_SCRIPT = REPO_ROOT / "scripts" / "sync_docs_to_ai.sh"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync documentation into AIDB")
    parser.add_argument("--docs", type=Path, default=Path("docs"), help="Docs directory (default: %(default)s)")
    parser.add_argument("--project", default="NixOS-Dev-Quick-Deploy", help="Project label used in AIDB")
    parser.add_argument(
        "--base-url",
        default=os.environ.get("AIDB_BASE_URL"),
        help="AIDB base URL (default: AIDB_BASE_URL env, else config/service-endpoints.sh)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print the sync command without running it")
    args = parser.parse_args(argv)

    if not SYNC_SCRIPT.is_file():
        parser.error(f"Sync script missing: {SYNC_SCRIPT}")

    docs_dir = args.docs if args.docs.is_absolute() else REPO_ROOT / args.docs
    if not docs_dir.exists():
        parser.error(f"Docs directory not found: {docs_dir}")

    cmd = [str(SYNC_SCRIPT), "--docs", str(docs_dir), "--project", args.project]
    env = os.environ.copy()
    if args.base_url:
        env["AIDB_BASE_URL"] = args.base_url

    print(f"Running: {' '.join(cmd)}")
    if args.dry_run:
        # --help parses nothing and writes nothing but still sources the endpoint config.
        probe = subprocess.run([str(SYNC_SCRIPT), "--help"], cwd=REPO_ROOT, env=env, capture_output=True, text=True, check=False)
        if probe.returncode != 0:
            print(f"Dry run failed: sync script not runnable ({probe.returncode}): {probe.stderr.strip()}", file=sys.stderr)
            return 1
        print("Dry run enabled. Sync script resolves and runs. No changes made.")
        return 0

    return subprocess.run(cmd, cwd=REPO_ROOT, env=env, check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
