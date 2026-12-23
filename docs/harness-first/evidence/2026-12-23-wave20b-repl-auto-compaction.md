# Wave 20b Evidence: Shared Auto-Compaction for aq-workspace Direct REPLs

## Objective
Eliminate unbounded conversation history growth in interactive `aq-workspace` REPLs (`aq-agent-window` and `aq-coordinator-repl`) by enforcing the canonical 25-turn / 50k-token auto-compaction budget. (`scripts/ai/aq-chat` remains frozen under the L2B golden manifest until milestone B1 unfreeze.)

## Scope
- `scripts/ai/lib/repl_compaction.py` — zero-dependency deterministic sliding-window compactor (`estimate_tokens`, `compact_messages`).
- `scripts/ai/aq-agent-window` — invoke `compact_messages` after each turn and emit HUD notice when compaction fires.
- `scripts/ai/aq-coordinator-repl` — invoke `compact_messages` after each turn and emit HUD notice when compaction fires.
- `scripts/testing/test-repl-compaction.py` & `config/ci-checks.json` — unit test suite registered in CI manifest.

## Plan
1. Implement `scripts/ai/lib/repl_compaction.py` preserving leading system messages and summarizing evicted user topics within a 1200-char cap.
2. Wire `compact_messages` into `aq-chat`, `aq-agent-window`, and `aq-coordinator-repl`.
3. Add unit tests in `scripts/testing/test-repl-compaction.py`.
4. Validate with `py_compile`, `unittest`, and `scripts/governance/tier0-validation-gate.sh --pre-commit`.

## Changes
- Added `scripts/ai/lib/repl_compaction.py`.
- Updated `scripts/ai/aq-agent-window` and `scripts/ai/aq-coordinator-repl` to compact conversation history automatically once >25 turns or >50,000 estimated tokens are reached.
- Added `scripts/testing/test-repl-compaction.py` (4 unit tests) and registered it in `config/ci-checks.json`.

## Verification
- `python3 -m py_compile scripts/ai/lib/repl_compaction.py scripts/ai/aq-chat scripts/ai/aq-agent-window scripts/ai/aq-coordinator-repl scripts/testing/test-repl-compaction.py`.
- `python3 -m unittest -v scripts/testing/test-repl-compaction.py` (`4/4` pass).
- `scripts/governance/tier0-validation-gate.sh --pre-commit` passed before commit.

## Live State
- Both non-frozen `aq-workspace` REPLs (`aq-workspace agent <model>` via `aq-agent-window`, `aq-workspace coordinator` via `aq-coordinator-repl`) now enforce the same 25-turn / 50k-token ceiling as the native CLI lanes (`claude`, `codex`, `gemini`). (`aq-chat` remains L2B golden-manifest frozen until milestone B1.)
- Addressed Codex review (`codex-20261223-015211-0277b8`): summary emitted with `assistant` role (never `system`), leading `system` prompts preserved verbatim regardless of prefix, pair-wise trimming prevents orphan assistant messages, hard truncation enforces `max_tokens - reserved_tokens`, and pre-send compaction accounts for system + incoming prompt tokens.

## Risks and Rollback
- **Risk:** Summarizing or truncating evicted turns drops older verbatim history once a chat exceeds 25 turns or the 50k estimated token budget.
- **Mitigation:** Leading system prompts remain verbatim; recent turns are retained up to the remaining `max_tokens - reserved_tokens` budget (or dropped cleanly when `reserved_tokens` exhausts the budget).
- **Rollback:** `git revert` cleanly restores prior unbounded append behavior.

## Follow-ups
- Wire `compact_messages` into `scripts/ai/aq-chat` once its L2B golden-manifest pin is unfrozen in milestone B1.
- Optional: add an interactive `/compact` slash command in `aq-agent-window` / `aq-coordinator-repl` that calls `compact_messages(..., max_turns=0)` on demand.
