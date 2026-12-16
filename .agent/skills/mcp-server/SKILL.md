---
name: mcp-server
description: "Inspect and operate the harness MCP services (ai-aidb, ai-aider-wrapper, ai-nixos-docs, redis-mcp, hybrid-coordinator) and discover community MCP servers. Use to check MCP service status/logs read-only or to browse candidates before capability-intake; building a server is mcp-builder, installing one is capability-intake."
---

# Skill: mcp-server

Read-only operation of the harness MCP services plus a community-directory browser
(the browser was the former `all-mcp-directory` skill, merged here on 2026-12-09).

## Status and logs (read-only)

```bash
systemctl status ai-aidb ai-aider-wrapper ai-nixos-docs redis-mcp --no-pager
journalctl -u ai-aidb -n 100 --no-pager
# or the helper:
python3 .agent/skills/mcp-server/scripts/mcp_service.py --action status
python3 .agent/skills/mcp-server/scripts/mcp_service.py --action logs --unit ai-aidb --tail 200
```

These are system units, not `--user` units. Restart or deploy is an owner act: give the owner exact
commands. `scripts/deploy/deploy-aidb-mcp-server.sh` is deprecated and disabled; the earlier
`aidb-mcp-server` user unit does not exist.

## Discover community servers

```bash
python3 .agent/skills/mcp-server/scripts/mcp_directory.py --query nix --limit 5
python3 .agent/skills/mcp-server/scripts/mcp_directory.py --refresh     # tries allmcpservers.com
```

The offline fallback list has four entries and their URLs are unverified. Any discovered server must
pass the `capability-intake` skill before anything is installed or enabled. To build a new server use
`mcp-builder`.

## Name note
`config/capability-index.json` also names a different "mcp-server" (`scripts/ai/mcp-server`); this
skill is the `.agent/skills/mcp-server` directory.

## Maintenance
- Scripts: `.agent/skills/mcp-server/scripts/mcp_directory.py`, `.agent/skills/mcp-server/scripts/mcp_service.py`.
- Unit names come from `nix/modules/services/mcp-servers.nix`; recheck them there.
