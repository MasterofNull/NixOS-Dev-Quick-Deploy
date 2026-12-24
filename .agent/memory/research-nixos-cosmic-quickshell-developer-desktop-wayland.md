# Research Brief: NixOS COSMIC Quickshell developer desktop Wayland

- **Version**: `aq-research v2.0`
- **Mode**: `prior-art` (live=`True`)
- **Generated**: `2026-12-24T09:25:40Z`
- **Local Search**: `184.2 ms`
- **Coordinator**: `http://127.0.0.1:8003`

## Synthesis
Mode=prior-art for 'NixOS COSMIC Quickshell developer desktop Wayland': found 2 paper(s), 4 research note(s), 7 registry source(s), 0 backlog item(s), 6 RAG hit(s), 6 MemoryBroker fact(s), 8 local doc(s), and 5 prior commit(s) (local search 184.2ms). Live (github=0, hf_daily=1, openalex=0).

## Local Research Papers (.agent/research/papers/)
- `2610.31810v1` — **PaperFormalizer: Author-in-the-Loop Autoformalization of Research Papers in Lean** (2026-10-22T18:46:53Z)
  - Implications: Interactive Formalization: Author-in-the-loop autoformalization of declarative NixOS system contracts and invariants.
- `2610.32851v1` — **Reimagining Enterprise RAG for Multi-Agent Systems: A Knowledge Layer That Organizes Before It Retrieves** (2026-10-23T16:21:56Z)
  - Implications: Organize-Before-Retrieve: pre-structures system behavioral logic into knowledge graphs before vector search, directly informing AIDB crystalline memory layers.

