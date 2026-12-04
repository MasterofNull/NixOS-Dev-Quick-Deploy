# aq-land: rerun a stale red check on resume

## Objective

Fix backlog AQ-LAND-RESUME-NEVER-REFRESHES-RED-HEAD. When aq-land resumes a PR with an unchanged head, a required check whose failing conclusion completed before this invocation started, or before origin/main's tip was committed, is re-run once (`gh run rerun <run> --failed`) and awaited instead of ending in STOP. Fresh failures and every other stop path are unchanged (fail closed).

## Workflow/Session IDs

Simurg@claude/sonnet-5.5, worktree agent-a01a42b0bc79500cc, rebased onto origin/main 9e6e8a749. No PRD session; bounded single-function slice dispatched by the orchestrator.

## Delegation Decision

Implemented directly in the delegated worktree (the dispatch was itself the implementer assignment). Kept the change inside the check-evaluation loop and one new method to avoid conflicts with PR #930 (claim / merge area). The existing runner-lost rerun helper (`handle_lost_check`) is annotation- and attempt-specific, so it was not reused; the new path calls the same `gh run rerun --failed` primitive.

## Commands Executed

Run from the worktree root. The old implementation is swapped in as `scripts/ai/aq-land` for the "without fix" runs and the fixed file is restored after (copies kept in the outdir as `aq-land.origmain` = `git show origin/main:scripts/ai/aq-land`, `aq-land.fixed`).

T="SelfHealing.test_stale_red_with_unchanged_head_is_rerun_once_then_lands_on_green SelfHealing.test_stale_red_that_is_red_again_after_the_rerun_stops SelfHealing.test_red_completed_after_start_but_before_the_main_tip_is_rerun SelfHealing.test_two_stale_checks_of_one_run_make_one_rerun SelfHealing.test_stale_rerun_waits_for_an_active_run_to_finish SelfHealing.test_failing_stale_rerun_call_stops_as_an_ordinary_failure"

1. Fails without the fix, against origin/main's aq-land: `git show origin/main:scripts/ai/aq-land > scripts/ai/aq-land && python3 scripts/testing/test-aq-land.py $T`
2. Fails against the previous revision of this branch (shared-run, mixed, active-run defects): `git show HEAD:scripts/ai/aq-land > scripts/ai/aq-land && python3 scripts/testing/test-aq-land.py SelfHealing.test_two_stale_checks_of_one_run_make_one_rerun SelfHealing.test_a_fresh_red_beside_a_stale_one_stops_without_any_rerun` and, separately, `... SelfHealing.test_stale_rerun_waits_for_an_active_run_to_finish`
3. With the fix: `python3 scripts/testing/test-aq-land.py SelfHealing` and the full `python3 scripts/testing/test-aq-land.py`

## Validation Evidence

Verbatim result lines, command 1 (origin/main aq-land), full output in `prefix-run.txt`:

```
ERROR: test_stale_red_that_is_red_again_after_the_rerun_stops (__main__.SelfHealing.test_stale_red_that_is_red_again_after_the_rerun_stops)
ERROR: test_failing_stale_rerun_call_stops_as_an_ordinary_failure (__main__.SelfHealing.test_failing_stale_rerun_call_stops_as_an_ordinary_failure)
FAIL: test_stale_red_with_unchanged_head_is_rerun_once_then_lands_on_green (__main__.SelfHealing.test_stale_red_with_unchanged_head_is_rerun_once_then_lands_on_green)
FAIL: test_red_completed_after_start_but_before_the_main_tip_is_rerun (__main__.SelfHealing.test_red_completed_after_start_but_before_the_main_tip_is_rerun)
FAIL: test_two_stale_checks_of_one_run_make_one_rerun (__main__.SelfHealing.test_two_stale_checks_of_one_run_make_one_rerun)
FAIL: test_stale_rerun_waits_for_an_active_run_to_finish (__main__.SelfHealing.test_stale_rerun_waits_for_an_active_run_to_finish)
Ran 6 tests in 43.047s
FAILED (failures=4, errors=2)
```

Command 2 (previous branch revision), `round1-run.txt` then `round1-wait-run.txt`:

```
FAIL: test_two_stale_checks_of_one_run_make_one_rerun (__main__.SelfHealing.test_two_stale_checks_of_one_run_make_one_rerun)
FAIL: test_a_fresh_red_beside_a_stale_one_stops_without_any_rerun (__main__.SelfHealing.test_a_fresh_red_beside_a_stale_one_stops_without_any_rerun)
Ran 3 tests in 26.818s
FAILED (failures=2)
FAIL: test_stale_rerun_waits_for_an_active_run_to_finish (__main__.SelfHealing.test_stale_rerun_waits_for_an_active_run_to_finish)
Ran 1 test in 5.203s
FAILED (failures=1)
```

Each of the first run's failures is a missing-rerun or STOP-on-stale (`AssertionError: 1 != 0` or no `reruns` key); the previous revision's failures are `Tuples differ: (['12', '12'], ['12', '12'], 1) != (['12'], ['12'], 1)` (second rerun on a shared run) and `'rerun_calls' unexpectedly found` (rerun fired although a fresh failure caused the STOP); the wait test makes the stub refuse `run rerun` while the run is not completed (`rerun_needs_idle`).

With the fix, full file (`full-run.txt`):

```
Ran 169 tests in 318.792s
OK
```

Cases covered: stale-then-green lands with one rerun; stale then red again STOPs after one rerun; fresh red STOPs with no rerun; `before main tip` branch (origin/main tip committed in the future, red completed after the invocation start); two stale checks sharing one run make one `gh run rerun`; stale plus fresh failure STOPs naming only the fresh one and calls no rerun; rerun waits for an in-progress run; `gh run rerun` returning non-zero STOPs as `ci_checks_failed`. `test_failure_conclusion_without_annotation_is_still_ordinary` keeps its no-rerun and event-kind assertions.

Design: reruns are collected in the poll loop and executed by `rerun_stale` only when `failed` is empty, per `run_id`, after `run_attempt` reports `completed`, skipping runs with an unclassified failure (`unknown_runs`) and runs already rerun in the poll (`poll_rerun_tried`, shared with the lost-runner path).

## Rollback Plan

Revert the commit; aq-land returns to stopping on any failing check. No state-file or schema change (the per-invocation bookkeeping lives in memory only).

## Residual Risk

Staleness uses GitHub `completedAt` against local wall clock and the local `refs/remotes/origin/main` commit time, so a skewed clock could mis-classify. `--failed` reruns every failed job of the run, so a fresh failure sharing a run with a stale one is rerun too only when no fresh failure is present in that poll (a fresh failure stops the landing before any rerun). The failure-event journal records no event for the rerun, only the stdout line.

## Hint Feedback

No aq-hints were consulted; the backlog entry and a direct read of the check loop were sufficient.
