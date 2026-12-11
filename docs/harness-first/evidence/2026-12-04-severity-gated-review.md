# Severity-gated review dispositions

## Objective
The 2026-12-04 owner decision makes severity-gated dispositions the default so wording and evidence-format findings can be recorded without holding up a merge. PR #960 also makes the rollback explicit in both reviewer prompts and closes the findings from `codex-20261204-114854-n844sr`.

## Workflow/Session IDs
Implementer Simurg@claude/sonnet-5.5, branch `feat/severity-gated-review`, orchestrator-assigned slice (orchestrate-20261203).

## Delegation Decision
Bounded single-slice implementation dispatched by the orchestrator with an explicit sonnet model override (Rule 17). No local-lane dispatch: prompt text, tests and canon parity are tightly coupled.

## Commands Executed
- Both `scripts/ai/aq-land` and `scripts/ai/aq-review-request` include the shared rule from `config/review-criteria/severity-gate.md` by default. `AQ_REVIEW_SEVERITY_GATED=0` replaces it with an explicit instruction to use `REQUEST_CHANGES` for any finding, overriding repository instructions.
- `aq-land` on `PASS_WITH_FOLLOWUPS` appends the `## Findings` section to `<state dir>/<branch>/followups.md` and prints the path (no existing follow-up ledger exists in aq-land or scripts/ai/lib; no new command).
- `scripts/ai/probe-reviewer-lane` deliberately unchanged: it measures a lane's raw disposition accuracy, so injecting the rule would change what it measures.
- Acceptance already allows the new path: `scripts/governance/check-review-disposition.py:75` (`DISPOSITIONS = {"PASS", "PASS_WITH_FOLLOWUPS"}`) and :255 (rejects anything else); `scripts/ai/lib/activation_signer.py:513`. No change to acceptance logic.
- Canon: `canon/blocks/delivery-workflow.md` (full line) and `.summary.md` (short line); regenerated with `python3 scripts/governance/canon-compile.py --write` into AGENTS.md, CLAUDE.md (`.claude/CLAUDE.md`), `.agent/CODEX.md`, `.agent/GEMINI.md`, `.agent/LOCAL-AGENT.md`, `.agent/WORKFLOW-CANON.md`.
- CODEX.md bytes 24426 -> 24584 (cap 24600).

## Validation Evidence

The baseline was an archive of `origin/main` at `409f5ba265a3534b7fd7740802f3d0e52449c2aa` extracted into a temporary directory, with the two updated test files copied into `scripts/testing/`. The following are verbatim excerpts from the baseline runs.

```console
$ python3 scripts/testing/test-aq-land.py Lanes.test_reviewer_prompt_carries_the_default_severity_rule Lanes.test_reviewer_prompt_explicitly_overrides_repo_rules_on_rollback
FAIL: test_reviewer_prompt_carries_the_default_severity_rule (__main__.Lanes.test_reviewer_prompt_carries_the_default_severity_rule)
FAIL: test_reviewer_prompt_explicitly_overrides_repo_rules_on_rollback (__main__.Lanes.test_reviewer_prompt_explicitly_overrides_repo_rules_on_rollback)
Ran 2 tests in 28.800s
FAILED (failures=2)
```

```console
$ python3 scripts/testing/test-aq-review-request.py
FAIL: test_default_severity_rule_in_prompt: AssertionError()
FAIL: test_rollback_prompt_explicitly_overrides_repo_rules: AssertionError()
4/6 tests passed
```

The following are verbatim excerpts from the updated worktree.

```console
$ python3 scripts/testing/test-aq-land.py
----------------------------------------------------------------------
Ran 178 tests in 154.499s

OK
```

```console
$ env AQ_REVIEW_SEVERITY_GATED=0 python3 scripts/testing/test-aq-land.py Lanes.test_reviewer_prompt_carries_the_default_severity_rule Lanes.test_reviewer_prompt_explicitly_overrides_repo_rules_on_rollback
..
----------------------------------------------------------------------
Ran 2 tests in 30.474s

OK
```

```console
$ python3 scripts/testing/test-aq-review-request.py
PASS: test_default_severity_rule_in_prompt
PASS: test_rollback_prompt_explicitly_overrides_repo_rules
6/6 tests passed
```

```console
$ python3 scripts/testing/test-agent-instruction-parity.py
.......
----------------------------------------------------------------------
Ran 7 tests in 0.136s

OK
```

BasedPyright and Ruff both passed on `scripts/testing/test-aq-land.py` and `scripts/testing/test-aq-review-request.py`. Running both tools directly on the two extensionless Python entry points reported 31 BasedPyright diagnostics and 10 Ruff diagnostics. The same diagnostic sets occur on the pinned `origin/main` baseline.

## Rollback Plan
Set `AQ_REVIEW_SEVERITY_GATED=0` at runtime to restore `REQUEST_CHANGES` for any finding, or revert the PR.

## Residual Risk
Reviewers still classify each finding. Missing or imprecise evidence formatting, citation wording, and non-material PR-body details use `PASS_WITH_FOLLOWUPS` when there are no High or Medium correctness, security, or data-loss defects. False pass or test claims count as High correctness defects. The owner can see `followups.md` after review. Promotion to the backlog is manual.

## Hint Feedback
No aq-hints used for this slice; no feedback to record.
