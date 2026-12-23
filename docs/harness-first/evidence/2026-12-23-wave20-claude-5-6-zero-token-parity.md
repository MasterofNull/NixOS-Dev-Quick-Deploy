# Wave 20 Evidence: Claude 5.6 Qualification & 4-Lane Zero-Token Context Parity

## Objective
Qualify returning Claude 5.6 models (`claude-opus-5-6`, `claude-sonnet-5-6`) via live probe and achieve measured 4-lane parity across Codex, Claude, Gemini, and Local/Qwen for zero-token pre-flight brief linting (`brief_lint.py`), `--context-profile auto|full|lean`, `--print-prompt`, and `aq-session-compact` transcript diagnostics.

## Scope
- `config/model-coordinator.json` — promote `flagship_fallback` to `claude-opus-5-6` and `balanced` to `claude-sonnet-5-6`.
- `scripts/ai/delegate-to-claude` — wire `brief_lint.py`, `--context-profile auto|full|lean`, `--print-prompt`, and Rule 17 `balanced` default for `implement`/`rsi`.
- `scripts/ai/delegate-to-gemini` — wire `brief_lint.py`, `--context-profile auto|full|lean`, and `--print-prompt`.
- `scripts/ai/delegate-to-local` — wire `brief_lint.py`, `--context-profile auto|full|lean`, and `--print-prompt`.
- `scripts/ai/aq-session-compact` & `scripts/testing/test-aq-session-compact.py` — add `--agent gemini` transcript scanner (`~/.gemini/antigravity-cli/brain/*/.system_generated/logs/transcript.jsonl` and `~/.gemini/tmp/*/chats/*.json`) with unit test coverage.

## Plan
1. Live-probe `claude-sonnet-5-6` and `claude-opus-5-6` via Claude CLI `2.1.354`.
2. Update `config/model-coordinator.json` tier mappings.
3. Wire uniform zero-token `brief_lint.py` + `--context-profile auto|full|lean` + `--print-prompt` across `delegate-to-claude`, `delegate-to-gemini`, and `delegate-to-local` (matching `delegate-to-codex`).
4. Extend `aq-session-compact` with `scan_gemini()` and regression tests.
5. Validate syntax, unit tests, `--print-prompt` parity probes, and Tier 0 pre-commit gate.

## Changes
- `config/model-coordinator.json`: promoted `claude-opus-5-6` (`flagship_fallback`) and `claude-sonnet-5-6` (`balanced`).
- `scripts/ai/delegate-to-claude`: added `resolve_context_profile`, `build_claude_prompt`, `--context-profile`, `--print-prompt`, `brief_lint.py` pre-flight check, and Rule 17 balanced default.
- `scripts/ai/delegate-to-gemini`: added `resolve_context_profile`, `build_gemini_prompt`, `--context-profile`, `--print-prompt`, and `brief_lint.py` pre-flight check.
- `scripts/ai/delegate-to-local`: added `resolve_context_profile`, `--context-profile`, `--print-prompt`, `AQ_CONTEXT_PROFILE` export, and `brief_lint.py` pre-flight check.
- `scripts/ai/aq-session-compact`: added `scan_gemini()` and `--agent gemini` option.
- `scripts/testing/test-aq-session-compact.py`: added `test_scan_gemini_reports_oversized_transcripts`.

## Verification
- Live Claude CLI probes: `claude-sonnet-5-6` -> `OK sonnet-5-6`; `claude-opus-5-6` -> `OK opus-5-6`.
- `bash -n scripts/ai/delegate-to-claude scripts/ai/delegate-to-gemini scripts/ai/delegate-to-local`.
- `python3 -m py_compile scripts/ai/aq-session-compact scripts/testing/test-aq-session-compact.py`.
- `python3 -m unittest scripts/testing/test-aq-session-compact.py`.
- `--print-prompt --context-profile lean` verified across `delegate-to-claude`, `delegate-to-gemini`, and `delegate-to-local`.
- `scripts/governance/tier0-validation-gate.sh --pre-commit` passed before commit.
- Addressed Claude 5.6 (`claude-20261223-013647-ls1x7p` + `claude-20261223-014644-qbbv7e`) review findings: `delegate-to-gemini` never auto-downgrades write modes to `lean` (keeps full constraints + no-commit in lean header), `delegate-to-local` preserves explicit `HARNESS_GROUNDING_FILE` overrides and keeps `auto` on `lean` (micro grounding) unless `--context-profile full` is explicit, `AQ_BRIEF_LINT` opt-out + `full-auto` lint mode match Codex, `aq-agent-launcher` parses `tmp/chats/*.json` session IDs, and `test-aq-session-compact.py` covers `tmp/chats` and symlinks (`7/7` pass).

## Live State
- Local host (`hyperd`) already runs `lean-ctx` hooks/MCP across interactive Claude, Codex, Gemini CLI, and Antigravity CLI, plus Redis `EmbeddingCache` + `SemanticCache` in `ai-hybrid-coordinator`.
- All 4 headless delegators (`delegate-to-codex`, `delegate-to-claude`, `delegate-to-gemini`, `delegate-to-local`) and `aq-collab-round` (which dispatches them with `--role reviewer`) now share zero-token brief lint and lean context profile resolution.

## Risks and Rollback
- **Risk:** Strict `brief_lint.py` could block a legacy caller passing an unconventional prompt.
- **Mitigation:** `DELEGATE_BRIEF_LINT=0` opt-out and `--context-profile full` override preserve backwards compatibility.
- **Rollback:** `git revert` of the Wave 20 squash commit cleanly restores prior wrapper behavior.

## Follow-ups
- Renew Claude OAuth token (`claude auth login`) before 2026-12-27.
- Optionally add `lean-ctx` to `~/.claude/settings.json` `mcpServers` (currently wired via all 7 lifecycle hooks) and add `aq-hook-session-start` / `aq-rsi-hook` parity to interactive Claude & Gemini CLI hooks in a dedicated Nix Home Manager slice.
