---
name: aidb-knowledge
description: "Search or print repository docs under docs/ with a deterministic local helper (no network, no AIDB). Use for a quick keyword lookup when the coordinator is down; prefer rag-operations for semantic search and wiki-navigation for code structure."
---

# Skill: aidb-knowledge (local docs lookup)

Despite the name, this skill does not query AIDB. It is a deterministic, offline helper that scans
markdown under `docs/` and prints matching files, line numbers and snippets.

## When to use
- Quick keyword lookup in `docs/` when the coordinator or AIDB is unavailable.
- Listing or printing a specific doc without loading it through the RAG path.

For semantic search use `rag-operations`; for code structure use `wiki-navigation`.

## Usage

```bash
python3 .agent/skills/aidb-knowledge/scripts/docs_lookup.py --search "Phase 9" --limit 5
python3 .agent/skills/aidb-knowledge/scripts/docs_lookup.py --list
python3 .agent/skills/aidb-knowledge/scripts/docs_lookup.py --show docs/AGENTS.md
```

Options: `--docs DIR` (default `docs/`), `--project LABEL` (display only), `--search KEYWORD`,
`--limit N`, `--list`, `--show PATH`. Matching is a case-insensitive substring search.

## Maintenance
- Script: `.agent/skills/aidb-knowledge/scripts/docs_lookup.py` (moved out of SKILL.md on 2026-12-09; evaluation group C).
