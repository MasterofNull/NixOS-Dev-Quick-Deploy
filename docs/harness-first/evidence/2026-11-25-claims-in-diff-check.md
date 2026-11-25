# Claims-in-diff check evidence

## Objective
This slice adds `check-claims-in-diff`, which flags commit-body claims that the diff does not change, as advisory output in the aq-land review. It is a follow-up to PR834-PROMPT-EVAL-FIX-NEVER-COMMITTED.

## Workflow/Session IDs
Orchestrator: Simurg@claude/opus-5.5#d1203103. Implementer: Claude Sonnet 5.5.

## Delegation Decision
The bounded mechanical fix (CI invocation and evidence file) was delegated to a headless Claude Haiku 5.5 sub-agent in its own worktree. The checker logic was not changed.

## Commands Executed
- `python3 scripts/testing/test-check-claims-in-diff.py`
- `python3 -m py_compile scripts/ai/aq-land`

## Validation Evidence
The unit test `test-check-claims-in-diff.py` passes. Running the check over `f44c7fb3a` and the last 5 commits on `main` flags nothing.

## Rollback Plan
Revert this commit. The aq-land review path is otherwise unchanged, so reverting only removes the advisory claims output.

## Residual Risk
The check is file-level only. For example, `3dd3956e0` is not flagged because it touched `ai-stack.nix` for another unit.

## Hint Feedback
None.
