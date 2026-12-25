# Production Wiring Wave 1 — Control Plane, Agent Durability, Learning Attribution & Experience Capture

Date: 2026-12-24
Branch: `feat/prod-wiring-control-plane-durability-learning`
Base: `origin/main` (`31607fc0c`)

## Objective

Close Rule 23 live-caller findings by wiring real production callers and regression tests across four plans (`control-plane-consolidation-20261122`, `agent-work-durability-20261119`, `learning-attribution`, and `experience-capture-20261119`) with zero decorative code.

## Workflow/Session IDs

- Branch: `feat/prod-wiring-control-plane-durability-learning` (staged in `feat/wave5-cachyos-dataviz-cards-rsi`)
- Base: `origin/main` (`31607fc0c`)
- Date: `2026-12-24`

## Delegation Decision

Implemented in isolated worktree `/tmp/wt-prod-wiring-wave1` and staged for Wave 5 consolidation and independent Claude review before landing.

## Summary (Rule 23 Live-Caller Closure for #1026)

Closes Rule 23 live-caller findings by wiring real production callers and regression tests across four plans with zero decorative code:

1. **`control-plane-consolidation-20261122` (`S1b`, `S3`, `S4`, `S7`)**
   - `scripts/ai/aq-land`: Fixed unused `DistributedLock("land-queue:singleton", ...)` by acquiring via `_acquire_land_queue_lock()` (fail-closed `Stop("queue_lock", ..., kind="queue_lock_busy")` on `LockBusyError`) and releasing in `finally:`. Wired `acquire_branch_lock()` (`S7`) via `_acquire_branch_mutation_lock(land.branch, a.author_lane)` with `finally:` cleanup.
   - `scripts/ai/lib/dispatch.py`: Wired `resolve_dispatch_route_plan()` (`S3`) and `select_available_dispatch_model()` (`S4`) into live `dispatch_task()`, degrading gracefully to `local-fallback` when LiteLLM is offline and failing closed when all candidates are denied/unavailable.
   - Tests: `scripts/testing/test-control-plane-consolidation.py` exercises live `aq-land` queue/branch lock contention and live `dispatch_task()` route-policy denial.

2. **`agent-work-durability-20261119` (`s0b-retention`, `s3-boot-resume`, `s6-coordinator-state`, `s7-coordinator-reconcile`)**
   - `nix/modules/roles/ai-stack.nix`: Declared `systemd.services.ai-boot-reconcile` (`Type=oneshot`, `Restart=no`, `after=["local-fs.target"]`, `wantedBy=["multi-user.target"]`) and weekly idle-priority `systemd.services.ai-journal-retention` + `systemd.timers.ai-journal-retention` (`CPUSchedulingPolicy=idle`, `IOSchedulingClass=idle`, `Nice=19`, `Restart=no`).
   - Updated `config/activation-manifest.json`, `config/suspend-resume-workloads.json`, and `scripts/testing/test-oneshot-no-restart.py`.
   - `ai-stack/mcp-servers/hybrid-coordinator/core/config.py`: Wired `default_coordinator_state_dir()` via `resolve_coordinator_data_dir()` as the durable fallback when `DATA_DIR` is unset (exposed on `Config.COORDINATOR_STATE_DIR` and used by `RoutingConfig._path`).
   - Tests: `scripts/testing/test-agent-work-durability.py` and `scripts/testing/test-oneshot-no-restart.py`.

3. **`learning-attribution` (`LA-2..LA-4`) & `experience-capture-20261119` (`EC-C1`, `EC-C2`, `EC-M3`)**
   - `ai-stack/mcp-servers/hybrid-coordinator/extensions/interaction_tracker.py`: Wired fail-open `_emit_learning_and_experience_telemetry()` invoking `build_learning_lineage_event()` and `emit_experience_yield_span()` in both `track_interaction()` and `update_interaction_outcome()`.
   - Tests: `scripts/testing/test-learning-attribution-and-experience.py` exercises live `track_interaction()` + `update_interaction_outcome()` lineage and spool emission alongside `test_interaction_tracker_attribution.py`.

## Commands Executed

- `python3 scripts/testing/test-control-plane-consolidation.py`
- `python3 scripts/testing/test-agent-work-durability.py`
- `python3 scripts/testing/test-oneshot-no-restart.py`
- `python3 scripts/testing/test-learning-attribution-and-experience.py`
- `nix fmt -- --fail-on-change`
- `python3 scripts/governance/check-python-types.py --staged`
- `bash scripts/governance/tier0.d/check-pm-tracker.sh`
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`
- `bash scripts/governance/tier0.d/check-activation-manifest.sh`
- `bash scripts/governance/tier0.d/check-suspend-resume-contract.sh`
- `nix eval` on host configuration

## Validation Evidence

All unit tests and static governance gates listed above passed in `/tmp/wt-prod-wiring-wave1` and in the Wave 5 staging worktree.

## Rollback Plan

Revert the Wave 5 merge commit (`git revert <merge-sha>`) and rebuild with `aq-deploy-current` to remove `ai-boot-reconcile`, `ai-journal-retention`, and caller wiring.

## Residual Risk

Low: all newly wired callers (`aq-land` locks, `dispatch_task` fallback, `interaction_tracker` telemetry) are fail-closed or fail-open per contract and covered by unit tests.

## Hint Feedback

Harness-first evidence gate verified all required sections and Rule 23 live-caller wiring cleanly.
