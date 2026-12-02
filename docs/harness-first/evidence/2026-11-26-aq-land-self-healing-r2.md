# aq-land self-healing (r2): runner-lost rerun and rejected-lane skip

## Objective
Harden `scripts/ai/aq-land` against two land-time failure modes: (1) a hosted runner lost mid-check was handled per check, so two failed jobs of one run caused two reruns, a rerun before the run completed, and an annotation-API error was read as "not a loss"; (2) a lane whose receipt mint was rejected for a head could be re-selected as reviewer once main advanced during review and the head string changed.

## Workflow/Session IDs
Headless slice, worktree agent-a3af9a5a27bcae7c0. No workflow run id; staged only, not committed.

## Delegation Decision
Bounded single-file fix plus tests, implemented by a Claude Sonnet 5.5 sub-agent on the orchestrator's assignment. The reviewer lane for the eventual PR is chosen by `aq-land` and must differ from the author lane.

## Commands Executed
- `runner_lost` returns `None` on lookup failure; `classify_failed_check` / `handle_lost_check` / `runner_lost_state` / `save_runner_lost` replace `handle_runner_lost` (earlier drafts called the pair `handle_failed_check`).
- Reruns are tracked per (head, run, attempt), at most 2 per run and one `gh run rerun` call per run per poll, and only after `gh run view` reports the run completed; a failing `gh run rerun` is typed (`checks_runner_rerun_failed`) and bounded to 3 tries.
- Annotation lookup errors stay pending for 3 polls, then count as an ordinary failure.
- Reviewer selection skips a lane rejected for any earlier head whose review is still valid for the current head.
- `python3 scripts/testing/test-aq-land.py` (six new tests added).

## Validation Evidence
New tests: rerun waits for run completion then happens once; two failed jobs of one run are one rerun; a failing rerun call is typed and bounded; annotation API error is unknown not a loss; persistent annotation error is an ordinary failure; a rejected lane stays skipped after main advances during review. Tier0 `--pre-commit` previously failed only the cross-surface docs contract (runtime change in `scripts/ai/aq-land` with no connected doc); this evidence file is the connected doc.

## Rollback Plan
Revert the two staged files. Existing checkpoints keyed by the old `runner_lost` shape (`{head:check: [job ids]}`) are read as no state by the new code, which at worst allows one extra rerun for an in-flight land.

## Residual Risk
The new checkpoint shape is not migrated from the old one. Rerun behaviour against real hosted-runner loss is covered by stubbed `gh` tests only; it has not been exercised on a live PR.

## Hint Feedback
None.

## Gemini REQUEST_CHANGES follow-up (2026-11-27)
- Reruns are tracked per (head, run, attempt) with the attempt read from `gh run view --json status,attempt`; a different job lost on a later attempt is rerun again, bounded at 2 reruns per run, then stops with typed `checks_runner_rerun_failed` instead of waiting out `ci_checks_timeout`.
- Non-list annotation JSON and non-object `run view` JSON are "unknown" plus a `checks_runner_lost_unknown` event, never a TypeError/AttributeError.
- All failed checks in a poll are classified before any action: any ordinary failure stops with `ci_checks_failed` and no `gh run rerun`; reruns fire only when every failure is runner-lost.
- A checkpoint holding the previous bare-`True` run value is read as `{attempt:1,count:1}`, counted toward the cap and rewritten in the new shape.
- Six new tests in `SelfHealing`; each fails on the previous code (hang/timeout, TypeError, rerun fired before ordinary failure) and passes now.

## Codex REQUEST_CHANGES follow-up (2026-11-28)
- `gh run rerun --failed` retries every failed job of a run, so a rerun now fires only when no failed check of that run is unclassified: an unknown annotation lookup defers the rerun (existing 3-poll bound), then becomes an ordinary failure (`ci_checks_failed`, no rerun).
- A CANCELLED job on the same head (superseding pushes are already ruled out by the head check) with no runner-loss annotation is infra: rerun once, counted toward the per-check and per-run caps.
- Six new tests in `SelfHealing` (mixed unknown/lost in both orders resolving lost, ordinary and never; cancelled rerun; second cancellation stops; FAILURE without annotation stays ordinary).

## Gemini follow-up round 3 (2026-12-02): fails-without-the-fix evidence
Fixes: `run_attempt` unknown results (failed call, non-object JSON, missing/bool/non-positive `attempt`) are bounded at 3 polls with one `checks_runner_rerun_unknown` event then `ci_checks_failed`; one `gh run rerun` per run per poll with `tries` kept per run; a CANCELLED job is `lost` without an annotation lookup (also when only the job's own conclusion says cancelled).

Command (new tests run against the previous `scripts/ai/aq-land`, head 049a8390b, restored afterwards):
`python3 scripts/testing/test-aq-land.py SelfHealing.test_unusable_run_view_is_bounded_one_event_then_an_ordinary_failure SelfHealing.test_many_lost_jobs_of_one_run_make_one_failing_rerun_call_per_poll SelfHealing.test_cancelled_job_is_infra_even_when_the_annotation_lookup_keeps_failing`

Output (previous code):
```
FAIL: test_unusable_run_view_is_bounded_one_event_then_an_ordinary_failure (__main__.SelfHealing.test_unusable_run_view_is_bounded_one_event_then_an_ordinary_failure)
AssertionError: 'aq-land: STOP checks: timed out waiting for: test; re-run aq-land to resume' != 'aq-land: STOP checks: failed: test'
FAIL: test_many_lost_jobs_of_one_run_make_one_failing_rerun_call_per_poll (__main__.SelfHealing.test_many_lost_jobs_of_one_run_make_one_failing_rerun_call_per_poll)
AssertionError: Lists differ: ['12', '12', '12', '12', '12', '12', '12'] != ['12', '12', '12']
FAIL: test_cancelled_job_is_infra_even_when_the_annotation_lookup_keeps_failing (__main__.SelfHealing.test_cancelled_job_is_infra_even_when_the_annotation_lookup_keeps_failing)
AssertionError: 1 != 0 : [aq-land] WARN no owned-path declaration (--owned or .agents/delegation/owned/feat_x.txt): scope not checked
Ran 3 tests in 9.401s
FAILED (failures=3)
```
Same three tests plus the rest of the class with the fix: `python3 scripts/testing/test-aq-land.py SelfHealing` -> `Ran 27 tests ... OK`.
