# Fix `test-aq-land.py` deadline flake under load

## Objective

Remove the 14-19 spurious failures `scripts/testing/test-aq-land.py` shows on unmodified `origin/main` (`e13c6f4b8`) when the host is loaded. The failing tests are the SelfHealing and MergeFreshness CI-check and runner-loss paths.

## Workflow/Session IDs

- Author: `Simurg@claude/sonnet-5.5` sub-agent, worktree `agent-a786a1c497bd041aa`, 2026-12-02.

## Delegation Decision

Bounded 2-file fix (`scripts/ai/aq-land`, `scripts/testing/test-aq-land.py`) plus this evidence file, delegated by the orchestrator as one slice. #921's `AQ_TRAJECTORY_COLLECT=0` and the in-process parallel runner are kept.

## Commands Executed

- Loaded run, repeated 3 times before and 3 times after the fix: 12 CPU burners (`python3 -c "while True: pass"`) plus two concurrent copies of `python3 scripts/testing/test-aq-land.py` on a 16-CPU host (each copy runs 8 pool workers).
- `AQ_LAND_TEST_JOBS=1 python3 scripts/testing/test-aq-land.py` (serial)
- `python3 scripts/testing/test-aq-land.py MergeFreshness.test_behind_pr_is_updated_rechecked_then_merged`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence

Root cause: every CI-check deadline in `aq-land` (`gh_poll` retry budget, `stage_ready`, `wait_and_merge`, `update_if_behind`, merge-in-progress wait) is `time.time() + AQ_LAND_CHECKS_TIMEOUT_S` (or `AQ_LAND_MERGE_POLL_TIMEOUT_S`) and is spent in real time. #921 lowered the test value from 5 to 1 s. The 1 s budget also pays for every fake-`gh` subprocess spawn (several per poll, plus `git` calls) before the third rollup arrives. With 8 pool workers per test file plus other load, spawns take far longer than 1 s, so tests that expect a merge or a specific rerun count hit `timed out waiting for: ...` (or `still OPEN after merge-in-progress`) first. Failures are unrelated to the logic under test. A tight deadline is not a bug in aq-land: the tests raced the wall clock.

Reproduction on unmodified main under the loaded run (159 tests each, both concurrent copies agreed every time):

| run | failures before |
|-----|-----------------|
| 1 | 24 |
| 2 | 23 |
| 3 | 23 |

Failing tests include `test_waits_for_pending_then_merges`, `test_merge_in_progress_completes_on_expected_head`, `test_behind_pr_is_updated_rechecked_then_merged`, `test_transient_network_error_is_retried_within_the_deadline`, and the runner-loss set (`test_runner_lost_is_rerun_once_and_the_landing_waits`, `test_second_runner_loss_on_the_same_head_stops`, `test_two_failed_jobs_in_one_run_are_one_rerun`, and others). Their output is dominated by `STOP checks: timed out waiting for: test`. The 24 here is above the 14-19 seen on 2026-12-02 only because this load was heavier.

Fix: `aq-land` gets `now()` and `nap()` for the checks/merge deadline paths. With `AQ_LAND_VIRTUAL_CLOCK=1` (set only in the test env), time advances solely through `nap()`, so a deadline counts polls and not host load. Without the variable both are plain `time.time()` and `time.sleep()`; production is unchanged. The review-wait, lock-wait, transport-wait and tier0 timing are untouched. One test (`test_behind_pr_is_updated_rechecked_then_merged`) asserted `extra_ci_wait_s > 0`, which relied on real elapsed time; it now sets `AQ_LAND_POLL_S=0.5` so a pending poll spans a rounded tenth of virtual time.

Loaded results after the fix (same harness, same test count 159):

| run | failures after |
|-----|----------------|
| 1 | 0 (both copies) |
| 2 | 0 (both copies) |
| 3 | 0 (both copies) |

Serial run on the fixed tree (`AQ_LAND_TEST_JOBS=1`): 159 tests OK in 450 s (host busy with other sessions; a serial baseline on main was not run, the loaded-parallel table above is the before/after comparison). Unloaded parallel run: 159 tests OK in about 107 s.

## Rollback Plan

Revert the commit. Tests return to wall-clock deadlines, and the loaded flake returns.

## Residual Risk

The virtual clock does not exercise real sleeping in the poll loops, so a regression where `nap` is skipped in production is only caught by code review. The review wait, lock wait and stall detection still use real time and could be sensitive to heavy load (none failed in 6 loaded runs). Tests with the longest virtual deadlines (4 s at a 0.05 s poll) run about 80 polls, each spawning fake `gh`.

## Hint Feedback

None.

## Review follow-up (Gemini REQUEST_CHANGES on acb74e116)

- `AQ_LAND_VIRTUAL_STEP_S` (tests: 0.25) fixes the virtual advance per `nap()`, so deadline tests do at most 8 polls (was 21-81); the 3/4/5 s check-timeout overrides became 2. `test-aq-land.py` runtime: 75-79 s before, 67-70 s after on the same host.
- `nap()` under the virtual clock advances at least 0.05, so a zero/negative poll cannot freeze time.
- `test_real_clock_deadline_still_times_out` runs the production wall-clock path.
