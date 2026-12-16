#!/usr/bin/env python3
"""Offline-friendly client for browsing the community MCP server directory.

Merged from the former all-mcp-directory skill. Any discovered server must
pass the capability-intake skill before it is installed or enabled.

Examples:
    python3 mcp_directory.py --query nix --limit 5
    python3 mcp_directory.py --refresh
"""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request
from collections.abc import Iterable

FALLBACK_DATA = [
    {
        "name": "nixpkgs-mcp",
        "url": "https://github.com/nix-community/nixpkgs-mcp",
        "description": "Query nixpkgs and surface package metadata.",
        "tags": ["nix", "devtools"],
    },
    {
        "name": "open-webui-tools",
        "url": "https://github.com/open-webui/open-webui/tree/main/packages/mcp-server",
        "description": "Expose Open WebUI automation hooks to MCP clients.",
        "tags": ["ops", "ui"],
    },
    {
        "name": "stripe-mcp",
        "url": "https://github.com/stripe/mcp-server",
        "description": "Interact with Stripe test accounts directly from MCP agents.",
        "tags": ["finance", "api"],
    },
    {
        "name": "timescale-toolkit",
        "url": "https://github.com/timescale/toolkit-mcp",
        "description": "Introspect TimescaleDB hypertables and run diagnostics.",
        "tags": ["database", "monitoring"],
    },
]

REMOTE_ENDPOINTS = [
    "https://www.allmcpservers.com/api/servers.json",
    "https://www.allmcpservers.com/api/servers",
]


def fetch_remote_catalog() -> list[dict] | None:
    for url in REMOTE_ENDPOINTS:
        if not url.startswith(("https://", "http://")):
            raise ValueError(f"unsupported URL scheme: {url}")
        try:
            with urllib.request.urlopen(url, timeout=5) as response:  # nosec B310  # noqa: S310
                payload = response.read(2 * 1024 * 1024).decode()
        except (urllib.error.URLError, TimeoutError, UnicodeDecodeError):
            continue

        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            continue

        candidate = data.get("servers") if isinstance(data, dict) else data
        if not isinstance(candidate, list):
            continue
        entries = [
            item for item in candidate
            if isinstance(item, dict)
            and isinstance(item.get("name"), str) and item["name"]
            and isinstance(item.get("description", ""), str)
        ]
        if entries:
            return entries
    return None


def entry_tags(entry: dict) -> list[str]:
    tags = entry.get("tags")
    return [tag for tag in tags if isinstance(tag, str)] if isinstance(tags, list) else []


def filter_catalog(catalog: Iterable[dict], query: str | None) -> list[dict]:
    if not query:
        return list(catalog)
    q = query.lower()
    results = []
    for entry in catalog:
        haystack = " ".join(
            [entry.get("name") or "", entry.get("description") or "", " ".join(entry_tags(entry))]
        ).lower()
        if q in haystack:
            results.append(entry)
    return results


def print_entry(entry: dict) -> None:
    name = entry.get("name") or "(unknown)"
    url = entry.get("url", "")
    description = entry.get("description") or ""
    tags = ", ".join(entry_tags(entry))
    print(f"* {name}")
    if description:
        print(f"  {description}")
    if tags:
        print(f"  Tags: {tags}")
    if url:
        print(f"  URL: {url}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Browse MCP directory entries")
    parser.add_argument("--query", help="Filter by keyword")
    parser.add_argument("--limit", type=int, default=10, help="Maximum entries to display")
    parser.add_argument("--refresh", action="store_true", help="Attempt to download the live directory")
    args = parser.parse_args(argv)

    catalog = None
    if args.refresh:
        catalog = fetch_remote_catalog()
        if catalog:
            print(f"Fetched {len(catalog)} entries from allmcpservers.com")
        else:
            print("Unable to refresh directory; falling back to bundled snapshot.")

    if catalog is None:
        catalog = FALLBACK_DATA

    results = filter_catalog(catalog, args.query)
    if not results:
        print("No matching MCP servers found.")
        return 0

    for entry in results[: args.limit]:
        print_entry(entry)

    if len(results) > args.limit:
        print(f"... {len(results) - args.limit} more entries available. Increase --limit to view them.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
