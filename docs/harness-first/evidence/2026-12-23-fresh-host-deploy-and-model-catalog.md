# Fresh-Host Deploy Fixes & Model Catalog Refresh (2026-12-23)

Evidence & review brief for multi-host/multi-user deployment fixes validated on `tower` (`tower-ai-dev`, AMD Ryzen 5 5600G, 62 GiB RAM, RX 5500 4 GB VRAM, user `packman`).

## Summary of Root-Cause Fixes

1. **SOPS secrets bootstrap parity & backfill** (`scripts/governance/manage-secrets.py`, `scripts/ai/mcp-github-server`, `nixos-quick-deploy.sh`):
   - Added the 5 missing core secrets required by `nix/modules/core/secrets.nix` (`aq-lease-signing-key`, `aq-grant-signing-key`, `lease-signing-ed25519-private-key`, `c6-scheduler-context-signing-key`, `github_mcp_token`) plus `ed25519_hex` and `placeholder` secret generators.
   - Updated `mcp-github-server` to treat `UNSET_OPTIONAL_SECRET` as unset so `gh auth token` fallback remains intact.
   - Updated `nixos-quick-deploy.sh` to check `core_ready` via `manage-secrets.sh status` and non-destructively backfill missing core keys even when `secrets.enable = true` is already set.

2. **Fresh-host systemd namespace & permission fixes** (`nix/modules/services/switchboard.nix`, `nix/modules/roles/ai-stack.nix`, `nix/modules/services/execution-cell-runner.nix`, `nix/modules/services/mcp-servers.nix`):
   - Added declarative `systemd.tmpfiles.rules` in `switchboard.nix` using `users.users.${cfg.primaryUser}.home` so `localAgentStateDir` exists before `ai-switchboard.service` starts (`226/NAMESPACE`).
   - Added systemd `-` optional-path prefix to `~/.codex` and `~/.gemini` in `ai-prsi-rsi-dispatch.service` `ReadWritePaths`.
   - Passed `-c safe.directory=$SOURCE` and `-c safe.directory=$SOURCE/.git` in `execution-cell-runner.nix` `mirrorSyncScript`.
   - Added `${mcp.repoPath}/** r,` and `${mcp.repoPath}/ r,` to the `command-center-dashboard-api` AppArmor profile.

3. **PostgreSQL glibc collation refresh** (`nix/modules/services/mcp-servers.nix`):
   - Added `systemd.services.postgresql-setup.preStart` to dynamically `REINDEX DATABASE` and `ALTER DATABASE ... REFRESH COLLATION VERSION` for any database whose collation version mismatches glibc before `ensureDatabases` runs (fixes `2.42 -> 2.44` upgrades and `ai-artex.service` role creation).

4. **Dynamic GID support in localhost isolation** (`nix/modules/core/localhost-isolation.nix`):
   - Switched `ai_localhost_isolation` to a named nftables set (`@allowed_service_gids`) and added `ExecStartPost` + `ExecReload` on `nftables.service` to populate live `/etc/group` GIDs (`ai-stack`, `prometheus`, `postgres`, `redis`, `qdrant`, `llama`, primary user group). Works on both fresh hosts and existing hosts with dynamic GIDs.

5. **`llama-cpp` flags, fresh-host model conditions & resumable downloads** (`nix/modules/profiles/ai-dev.nix`, `nix/modules/roles/ai-stack.nix`, `nixos-quick-deploy.sh`):
   - Removed invalid `--prompt-cache-capacity 3` and duplicate `--flash-attn` / `--cache-type-{k,v}` from `ai-dev.nix`.
   - Added `unitConfig.ConditionPathExists` to `llama-cpp.service` and `llama-cpp-embed.service`, and auto-start after post-switch model download in `nixos-quick-deploy.sh`.
   - Switched `llama-model-fetch` and `llama-embed-model-fetch` to deterministic `$model.part` + `--http1.1 --continue-at - --retry 10 --retry-all-errors --speed-limit 10240 --speed-time 120` to prevent `curl` exit 92 (`CURLE_HTTP2_STREAM`) from discarding multi-GB downloads.

6. **Dashboard read-only `$HOME` cache fix** (`lib/l4-coord/agents/*.py`):
   - Updated all 6 agent coordination modules to respect `XDG_CACHE_HOME` instead of hardcoding `Path.home() / ".cache" / "ai-harness"`.

7. **Home Manager Nerd Font & Powerlevel10k ZDOTDIR fixes + fresh-host MCP baseline** (`nix/home/base.nix`, `scripts/deploy/p10k-setup-wizard.sh`, `nixos-quick-deploy.sh`):
   - Set VSCodium `terminal.integrated.fontFamily = "MesloLGS Nerd Font Mono"` and updated `scripts/deploy/p10k-setup-wizard.sh` from stale `"MesloLGS NF"` to `"MesloLGS Nerd Font Mono"`.
   - Updated `base.nix` p10k checks/sourcing to use `${ZDOTDIR:-$HOME}/.p10k.zsh` (falling back to `$HOME/.p10k.zsh`).
   - Added first-time `/var/lib/nixos-ai-stack/mcp-source-baseline.sha256` initialization in `nixos-quick-deploy.sh`.

8. **Model catalog refresh** (`nixos-quick-deploy.sh`, `nix/modules/roles/ai-stack.nix`, `config/model-catalog.yaml`):
   - Added verified HuggingFace GGUF entries: `qwen3.5-4b`, `qwen3.5-9b`, `gpt-oss-20b`, `gemma4-26b-a4b`, `qwen3-coder-30b-a3b`, `glm-4.7-flash`, `nemotron-3-nano-30b`, `qwen3-embed-0.6b`, `qwen3-embed-4b`.

## Verification on `tower`
- `nixos-quick-deploy.sh --host tower --profile ai-dev --skip-model-selection` completed System Switch, Home Switch, and all 6 repo-backed AI service restarts with 0 failed systemd units.
- `command-center-dashboard-api.service` active and `http://127.0.0.1:8889/api/health` returned `{"status":"healthy"}`.
- `tier0-validation-gate.sh --pre-commit`: 77/83 passed; remaining notes for main-branch reviewer:
  - `check-activation-manifest` & `check-suspend-resume-contract` flagged upstream unit overrides (`nftables`, `postgresql-setup`).
  - `check-pm-tracker` needs `origin/main` ref (not fetched on `tower`), `check-instruction-budget` flagged pre-existing `.agent/LOCAL-AGENT.md` (203 > 200 lines), and `check-sops-sync` flagged optional `remote_llm_api_key` on `tower`.
