# run-test-group.py: kill the test's process tree, harden temp cleanup, never crash the group

## Objective

Stop `scripts/testing/run-test-group.py` from crashing a whole CI test group (PR #904, PR #927; `tests-aq`) when one test file times out. Root cause: on timeout, `subprocess.run` killed only the direct child; grandchildren kept writing into the per-file temp dir while `TemporaryDirectory` cleanup ran, raising `OSError: [Errno 39] Directory not empty` out of `run_one` and through `pool.map`, hiding every other file's result.

## Workflow/Session IDs

- Author: `Simurg@claude/sonnet-5.5` worktree sub-agent `agent-acc9eacb71fad4c3f`, branch `worktree-agent-acc9eacb71fad4c3f` from `origin/main` `9cd87b8f0`.

## Delegation Decision

Bounded 2-file fix (runner plus its registered test `test-run-test-group-state-isolation.py`, already in `config/ci-checks.json`), dispatched by the orchestrator as a single slice.

## Commands Executed

- `python3 scripts/testing/test-run-test-group-state-isolation.py` (after, and against the `origin/main` runner for fail-before)
- `./scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence

- Fix: each test file runs via `Popen(start_new_session=True)`; the process group is `SIGKILL`ed on timeout and after completion; temp dir removed by `_rmtree` (10 retries x 0.2s on ENOTEMPTY/EBUSY, then a WARN, never raises); `run_one` wraps `_run_one` so any exception becomes that file's `FAIL rc=1 runner error: ...`. `AQ_TEST_GROUP_TIMEOUT` overrides the 120s default (used by the test).
- Fail-before (origin/main runner): test (a) died with `OSError: [Errno 39] Directory not empty: '/tmp/aq-test-group-4o9tb5da'` after the 120s timeout and left the writer child alive; test (b) died with `UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff` escaping the pool.
- After: `PASS test-run-test-group-state-isolation`; (a) group completes, `t_hang.py` FAIL rc=124, `t_ok.py` still passes, no traceback, child pid gone; (b) `t_bad.py` FAIL rc=1 with `runner error`, `t_ok.py` still passes.

## Rollback Plan

Revert the commit; the runner returns to `subprocess.run` plus `TemporaryDirectory`.

## Residual Risk

A test that daemonizes with `setsid` escapes the process group and can still outlive the kill; cleanup then warns instead of crashing. A test that exits normally while a grandchild holds its stdout pipe still blocks `communicate` until the child exits or the timeout fires (unchanged behavior). Undecodable test output now reports as FAIL rather than being tolerated.

## Hint Feedback

None.

## Review follow-up (Gemini REQUEST_CHANGES on acb74e116)

- A `setsid` grandchild holding stdout/stderr made the post-kill `communicate()` hang. It is now a 5 s bounded drain; on expiry the pipes are closed, the leader is killed and reaped, and the partial output is kept in the FAIL reason (test (c)).
- `_rmtree` treats ENOENT from an inner entry as retryable and returns only when the path itself is gone (test (d)).
