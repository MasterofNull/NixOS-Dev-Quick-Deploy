# Wave 20 Evidence: Claude 5.6 Qualification & 4-Lane Zero-Token Context Parity

## Objective
Qualify returning Claude 5.6 models (`claude-opus-5-6`, `claude-sonnet-5-6`) via live probe and achieve measured 4-lane parity across Codex, Claude, Gemini, and Local/Qwen for zero-token pre-flight brief linting (`brief_lint.py`), `--context-profile auto|full|lean`, `--print-prompt`, `aq-session-compact --agent gemini`, and `aq-agent-launcher` Gemini token-budget warnings.

## Workflow/Session IDs
- Branch: `feat/wave20-claude-5-6-zero-token-parity` (PR #1002)
- Independent review runs: `claude-20261223-013647-ls1x7p`, `claude-20261223-014644-qbbv7e`, `claude-20261223-020118-kp6e82`, `claude-20261223-020248-od1999`

## Delegation Decision
- Implemented by Gemini orchestrator in isolated worktree `wave20-claude-5-6-zero-token-parity`; independently reviewed by Claude 5.6 (`claude-sonnet-5-6`) per Rules 17/18.

## Commands Executed
- Live Claude CLI `2.1.354` probes for `claude-sonnet-5-6` and `claude-opus-5-6`.
- `bash -n` and `shellcheck -S warning` on `delegate-to-claude`, `delegate-to-gemini`, `delegate-to-local`, `aq-agent-launcher`.
- `python3 -m unittest -v scripts/testing/test-aq-session-compact.py`.
- `python3 scripts/testing/test-work-ledger.py` and `python3 scripts/testing/test-claude-dispatch-payload-safety.py`.
- `scripts/governance/tier0-validation-gate.sh --pre-commit`.

## Validation Evidence
- Live probes: `OK sonnet-5-6`, `OK opus-5-6`.
- `shellcheck -S warning`: 0 warnings.
- `test-aq-session-compact.py`: 7/7 OK.
- `delegate-to-claude` only defaults `model_tier=balanced` when `config/model-coordinator.json` exists (keeps synthetic temp-dir tests passing); `delegate-to-gemini` runs `check_prompt_size` before `brief_lint.py` so oversize prompts fail at `check_prompt_size` before hitting the brief linter; `test-claude-dispatch-payload-safety.py` (2/2 OK) verifies the lean header plus intact inert payload.
- `scripts/governance/tier0-validation-gate.sh --pre-commit`: PASS.

## Rollback Plan
- `git revert` of the PR #1002 squash commit cleanly restores prior wrapper behavior and `config/model-coordinator.json`.

## Residual Risk
- `AQ_BRIEF_LINT=0` / `DELEGATE_BRIEF_LINT=0` opt-outs and `--context-profile full` preserve backwards compatibility for legacy callers.

## Hint Feedback
- `scripts/ai/aq-hints` and `config/harness-first-policy.json` guided required evidence sections and pre-flight lint parity.
