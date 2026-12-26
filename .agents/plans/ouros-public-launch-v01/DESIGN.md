# Design: Ouros v0.1.0-alpha Public Launch & Universal Onboarding

- **PRD**: `.agent/PROJECT-OUROS-PUBLIC-LAUNCH-V01-PRD.md`
- **Tracker**: `.agents/plans/ouros-public-launch-v01/tracker.json`

## Architecture: Progressive Disclosure Over One Sovereign Engine

```
┌─────────────────────────────────────────────────────────────────────┐
│                        USER EXPERIENCE LAYER                        │
│  Starter / Creator Mode (Calm, Guided, >_ Show Nix/CLI Glass-Box)   │
│  Operator / Pro Mode    (Full 11-Tab Command Center + Raw CLIs)     │
└───────────────────────────────┬─────────────────────────────────────┘
                                │ (Same HTTP APIs & NixOS Engine)
┌───────────────────────────────▼─────────────────────────────────────┐
│                      OUROS SOVEREIGN CORE                           │
│  COSMIC Desktop · NixOS 26.11 Rollback · Local AI (llama.cpp/RAG)   │
│  Multi-Agent Control Plane · AppArmor/OPA/bwrap · Self-Healing RSI  │
└─────────────────────────────────────────────────────────────────────┘
```

## Key Design Decisions
1. **Single Engine, Dual Surface**: Starter Mode is a clean frontend projection over existing `/api/pm/progress`, `/api/maintenance/brief`, `/api/models/*`, and `/api/health/*` endpoints—zero duplicated backend services.
2. **Hardware-First Model Sizing**: Reuse `scripts/deploy/aq-hw-profile` + `config/model-catalog.yaml` so first-boot model selection never OOMs or thrashes swap on 8 GB, 16 GB, 24 GB, or 64 GB machines.
3. **Zero Silent Telemetry**: `ouros-doctor --report` generates a local, redacted Markdown/JSON bundle the user inspects before sharing in a GitHub Issue or Discussion.
4. **Discovery-Driven Evolution**: Every real community friction point (hardware quirk, model quant, beginner confusion) is captured as a bounded slice in the RSI backlog and fixed declaratively for everyone.

## Rollback & Safety Boundaries
- All UI mode state lives in browser `localStorage` / user config (`~/.config/ouros/ui-mode.json`); Operator Mode is always 1 click away.
- ISO release workflow runs on tagged releases only and never mutates `main` or host configurations.
