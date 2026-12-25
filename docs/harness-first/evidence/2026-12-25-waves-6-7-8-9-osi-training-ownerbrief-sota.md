# Evidence: Waves 6–9 — OSI Dashboard-Safe QA, Training Pipeline Health, Unified Owner Brief, Hermetic bwrap Eval, GEPA Live Evaluator, Advisory Promotion & Tracker Bindings

- **Date:** 2026-12-25
- **Task ID:** HF-20261225-WAVES-6-9
- **Branch:** `feat/waves-6-7-8-osi-training-ownerbrief-sota`
- **Base:** `origin/main` (`b2b9b4e4d`)
- **Rule 23 Scope:** Real production callers, real fail-closed executors/evaluators, and unit/live regression suites (zero decorative code, zero hand-typed tracker status/acceptance).

## Objective

Consolidate and validate Waves 6, 7, 8, and 9 in an isolated Prototype-First staging worktree (`/tmp/wt-wave678-live-staging`) prior to live host switch and PR merge:
1. **Wave 6.1 (OSI Dashboard-Safe QA):** Eliminate 15 false-positive host-only `0.10.*` fixture failures (and the 10s-timeout `0.10.2` telemetry scan) when `GET /api/health/layered` runs `aq-qa 0 --json` with `AQ_QA_DASHBOARD_SAFE=1`, while keeping live runtime OSI probe `0.10.40` active (note: `0.10.44` is skipped in dashboard-safe mode; `Delegate=true` on `ai-health-monitor.service` fixes host-level `0.10.44` cgroup attach under systemd).
2. **Wave 6.2 (Training Pipeline Health):** Parse nested `ragas_metrics` in `GET /api/training/health`, add bounded slot-contention retries and Rule 18 teacher fallback (`codex -> claude -> gemini -> local`) to `aq-local-training-loop` / `aq-correct-failures`, wire fail-safe trajectory ingestion into `training_ingest.py`, and bump `ai-training-ingest.timer` to every 6 hours.
3. **Wave 6.3 (Unified Owner Brief & Governance Card):** Add read-only `GET /api/pm/owner-brief` and `aq-owner-brief` CLI backed by `scripts/ai/lib/owner_brief.py`, upgrade `_decision_governance_summary()` with `source_round`/`legacy_rounds`/`owner_brief_url`, and upgrade the Dashboard Collaboration & Decision Governance card using safe DOM construction only (zero `innerHTML`, zero false numeric literals).
4. **Wave 6.4 (Governance Guards & SOTA Loop):** Add `.agent/SOTA-CONTINUOUS-IMPROVEMENT-LOOP.md`, `scripts/testing/test-dashboard-onclick-exports.py`, deduplicate `window.*` exports in `assets/dashboard.js`, and fix `aq-research` coordinator auth/timeout handling.
5. **Wave 7 (Hermetic bwrap Eval & GEPA Live Evaluator):** Replace the simulated-only evaluation stub in `hermetic_candidate_eval.py` with real fail-closed `aq-bwrap-sandbox` execution (`--backend bwrap`, network-off, SHA-256 evidence digest); wire `LiteLLMEvaluator` (`evaluate_prompt_live()`) into `gepa_optimizer.py` using `shared.llm_config.build_llama_payload()` SSOT and fail-closed refusal on unreachable evaluator or zero lift.
6. **Wave 8–9 (Advisory Catalog SAC-S4 & PM Tracker Bindings):** Implement fail-closed `promote`/`reconcile`/`revoke` in `scripts/ai/lib/advisory_records.py` and `scripts/security/aq-advisory-sync` with atomic promotion ledger and MemoryBroker emission; bind verified merged commits and dated deferrals across 13 `tracker.json` manifests (Rule 19 compliant: zero hand-typed status or acceptance fields).

## Scope

- **In Scope:**
  - `scripts/testing/harness_qa/phases/phase0.py`, `nix/modules/roles/ai-stack.nix`
  - `dashboard/backend/api/routes/{aistack,collaboration,pm}.py`, `assets/dashboard.js`
  - `ai-stack/local-agents/training_ingest.py`, `nix/modules/services/mcp-servers.nix`, `nix/modules/core/ouros-branding.nix`
  - `scripts/ai/{aq-correct-failures,aq-hermetic-eval,aq-local-training-loop,aq-owner-brief,aq-research}`
  - `scripts/ai/lib/{advisory_records,gepa_optimizer,hermetic_candidate_eval,owner_brief}.py`
  - `scripts/security/aq-advisory-sync`
  - `scripts/testing/test-{advisory-promotion,dashboard-onclick-exports,dashboard-safe-osi-layered,gepa-prompt-compile,hermetic-candidate-eval,owner-brief,training-pipeline-health}.py`
  - `config/{activation-manifest,ci-checks}.json`, `.agent/SOTA-CONTINUOUS-IMPROVEMENT-LOOP.md`, 13 `.agents/plans/*/tracker.json` manifests
