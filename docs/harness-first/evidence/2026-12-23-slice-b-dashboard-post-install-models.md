# Evidence: Slice B Dashboard Post-Install Model Automation & Quick-Deploy Handoff

## Objective
Move multi-GB GGUF model downloads and model hot-swaps out of the OS installer into the post-install AI Command Center Dashboard (`dashboard/backend/api/routes/models.py`, `ai-stack/mcp-servers/hybrid-coordinator/model_registry.py`) backed by `config/model-catalog.yaml` as SSOT, and default `nixos-quick-deploy.sh` to skip mid-install model downloads and direct users to `http://127.0.0.1:8889` (Models panel).

## Workflow/Session IDs
- Orchestrator session: `a7345a84-2cb5-4834-86c0-27122d02df9d`
- Implementer delegation: `claude-20261223-113111-j8tuiy` (Rule 18 failover from Codex quota reset)
- Branch: `feat/dashboard-post-install-models`

## Delegation Decision
- Re-routed to Claude (`claude-20261223-113111-j8tuiy`, `--force-budget`) after Codex hit ChatGPT Pro quota; folded into `live-test-all`, switched live on `hyperd`, and verified via live `:8889/api/models` and `:8889/api/models/active` probes.
- Independent review routed to Gemini (`delegate-to-gemini --role reviewer --mode plan`).

## Commands Executed
- `python3 -m py_compile dashboard/backend/api/routes/models.py ai-stack/mcp-servers/hybrid-coordinator/model_registry.py`
- `ruff check` delta comparison (0 new findings)
- `bash -n nixos-quick-deploy.sh` & `bash scripts/testing/test-quick-deploy-fresh-bootstrap.sh`
- Live probes on `http://127.0.0.1:8889/api/models` and `/api/models/active` + `aq-live-oracle` (9/9 PASS)
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- 0 new ruff findings; `test-quick-deploy-fresh-bootstrap.sh` passes; 13 non-legacy dashboard tests pass.
- Live Dashboard API serves 7 models with `qwen3.6-35b-mtp` active and `aq-live-oracle` 9/9 PASS.

## Rollback Plan
Revert this PR commit and restart `command-center-dashboard-api.service`.

## Residual Risk
Low: Hugging Face repo filenames for fallback small models (`gemma4-e2b`, `qwen3.5-4b`) should be verified against upstream Hugging Face before relying on 1-click download for <16 GB hosts.

## Hint Feedback
Deferring multi-GB GGUF downloads to post-install Dashboard streaming eliminates the #1 fresh-install failure mode.
