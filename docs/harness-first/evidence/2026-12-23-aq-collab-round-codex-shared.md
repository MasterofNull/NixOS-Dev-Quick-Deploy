# Evidence: aq-collab-round --shared on Read-Only Codex Reviewer Dispatches

- **Date**: 2026-12-23
- **Slice**: `fix/aq-collab-round-codex-shared`
- **Alert addressed**: `attn-6b8ee1025fac48c2` (`Payload audit: high finding`)

## Change
- `scripts/ai/aq-collab-round:364`: added `"--shared"` to `delegate-to-codex --role reviewer --mode safe --shared --last-message` so multi-round read-only Codex reviews reuse the shared worktree instead of creating redundant per-round worktrees.

## Live Verification on `hyperd`
- Executed `python3 scripts/ai/aq-payload-audit --repo .agents/delegation/worktrees/fix-aq-collab-round-codex-shared --json` → **0 `high` findings**.
- Tier 0 `--pre-commit` gate: PASS.
