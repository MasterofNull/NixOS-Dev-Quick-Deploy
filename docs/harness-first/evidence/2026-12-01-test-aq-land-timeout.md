# Fix `test-aq-land.py` live `gh` network leak and 120s CI timeout

## Objective

Eliminate the systemic 120s CI timeout in `scripts/testing/test-aq-land.py` observed on PRs #901, #903, and #920.

## Workflow/Session IDs

- Author: `gemini-20261201-100117-3la8ri` (cherry-picked from `5d3dcac` onto `origin/main` `432a0317d` after PR #901 merged an earlier head).

## Delegation Decision

Bounded 2-file runtime/test fix (`scripts/ai/aq-land`, `scripts/testing/test-aq-land.py`) isolated in `fix/test-aq-land-timeout`.

## Commands Executed

- `timeout 60 python3 scripts/testing/test-aq-land.py`
- `python3 scripts/testing/test-collect-trajectories.py -v`
- `python3 scripts/testing/test-aq-land-outcome.py -v`
- `python3 scripts/testing/test-aq-land-pre-review-gate.py -v`
- `./scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence

- Root cause: `test-aq-land.py::Base.setUp` did not set `AQ_TRAJECTORY_COLLECT=0`, so ~100+ mocked merges spawned `collect-verified-trajectories.py --pr 77` making live `gh pr view` calls; `aq-land` also spawned the helper even when `AQ_TRAJECTORY_COLLECT=0`; static modulo sharding + 5s check timeouts pushed CI past 120s.
- Verified: `test-aq-land.py` `132/132` OK in `43.97s` (down from `89.16s` locally / `>120s` in CI), `test-collect-trajectories.py` `26/26` OK, `test-aq-land-outcome.py` `4/4` OK, `test-aq-land-pre-review-gate.py` `4/4` OK.

## Rollback Plan

Revert the commit; behavior returns to spawning `collect-verified-trajectories.py` unconditionally and static modulo sharding.

## Residual Risk

None; `collect_trajectory()` still runs identically when `AQ_TRAJECTORY_COLLECT` is unset or `!= 0`.

## Hint Feedback

None.
