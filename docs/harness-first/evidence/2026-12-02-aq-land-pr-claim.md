# aq-land PR-level claim, head agreement and repair hand-off (catch-up queue slice D)

## Objective

Close CROSS-LANE-PR-CLAIM-MISSING, REPAIR-TO-LAND-HANDOFF-DROPPED, PR878-CONCURRENT-LANDS-MERGED-PRE-FIX and MERGED-STALE-HEAD-AFTER-FOLLOWUP: aq-land takes a branch-keyed claim (reusing `aq-slice-claim`, no new store) before review and holds it through merge; it refuses a run whose tracked tree or local HEAD differs from what is reviewed or merged; a repair lane can hand a branch to aq-land as an owned land item.

## Workflow/Session IDs

- Author: Simurg@claude/sonnet#slice-D (worktree-agent-a66b913350f14ab40), branched from origin/main cb52375bf (includes aq-land self-healing, slice C).
- Spec: AGENT-CATCHUP-QUEUE "D (P1) PR-level claim".

## Delegation Decision

Bounded single-script change (`scripts/ai/aq-land`, small additive flags in `scripts/ai/aq-slice-claim`) plus one new test file; implemented directly by the dispatched implementer lane. Independent review is left to the landing run's reviewer lanes.

## Commands Executed

- `python3 scripts/testing/test-aq-land-claim.py` (new, 14 tests)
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
- Tests: `test-aq-land-claim.py` 14/14 OK. Against origin/main 13 of 14 fail (the 14th, claim release, passes vacuously because main takes no claim). Registered in `config/ci-checks.json` `tests-aq`. Two existing tests needed fixture fixes: the copied-tool-tree test links `aq-slice-claim`, and the exec-bit test now chmods the work-tree file so it agrees with the index.
- `test-aq-land.py` timing tests (1s CI deadline) flake under machine load on origin/main too (2 to 11 failures per full run); the SelfHealing group is 27/27 OK in isolation on both trees.

## Rollback Plan

Revert the commit. Runtime bypass without revert: `AQ_LAND_NO_CLAIM=1` skips the claim. Existing claim files under `<state>/claims` and queue items under `<state>/land-queue` are inert after a revert.

## Residual Risk

- Before review only a dirty tracked tree is refused; a HEAD ahead of the PR head is the normal re-land input there (aq-land reviews then pushes), so the HEAD-versus-PR-head refusal applies at the merge, where the #903/#904 follow-up commits were lost.
- A crashed holder of a different lane blocks until the TTL (up to about 9.5h with default limits); same-lane resume is immediate.
- The claim bypass and a missing claim tool: a tool error refuses the land (fail closed) rather than landing unclaimed.
- The oncall daemon's own incident claims and `dispatch_consult` subject claims are separate stores and are not wired to the land claim; repair dispatchers must call `aq-land --enqueue-land` (or aq-land directly) to hand off.

## Hint Feedback

None.
