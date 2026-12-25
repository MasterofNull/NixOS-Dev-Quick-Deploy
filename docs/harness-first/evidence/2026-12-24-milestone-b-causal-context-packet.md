# Harness-First Evidence: Milestone B — Unified Causal Context Packet (`aq-context-packet` v2)

## Objective
Assemble a deterministic, strictly token-bounded (`<= 2000` tokens / `<= 8000` chars) Unified Causal Context Packet (`aq-context-packet` v2) combining Beads task context, bi-temporal MemoryBroker facts, live Tempo traces, and git/CI code ownership across CLI, dispatch, workspace, and dashboard callers, including `/nix/store`-safe `REPO_ROOT` resolution.

## Workflow/Session IDs
- Branch: `feat/milestones-abc-sota-factory` (staged from `feat/milestone-b-causal-context-packet`)
- PR: `#1032`
- Author lane: `gemini`
- Independent reviewer lane: `claude` (`claude-20261224-214533-z4fgfn`, `claude-20261224-220006-q6ad8i`)

## Delegation Decision
- Implemented in isolated worktree `/tmp/wt-milestone-b-causal-context`, integrated and live-verified on the switched host via `/tmp/wt-milestones-abc-live-staging`, and independently reviewed by Claude (`delegate-to-claude --role review --model-tier balanced`) per Rules 17/18.

## Commands Executed
- `python3 scripts/ai/aq-research --mode prior-art --live "causal context packet graph memory coding agents Graphiti Zep lean-ctx"`
- `python3 scripts/testing/test-causal-context-packet.py -v`
- `python3 scripts/testing/test-aq-context-packet.py`
- `python3 scripts/testing/test-aq-skip-check-and-context-quotas.py`
- `python3 scripts/governance/check-python-types.py --staged`
- `bash scripts/governance/tier0.d/check-contracts.sh`
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`
- `bash scripts/governance/tier0.d/check-consumer-sync.sh`
- `nix fmt -- --fail-on-change`

## Validation Evidence
- `python3 scripts/testing/test-causal-context-packet.py -v`: PASS (10/10 tests, including `_resolve_default_repo_root()` rejecting `/nix/store` in favor of `REPO_ROOT` / `cwd` walk-up and `GET /api/observability/causal-packet` resolving `REPO_ROOT` cleanly).
- Live host verification (`aq-context-packet --task ... --json`, `aq-workspace context`, and FastAPI `GET /api/observability/causal-packet`): all 4 sources (`beads`, `code_ownership`, `memory_facts`, `tempo_traces`) reported `ok` within the `<= 2000`-token cap, and traversal probes (`../etc/passwd`) returned HTTP 400 with sanitized error detail.
- `check-python-types.py --staged`: PASS (`basedpyright: 0, ruff: 0`).
- `check-contracts.sh`, `check-ci-test-coverage.sh`, `check-consumer-sync.sh`, `nix fmt -- --fail-on-change`: PASS.

## Rollback Plan
- `git revert` of the PR #1032 squash commit removes `scripts/ai/lib/causal_context.py`, `scripts/testing/test-causal-context-packet.py`, and reverts `scripts/ai/aq-context-packet`, `scripts/ai/lib/dispatch.py`, `scripts/ai/aq-workspace`, `dashboard/backend/api/routes/observability.py`, `nix/modules/core/ouros-branding.nix`, and `config/ci-checks.json`.

## Residual Risk
- Low: `AQ_CAUSAL_CONTEXT_PACKET` in `scripts/ai/lib/dispatch.py` remains opt-in (`0` by default) pending a dedicated activation slice; CLI (`aq-context-packet --task`), `aq-workspace context`, and dashboard `GET /api/observability/causal-packet` are live and fail-open when MemoryBroker or Tempo are offline.

## Hint Feedback
- Live switched-host verification caught `/nix/store` `repo_root` fallback bugs in both `causal_context.py` and `observability.py`; both are now covered by unit regression tests.
