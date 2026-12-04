# Landing failure intake evidence

On 2026-11-24 the independent planning review accepted the contract at SHA-256
`c118e8be72cdce0e422ace750da3427e084b4064e4bdc9d9b61e7b8c24957a73`.
The contract bounds journal reads and keeps the observations outside the
incident lifecycle.

- `python3 scripts/testing/test-rsi-sweep.py` passed 57 tests covering the
  aggregation, read limits, malformed input, and lifecycle invariance.
- `python3 -m py_compile scripts/ai/lib/rsi_sweep.py scripts/testing/test-rsi-sweep.py`
  and `git diff --check` passed.
- `scripts/ai/aq-rsi sweep --dry-run --json` reported an absent journal with an
  isolated empty delegation directory. With two current records in the
  producer's timestamp format, it reported one group with count two and zero
  invalid rows. The fixture used a synthetic check and PR number.
- The existing `ai-rsi-sweep.timer` was active on the host. Execution by the
  installed timer is deferred as of 2026-11-24 until the service checkout
  includes this change. Verify the next real sweep reports
  `observations.landing_failures` in its JSON output.

## Observability and lint follow-up (2026-12-03)

The landing-failure intake is observed through the `observations.landing_failures`
key of the `scripts/ai/aq-rsi sweep --json` summary (built in
`scripts/ai/lib/rsi_sweep.py`, `summary["observations"]`). Operators read it from the
`ai-rsi-sweep.timer` output and from `aq-rsi sweep --dry-run --json`. The
contract is in `.agent/PROJECT-RSI-LANDING-FAILURE-INTAKE-PRD.md`.

This landing pass staged only lint cleanups on the branch: two f-strings without
placeholders (`rsi_sweep.py` line 607 and `test-rsi-sweep.py` line 539) became
plain strings. Behaviour is unchanged. `python3 scripts/testing/test-rsi-sweep.py`
passed 57 tests after the change.

## Objective

Add a bounded landing-failure intake to the scheduled RSI sweep, kept outside the incident lifecycle.

## Workflow/Session IDs

Worktree `land-rsi-intake`, 2026-12-03. No harness run-start workflow ID was recorded for this slice.

## Delegation Decision

Bounded slice delegated by the orchestrator; independent review and landing go through `aq-land`.

## Commands Executed

`python3 scripts/testing/test-rsi-sweep.py`, `python3 -m py_compile` on the two files, `git diff --check` and `scripts/ai/aq-rsi sweep --dry-run --json`, as listed above.

## Validation Evidence

The bullet list in the opening section (57 tests passed, dry-run results) and the 2026-12-03 follow-up.

## Rollback Plan

Revert the commit; the sweep stops reporting `observations.landing_failures`.

## Residual Risk

Execution by the installed `ai-rsi-sweep.timer` is deferred until the service checkout includes this change; verify the next real sweep reports `observations.landing_failures`.

## Hint Feedback

None.
