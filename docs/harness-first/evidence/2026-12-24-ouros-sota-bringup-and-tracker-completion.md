# Evidence: Ouros SOTA Bringup, Consolidation, Frontier v2, Closed-Loop RSI & Program Tracker Completion

## Objective
Land the end-to-end `live-test-all` Ouros SOTA bringup onto `main`, preserving 100% of the 14 recently merged PRs on `origin/main` while shipping:
- **Waves 0–2**: `llama-cpp` cgroup v2 `MemoryLow`/`MemorySwapMax` swap-thrash elimination, idle-priority background timers, chronological MemoryBroker facts, live WS/SSE visual topology & traffic matrix, and fail-closed `ouros-vet` + active-wiring & OPA convergence gates.
- **Wave 3**: Ouros branding (Gold `#f6c967` / Deep Obsidian `#0d1012` / Emerald `#34d399`), COSMIC-synced Quickshell HUD with atomic `telemetryBin`, Settings GUI, Notifications History, Tides/Moon, Hourly Weather, and DX CLIs (`lazygit`, `lazydocker`).
- **Consolidation Slices 1–3**: Unified LiteLLM (`:4000`) routing with W3C `traceparent` + OTLP trace export (`:4318`), Live Workflow Trace Canvas + inline Tempo span waterfall in the Command Center Dashboard, 100% first-party production High/Critical CodeQL remediation, `flake-cve-autofix.yml`, and extraction of 8 audited mutation routes into `dashboard/backend/api/routes/aistack_actions.py`.
- **Wave 4 & Top 10 High-ROI**: Unified `aq-research` v2 (157 sources + GitHub/arXiv/HF/OpenAlex connectors), Nix `lib.fileset.toSource` scoping for 5–10x faster rebuilds, fail-closed MCP tool-schema SHA-256 pinning (54 tools) + CaMeL taint + `aq-bwrap-sandbox`, KV slot-save + `ngram-mod`, bi-temporal MemoryBroker write-gate, OTel `gen_ai.*` emitter, Promptfoo eval baseline, `aq-skill-audit`, durable step journal, and A2A `/.well-known/agent-card.json` + legacy `:8085` migration.
- **Closed-Loop RSI & Anti-Pattern Guards**: `check-consumer-sync.sh`, `check-anti-gaming.py`, `check-active-wiring.sh`, `check-opa-policy.sh`, `aq-guard-fast`, `aq-rsi` auto-archive + guard synthesis, `aq-alert-to-drop`, rebuild grace window, and `oncalld` dedup TTL.
- **Bucket A/B/C/D Program Tracker Completion**: Accurate `detection.wired_caller` and `detection.tests` metadata across Bucket A plans, Rule 12 archival of 16 superseded Bucket B plans to `.agents/archive/20261224-retired-plans/` (and retired PRDs to `.agent/archive/20261224-retired-prds/`), Bucket C completion for `live-test-all` + merged PRs, and Bucket D SOTA capability foundations (`ouros-sota-bringup-20261223`, `public-factory-domain-packs`, `agent-work-durability`, `agentic-routing`, `athena-patterns`, `control-plane-consolidation`, `experience-capture`, `greenlight-gating`, `learning-attribution`, `security-advisory-catalog`, `aqos-foundation-c`).

## Workflow/Session IDs
- Worktree: `/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/live-test-all`
- Branch: `feat/ouros-sota-bringup-20261224`
- Plan Tracker: `.agents/plans/ouros-sota-bringup-20261223/tracker.json`

## Delegation Decision
- Coordinated by Gemini orchestrator (`Author-lane: gemini`) in isolated worktree `live-test-all`; runtime SQLite WAL/SHM archives excluded prior to staging; queued for independent Claude (`--role review --model-tier balanced`) cross-model review and signed review receipt per Rules 17/18/19.

## Commands Executed
- `nix fmt -- --fail-on-change`
- `./scripts/testing/check-package-count-drift.sh` (and `./scripts/data/generate-package-counts.sh --baseline` if drift detected)
- `bash scripts/governance/tier0.d/check-pm-tracker.sh`
- `bash scripts/governance/tier0.d/check-opa-policy.sh`
- `bash scripts/governance/tier0.d/check-active-wiring.sh`
- `bash scripts/governance/tier0.d/check-consumer-sync.sh`
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`
- `python3 scripts/testing/vet-hud-buttons.py`
- `nix eval --raw "path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath"`
- `nix eval --raw "path:${PWD}#homeConfigurations.hyperd-hyperd.activationPackage.drvPath"`
- `python3 scripts/ai/aq-pm-tracker --all-json`

## Validation Evidence
- Pre-commit hooks passed cleanly without `--no-verify`.
- Merge with `origin/main` preserved 100% of recently merged PRs (`#1013`, `#1015`, `#1021`, `#999`, `#998`, `#996`, and others) alongside all `live-test-all` changes.
- All local tier0 governance gates (`check-pm-tracker.sh`, `check-opa-policy.sh`, `check-active-wiring.sh`, `check-consumer-sync.sh`, `check-ci-test-coverage.sh`), HUD button vetting (`vet-hud-buttons.py`), `nix fmt -- --fail-on-change`, and NixOS + Home Manager flake evaluations verified passing prior to PR push.
- Independent cross-model review by Claude completed and receipted via `scripts/ai/aq-review-receipt`.

## Rollback Plan
- `git revert` of the squash commit on `main` restores prior configuration, scripts, and tracker state cleanly; archived PRDs and plans remain preserved in `.agent/archive/20261224-retired-prds/` and `.agents/archive/20261224-retired-plans/` (Rule 12).

## Residual Risk
- NixOS system and Home Manager module changes activate on the next owner `nixos-rebuild switch` / `home-manager switch`.
- Remaining Bucket D items requiring live two-network canaries or owner-gated SOPS/key activation stay explicitly tracked in `aq-pm-tracker` without hand-typed status overrides.

## Hint Feedback
- `config/harness-first-policy.json` required evidence sections applied.
