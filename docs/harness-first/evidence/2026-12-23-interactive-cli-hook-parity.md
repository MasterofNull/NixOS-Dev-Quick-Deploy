# Evidence: Interactive CLI SessionStart Hook Parity & Repo-Boundary Guard

## Objective
Bring interactive Claude Code (`~/.claude/settings.json`) and Gemini CLI (`~/.gemini/settings.json`) to `SessionStart` hook parity with Codex in `nix/home/base.nix`, add a fail-closed repo-boundary guard to `scripts/ai/aq-hook-session-start` so global hooks never write `.agent/` or `.agents/` into unrelated repositories, and add `--format gemini` JSON output (`hookSpecificOutput.additionalContext`) for Gemini CLI.

## Workflow/Session IDs
- Branch: `feat/interactive-cli-hook-parity` (PR #1007)
- Implementation runs: `claude-20261223-085658-0p0ycv`, `claude-20261223-085857-ws4fvt`

## Delegation Decision
- Implemented by Claude 5.6 (`claude-sonnet-5-6`, `--role implement --context-profile lean`) in isolated worktree `feat/interactive-cli-hook-parity`; queued for independent Codex (`gpt-6.2-sol`) review per Rules 17/18.

## Commands Executed
- `python3 -m py_compile scripts/testing/test-aq-hook-session-start.py`
- `ruff check scripts/testing/test-aq-hook-session-start.py`
- `python3 scripts/testing/test-aq-hook-session-start.py`
- `python3 scripts/testing/test-auto-session-start.py`
- `python3 scripts/testing/test-session-rule-enforcement.py`
- `python3 scripts/testing/test-persona-fact-files.py`
- `nix-instantiate --parse nix/home/base.nix`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- `test-aq-hook-session-start.py`: 3/3 OK (`ruff`: 0 warnings).
- `test-auto-session-start.py`: 13/13 OK.
- `test-session-rule-enforcement.py`: 35/35 OK.
- `test-persona-fact-files.py`: 50/50 OK.
- `test-agent-surface-parity`: PASS.
- `nix-instantiate --parse nix/home/base.nix`: PASS.
- `tier0-validation-gate.sh --pre-commit`: PASS.
- Addressed Codex review (`codex-20261223-090944-fcmhbo`): `aq-hook-session-start` now requires BOTH `.agent/WORKFLOW-CANON.md` and `scripts/ai/aq-session-start` at the same root (4/4 tests OK), and `nix/home/base.nix` validates Claude & Gemini JSON settings with `jq -se 'length == 1 and (.[0] | type == "object")'`.

## Rollback Plan
- `git revert` of PR #1007 squash commit cleanly restores prior `nix/home/base.nix` hook reconciliation and `aq-hook-session-start` behavior.

## Residual Risk
- `nix/home/base.nix` activates on next `home-manager switch`. Live Gemini CLI hook injection and duplicate-run deduplication with project-level `.claude/settings.json` will be verified post-switch.

## Hint Feedback
- `config/harness-first-policy.json` required evidence sections applied.
