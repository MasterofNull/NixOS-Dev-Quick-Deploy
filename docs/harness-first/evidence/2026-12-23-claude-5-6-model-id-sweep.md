# Evidence: Claude 5.6 Model-ID Sweep Across Orchestrator, Hybrid Coordinator & Role Router

## Objective
Replace all remaining stale `claude-opus-5-5` / `claude-sonnet-5-5` runtime API model IDs with the live-verified `claude-opus-5-6` / `claude-sonnet-5-6` IDs so `remote_agents.py`, `hybrid-coordinator`, and `aq-role-route` match `config/model-coordinator.json` (PR #1002).

## Scope
- `ai-stack/local-orchestrator/remote_agents.py`
- `ai-stack/mcp-servers/hybrid-coordinator/core/config.py`
- `ai-stack/mcp-servers/hybrid-coordinator/core/routing_contract.py`
- `ai-stack/mcp-servers/hybrid-coordinator/knowledge/llm_router.py`
- `ai-stack/mcp-servers/hybrid-coordinator/tests/test_advisor_fallback_chains.py`
- `scripts/ai/aq-role-route`

## Plan
1. Dispatch Claude 5.6 (`claude-sonnet-5-6`, `--role implement --context-profile lean --force-budget`) in isolated worktree `fix/remote-agents-claude-5-6-pins`.
2. Update all 6 files (`12 insertions, 12 deletions`) without touching `config/model-coordinator.json` (owned by PR #1002).
3. Validate with `py_compile`, `pytest` (`8 passed`), and `scripts/governance/tier0-validation-gate.sh --pre-commit`.

## Changes
- Updated 12 lines across the 6 files above from `claude-opus-5-5` / `claude-sonnet-5-5` to `claude-opus-5-6` / `claude-sonnet-5-6`.

## Verification
- Live Claude CLI `2.1.354` probes verified `claude-opus-5-6` (`OK opus-5-6`) and `claude-sonnet-5-6` (`OK sonnet-5-6`) in Wave 20.
- `python3 -m py_compile` on all 6 files -> `COMPILE_OK`.
- `python3 -m pytest -q ai-stack/mcp-servers/hybrid-coordinator/tests/test_advisor_fallback_chains.py` -> `8 passed in 0.31s`.
- `scripts/governance/tier0-validation-gate.sh --pre-commit` passed before commit.

## Live State
- Aligns all runtime routing tables (`hybrid-coordinator`, `local-orchestrator`, `aq-role-route`) with `config/model-coordinator.json` once PR #1002 + this PR merge and services restart on next rebuild.

## Risks and Rollback
- **Risk:** Low — both `claude-opus-5-6` and `claude-sonnet-5-6` were live-probed on this host.
- **Rollback:** `git revert` cleanly restores prior 5.5 IDs.

## Follow-ups
- Renew Claude OAuth before 2026-12-27.
