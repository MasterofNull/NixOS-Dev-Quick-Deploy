# aq-land: self-healing review rotation, runner-lost reruns, durable failure events

## Objective

Close backlog items AQ-LAND-NONSUBSTANTIVE-REVIEW-DEAD-STOPS, CI-RUNNER-LOST-RECURRING and LANDING-FAILURES-NOT-CONSUMED in `scripts/ai/aq-land`, and give aq-baseline AT-3 a durable mint-failure producer. (1) A PASS the receipt mint rejects on substance or integrity makes that lane unusable for the head: aq-land records it and rotates to the next eligible lane instead of stopping. (2) Every Stop path writes one structured event with a stable `kind`. (3) A failed check whose annotations say the hosted runner lost communication is treated as infrastructure and re-run once per check per head.

## Workflow/Session IDs

Headless implementer slice, worktree `agent-a3af9a5a27bcae7c0`, branched from origin/main 0e150540b (contains #872 and #874). Author lane: Simurg@claude/sonnet-5-5. Not committed; staged for the orchestrator.

## Delegation Decision

Dispatched by the orchestrator as a bounded single-file slice (aq-land plus its test file) with an explicit sonnet model override (Rule 17). No sub-delegation.

## Commands Executed

- `git fetch origin`; `git reset --hard origin/main` in the clean worktree.
- Read `scripts/ai/aq-land` (review, stage_receipt, wait_and_merge, record_failure, main), `scripts/ai/aq-review-receipt` (`substantive`, `integrity_errors`), and `scripts/ai/lib/aq_baseline.py` on `origin/feat/experience-capture-prd` for the expected kind.
- `python3 scripts/testing/test-aq-land.py`; `python3 -m unittest scripts/testing/test-aq-land.py -k SelfHealing -v`.
- Not run individually: ruff, basedpyright, the cross-surface contract and CI test-coverage checks run inside `scripts/governance/tier0-validation-gate.sh --pre-commit`, whose pass is the evidence; `test-aq-review-receipt.py` was not run (this slice does not touch `aq-review-receipt`).

## Validation Evidence

Behaviour added (all in `scripts/ai/aq-land`):

- `Stop` carries a `kind` (default `<stage>_stopped`). `main()` emits one generic event for any Stop that reaches it with no event already recorded (`record_failure` sets a `recorded` flag; non-final events pass `final=False`). Explicit kinds: `review_exhausted`, `review_negative`, `tier0_failed`, `mint_failed`, `receipt_lane_mismatch`, `receipt_publish_failed`, `receipt_verify_failed`, `merge_conflict`, `merge_receipt_refused`, `merge_failed`, `ci_checks_failed`, `ci_checks_timeout`, `checks_infra_runner_lost`, `checks_pr_not_open`, `checks_head_changed`; every other Stop is `<stage>_stopped`.
- Mint failure: event `kind=mint_failed` with PR, head, lane, run id and the tool's stderr. aq_baseline's `receipt_mint_failures` row matches any kind containing `mint`, so this flips it from `no_producer` to a count.
- Rotation: a mint stderr matching `MINT_REJECTS_REVIEW` (no substantive review, missing/mismatched wrapper-recorded hash, modified output, registry head/pr mismatch) saves `rejected_lanes[head]`, clears the saved review and raises `LaneRejected`; `locked()` loops back and `lane_plan` skips rejected lanes for that head. When none is left the existing `review_exhausted` path stops. Other mint failures still Stop as `mint_failed`.
- Runner lost: for a failed non-review check, `gh api repos/<repo>/check-runs/<job>/annotations` is read; "The hosted runner lost communication with the server" emits `checks_infra_runner_lost`, runs `gh run rerun <run> --failed` once per check per head (checkpoint `runner_lost`), and keeps waiting. A loss on a different job of the same check on the same head after that Stops (second `checks_infra_runner_lost`). The same job still showing in a stale rollup stays pending.

Tests (`SelfHealing` in `scripts/testing/test-aq-land.py`, 7 tests, plus gh stub annotations and a receipt-stub reject mode): non-substantive PASS on gemini then codex lands with `Reviewed-by: codex`; all lanes non-substantive gives `[mint_failed, mint_failed, review_exhausted]`; generic mint failure gives one `mint_failed` and no second lane; runner lost then success has exactly one rerun with `--failed`; second loss stops with two `checks_infra_runner_lost` and one rerun; ordinary annotation is not rerun (`ci_checks_failed`); unknown lane, negative review and merge error each write exactly one event (`review_stopped`, `review_negative`, `merge_failed`). Full `test-aq-land.py` passes (exit 0).

## Rollback Plan

Revert the commit. No schema or data migration: events are append-only JSONL rows with the existing schema 1 fields, and the new checkpoint keys (`rejected_lanes`, `runner_lost`) are ignored by older code.

## Residual Risk

- The mint-rejection patterns are a regex over `aq-review-receipt` stderr; a reworded message degrades to a `mint_failed` Stop (the old behaviour), never to a wrong merge.
- A rerun is bounded to one per check per head, so a persistently lost runner still stops after the second loss.
- aq-baseline reads the new kind only once that branch merges; until then the `mint_failed` rows are recorded but unconsumed.

## Hint Feedback

No aq-hints were consulted for this slice; none to rate.