## Research Notes (research_notes/)
- `research_notes/Autonomous system capability parity/capabilities.md` — A bounded manifest and Nix-declaration scan found the named framework dependencies only in the inactive example template [`templates/nixos-improvements/ai-agent
- `research_notes/Autonomous system capability parity/memory.md` — - **Implemented:** `POST /api/memory/facts` accepts structured facts and sends each fact's text to `MemoryBroker` as `semantic` memory; `GET` sends a semantic q
- `research_notes/Autonomous system capability parity/parity-qa0-live.json` — "description": "delegate 24h success rate (coordinator /stats/delegate unavailable (needs nixos-rebuild))"
- `research_notes/Software factory SOTA comparison/coding-factories.md` —

## Unified Source Matches
- `cosmic-epoch` [sources.yaml · os-security/primary] System76 COSMIC Epoch Desktop (https://github.com/pop-os/cosmic-epoch)
- `quickshell` [sources.yaml · os-security/primary] Quickshell (QtQuick Wayland Shell Toolkit) (https://git.outfoxxed.me/quickshell/quickshell)
- `nixos-security-advisories` [frontier-radar-registry.json · runtime_systems/tier1_authoritative] NixOS Security Disclosures (https://github.com/NixOS/nixpkgs/security/advisories)
- `nixpkgs` [sources.yaml · os-security/primary] NixOS/nixpkgs releases (https://github.com/NixOS/nixpkgs/releases)
- `security-advisories:nixos-security-announcements` [curated-web-research-sources.json · security-advisories/curated_web] nixos-security-announcements (https://discourse.nixos.org/c/announcements/security)
- `tech-documentation:nixos-manual` [curated-web-research-sources.json · tech-documentation/curated_web] nixos-manual (https://nixos.org/manual/nixos/stable/)
- `typesafe-jev` [sources.yaml · agent-architecture/secondary] TypeSafe Jev Autonomous Agent Systems (https://github.com/MasterofNull/NixOS-Dev-Quick-Deploy)

## Live Connector (github)
- None (error: no results)

## Live Connector (hf_daily_papers)
- `2612.39690` (1▲) — **Session Master Kit: Running a Long-Lived Autonomous Loop** (2026-12-23T00:00:00.000Z) [https://huggingface.co/papers/2612.39690]

## Live Connector (openalex)
- None (error: no results)

## Coordinator RAG Hits
- [codebase-context] (score=0.71591204) # templates/configuration.nix (chunk 29/56) giteaRepositoriesDir giteaLfsDir ]; }; }; @GITEA_ADMIN_SERVICE_BLOCK@ # ================================================================
- [codebase-context] (score=0.6975143) # templates/configuration.nix (chunk 15/28) giteaRepositoriesDir giteaLfsDir ]; }; }; @GITEA_ADMIN_SERVICE_BLOCK@ # ================================================================
- [codebase-context] (score=0.676546) # templates/configuration.nix (chunk 16/28) cosmic"; # Optional: Auto-login to skip password prompt (DISABLED for security) # Uncomment to boot directly to desktop without login sc
- [codebase-context] (score=0.6622128) # nix/modules/roles/desktop.nix (chunk 2/9) hasGnomePortal) pkgs.xdg-desktop-portal-gnome; in { config = lib.mkIf desktopEnabled { # Shorten user-session stop timeout so hung GUI a
- [codebase-context] (score=0.66156644) # nix/modules/roles/desktop.nix (chunk 1/9) { lib, config, pkgs, ... }: # --------------------------------------------------------------------------- # Desktop role — COSMIC deskto
- [best-practices] (score=0.46330935) Runtime chmod/chown/config writes are wiped by the next nixos-rebuild switch. Always commit the Nix declaration (system.activationScripts, systemd.tmpfiles.rules, users.users.<n>.e

## MemoryBroker Prior Facts
- (general) The target configuration is NixOS 26.11 (specifically `26.11.20261203.dd3cfca`) with kernel 7.3.7 and the COSMIC Calamares installer.
- (general) PAST INTERACTION: Q: NixOS COSMIC Quickshell developer desktop Wayland A: - NixOS flake inputs follows lock file management (score=1.30, source=keyword)
- docs(nixos): lib.mkIf lib.mkForce module system override and merge priority reference [nix/modules/core/options.nix] (score=1.33, source=keyword)
- Lib.mkIf lib.mkForce NixOS module override priority (score=1.05, source=keyword)
- (general) The workspace root is `/home/hyperd/Documents/NixOS-Dev-Quick-Deploy`.
- (general) The NixOS development project is located at `/home/hyperd/Documents/NixOS-Dev-Quick-Deploy`.
- (general) {"artifact_path": "/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/context-artifacts/1783300626-aq-1783299689-read | {"function": "run_command", "arguments": {"command": "cat -n .agents/scratchpad/capability-experiment/collaborative_plan
- (general) {"artifact_path": "/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/context-artifacts/1782789038-aq-1782782412-read

## Local Docs & Plans
- `.agent/memory/local-insights-20260607.md` — The NixOS-Dev-Quick-Deploy harness is operating in a healthy state with high routing efficiency and strong retrieval performance. Local rout
- `.agent/memory/prior-art-and-architecture-findings-20261223.md` — ## 3. Native COSMIC Network/DNS Panel Applet (`pop-os/cosmic-applet-template` + `zbus`)
- `.agent/memory/research-mcp-tool-poisoning-schema-pinning-camel-tetragon-ebpf.md` — - Implications: Interactive Formalization: Author-in-the-loop autoformalization of declarative NixOS system contracts and invariants.
- `docs/AGENTS.md` — ### `nixos-systems-architect`
- `.agent/memory/rsi-session-handoff-20261002.md` — - Checkout: `/home/hyperd/Documents/NixOS-Dev-Quick-Deploy`, branch `fix/rsi-takeover-20261002`, latest own commit `0785d235`.
- `.agent/memory/issues-backlog.md` — [FIXED 2026-11-02] radar-ingest-frontier-scan-cve-and-youtube-blindness — RESOLVED 2026-11-02 in worktree `/tmp/wt-radar-ingest-fix-20261102
- `.agent/memory/ouros-ux-and-os-polish-lessons.md` — - Full developer, sysadmin, and AI-ops power (`--dry-run`, `--flake`, `--firmware`, `--gc`, AI Command Center, Active Defense, `aq-live-orac
- `.agent/memory/research-opentelemetry-genai-semantic-conventions-tempo-grafana-llm-t.md` — - Implications: Interactive Formalization: Author-in-the-loop autoformalization of declarative NixOS system contracts and invariants.

## Frontier Backlog Matches
- None

## Git History Prior Art
- `1f80a964d fix(deploy): harden fresh-host quick-deploy, services, and refresh model catalog (#1001)`
- `6cc430c1f feat(factory): SOTA 20-layer factory Waves 1-15 (NixOS 26.11, Linux 7.4, NATS/Temporal/ARTEX/OpenClaw/LiteLLM/Incus/Podman/GameDev/Fabric) (#995)`
- `de180ace5 feat(agents): evaluate and consolidate skills/commands/wrappers; cross-lane config parity (#972)`
- `c828e442e fix(aq-hints): keep unrelated tool errors fallback-only, order fallbacks last, make the relevance test hermetic (#954)`
- `6500cec26 chore(flake): refresh all inputs (2026-12-10) and adapt disko install-VM checks (supersedes #937) (#977)`
