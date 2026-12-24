# Sprawl & Hygiene Consolidation Wave — Evidence

Date: 2026-12-24
Branch: `feat/sprawl-hygiene-consolidation`
Author-lane: `gemini`

## Objective

Eliminate imperative `home-manager switch` VSCodium marketplace timeouts, add a fail-closed git worktree & merged-branch garbage collector with an idle-priority weekly systemd timer, and bound `/var/lib/aq-oncalld` disk growth (previously 344 MiB).

## Workflow/Session IDs

- Branch: `feat/sprawl-hygiene-consolidation`
- PR: `#1031`
- Independent reviewer runs (Claude): `claude-20261224-111557-xj7seo` (`REQUEST_CHANGES`), `claude-20261224-112130-d7sfxp` (`PASS_WITH_FOLLOWUPS`), `claude-20261224-112402-p369fb` (`PASS_WITH_FOLLOWUPS`)

## Delegation Decision

- Implemented in isolated worktree `/tmp/wt-sprawl-hygiene-consolidation` branched from `origin/main` (`Author-lane: gemini`).
- Independent security/correctness review delegated to Claude (`delegate-to-claude --role review --model-tier balanced`).

## Commands Executed

1. `nix eval --impure` checking `pkgs.vscode-extensions.{ms-python.debugpy,ms-toolsai.jupyter*}` availability in pinned `nixpkgs`.
2. `python3 scripts/testing/test-sprawl-hygiene.py -v`
3. `ruff check scripts/ai/aq-worktree-gc scripts/testing/test-sprawl-hygiene.py`
4. `scripts/governance/check-python-types.py --staged`
5. `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`
6. `bash scripts/governance/tier0.d/check-consumer-sync.sh`
7. `bash scripts/governance/tier0.d/check-activation-manifest.sh`
8. `bash scripts/governance/tier0.d/check-suspend-resume-contract.sh`
9. `scripts/testing/check-harness-first-static-gates.sh`
10. `nix fmt -- --fail-on-change`
11. `nix eval --raw "path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath"`
12. `nix eval --raw "path:${PWD}#homeConfigurations.hyperd-hyperd.activationPackage.drvPath"`

## Validation Evidence

- **Declarative VSCodium Extensions (`nix/home/base.nix`)**: Promoted `ms-python.debugpy`, `ms-toolsai.jupyter`, `ms-toolsai.jupyter-keymap`, and `ms-toolsai.jupyter-renderers` to declarative `vsExt` entries; deduplicated `continueVersion = "1.3.38"`; made local Continue VSIX install idempotent; gated optional Open VSX marketplace extensions behind `AQ_VSCODIUM_INSTALL_MARKETPLACE=1`.
- **Safe `aq-worktree-gc` CLI & Weekly Idle Timer (`scripts/ai/aq-worktree-gc`, `nix/modules/core/ouros-branding.nix`, `nix/modules/roles/ai-stack.nix`)**: Fail-closed GC (`--dry-run` default, `--apply`, `--max-age-days 7`, `--json`). Protects primary checkout, `main`/`master`/`live-test-all`, `/tmp/` and `TMPDIR`, locked/prunable worktrees, dirty worktrees, non-cache gitignored files (e.g. `.env`), unmerged worktrees, and recent worktrees. Detects merged worktrees/branches via ancestry, `git cherry` + multi-commit squash-merge patch-id equivalence, and `gh pr list --state merged --json headRefName,headRefOid` (requiring `headRefOid` equality/ancestry). Packaged in `ouros-branding.nix` and wired as weekly idle-priority `ai-worktree-gc.timer` (`CPUSchedulingPolicy=idle`, `IOSchedulingClass=idle`, `Nice=19`).
- **Bounded Retention for `aq-oncalld` (`scripts/ai/lib/oncalld_engine.py`, `nix/modules/services/oncalld.nix`)**: Added `enforce_oncalld_retention` (14d / 50 MiB soft cap, `zstd` archival via `archive_old_journals_zstd`, stale/oversized inactive worktree pruning preserving active DB claims, fail-closed skip when SQLite is in volatile `:memory:` fallback mode, SQLite terminal row pruning + `PRAGMA wal_checkpoint(TRUNCATE)`, and `systemd.tmpfiles.rules` age rule restricted strictly to `${cfg.stateDir}/archive`).
- **Test & Gate Results**: `test-sprawl-hygiene.py` (3/3 PASS), `check-python-types.py --staged` (PASS), `tier0.d/check-ci-test-coverage.sh` (PASS), `tier0.d/check-consumer-sync.sh` (PASS), `tier0.d/check-activation-manifest.sh` (PASS), `tier0.d/check-suspend-resume-contract.sh` (PASS), `check-harness-first-static-gates.sh` (PASS), `nix fmt -- --fail-on-change` (PASS), NixOS + Home Manager `nix eval` (PASS).

## Rollback Plan

Revert the squash commit on `main` (`git revert <merge-sha>`) and run `nixos-quick-deploy.sh` / `home-manager switch`. No destructive migrations or irreversible schema changes are introduced.

## Residual Risk

- `ai-worktree-gc.timer` runs weekly with `--apply --max-age-days 7` as `primaryUser`; mitigated by fail-closed checks (cleanliness including non-cache ignored files, `headRefOid`-verified merge proof, `/tmp` + `TMPDIR` protection, protected branches).
- Activation of the new systemd timer and updated `oncalld` service unit requires the next owner `nixos-rebuild switch` + `home-manager switch`.

## Hint Feedback

- No harness hint regressions observed; `aq-worktree-gc` squash-merge detection (`git cherry` + `commit-tree` + `gh headRefOid`) directly addresses squash-merged PR worktree accumulation observed during live GC passes.
