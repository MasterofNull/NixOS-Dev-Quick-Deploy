# Fresh-Host Deploy Fixes & Model Catalog Refresh (2026-12-23)

Evidence & review brief for multi-host/multi-user deployment fixes validated on `tower` (`tower-ai-dev`, AMD Ryzen 5 5600G, 62 GiB RAM, RX 5500 4 GB VRAM, user `packman`) and independently reviewed on `hyperd`.

## Objective
Harden `nixos-quick-deploy.sh`, core secrets bootstrap, PostgreSQL glibc collation refresh, localhost isolation dynamic GID sync, `llama-cpp` resumable GGUF fetchers, read-only `$HOME` agent caches, and Home Manager font/ZDOTDIR defaults so fresh multi-host deployments succeed cleanly with 0 failed units.

## Workflow/Session IDs
- Source tower commit: `5f6a473c0` (`origin/fix/fresh-host-deploy-and-model-catalog`)
- Clean PR branch: `fix/fresh-host-deploy-clean`
- Independent reviewer lane (Codex): `codex-20261223-011218-ijn9t1`

## Delegation Decision
- **Author lane**: `gemini` (cherry-picked tower fixes cleanly onto `origin/main` and resolved all 5 Codex review findings)
- **Independent reviewer lane**: `codex` (`delegate-to-codex --role review`)

## Commands Executed
- `bash -n nixos-quick-deploy.sh scripts/deploy/p10k-setup-wizard.sh scripts/ai/mcp-github-server`
- `shellcheck -S error nixos-quick-deploy.sh scripts/deploy/p10k-setup-wizard.sh scripts/ai/mcp-github-server`
- `bash scripts/testing/test-quick-deploy-fresh-bootstrap.sh`
- `python3 -m py_compile scripts/governance/manage-secrets.py lib/l4-coord/agents/*.py`
- `nix fmt nix/home/base.nix nix/modules/core/localhost-isolation.nix nix/modules/profiles/ai-dev.nix nix/modules/roles/ai-stack.nix nix/modules/services/execution-cell-runner.nix nix/modules/services/mcp-servers.nix nix/modules/services/switchboard.nix`
- `nix eval --raw path:.#nixosConfigurations.hyperd-ai-dev.config.system.stateVersion`
- `bash scripts/testing/check-harness-first-pr-evidence-gate.sh`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
1. **SOPS secrets bootstrap parity & backfill** (`scripts/governance/manage-secrets.py`, `scripts/ai/mcp-github-server`, `nixos-quick-deploy.sh`):
   - Added 5 missing core secrets (`aq-lease-signing-key`, `aq-grant-signing-key`, `lease-signing-ed25519-private-key`, `c6-scheduler-context-signing-key`, `github_mcp_token`).
   - Hardened manual bootstrap mode so typed `ed25519_hex` signing keys always receive independent 32-byte keys rather than a shared password.
2. **Fresh-host systemd namespace & permission fixes** (`switchboard.nix`, `ai-stack.nix`, `execution-cell-runner.nix`, `mcp-servers.nix`):
   - Declarative `systemd.tmpfiles.rules` for `localAgentStateDir`, `-` optional prefix on `~/.codex`/`~/.gemini`, `-c safe.directory` on mirror sync, and `${mcp.repoPath}` AppArmor read rules.
3. **PostgreSQL glibc collation refresh** (`nix/modules/services/mcp-servers.nix`):
   - `postgresql-setup.preStart` skips cleanly on read-only standbys (`pg_is_in_recovery()`), propagates `psql` enumeration failures, and refreshes mismatched database collations before `ensureDatabases`.
4. **Dynamic GID support in localhost isolation** (`nix/modules/core/localhost-isolation.nix`):
   - Restricts dynamic nftables GID sync strictly to authorized service groups (`ai-stack`, `prometheus`, primary user group) and fails fast on nftables insertion errors.
5. **`llama-cpp` flags, fresh-host model conditions & resumable downloads** (`ai-dev.nix`, `ai-stack.nix`, `nixos-quick-deploy.sh`):
   - Removed invalid/duplicate flags, gated missing GGUFs with `ConditionPathExists`, keyed `.part` filenames to source ref + expected sha256, and discard corrupted partials on SHA256 mismatch.
6. **Dashboard read-only `$HOME` cache fix** (`lib/l4-coord/agents/*.py`), **Nerd Font / ZDOTDIR / MCP baseline** (`nix/home/base.nix`, `scripts/deploy/p10k-setup-wizard.sh`, `nixos-quick-deploy.sh`), and **Model catalog refresh** (`config/model-catalog.yaml` with explicit re-embedding note on `qwen3-embed-0.6b`).
7. **Live tower validation**: `nixos-quick-deploy.sh --host tower --profile ai-dev --skip-model-selection` completed System Switch, Home Switch, and all 6 repo-backed AI service restarts with 0 failed systemd units; `test-quick-deploy-fresh-bootstrap.sh` 6/6 PASS; `shellcheck` 0 errors; `nix eval` PASS.

## Rollback Plan
Revert the merge commit on `main` (`git revert -m 1 <merge-sha>`) and run `nixos-rebuild switch`; all changes are declarative Nix/script/catalog updates with no destructive data migrations.

## Residual Risk
`nftables.service` `ExecStartPost`/`ExecReload` and `postgresql-setup.service` `preStart` are upstream NixOS unit extensions; verify on next `hyperd` and `tower` switch that both units activate cleanly.

## Hint Feedback
- Codex independent review (`codex-20261223-011218-ijn9t1`) caught 5 high/medium multi-host edge cases (over-broad nftables GID set, manual-mode shared Ed25519 key reuse, stale `.part` resume on checksum mismatch, standby PostgreSQL recovery guard, and BGE-M3 vs Qwen3 embedding space wording), all fixed prior to PR submission.
