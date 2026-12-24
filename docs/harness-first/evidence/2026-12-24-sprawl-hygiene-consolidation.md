# Sprawl & Hygiene Consolidation Wave — Evidence

Date: 2026-12-24
Branch: `feat/sprawl-hygiene-consolidation`
Author-lane: `gemini`

## Summary of Changes

1. **Declarative VSCodium Extensions (`nix/home/base.nix`)**:
   - Promoted `ms-python.debugpy`, `ms-toolsai.jupyter`, `ms-toolsai.jupyter-keymap`, and `ms-toolsai.jupyter-renderers` from imperative `codium --install-extension` activation loops to declarative `pkgs.vscode-extensions.*` (`vsExt`) entries (verified available in pinned `nixpkgs`).
   - Made local store VSIX install of `continue.continue` idempotent (skips when already installed) and gated optional Open VSX marketplace extensions (`qwenlm.qwen-code-vscode-ide-companion`) behind explicit opt-in `AQ_VSCODIUM_INSTALL_MARKETPLACE=1` so `home-manager switch` never blocks or times out on network marketplace calls.

2. **Safe `aq-worktree-gc` CLI & Weekly Idle Timer (`scripts/ai/aq-worktree-gc`, `nix/modules/core/ouros-branding.nix`, `nix/modules/roles/ai-stack.nix`)**:
   - Added `scripts/ai/aq-worktree-gc` (`--dry-run` default, `--apply`, `--max-age-days 7`, `--json`).
   - Enforces fail-closed safety: never removes primary checkout, protected branches (`main`, `master`, `live-test-all`), active `/tmp/` (and `TMPDIR`) worktrees, locked worktrees, dirty worktrees (including non-cache gitignored files such as `.env`), unmerged worktrees, or recent worktrees. Detects merged worktrees/branches via `git merge-base --is-ancestor`, `git cherry` (per-commit & multi-commit squash-merge patch-id equivalence), and `gh pr list --state merged --json headRefName,headRefOid` (requiring `headRefOid` equality/ancestry so reused branch names with new commits are never deleted; graceful fallback when offline). Uses safe `git worktree remove` and `git branch -d` (`-D` only after explicit squash/PR `headRefOid` merge proof).
   - Packaged `aq-worktree-gc` in `nix/modules/core/ouros-branding.nix`.
   - Wired idle-priority (`CPUSchedulingPolicy=idle`, `IOSchedulingClass=idle`, `Nice=19`) weekly `ai-worktree-gc.timer` + `ai-worktree-gc.service` running as `primaryUser` in `nix/modules/roles/ai-stack.nix`.

3. **Bounded Retention for `aq-oncalld` (`scripts/ai/lib/oncalld_engine.py`, `nix/modules/services/oncalld.nix`)**:
   - Added `enforce_oncalld_retention` (and periodic `OnCallDaemonEngine.enforce_retention`) with configurable `retentionDays` (default `14`) and `maxStateMiB` (default `50`).
   - Reuses `archive_old_journals_zstd` for verified `zstd` archival of old `*.jsonl` files, prunes stale/oversized inactive worktrees while preserving active claim worktrees (failing closed without pruning when SQLite is in volatile `:memory:` fallback mode), prunes old terminal SQLite rows + `PRAGMA wal_checkpoint(TRUNCATE)`, and limits `systemd.tmpfiles.rules` age cleanup strictly to `/var/lib/aq-oncalld/archive` (never blind-deleting `worktrees/`).

4. **Tests & CI Coverage (`scripts/testing/test-sprawl-hygiene.py`, `config/ci-checks.json`)**:
   - Added unit tests exercising `aq-worktree-gc` (`--dry-run` and `--apply`) on a synthetic git repository and `enforce_oncalld_retention` across worktrees, `zstd` archives, and SQLite rows.
   - Registered `scripts/testing/test-sprawl-hygiene.py` in `config/ci-checks.json`.

## Verification Commands & Results

- `python3 scripts/testing/test-sprawl-hygiene.py` — PASS
- `nix fmt -- --fail-on-change` — PASS
- `scripts/governance/check-ci-test-coverage.sh` — PASS
- `scripts/governance/check-consumer-sync.sh` — PASS
- `nix eval --raw "path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath"` — PASS
- `nix eval --raw "path:${PWD}#homeConfigurations.hyperd-hyperd.activationPackage.drvPath"` — PASS
