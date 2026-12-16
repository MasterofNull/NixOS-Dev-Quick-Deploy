# CI failure detail visibility: test-group runner and aq-qa (2026-12-10)

## Problem
Two CI failures on PR #972 could not be diagnosed, because the tools threw away the failure detail:

1. **The test-group runner kept the wrong lines.**
   - `scripts/testing/run-test-group.py` kept only lines that start with `FAIL`, `Traceback` or `AssertionError` above an 8-line tail.
   - Tests that report `[FAIL] name -- detail` (bracketed) lost that line.
   - So shard 2 showed only `FAILED: aq-trading accepts a leading ^ index ticker (encoded)`.
2. **`aq-qa` kept no output at all.**
   - `scripts/ai/_aq-qa-bash` `_check`/`_check_timeout` sent every check's output to `/dev/null`.
   - The parity-scorecard gate failed QA rows 0.10.51 (PR #970) and 0.10.55 (PR #972, twice) with only a table row.
   - Neither failure reproduced locally (0.10.55 was tried three ways: the branch, an empty HOME, and the branch merged with current main).

## Fixes
- **run-test-group.py** also keeps lines starting with `[FAIL]`.
- **`_aq-qa-bash`** captures each check's output to a temp file. On failure only, it prints the last 20 lines to stderr, prefixed `[aq-qa]`. Passes stay silent.

## Evidence
**Runner fix, before and after.** With it, the next CI run of shard 2 showed the real cause:
```
[FAIL] aq-trading accepts a leading ^ index ticker (encoded) -- ['/health', '/trading/history?ticker=%5eGSPC&limit=10']
```
- CI's curl percent-encodes `^` in lowercase (`%5e`); the local Nix curl writes `%5E`. Both are valid (RFC 3986 hex is case-insensitive).
- main had already made the assertion case-insensitive, and merging main resolved it.

Probe for the runner (`.agents/delegation/probe-fail-tail.py`: a `[FAIL]` line above 20 filler lines): `PROBE PASS rc=1`. Before the fix, `"[FAIL] ...".startswith("FAIL")` is false, so the line was dropped.

**`aq-qa` probe** (`.agents/delegation/probe-qa-tail.sh`). It extracts the real `_qa_fail_tail`/`_check`/`_check_timeout` from `_aq-qa-bash` with stubbed helpers and checks four things:
- a failing check prints `9.9.1 failed` plus its output line
- a passing check prints nothing
- a timeout prints its tail
- the pass/fail counters stay correct

Result:
```
PROBE PASS
```
`bash -n scripts/ai/_aq-qa-bash` passes.

## Still open
QA 0.10.55 (provider projection) and the `tests-aq` receipt-reuse failure on PR #972 remain undiagnosed until the next CI run prints their detail. Backlog: FLAKY-PARITY-SCORECARD-QA-ROWS.
