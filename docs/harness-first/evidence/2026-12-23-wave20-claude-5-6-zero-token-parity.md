# Wave 20 Evidence — Claude Opus 5.6 / Sonnet 5.6 Promotion & Zero-Token Parity

Date: 2026-12-23
Branch: `feat/wave20-claude-5-6-zero-token-parity`

## Objective
Promote live-verified `claude-opus-5-6` (`flagship_fallback`) and `claude-sonnet-5-6` (`balanced`) in `config/model-coordinator.json` and bring `scripts/ai/delegate-to-claude` to full zero-token efficiency parity with `scripts/ai/delegate-to-codex` (zero-token pre-flight `brief_lint.py`, `--context-profile auto|full|lean`, `--print-prompt`, and Rule 17 default `balanced` tier for implementer dispatches).

## Workflow/Session IDs
- Branch: `feat/wave20-claude-5-6-zero-token-parity`
- Independent reviewer lane: `codex` (dispatched upon PR open)

## Delegation Decision
- **Author lane**: `gemini` in isolated worktree `wave20-claude-5-6-zero-token-parity`
- **Independent reviewer lane**: `codex` (`delegate-to-codex --role review`)

## Commands Executed
- `claude -p "Reply with exactly: OK sonnet-5-6" --model claude-sonnet-5-6 --output-format text`
- `claude -p "Reply with exactly: OK opus-5-6" --model claude-opus-5-6 --output-format text`
- `bash -n scripts/ai/delegate-to-claude`
- `shellcheck -S error scripts/ai/delegate-to-claude`
- `scripts/ai/delegate-to-claude --print-prompt --role review --prompt "Synthetic parity probe"`
- `bash scripts/testing/check-harness-first-pr-evidence-gate.sh`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- Live probes on `Claude Code 2.1.354`: `claude-sonnet-5-6` → `OK sonnet-5-6`; `claude-opus-5-6` → `OK opus-5-6`.
- `delegate-to-claude --print-prompt --role review --prompt "..."` runs zero-token `brief_lint.py` and emits lean-profile header (~95 tokens vs ~2,700 tokens full profile) with `lean-ctx` + AIDB/MemoryBroker (`:8003`) directives.
- `delegate-to-claude` defaults omitted `--model-tier` on `implement`/`rsi` roles to `balanced` (`claude-sonnet-5-6`) per Rule 17.
- `.claude/settings.json` confirmed `mcp__lean-ctx__ctx_edit` hooks intact.

## Rollback Plan
Revert the Wave 20 merge commit (`git revert -m 1 <merge-sha>`) to restore `claude-opus-5-5`/`claude-sonnet-5-5` pins and prior `delegate-to-claude` behavior.

## Residual Risk
Claude CLI OAuth sign-in on `hyperd` expires between 2026-12-27 and 2026-12-30; operator should run `claude auth login` or `claude setup-token` prior to expiry.

## Hint Feedback
- Audited `delegate-to-claude` directly against `delegate-to-codex` (PR #984 `brief_lint.py` + lean context profile) to close the zero-token cache & brief-lint parity gap.
