# aq-land PR-level claim, head agreement and repair hand-off (catch-up queue slice D)

## Objective

Close CROSS-LANE-PR-CLAIM-MISSING, REPAIR-TO-LAND-HANDOFF-DROPPED, PR878-CONCURRENT-LANDS-MERGED-PRE-FIX and MERGED-STALE-HEAD-AFTER-FOLLOWUP: aq-land takes a branch-keyed claim (reusing `aq-slice-claim`, no new store) before review and holds it through merge; it refuses a run whose tracked tree or local HEAD differs from what is reviewed or merged; a repair lane can hand a branch to aq-land as an owned land item.

## Workflow/Session IDs

- Author: Simurg@claude/sonnet#slice-D (worktree-agent-a66b913350f14ab40), branched from origin/main cb52375bf (includes aq-land self-healing, slice C).
- Spec: AGENT-CATCHUP-QUEUE "D (P1) PR-level claim".

## Delegation Decision

Bounded single-script change (`scripts/ai/aq-land`, small additive flags in `scripts/ai/aq-slice-claim`) plus one new test file; implemented directly by the dispatched implementer lane. Independent review is left to the landing run's reviewer lanes.

## Commands Executed

- `python3 scripts/testing/test-aq-land-claim.py` (new, 22 tests)
- `python3 scripts/testing/test-aq-land.py`, `test-aq-land-outcome.py`, `test-aq-land-pre-review-gate.py`
- `python3 scripts/testing/test-dispatch-consult.py`, `test-agent-agnostic-router.py` (other `aq-slice-claim` users)
- The same new test file run against a detached checkout of origin/main (fail-before)
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence

- Claim: key `land-<branch-slug>` in `<state>/claims` (shared by every worktree of the repo, via the new `AQ_SLICE_CLAIMS_DIR`); owner `aq-land:<author-lane>` plus the holder pid. A second live process is refused with `STOP claim` and failure-event kind `land_claim_held`, before preflight, review or push, and never releases the holder's claim. Released on success and on every stop; a killed land is covered by the TTL.
- Same-lane resume: `aq-slice-claim acquire --reenter --holder-pid` replaces the claim only when the recorded owner is the same and the recorded pid is the caller or no longer exists on this host. A different lane cannot take a crashed holder's unexpired claim.
- TTL: lock wait + five review limits + checks deadline + 900s margin (two runner reruns' slack, `RUNNER_RERUNS_PER_RUN`), `AQ_LAND_CLAIM_TTL_S` overrides; refreshed before the CI wait. An expired claim is reclaimed by the existing `acquired-after-stale-reclaim` path.
- Head agreement: `land_dirty_tree` before each review and before the merge (any tracked change versus HEAD, staged or not); `land_head_mismatch` at the merge when local HEAD differs from the PR head (a follow-up commit never pushed).
- Repair hand-off: `aq-land --enqueue-land --author-lane <owner>` writes `<state>/land-queue/<branch>.json` (owner, branch, pr, head, status) and keeps the owner's claim; the owner's next `aq-land` lands it and sets `status: landed`; another lane is refused meanwhile.
- Review round 1 (Gemini REQUEST_CHANGES on f371b798c) fixes: the queued item is landed or cancelled only by its owner (`land_queue_not_owner`, `--cancel-queued`); a failed land of an owned queued item keeps the owner's claim, success or cancel releases it; `aq-slice-claim release` runs under the claim lock and with `--holder-pid`/`--host` verifies owner, pid and host (aq-land passes both); `guard_pr_head` retries via `ghjson_poll` and refuses an unreadable head; `guard_tree` checks `HEAD` and `--cached`; `_pid_dead` rejects pid <= 0 and bool; `_reenter` requires host equality.
- Tests: `python3 scripts/testing/test-aq-land-claim.py` 22/22 OK on this tree.
- Fail-before (command: reverse-apply the `scripts/ai` diff, run `python3 scripts/testing/test-aq-land-claim.py`, re-apply): `Ran 22 tests ... FAILED (failures=6, errors=2)`. Failing: `test_stalled_first_process_cannot_release_the_second_processs_claim` (ERROR, release has no `--holder-pid`), `test_failed_land_of_an_owned_queued_item_keeps_the_owners_claim` (ERROR), `test_pid_dead_rejects_non_positive_and_bool_and_reenter_checks_host`, `test_release_is_serialized_with_the_claim_lock`, `test_index_only_divergence_at_merge_is_refused`, `test_transient_error_reading_the_pr_head_is_retried`, `test_non_owner_cannot_land_a_queued_item_even_after_the_claim_expired`, `test_owner_cancel_releases_the_claim_and_closes_the_item`. The claim-release test now asserts `claim land-feat_x: acquired` in the output so it cannot pass vacuously.
- `test-aq-land.py` runs 1s-deadline timing tests, so it fails under machine load independent of this change. Measured at load average 44 to 55 (shared host): full runs on this tree failed 23 and 25 of 159 (a different set each run), and the three tests `MergeFreshness.test_merge_in_progress_completes_on_expected_head`, `SelfHealing.test_two_failed_jobs_in_one_run_are_one_rerun` and `Checks.test_waits_for_pending_then_merges`, run one at a time via `python3 scripts/testing/test-aq-land.py <Class.test>`, failed identically on both the fixed tree and the pre-fix tree (`AssertionError: 1 != 0 ... claim land-feat_x: acquired` on the fixed tree; the same assertion on the base). At load 7 a subset run of 42 had 5 failures. A clean full pass was not obtainable on this host while loaded; rerun on an idle host before relying on it.

## Rollback Plan

Revert the commit. Runtime bypass without revert: `AQ_LAND_NO_CLAIM=1` skips the claim. Existing claim files under `<state>/claims` and queue items under `<state>/land-queue` are inert after a revert.

## Residual Risk

- Before review only a dirty tracked tree is refused; a HEAD ahead of the PR head is the normal re-land input there (aq-land reviews then pushes), so the HEAD-versus-PR-head refusal applies at the merge, where the #903/#904 follow-up commits were lost.
- A crashed holder of a different lane blocks until the TTL (up to about 9.5h with default limits); same-lane resume is immediate.
- The claim bypass and a missing claim tool: a tool error refuses the land (fail closed) rather than landing unclaimed.
- The oncall daemon's own incident claims and `dispatch_consult` subject claims are separate stores and are not wired to the land claim; repair dispatchers must call `aq-land --enqueue-land` (or aq-land directly) to hand off.

## Hint Feedback

None.
