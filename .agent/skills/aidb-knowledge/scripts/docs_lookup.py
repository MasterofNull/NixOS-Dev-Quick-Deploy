#!/usr/bin/env python3
"""Local documentation lookup helper (no network, no AIDB).

Scans the repository `docs/` tree and surfaces matching files, line numbers
and snippets. Deterministic fallback for when the coordinator is down.

Usage:
    python3 docs_lookup.py --search "Phase 9" --limit 5
    python3 docs_lookup.py --list --project NixOS-Dev-Quick-Deploy
    python3 docs_lookup.py --show docs/AGENTS.md
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from textwrap import dedent

# <repo>/.agent/skills/aidb-knowledge/scripts/docs_lookup.py -> repo root is parents[4]
REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_DOCS_DIR = REPO_ROOT / "docs"


def display_path(path: Path) -> Path:
    resolved = path.resolve()
    try:
        return resolved.relative_to(REPO_ROOT)
    except ValueError:
        return resolved


def iter_docs(docs_root: Path):
    for path in sorted(docs_root.rglob("*.md")):
        if ".git" in path.parts:
            continue
        yield path


def list_documents(docs_root: Path, project: str) -> None:
    print(f"Documents for project '{project}' under {docs_root}")
    for path in iter_docs(docs_root):
        rel = display_path(path)
        print(f"- {rel}")


def show_document(path: Path) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"Document not found: {path}")
    print(dedent(
        f"""
        ----------------------------------------------------------------
        {display_path(path)}
        ----------------------------------------------------------------
        """
    ))
    print(path.read_text())


def search_documents(docs_root: Path, query: str, limit: int) -> None:
    matches = 0
    q = query.lower()
    for doc in iter_docs(docs_root):
        text = doc.read_text(errors="ignore")
        lowered = text.lower()
        if q not in lowered:
            continue
        rel = display_path(doc)
        lines = text.splitlines()
        found_line = next(
            (
                f"{idx + 1}: {line.strip()}"
                for idx, line in enumerate(lines)
                if q in line.lower()
            ),
            None,
        )
        print(f"match {rel}")
        if found_line:
            print(f"    {found_line}")
        matches += 1
        if matches >= limit:
            break
    if matches == 0:
        print(f"No matches for '{query}' in {docs_root}.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Local documentation lookup helper")
    parser.add_argument("--docs", type=Path, default=DEFAULT_DOCS_DIR, help="Docs directory (default: %(default)s)")
    parser.add_argument("--project", default="NixOS-Dev-Quick-Deploy", help="Logical project label for display only")
    parser.add_argument("--search", help="Keyword to search for inside docs")
    parser.add_argument("--limit", type=int, default=10, help="Max search matches to show")
    parser.add_argument("--list", action="store_true", help="List every markdown file under --docs")
    parser.add_argument("--show", type=Path, help="Print the contents of the specified document")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    docs_dir = args.docs.resolve()

    if not docs_dir.exists():
        parser.error(f"Docs directory not found: {docs_dir}")

    if args.list:
        list_documents(docs_dir, args.project)
        return 0

    if args.show:
        # Relative names resolve against the selected docs dir first, then the repo root.
        if args.show.is_absolute():
            target = args.show
        elif (docs_dir / args.show).is_file():
            target = docs_dir / args.show
        else:
            target = REPO_ROOT / args.show
        if not target.is_file():
            parser.error(f"Document not found: {target}")
        show_document(target)
        return 0

    if args.search:
        search_documents(docs_dir, args.search, args.limit)
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