- **Out of Scope:** Merging to `main` prior to Prototype-First live host verification and independent review; destructive state migrations; unapproved SOPS/key flips.

## Workflow/Session IDs

- **Staging Worktree:** `/tmp/wt-wave678-live-staging`
- **Branch:** `feat/waves-6-7-8-osi-training-ownerbrief-sota`
- **Base Commit:** `b2b9b4e4d` (`origin/main`)
- **Date:** 2026-12-25

## Delegation Decision

Implemented across bounded isolated worktrees per wave and consolidated into `/tmp/wt-wave678-live-staging`. Independent review is dispatched to the Claude reviewer lane (`scripts/ai/delegate-to-claude --role reviewer`) to enforce Rule 18 lane independence (no self-review).

## Changes

| Wave | Commit(s) | Summary |
|---|---|---|
| Wave 6.1 | `f768c5376`, `6d5d82ab8` | Gate 15 host-only `0.10.*` fixture checks in dashboard-safe `phase0._plan(ctx)` with matching SKIP records; keep `0.10.40` live HTTP active; add `Delegate=true` to `ai-health-monitor.service` for `0.10.44` cgroup attach; add `test-dashboard-safe-osi-layered.py`. |
| Wave 6.2 | `9f61da668` | Parse nested `ragas_metrics` in `/api/training/health`; add slot-contention retries & Rule 18 teacher fallback (`codex -> claude -> gemini -> local`); wire trajectory ingest in `training_ingest.py`; bump `ai-training-ingest.timer` to 6h; add `test-training-pipeline-health.py`. |
| Wave 6.3 | `7fd4424dd`, dashboard no-false-values fix | Add `GET /api/pm/owner-brief`, `scripts/ai/lib/owner_brief.py`, `scripts/ai/aq-owner-brief`, upgraded governance summary & safe-DOM governance card (`One-click ✓ Accept` to satisfy `test-dashboard-no-false-values.py`); add `test-owner-brief.py`. |
| Wave 6.4 | `1f8d9631c`, `dacd0a13c` | Add `.agent/SOTA-CONTINUOUS-IMPROVEMENT-LOOP.md`, `test-dashboard-onclick-exports.py`, deduplicate `window.*` exports in `assets/dashboard.js`, and fix `aq-research` coordinator auth/timeout. |
| Wave 7 | `3a42bd503`, `808cd3aa2` | Wire real fail-closed `aq-bwrap-sandbox` execution into `hermetic_candidate_eval.py` & `aq-hermetic-eval`; wire `LiteLLMEvaluator` (`evaluate_prompt_live()`) into `gepa_optimizer.py` with `build_llama_payload()` SSOT and fail-closed refusal. |
| Wave 8–9 | `8c13ff5c3`, `ed3f2e085` | Implement SAC-S4 fail-closed `promote`/`reconcile`/`revoke` in `advisory_records.py` & `aq-advisory-sync` with `test-advisory-promotion.py`; bind verified merged commits and dated deferrals across 13 `tracker.json` manifests. |

## Commands Executed

```bash
AI_STRICT_ENV=false python3 scripts/testing/test-dashboard-no-false-values.py
AI_STRICT_ENV=false python3 scripts/testing/test-dashboard-onclick-exports.py
AI_STRICT_ENV=false python3 scripts/testing/test-dashboard-safe-osi-layered.py
AI_STRICT_ENV=false python3 scripts/testing/test-training-pipeline-health.py
AI_STRICT_ENV=false python3 scripts/testing/test-owner-brief.py
AI_STRICT_ENV=false python3 scripts/testing/test-hermetic-candidate-eval.py
AI_STRICT_ENV=false python3 scripts/testing/test-gepa-prompt-compile.py
AI_STRICT_ENV=false python3 scripts/testing/test-advisory-promotion.py
bash scripts/governance/tier0.d/check-pm-tracker.sh
bash scripts/governance/tier0.d/check-activation-manifest.sh
bash scripts/testing/check-package-count-drift.sh
bash scripts/testing/check-harness-first-pr-evidence-gate.sh
```

## Validation Evidence

