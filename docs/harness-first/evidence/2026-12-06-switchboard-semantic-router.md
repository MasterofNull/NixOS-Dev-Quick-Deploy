# Switchboard semantic router rebase

## Objective

Replay Slice B (`39851564f`) on top of PR #961 (`c4256b33b`) and preserve fail-open OpenTelemetry spans, L0 policy routing, L1 centroid routing, the L2 SMALL_RESIDENT shadow tie-breaker, and the `/health` tier counters and latency totals. Register the standalone semantic routing suite in CI and refresh the L2b source pin.

## Workflow/Session IDs

- Integration target is Round 1, PR #963.
- Headless delegate session `codex-20261206-171111-ef2qbu`, branch `delegate/codex-20261206-171111-ef2qbu`.

## Delegation Decision

The orchestrator assigned one isolated rebase slice. The delegate resolved the conflicts and ran the specified local checks. The orchestrator owns Tier 0, independent review, and integration.

## Commands Executed

- `git cherry-pick 39851564f`
- `python3 scripts/testing/test-switchboard-semantic-routing.py`
- `python3 scripts/testing/test-switchboard-tracing.py`
- `python3 scripts/testing/test-local-inference-l2b.py`
- `basedpyright scripts/testing/test-switchboard-semantic-routing.py`
- `ruff check scripts/testing/test-switchboard-semantic-routing.py`
- `python3 -m py_compile ai-stack/switchboard/switchboard.py scripts/testing/test-switchboard-semantic-routing.py`
- `bash -n scripts/testing/check-harness-first-pr-evidence-gate.sh`
- `bash scripts/testing/check-harness-first-pr-evidence-gate.sh`
- `git diff --cached --check`

## Validation Evidence

- The standalone semantic suite passed all 7 tests. Coverage includes L0 precedence, L1 centroid selection and caching, L2 live selection and shadow behavior, and fallback on timeouts.
- The tracing suite passed all 5 tests. Coverage includes route and upstream span attributes and continued proxy service when the SDK or span operations fail.
- The L2b suite passed all 16 checks with the updated switchboard source hash.
- Basedpyright reported 0 errors, warnings, or notes. Ruff, Python compilation, shell syntax, and the staged whitespace check passed.
- The harness-first gate passed and reported that the changed paths do not require evidence under its configured path rules. This file includes all eight required headings.

## Rollback Plan

If the slice causes a regression after integration, revert its commit and run the tracing suite on the result. Reverting this slice restores the routing policy and fixture from its PR #961 parent while retaining the parent’s tracing implementation.

## Residual Risk

The local suites mock semantic services and span failures. Live inference latency, behavior of the running `/health` endpoint under traffic, and delivery to the configured telemetry collector require runtime validation during integration.

## Hint Feedback

The cherry-pick markers located the proxy and shutdown overlaps. The standalone tests and type checker exposed a module resolution mismatch in the semantic suite. Loading switchboard by source path, as the tracing suite does, resolved it. This slice used no harness hints.
