# Evidence: Production Wiring Wave 2 (`SAC-S3`, `h3-execution`, `A4`, `k11`)

- **Date:** 2026-12-24
- **Branch:** `feat/prod-wiring-sac-herdr-athena-k11`
- **Base:** `origin/main` (`31607fc0c`)
- **Rule 23 Scope:** Real production callers + real unit/live tests (zero decorative code, zero hand-typed tracker status/acceptance).

## Objective

Wire real production callers and unit/live regression tests for `security-advisory-catalog-20261209` (`SAC-S3`), `herdr-agent-operations` (`h3-execution`), `athena-patterns-20261127` (`A4`), and `software-dev-factory-rollout` (`k11`) with zero decorative code.

## Workflow/Session IDs

- Branch: `feat/prod-wiring-sac-herdr-athena-k11` (staged in `feat/wave5-cachyos-dataviz-cards-rsi`)
- Base: `origin/main` (`31607fc0c`)
- Date: `2026-12-24`

## Delegation Decision

Implemented in isolated worktree `/tmp/wt-prod-wiring-wave2` and staged for Wave 5 consolidation and independent Claude review before landing.

## Wired Items

1. **`security-advisory-catalog-20261209` (`SAC-S3` — Visibility on `/durable/sweeper`):**
   - Added bounded, fail-open `summarize_advisory_catalog()` to `scripts/security/aq-advisory-sync` (reads `config/advisory-origins.json` and optional local CycloneDX 1.5 VEX snapshot without spawning network calls).
   - Wired `_advisory_catalog_summary()` into `_durable_sweeper_health_summary()` backing `@router.get("/durable/sweeper")` in `dashboard/backend/api/routes/aistack.py`.
   - Verified in `scripts/testing/test-security-advisory-catalog.py` (`test_sac_s3_durable_sweeper_advisory_catalog_visibility`).

2. **`herdr-agent-operations` (`h3-execution` — Brokered and confined agent panes):**
   - Added `aq-workspace sandbox-pane [--worktree <dir>] [--allow-net] [--dry-run] -- <cmd>` in `scripts/ai/aq-workspace`.
   - Enforces `--no-net` by default via `scripts/security/aq-bwrap-sandbox` (with explicit `--allow-net` opt-in) and scrubs all `HERDR_*` control environment variables prior to `exec`.
   - Verified in `scripts/testing/test-wave4c-security.py` (`test_workspace_sandbox_pane`) and `scripts/testing/test-herdr-h3-execution-boundary.py`.

3. **`athena-patterns-20261127` (`A4` — Live validation):**
   - Verified live Prometheus exposition on `http://127.0.0.1:8003/metrics` exports `hybrid_topic_drift_events_total` (`TOPIC_DRIFT_EVENTS`) and `hybrid_source_trust_results_total`.
   - Verified `agent_budget_phase` and `compute_budget_phase` wiring in `ai-stack/local-agents/agent_executor.py`.
   - Added `test_a4_metrics_and_budget_phase_live_wiring` in `scripts/testing/test-athena-patterns.py`.

4. **`software-dev-factory-rollout` (`k11` — `check-kit-parity`):**
   - Implemented real tier0 gate `scripts/governance/tier0.d/check-kit-parity.sh` validating `factory/packs/dp1-portable-core-kit.json` against `contracts/factory-domain-pack-v1.json`, on-disk layer presence, and `scripts/ai/aq-factory` CLI parity symbols.
   - Added unit test suite `scripts/testing/test-factory-kit-k11.py` (real repo pass + negative drift cases) and registered it in `config/ci-checks.json` (`tests-factory`).

## Commands Executed

- `python3 scripts/testing/test-security-advisory-catalog.py`
- `python3 scripts/testing/test-wave4c-security.py`
- `python3 scripts/testing/test-herdr-h3-execution-boundary.py`
- `python3 scripts/testing/test-athena-patterns.py`
- `python3 scripts/testing/test-factory-kit-k11.py`
- `bash scripts/governance/tier0.d/check-kit-parity.sh`
- `python3 scripts/governance/check-python-types.py --staged`
- `bash scripts/governance/tier0.d/check-pm-tracker.sh`
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`
- `bash scripts/governance/tier0.d/check-consumer-sync.sh`
- `nix fmt -- --fail-on-change`
- `nix eval`

## Validation Evidence

All unit tests and governance gates listed above passed in `/tmp/wt-prod-wiring-wave2` and in the Wave 5 staging worktree.

## Rollback Plan

Revert the Wave 5 merge commit (`git revert <merge-sha>`) to remove the advisory catalog sweeper summary, `sandbox-pane` subcommand, and `check-kit-parity.sh` gate.

## Residual Risk

Low: `summarize_advisory_catalog()` is bounded and fail-open with zero network calls; `sandbox-pane` defaults to `--no-net` and scrubs `HERDR_*` env vars.

## Hint Feedback

Harness-first evidence gate and `check-kit-parity.sh` verified parity and contract compliance cleanly.
