# Evidence: SOTA Dashboard Monitoring Cards Redesign & Dead-Card Fix

## Objective

Eliminate all 7 stuck `"Loading..."` / `"unknown"` monitoring cards on `OVERVIEW`, eliminate dead-row bloat on `AGENT OBSERVABILITY` (`SPEC VARIANT RACE` and `MULTI-AGENT SWIMLANE`) via progressive disclosure, wire live `GET /api/models/local-perf` telemetry into `INFERENCE SLOTS` and `LOCAL INFERENCE QUEUE`, and add the Tier-1 **Agentic Golden Signals** 4-card hero strip (`#section-agentic-golden-signals`) using 100% safe DOM APIs (`createElement` / `textContent`, zero `innerHTML`).

## Workflow/Session IDs

- **Date:** 2026-12-24
- **Branch:** `feat/dashboard-cards-sota-redesign`
- **Base Commit:** `18292a97b7a8c06b3d10cf8a5b61e3d17964e7e3`
- **Worktree:** `/tmp/wt-dashboard-cards-sota-redesign`
- **SOP:** Prototype-First SOP (isolated worktree commit for local live verification before push/PR)

## Delegation Decision

Implemented as a single bounded frontend/testing slice in `/tmp/wt-dashboard-cards-sota-redesign` (branched from `18292a97b7a8c06b3d10cf8a5b61e3d17964e7e3` for zero-conflict merge with the Tempo Service Graph & Data-Flow Map slice). No backend or NixOS service config changes were required because `GET /api/models/local-perf`, `GET /api/observability/service-graph`, `GET /api/observability/live-workflow-traces`, and `GET /api/aistack/network-policy` are already live.

## Commands Executed

```bash
node --check assets/dashboard.js
python3 scripts/testing/test-dashboard-sota-cards.py -v
python3 scripts/testing/test-dashboard-program-progress.py --static-only
bash scripts/governance/tier0.d/check-ci-test-coverage.sh
bash scripts/testing/check-harness-first-pr-evidence-gate.sh
nix eval --raw "path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath"
```

## Validation Evidence

1. **7 Stuck `"Loading..."` / `"unknown"` Cards Fixed (`assets/dashboard.js`)**:
   - `loadServices()`, `loadRemediations()`, `loadAuditLog()`, `loadInferenceSlots()`, `loadActiveAgentTasks()`, `loadAgentCollabState()`, and `updateNetworkResilience()` are now hydrated independently on `DOMContentLoaded` and `refreshAll()` with defensive `try/catch` / `AbortError` handling.
   - Added 5-second watchdog (`sweepStuckLoadingCards()` / `scheduleLoadingWatchdog(5000)`) that replaces any remaining `"Loading..."` placeholder with an honest compact state (`"Idle — 0 active"` or `"Unavailable — click Refresh"` + timestamp).
   - Wired `INFERENCE SLOTS` and `LOCAL INFERENCE QUEUE` directly to `GET /api/models/local-perf` (`primary`, `small_resident`/`fast`, `slots`, `memory_current_bytes`, `memory_swap_current_bytes`, `speculative`, `kv_cache`), removing `"unavailable (not observed)"`.
   - Collapsed unavailable/unknown `NETWORK RESILIENCE` into a single compact pill (`"Unconfigured — default loopback profile"`).
2. **SOTA Progressive Disclosure (`dashboard.html`, `assets/dashboard.js`)**:
   - `SPEC VARIANT RACE` hides `no_data` rows by default behind `#raceToggleInactiveBtn` (`Show inactive / no_data rows (N)`) and displays `"No active spec-variant races yet"` when all rows are `no_data`.
   - `MULTI-AGENT SWIMLANE` hides `0 events` rows by default behind `#swimlaneToggleIdleBtn` (`Show idle lanes (N)`).
3. **Tier-1 Agentic Golden Signals Hero Strip (`dashboard.html`, `assets/dashboard.js`)**:
   - Added `#section-agentic-golden-signals` at the top of `AGENT OBSERVABILITY` with 4 live KPI tiles (Traffic & Fleet Pulse, Latency & Local KV, Explicit vs. Semantic Health, Saturation & Thermal) hydrated by `loadAgenticGoldenSignals()` using 100% safe DOM APIs.
4. **Automated Gate Results**:
   - `node --check assets/dashboard.js`: PASS
   - `python3 scripts/testing/test-dashboard-sota-cards.py -v`: PASS (6/6 tests)
   - `python3 scripts/testing/test-dashboard-program-progress.py --static-only`: PASS (33/33 tests)
   - `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`: PASS
   - `bash scripts/testing/check-harness-first-pr-evidence-gate.sh`: PASS
   - `nix eval`: PASS

## Rollback Plan

Revert the single commit on `feat/dashboard-cards-sota-redesign` (`git revert HEAD`) or discard the isolated worktree (`/tmp/wt-dashboard-cards-sota-redesign`) without touching `main` or any system configuration.

## Residual Risk

- If a newly added overview card uses a DOM ID outside `_LOADING_WATCHDOG_TARGETS`, it should be added to that list to inherit the 5-second watchdog fallback.
- `GET /api/models/local-perf` returns live cgroup memory/swap only when `llama-cpp.service` is active; when stopped, the cards fall back cleanly to `"offline"` / `"Idle — 0 active"`.

## Hint Feedback

No hint conflicts encountered. Live backend inspection of `dashboard/backend/api/routes/models.py` (`lanes.primary` / `lanes.fast`) and `dashboard/backend/api/routes/aistack.py` (`/network-policy` returning `policy_state: "unavailable"`) prevented payload-shape mismatches on first implementation.
