# aq-baseline verify survives row growth; tier0 names failing QA ids

## Objective
Root-cause fix for two defects. (1) `aq-baseline verify` recomputed the CURRENT row-definition set and compared it to a snapshot's stored rows, so adding rows broke every older snapshot (QA 0.10.71: "recomputed rows differ (23 vs 19)"). (2) tier0 `gate_qa_phase0` FAIL line did not name the failing check ids.

## Workflow/Session IDs
Worktree branch worktree-agent-a3017372075d7cf33; single-slice sub-agent dispatch, no aqd workflow id.

## Delegation Decision
Bounded two-file slice implemented directly by the dispatched sub-agent per the orchestrator's instruction; no further delegation.

## Commands Executed
- `python3 scripts/testing/test-aq-baseline.py`
- `bash scripts/testing/test-tier0-qa-failed-detail.sh`
- `python3 scripts/testing/test-tier0d-gate-mutation.py`
- `python3 scripts/testing/test-qa-host-mode.py`, `test-aq-qa-progress-heartbeat.py`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
Root cause 1: `verify_snapshot` compared `compute_rows()` (all current definitions) to the stored rows. New test `test_verify_ignores_rows_defined_after_snapshot_but_not_tamper_or_lost_rows` failed before the fix with "recomputed rows differ from stored rows (17 vs 15): aq_land_reruns,...", passes after. It also asserts a stored row that can no longer be recomputed fails, and a tampered stored value fails. Live: `snapshot_status()` now reports verify pass "19 rows recomputed ... 4 rows not in snapshot (defined after capture): aq_land_reruns,duplicate_reviews_per_head,guard_deny_rate,land_queue_oldest_age_s". Phase0 0.10.71 needs no change (it reads `snapshot_status()["verify"]`).
Root cause 2: the existing code already called `log_failed_qa_rows` on the final failure path (CI log of PR #903 shows the row "0.10.69" under "QA failed rows"), but the FAIL line carried no ids and the reason was blank (no progress JSONL in CI). Added `qa_failed_ids` and put ids in both the plain-failure and timeout FAIL lines; `test-tier0-qa-failed-detail.sh` fails before (qa_failed_ids: command not found) and passes after.

## Rollback Plan
Revert the commit; verify returns to the strict full-set comparison (and re-breaks on row growth).

## Residual Risk
Rows added later are not verified for old snapshots by design. Row definition code changing semantics for an existing id is caught as a value diff (fail-closed). The CI reason text for a failing row is still empty when the progress JSONL is not produced in CI; not addressed here.

## Hint Feedback
No aq-hints used for this slice.

## Gemini REQUEST_CHANGES follow-up (2026-12-02, reviewed head 862db7493)

| Finding | Fix | Fail-before (on 862db7493) |
|---|---|---|
| MEDIUM `qa_failed_ids` named every dotted number | extract only the first id token per failing row / `FAIL <id>` line, instance suffix allows `.` | `FAIL: only id-column tokens may be named, got '0.10.71,1.25,3.4.5,127.0.0.1,0.1.3:ai-mcp-integrity-check,2.15'` |
| LOW `qa_failed_ids` ordering vs 30 cap | non-live-service ids first, same regex as `log_failed_qa_rows` | 35 live-service + one layer-5 row: output was `0.2.1:svc1..svc30`, `0.10.71` truncated |
| LOW no test for deleted stored row | `test_verify_fails_when_a_stored_row_is_deleted` | none: verify already failed via the snapshot_id hash over `metric_ids`; no code fix needed. Invariant proven load-bearing: with the snapshot_id check disabled the new test fails (`AssertionError: 16 rows recomputed ... 1 rows not in snapshot`) |
