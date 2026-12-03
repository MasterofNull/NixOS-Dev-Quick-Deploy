# aq-land: rerun a stale red check on resume

## Objective

Fix backlog AQ-LAND-RESUME-NEVER-REFRESHES-RED-HEAD. When aq-land resumes a PR with an unchanged head, a required check whose failing conclusion completed before this invocation started, or before origin/main's tip was committed, is re-run once (`gh run rerun <run> --failed`) and awaited instead of ending in STOP. Fresh failures and every other stop path are unchanged (fail closed).

## Workflow/Session IDs

Simurg@claude/sonnet-5.5, worktree agent-a01a42b0bc79500cc, branched from origin/main b850aa5d9. No PRD session; bounded single-function slice dispatched by the orchestrator.

## Delegation Decision

Implemented directly in the delegated worktree (the dispatch was itself the implementer assignment). Kept the change inside the check-evaluation loop and one new method to avoid conflicts with PR #930 (claim / merge area). The existing runner-lost rerun helper (`handle_lost_check`) is annotation- and attempt-specific, so it was not reused; the new path calls the same `gh run rerun --failed` primitive.

## Commands Executed

- `python3 scripts/testing/test-aq-land.py SelfHealing` (30 tests)
- the three new tests alone, against `git show origin/main:scripts/ai/aq-land` and against the patched file
- `python3 scripts/testing/test-aq-land.py` (full file, 164 tests)
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence

New tests (SelfHealing): stale red then green lands with exactly one rerun; stale red then red again STOPs after one rerun; fresh red STOPs with no rerun.
On unmodified aq-land: stale-red-then-green FAILS (exit 1, no rerun), red-again ERRORS (no rerun recorded), fresh-red passes (regression guard). After the patch all three pass.
Full test-aq-land.py after the patch: Ran 164 tests, OK. No failures in this worktree, so there is no delta against origin/main.
A check with no `completedAt` or no run id is never treated as stale. One log line is printed per rerun: `<check>: stale failure from <time>, before this invocation|before main tip; re-ran failed jobs of run <id> once, waiting`.

## Rollback Plan

Revert the commit; aq-land returns to stopping on any failing check. No state-file or schema change (the per-invocation bookkeeping lives in memory only).

## Residual Risk

Staleness uses GitHub `completedAt` against local wall clock and the local `refs/remotes/origin/main` commit time, so a skewed clock could mis-classify. `--failed` reruns every failed job of the run, so a fresh failure sharing a run with a stale one is rerun too (it then reports as red again and STOPs). The failure-event journal records no event for the rerun, only the stdout line.

## Hint Feedback

No aq-hints were consulted; the backlog entry and a direct read of the check loop were sufficient.
