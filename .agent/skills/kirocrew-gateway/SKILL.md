---
name: kirocrew-gateway
description: Operate the sandboxed KiroCrew persistent agent gateway (Slack/Discord/Desktop/Web channels, installable Kiro Crew Apps, and local MCP bridge) from aq-workspace.
---

# KiroCrew Gateway Skill

Use this skill when offloading persistent multi-channel UX (Slack, Discord, Telegram, Web, Desktop app), recurring scheduled jobs, screenshot diagnosis, or domain-specific **Kiro Crew Apps** (e.g., marine restoration VIAME UI, Game-Dev Cell, Active Defense SOC) to [`kirodotdev/KiroCrew`](https://github.com/kirodotdev/KiroCrew) while keeping our NixOS-Dev-Quick-Deploy OS, `aq-workspace`, `AIDB`, and `MemoryBroker` as the authoritative backend.

## Single Control Plane Commands

All operations run through `aq-workspace kiro` (backed by rootless Podman in `scripts/ai/aq-kirocrew`):

```bash
# 1. Check readiness (Podman, cached image, container state, loopback URL)
aq-workspace kiro status --json

# 2. Pull image and verify SLSA provenance of the exact pulled digest
aq-workspace kiro pull
aq-workspace kiro verify-attestation

# 3. Start sandboxed rootless loopback gateway (--pull=never, 127.0.0.1:5476, persistent volume aq-kirocrew-home)
aq-workspace kiro start

# 4. First-run sign-in and short-lived dashboard login link
aq-workspace kiro login
aq-workspace kiro token --ttl 2h

# 5. Print container-reachable MCP bridge config (host.containers.internal) for AIDB (:8002) and Hybrid (:8003)
aq-workspace kiro mcp-bridge
```

## Security & Boundary Rules
- **Loopback & attested digest only by default:** Gateway runs strictly under rootless Podman (rejects privileged containers or extra published ports), binds only to `127.0.0.1:5476` with `--security-opt=no-new-privileges:true`, `--memory 4g`, and `--cpus 2`, and enforces a locally attested `@sha256:` digest on both new and existing containers before `start` (`--pull=never`).
- **No host package pollution:** Runs via rootless Podman (`ghcr.io/kirodotdev/kirocrew:stable`) rather than imperative host `pip`/`npm` installs.
- **No hardcoded secrets:** Channel tokens (`SLACK_BOT_TOKEN`, `DISCORD_BOT_TOKEN`, `KIRO_API_KEY`) are supplied only via KiroCrew's persistent volume `.env` or interactive `kirocrew kas login`.
