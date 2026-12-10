---
name: project-import
description: "Sync docs/ into the AIDB catalog via scripts/data/sync-docs-to-ai.sh. Use after documentation changes that should be searchable through rag-operations; dry-run first."
---

# Skill: project-import

Pushes repository documentation into the AIDB knowledge catalog. This is a write to AIDB:
always run `--dry-run` first and confirm the project label.

## Usage

```bash
python3 .agent/skills/project-import/scripts/sync_docs.py --dry-run
python3 .agent/skills/project-import/scripts/sync_docs.py --docs docs --project NixOS-Dev-Quick-Deploy
# or call the underlying script directly:
scripts/data/sync-docs-to-ai.sh --docs docs --project NixOS-Dev-Quick-Deploy
```

The AIDB URL comes from `--base-url` or `AIDB_BASE_URL`; when neither is set the sync script reads
`config/service-endpoints.sh` (port SSOT: `nix/modules/core/options.nix`). Never hard-code a port.
`scripts/sync_docs_to_ai.sh` is a shim that forwards to `scripts/data/sync-docs-to-ai.sh`.

After a sync, query the result through the coordinator (see `rag-operations`), not AIDB directly.

## Maintenance
- Script: `.agent/skills/project-import/scripts/sync_docs.py` (moved out of SKILL.md on 2026-12-09; the old default URL on a
  wrong port and the `AI-Optimizer` project label were removed).
