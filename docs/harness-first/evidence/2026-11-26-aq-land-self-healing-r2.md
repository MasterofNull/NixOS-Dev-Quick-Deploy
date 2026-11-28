# aq-land self-healing (r2): runner-lost rerun and rejected-lane skip

## Objective
Harden `scripts/ai/aq-land` against two land-time failure modes: (1) a hosted runner lost mid-check was handled per check, so two failed jobs of one run caused two reruns, a rerun before the run completed, and an annotation-API error was read as "not a loss"; (2) a lane whose receipt mint was rejected for a head could be re-selected as reviewer once main advanced during review and the head string changed.

## Workflow/Session IDs
Headless slice, worktree agent-a3af9a5a27bcae7c0. No workflow run id; staged only, not committed.

## Delegation Decision
Bounded single-file fix plus tests, implemented by a Claude Sonnet 5.5 sub-agent on the orchestrator's assignment. The reviewer lane for the eventual PR is chosen by `aq-land` and must differ from the author lane.

## Commands Executed
- `runner_lost` returns `None` on lookup failure; new `handle_failed_check` / `runner_lost_state` / `save_runner_lost` replace `handle_runner_lost`.
- Rerun is issued once per run per head, only after `gh run view` reports the run completed; a failing `gh run rerun` is typed (`checks_runner_rerun_failed`) and bounded to 3 tries.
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