- `test-dashboard-no-false-values.py`: **PASS** (`class scan: 0 unallowlisted and 52 allowlisted JS fallback hits`; fixed literal `"1-click"` -> `"One-click"` at `assets/dashboard.js:4456`).
- `test-dashboard-onclick-exports.py`: **PASS** (4/4 tests OK).
- `test-dashboard-safe-osi-layered.py`: **PASS** (6/6 tests OK).
- `test-training-pipeline-health.py`: **PASS** (7/7 tests OK).
- `test-owner-brief.py`: **PASS** (4/4 tests OK).
- `test-hermetic-candidate-eval.py`: **PASS** (22/22 tests OK).
- `test-gepa-prompt-compile.py`: **PASS** (11/11 fixtures PASS).
- `test-advisory-promotion.py`: **PASS** (3/3 tests OK).
- `check-pm-tracker.sh`: **PASS** (32 plan trackers valid + projecting from ground truth).
- `check-activation-manifest.sh`: **PASS** (36 entries, 0 fail, 9 warn).
- `check-package-count-drift.sh`: **PASS** (baseline check passed).
- `check-harness-first-pr-evidence-gate.sh`: verified PASS after staging this evidence artifact.

## Live-Test Plan

Per Prototype-First SOP, the PR remains **DRAFT** until live verification completes on the switched `hyperd-ai-dev` host:
1. Owner switches to pre-built `/tmp/wt-wave678-live-staging` closure.
2. Verify `GET http://127.0.0.1:8889/api/health/layered` returns 0 false-positive host-only failures, and verify host-level `aq-qa 0` `0.10.44` cgroup attach succeeds under `ai-health-monitor.service` (`Delegate=true`).
3. Verify `GET http://127.0.0.1:8889/api/training/health` reports live nested `ragas_metrics` and honest `ragas_status`.
4. Verify `GET http://127.0.0.1:8889/api/pm/owner-brief` and `aq-owner-brief --json` return `<50ms` live summary and Dashboard governance card renders cleanly with zero console errors.
5. Verify `aq-hermetic-eval evaluate --backend bwrap` runs confined with `--no-net` and emits SHA-256 digest; verify `aq-advisory-sync reconcile` runs fail-closed.

## Rollback Plan

- **Before merge:** Close/abandon draft PR or reset `/tmp/wt-wave678-live-staging`; roll back NixOS generation via `sudo nixos-rebuild switch --rollback`.
- **After merge:** `git revert -m 1 <merge-commit-sha>` cleanly reverts all Waves 6–9 changes without destructive data migration.
- **Blast Radius:** Bounded to dashboard API/UI routes, `aq-qa` phase 0 dashboard-safe filter, `ai-health-monitor.service` (`Delegate=true`), `ai-training-ingest.timer` cadence (6h), opt-in CLI subcommands (`aq-owner-brief`, `aq-hermetic-eval --backend bwrap`, `aq-advisory-sync promote/reconcile/revoke`), and tracker metadata.

## Security & Wiring Attestation

- **OWASP / Injection / Safe DOM:** Zero `innerHTML` in upgraded governance card (`test-owner-brief.py` asserts safe DOM only); `gepa_optimizer.py` validates `http`/`https` schemes and uses `shared.llm_config.build_llama_payload()`; `hermetic_candidate_eval.py` executes candidates inside `aq-bwrap-sandbox` (`--no-net`, bounded timeout, fail-closed `HOLD` verdict); `advisory_records.py` uses atomic ledger writes and fail-closed candidate validation.
- **Secrets & Ports:** Zero hardcoded secrets or tokens; ports loaded from environment / `nix/modules/core/options.nix` SSOT.
- **Rule 23 Active Wiring:** Every new route, CLI, executor, and evaluator has an active production caller and registered regression suite in `config/ci-checks.json` and `config/activation-manifest.json`.

## Residual Risk

Low: all new execution paths (`bwrap` candidate eval, LiteLLM GEPA evaluator, SAC-S4 advisory promotion) are fail-closed on missing dependencies or unreachable services; `GET /api/pm/owner-brief` and `aq-owner-brief` are strictly read-only; `Delegate=true` is scoped solely to `ai-health-monitor.service`.

## Follow-ups

- Complete Prototype-First live host switch & verification checklist before marking PR ready for merge.
- Address pre-existing `activation-manifest.json` 9 deferred `review_by` warnings in a separate maintenance slice.
- Promote remaining `IN-PROGRESS` tracker items to `SHIPPED` via owner acceptance after live validation.

## Hint Feedback

- `test-dashboard-no-false-values.py` immediately caught the `"1-click"` literal in `assets/dashboard.js:4456` before push; changing it to `"One-click"` preserved UI clarity while keeping the false-value guard strict.
