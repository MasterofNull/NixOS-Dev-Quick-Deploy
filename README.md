# AQ-OS: NixOS Dev Quick Deploy

![NixOS](https://img.shields.io/badge/NixOS-26.11-5277C3?style=flat-square&logo=nixos&logoColor=white)
![Desktop](https://img.shields.io/badge/desktop-COSMIC-F59E0B?style=flat-square)
![Local AI](https://img.shields.io/badge/AI-local--first-0F766E?style=flat-square)
![License](https://img.shields.io/badge/license-AGPL--3.0--or--later-16A34A?style=flat-square)

**A declarative NixOS 26.11 workstation with the COSMIC desktop, gaming and performance tuning, and a local 20-layer AI stack.** One opinionated flake profile (`ai-dev`) gives you all of it. There is no profile picker and nothing to assemble by hand.

![System overview](./assets/readme/system-overview.svg)

## What you get

- **COSMIC desktop** with a default theme and wallpaper seeded once at install. After that they belong to you; rebuilds never overwrite them.
- **Gaming and performance tuning** declared in the same profile.
- **Local AI stack:** inference (llama.cpp), embeddings, vector and SQL storage, a hybrid coordinator, a model switchboard, MCP servers and the AI Command Center dashboard.
- **Multi-agent control plane** for Claude, Codex, Gemini and local models working under one set of rules.
- **Rollback by default.** Every rebuild is a boot-menu entry.

## Install in 3 steps

Full walkthrough with prerequisites, TPM2/Secure Boot and troubleshooting: **[docs/INSTALL.md](docs/INSTALL.md)**.

1. **Install the system.** Pick one:
   - *Blank machine:* boot the COSMIC ISO and click **Install AQ-OS**.
   - *Existing NixOS host:* two commands.
     ```bash
     git clone https://github.com/MasterofNull/NixOS-Dev-Quick-Deploy.git ~/NixOS-Dev-Quick-Deploy
     cd ~/NixOS-Dev-Quick-Deploy && bash nixos-quick-deploy.sh --host <name> --user <user>
     ```
2. **Download a model.** After first boot, open the AI Command Center at <http://127.0.0.1:8889>, go to **Models**, pick one marked Recommended for your RAM and download it. Models are never part of the install, so a large download cannot break it.
3. **Verify.** Run `aq-qa 0` for the health suite, and `aq-live-oracle` for the end-to-end check if it is installed on your build.

## Documentation hub

### Getting started and install

| Guide | Use it for |
|-------|-----------|
| [docs/INSTALL.md](docs/INSTALL.md) | The single install guide: ISO and existing-host paths, first boot, rollback |
| [docs/CLEAN-SETUP.md](docs/CLEAN-SETUP.md) | Deploy script options: build-only, boot staging, recovery mode, rollback |
| [docs/CONFIGURATION-REFERENCE.md](docs/CONFIGURATION-REFERENCE.md) | Where settings live: Nix options, host facts, env overrides |
| [docs/operations/AQ-UNIVERSAL-INSTALLER-GUIDE.md](docs/operations/AQ-UNIVERSAL-INSTALLER-GUIDE.md) | Installer internals and secrets (SOPS/Age) setup |
| [docs/FLAKE-MANAGEMENT.md](docs/FLAKE-MANAGEMENT.md) | Updating pinned flake inputs safely |

### Desktop, themes, gaming and performance

| Topic | Where |
|-------|-------|
| `ai-dev` defaults (desktop, gaming, perf) | `nix/modules/profiles/ai-dev.nix` |
| Seed-once themes: set at install, preserved across upgrades | [docs/INSTALL.md#themes-and-updates](docs/INSTALL.md#themes-and-updates) |
| Host facts and per-machine overrides | [docs/CONFIGURATION-REFERENCE.md](docs/CONFIGURATION-REFERENCE.md) |
| Boot and filesystem safety | [docs/BOOT-FS-RESILIENCE-GUARDRAILS.md](docs/BOOT-FS-RESILIENCE-GUARDRAILS.md) |

### AI Command Center dashboard and models

| Guide | Use it for |
|-------|-----------|
| [docs/DASHBOARD-VISUAL-GUIDE.md](docs/DASHBOARD-VISUAL-GUIDE.md) | Tour of the dashboard panels |
| [docs/DASHBOARD-DEPLOYMENT-INTEGRATION.md](docs/DASHBOARD-DEPLOYMENT-INTEGRATION.md) | How the dashboard is deployed and wired in |
| [config/model-catalog.yaml](config/model-catalog.yaml) | The model catalog behind the Models page |
| [docs/LOCAL-AI-STARTER.md](docs/LOCAL-AI-STARTER.md) | First steps with local inference |

### Multi-agent control plane

| Guide | Use it for |
|-------|-----------|
| `aq-workspace` | The human endpoint for driving agents |
| [docs/agent-guides/01-QUICK-START.md](docs/agent-guides/01-QUICK-START.md) | Agent onboarding and harness commands |
| [docs/AQD-CLI-USAGE.md](docs/AQD-CLI-USAGE.md) | The `aqd` workflow CLI |
| [docs/MCP_SERVERS.md](docs/MCP_SERVERS.md) | MCP servers available to agents |

### Security, active defense and operations

| Guide | Use it for |
|-------|-----------|
| [docs/operations/AUTONOMOUS-OPERATIONS-POLICY.md](docs/operations/AUTONOMOUS-OPERATIONS-POLICY.md) | What agents may do unattended and what needs approval |
| [docs/BOOT-FS-RESILIENCE-GUARDRAILS.md](docs/BOOT-FS-RESILIENCE-GUARDRAILS.md) | Boot and filesystem failure guardrails |
| [docs/SOPS-NIX-INTEGRATION.md](docs/SOPS-NIX-INTEGRATION.md) | Secrets handling with sops-nix |
| [docs/SECURITY-EXCEPTIONS.md](docs/SECURITY-EXCEPTIONS.md) | Accepted security exceptions |

### Architecture and contributing

| Guide | Use it for |
|-------|-----------|
| [docs/AGENTS.md](docs/AGENTS.md) | Full agent policy and workflow contract |
| [docs/AGENT-PARITY-MATRIX.md](docs/AGENT-PARITY-MATRIX.md) | Which instruction file governs which agent |
| [docs/architecture/](docs/architecture/) | Architecture and role design |
| [docs/DOCUMENTATION-INDEX.md](docs/DOCUMENTATION-INDEX.md) | Everything else, indexed |

## Quick reference

```bash
aq-qa 0                      # health check for all services
aq-live-oracle               # end-to-end check of the live stack
aq-alerts                    # active alerts
sudo nixos-rebuild switch --rollback   # return to the previous generation
```

| I want to... | Go to |
|--------------|-------|
| Install on a new machine | [docs/INSTALL.md](docs/INSTALL.md) |
| Update an existing install | [docs/CLEAN-SETUP.md](docs/CLEAN-SETUP.md) |
| Change a setting | [docs/CONFIGURATION-REFERENCE.md](docs/CONFIGURATION-REFERENCE.md) |
| Download or swap a model | AI Command Center, Models page (see Dashboard and models above) |
| Roll back a bad update | `sudo nixos-rebuild switch --rollback` |

Ports are defined once in `nix/modules/core/options.nix`; never hardcode them.

Themes and wallpaper are seeded once at install. Later rebuilds do not overwrite your changes.
Older design notes live in [docs/archive/](docs/archive/).

## License

AGPL-3.0-or-later. See [LICENSE](LICENSE).
