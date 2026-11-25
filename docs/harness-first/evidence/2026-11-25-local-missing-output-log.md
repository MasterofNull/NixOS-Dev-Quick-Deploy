## Objective

Stop `delegate-to-local` from recording a run as done when its output log was never written (backlog LOCAL-DIRECT-DONE-WITHOUT-OUTPUT-LOG; run `local-20261124-231148-kd36u6` lost its review findings). A missing or empty output log now yields a failed registry status and exit code 6 in `--wait` mode.

## Workflow/Session IDs

- Delegated bounded implementer slice (headless), worktree `agent-adc530fd3aa415ee6`, branch `worktree-agent-adc530fd3aa415ee6`.
- Triggering run: `local-20261124-231148-kd36u6`.

## Delegation Decision

Bounded two-file change plus a hermetic test, routed to a Claude sonnet implementer by the orchestrator (Rule 17). `scripts/ai/lib/dispatch.py` is whole-file pinned by `test-local-inference-l2b.py`, so the registry-side check lives in `scripts/ai/lib/dispatch_measured.py` instead.

## Commands Executed

- `python3 scripts/testing/test-delegate-local-missing-output.py`
- `python3 scripts/testing/test-local-inference-l2b.py`
- `python3 scripts/testing/test-delegate-to-local-launch-verification.py`, `test-delegate-to-local-status-json.py`, `test-delegate-failure-classification.py`, `test-brief-caps.py`
- `bash scripts/testing/test-delegate-to-local-argparse.sh`
- `bash -n scripts/ai/delegate-to-local`

## Validation Evidence

- New test: 5 of 5 pass (shell missing output exits 6, empty output exits 6, normal output exits 0; the measured launcher marks the registry `failed` with exit 6 without output and keeps `done` with output).
- L2B pin test: 16 checks pass with `dispatch.py` unchanged.
- Existing delegate-to-local tests pass.
- Coverage: `--wait` mode for every dispatch mode (shell check, exit 6, registry set to failed with `terminal_reason`); runs launched through `dispatch_measured.py` (used whenever preflight wrote `.assembled.json`). Not covered: a detached run launched through plain `dispatch.py` (no assembled file) still records its registry status from the runner result.

## Rollback Plan

Revert the PR. No schema, config or data migration is involved; the only config change is registering the new test in `config/ci-checks.json`.

## Residual Risk

A detached run that bypasses `dispatch_measured.py` can still be marked done without output; preflight normally writes the assembled file, so this is rare. Fixing it requires a deliberate L2B pin update to `dispatch.py`. A run failed by the post-check gets a second HANDOFF line (`[failed]`) after the earlier `[done]` line; the registry status is authoritative.

## Hint Feedback

No aq-hints were consulted for this headless slice; none to rate.
