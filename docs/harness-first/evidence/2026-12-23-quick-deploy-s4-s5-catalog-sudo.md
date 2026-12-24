# Evidence: Quick-Deploy S4+S5 Single-SSOT Model Catalog & Batched Sudo

## Objective
Consolidate model download metadata into `config/model-catalog.yaml` as the single SSOT via `scripts/data/model-catalog-export.py`, add resilient `curl -C -` download resume + SHA256 verification + mode-0600 `curl -K` HF token handling, and batch privileged deploy operations (`install-model`, `facts-perms`, `hwconf-copy`, `nixos-rebuild switch|boot`) into an allowlisted `--run-privileged-batch` helper to reduce repeated `sudo` prompts under `timestamp_timeout=0`.

## Workflow/Session IDs
- Orchestrator session: `a7345a84-2cb5-4834-86c0-27122d02df9d`
- Implementer delegation: `claude-20261223-095607-z1y7dm`
- Branch: `fix/quick-deploy-s4-s5-catalog-sudo`

## Delegation Decision
- Implemented by Claude (`claude-20261223-095607-z1y7dm`, `--force-budget`) in isolated worktree; folded into `live-test-all` and verified live on `hyperd`.
- Independent review routed to Codex.

## Commands Executed
- `bash -n nixos-quick-deploy.sh`
- `python3 -m py_compile scripts/data/model-catalog-export.py`
- `python3 scripts/data/model-catalog-export.py config/model-catalog.yaml`
- `bash scripts/testing/test-quick-deploy-fresh-bootstrap.sh`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- `model-catalog-export.py config/model-catalog.yaml` exports all active models (`qwen3.6-35b-mtp`, `qwen3.6-35b-mtp-q5`, `gemma4-26b-a4b`, `gemma4-e4b`, `gpt-oss-20b`, etc.) cleanly with optional SHA256 hashes.
- `test-quick-deploy-fresh-bootstrap.sh`: all checks pass in `live-test-all`.
- Allowlisted `--run-privileged-batch` validates paths, owner names, and flake refs by regex before executing.

## Rollback Plan
Revert this PR commit. Existing deployed hosts and `/var/lib/llama-cpp/models` are unaffected.

## Residual Risk
Low: a few infrequent privileged calls (`disko`, `sbctl`, `systemctl`, old-model cleanup) remain separate `run_privileged` invocations rather than inside the main batch.

## Hint Feedback
Separating S4+S5 cleanly from S1+S2 kept the catalog SSOT and sudo batching diffs focused and easy to verify.
