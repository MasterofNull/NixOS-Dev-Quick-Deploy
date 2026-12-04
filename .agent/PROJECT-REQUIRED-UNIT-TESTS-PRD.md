# Required Unit Tests Verdict

## Scope

Make the legacy `Unit Tests` job use `tests/run-unit-tests.sh` and ensure the
shared runner fails when no `tests/unit/*.bats` files are discovered. Add BATS
regression coverage for the workflow's unmasked invocation and for pass, fail,
and empty runner outcomes.

## Acceptance

- The legacy job invokes only the shared runner; it cannot convert failure to
  success.
- Empty discovery, zero discovered BATS cases, and a failing suite return
  non-zero; a passing suite returns zero.
- The job summary reports the GitHub job status without a hard-coded success
  claim.

## Minimal-code decision

Rung 2/6: reuse the existing runner and workflow step, adding only a shell
glob guard and focused BATS checks. No dependencies or abstractions.

## Validation

Run the new BATS regression and the real unit-test suite.
