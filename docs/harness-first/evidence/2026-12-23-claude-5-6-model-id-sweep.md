# Evidence: Claude 5.6 Model-ID Sweep Across Orchestrator, Hybrid Coordinator & Role Router

## Objective
Replace all remaining stale `claude-opus-5-5` / `claude-sonnet-5-5` runtime API model IDs with the live-verified `claude-opus-5-6` / `claude-sonnet-5-6` IDs across `remote_agents.py`, `hybrid-coordinator`, and `aq-role-route` so they align with `config/model-coordinator.json` (PR #1002).

## Workflow/Session IDs
- Branch: `fix/remote-agents-claude-5-6-pins` (PR #1005)
- Implementation runs: `claude-20261223-020129-5jj4xf`, `claude-20261223-020432-pjln12`
- Independent review run: `codex-20261223-021044-g1a093`

## Delegation Decision
- Implemented by Claude 5.6 (`claude-sonnet-5-6`, `--role implement --context-profile lean`) in isolated worktree; independently reviewed by Codex (`gpt-6.2-sol`) per Rules 17/18.

## Commands Executed
- `python3 -m py_compile` across all 6 modified Python/CLI files.
- `python3 -m pytest -q ai-stack/mcp-servers/hybrid-coordinator/tests/test_advisor_fallback_chains.py`.
- `scripts/governance/tier0-validation-gate.sh --pre-commit`.

## Validation Evidence
- Live Claude CLI `2.1.354` probes verified `claude-opus-5-6` (`OK opus-5-6`) and `claude-sonnet-5-6` (`OK sonnet-5-6`).
- `py_compile`: `COMPILE_OK` on all 6 files; `test_advisor_fallback_chains.py`: `8 passed in 0.31s`.
- `tier0-validation-gate.sh --pre-commit`: 82/82 PASS.

## Rollback Plan
- `git revert` of PR #1005 squash commit cleanly restores the prior 5.5 model IDs.

## Residual Risk
- Low: environment overrides and fallback ordering are unchanged; Claude OAuth expires 2026-12-27 to 2026-12-30 and must be renewed before then.

## Hint Feedback
- `config/harness-first-policy.json` required evidence sections applied.
