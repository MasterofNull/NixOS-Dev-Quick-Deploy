# Evidence: aq-collab-round --shared on Read-Only Codex Reviewer Dispatches

- **Date**: 2026-12-23
- **Slice**: `fix/aq-collab-round-codex-shared`
- **Alert addressed**: `attn-6b8ee1025fac48c2` (`Payload audit: high finding`)

## Objective
Pass `--shared` on read-only Codex reviewer dispatches in `scripts/ai/aq-collab-round` and update its dispatch contract test so `aq-payload-audit` reports zero high findings without creating redundant per-round worktrees.

## Change
- `scripts/ai/aq-collab-round:364`: added `"--shared"` to `delegate-to-codex --role reviewer --mode safe --shared --last-message`.
- **Behavioral effect**: reverses the prior isolated-worktree contract for Codex reviews — `--shared` skips creating a per-round worktree and runs Codex read-only (`-s read-only`) directly against the live checkout (`REPO_ROOT`, or `AQ_DELEGATE_CWD` if set), matching `scripts/ai/lib/rsi_convene.py:252`.
- `scripts/testing/test-aq-collab-round-dispatch-contract.py`: updated contract test (`test_codex_dispatched_shared_safe_reviewer`) to enforce `--shared`, `--mode safe`, `--role reviewer`, and forbid `--mode edit`.

## Verification
- `python3 -m pytest scripts/testing/test-aq-collab-round-dispatch-contract.py` — PASS.
- `python3 scripts/ai/aq-payload-audit --repo .agents/delegation/worktrees/fix-aq-collab-round-codex-shared --json` — **0 `high` findings**.
- Tier 0 `--pre-commit` gate: PASS.
