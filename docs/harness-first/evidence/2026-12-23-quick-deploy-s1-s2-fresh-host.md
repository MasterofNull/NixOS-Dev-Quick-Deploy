# Evidence: Quick-Deploy S1 + S2 Fresh-Host Model Selection, Re-Exec Fix & Arbitrary `--user` Bootstrap

## Objective
Fix fresh-host `ai-dev` deployments via `nixos-quick-deploy.sh` so arbitrary `--host <name> --user <username> --profile ai-dev` runs succeed end-to-end: run host discovery/scaffolding before model selection, use RAM-aware latest model defaults (`qwen3.6-35b-mtp` / `gemma4-e4b`), fix the line 3070 `$0` re-exec crash under `nix shell`, wire `--user` through `manage-secrets.py` with isolated per-user SOPS/Age paths, prompt for target user password after account creation, and assign scaffold ownership cleanly under `sudo`.

## Workflow/Session IDs
- Orchestrator session: `a7345a84-2cb5-4834-86c0-27122d02df9d`
- Implementer delegations: `claude-20261223-091421-sqpfvb` (S1) + `codex-20261223-093139-mb71l6` (S2)
- Branch: `fix/quick-deploy-s1-fresh-host-models`

## Delegation Decision
- S1 implemented by Claude (`claude-20261223-091421-sqpfvb`, `--force-budget`); S2 implemented by Codex (`codex-20261223-093139-mb71l6`) after live testing in `live-test-all` caught the line 3070 `$0` re-exec crash. Combined into one cohesive PR because both slices touch `nixos-quick-deploy.sh` and `test-quick-deploy-fresh-bootstrap.sh`.
- Independent review routed to Claude/Codex reviewer lane.

## Commands Executed
- `bash -n nixos-quick-deploy.sh`
- `python3 -m py_compile scripts/governance/manage-secrets.py`
- `nix-instantiate --parse nix/modules/profiles/ai-dev.nix`
- `bash scripts/testing/test-quick-deploy-fresh-bootstrap.sh`
- Live tests in `live-test-all`: `bash nixos-quick-deploy.sh --help`, `python3 scripts/governance/manage-secrets.py --user alice paths`, `nix eval --raw .#nixosConfigurations.hyperd-ai-dev.config.mySystem.aiStack.llamaCpp.activeModel`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- `bash -n`, `py_compile`, and `nix-instantiate --parse` all passed.
- `test-quick-deploy-fresh-bootstrap.sh`: all 9 checks pass (syntax, NIX_CONFIG, missing-tool bootstrap args, fresh host scaffold, HM SSOT, discovery before model selection, AI override env export, arbitrary-user secrets path resolution).
- Live `bash nixos-quick-deploy.sh --help` re-execs cleanly without the line 3070 crash.
- Live `manage-secrets.py --user alice paths` isolates `alice` under `users/alice/secrets/...` and `users/alice/age/keys.txt`.
- `hyperd-ai-dev` retains `qwen3.6-35b-mtp` and passes `aq-qa 0` 210/210 (0 failed).

## Rollback Plan
Revert this PR commit. No existing host facts or live secrets are modified.

## Residual Risk
Low: interactive password prompt on a brand-new bare-metal host has been verified via script/unit contract rather than a fresh bare-metal install (covered in Track B ISO VM verification).

## Hint Feedback
Combining S1 and S2 after live-testing them together in `live-test-all` eliminated cross-PR merge conflicts on `nixos-quick-deploy.sh`.
