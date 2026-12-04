# Severity-gated review dispositions

## Objective
Owner decision 2026-12-04: stop spending review rounds and tokens on low-ROI findings (grammar, wording, evidence precision). Evidence: P0 PR #956 took 7 land rounds, mostly codex REQUEST_CHANGES on Low/evidence-wording findings (~70K codex tokens plus tier0 per round). Make severity-gated dispositions the standard SOP.

## Workflow/Session IDs
Implementer Simurg@claude/sonnet-5.5, branch `feat/severity-gated-review`, orchestrator-assigned slice (orchestrate-20261203).

## Delegation Decision
Bounded single-slice implementation dispatched by the orchestrator with an explicit sonnet model override (Rule 17). No local-lane dispatch: prompt text, tests and canon parity are tightly coupled.

## Commands Executed
- Prompt rule shared in `config/review-criteria/severity-gate.md`; injected in `scripts/ai/aq-land` (`prompt()`, after the unchanged parse-contract lines) and `scripts/ai/aq-review-request` (output contract). `AQ_REVIEW_SEVERITY_GATED=0` omits it, restoring the previous prompt text exactly.
- `aq-land` on `PASS_WITH_FOLLOWUPS` appends the `## Findings` section to `<state dir>/<branch>/followups.md` and prints the path (no existing follow-up ledger exists in aq-land or scripts/ai/lib; no new command).
- `scripts/ai/probe-reviewer-lane` deliberately unchanged: it measures a lane's raw disposition accuracy, so injecting the rule would change what it measures.
- Acceptance already allows the new path: `scripts/governance/check-review-disposition.py:75` (`DISPOSITIONS = {"PASS", "PASS_WITH_FOLLOWUPS"}`) and :255 (rejects anything else); `scripts/ai/lib/activation_signer.py:513`. No change to acceptance logic.
- Canon: `canon/blocks/delivery-workflow.md` (full line) and `.summary.md` (short line); regenerated with `python3 scripts/governance/canon-compile.py --write` into AGENTS.md, CLAUDE.md (`.claude/CLAUDE.md`), `.agent/CODEX.md`, `.agent/GEMINI.md`, `.agent/LOCAL-AGENT.md`, `.agent/WORKFLOW-CANON.md`.
- CODEX.md bytes 24426 -> 24584 (cap 24600).

## Validation Evidence
- `python3 scripts/testing/test-aq-land.py` -> `Ran 177 tests ... OK` (includes the 3 new tests).
- `python3 scripts/testing/test-aq-review-request.py` -> `5/5 tests passed`.
- Fail-before (head `aq-land`/`aq-review-request` copied into a scratch tree with the new tests): `test_reviewer_prompt_carries_the_severity_rule_unless_killed` FAIL (rule absent from prompt), `test_pass_with_followups_merges_and_records_the_findings` FAIL (no followups.md path), `test_severity_rule_in_prompt_unless_killed` FAIL; `test_request_changes_still_stops_and_records_no_followups` passes both before and after by design (guards existing behavior).
- Tests: default prompt contains the rule and the unchanged `Review-Disposition: <PASS|PASS_WITH_FOLLOWUPS|REQUEST_CHANGES>` contract; kill switch removes it; PASS_WITH_FOLLOWUPS merges and records the finding; REQUEST_CHANGES still stops and records nothing.

## Rollback Plan
Set `AQ_REVIEW_SEVERITY_GATED=0` (runtime, no deploy), or revert the PR.

## Residual Risk
A reviewer can pass a real defect as Low. Anti-gaming pairing: the escaped-defect metric of the agentic-platform PRD learning loop watches for real defects that shipped under PASS_WITH_FOLLOWUPS; a rise there is the trigger to tighten the rule or flip the kill switch. Fabricated or false evidence of a pass is explicitly NOT downgradable (it counts as correctness). Follow-ups in followups.md are not yet auto-promoted to the backlog (owner-visible, append-only file is not agent-staged).

## Hint Feedback
No aq-hints used for this slice; no feedback to record.
