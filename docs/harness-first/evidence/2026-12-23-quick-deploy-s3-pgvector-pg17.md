# Evidence: Quick-Deploy S3 Hardcoding Removal & Critical PG17 `pgvector` Fix

## Objective
Remove hardcoded `hyperd` user/host assumptions across NixOS system and Home Manager modules (`mcp-servers.nix`, `oncalld.nix`, `options.nix`, `cosmic-admin.nix`) so fresh arbitrary `--host`/`--user` `ai-dev` deployments evaluate and activate cleanly, and fix the critical live PostgreSQL 17 vs 18 `pgvector` ABI mismatch (`extensions = ps: [ps.pgvector]`) that caused `aq-qa 0.7.4` (`AIDB vector search`) to fail on NixOS 26.11.

## Workflow/Session IDs
- Orchestrator session: `a7345a84-2cb5-4834-86c0-27122d02df9d`
- Implementer delegation: `claude-20261223-091424-txbf0h` (S3) + live root-cause fix (`mcp-servers.nix:917`, `oncalld.nix:29`)
- Branch: `fix/quick-deploy-s3-remove-hyperd-hardcoding`

## Delegation Decision
- S3 parameterization delegated to Claude (`claude-20261223-091424-txbf0h`, `--force-budget`, isolated worktree); critical live `ps.pgvector` ABI fix and `oncalld.nix` follow-up applied in the same `ai-dev` module slice after live-testing on `hyperd` caught `Server is version 17, library is version 18`.
- Independent review routed to Codex (`delegate-to-codex --role reviewer`).

## Commands Executed
- `nix-instantiate --parse nix/modules/services/mcp-servers.nix nix/modules/services/oncalld.nix nix/modules/core/options.nix nix/home/cosmic-admin.nix`
- `nix eval --raw path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath`
- `sudo nixos-rebuild switch --flake "path:${PWD}#hyperd-ai-dev"` (from `live-test-all` integration worktree)
- `scripts/ai/aq-qa 0 --json`, `scripts/ai/aq-qa 74`, `scripts/ai/aq-qa 75`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- Live switch on `hyperd` succeeded with 0 failed systemd units; `postgresql.service`, `ai-pgvector-bootstrap.service`, and `ai-aidb.service` all active.
- `curl http://127.0.0.1:8002/health` returned `"pgvector":"ok"` with 0 `version mismatch` errors in `ai-aidb.service` journal.
- `aq-qa 0`: **210 passed, 0 failed, 9 skipped** (`0.7.4: PASS - AIDB vector search returns results`).
- `aq-qa 74`: **10/10 passed, 0 failed**; `aq-qa 75`: **4/4 passed, 0 failed**.
- `nix eval` confirmed `aiOncalld.repoDir` resolves to `/home/hyperd/Documents/NixOS-Dev-Quick-Deploy` via `config.mySystem.primaryUser`.

## Rollback Plan
Revert this PR commit and re-run `sudo nixos-rebuild switch --flake .#hyperd-ai-dev`. No schema or persistent data mutations are performed.

## Residual Risk
Low: `cosmic-admin.nix` falls back to `nixos-ai-dev` only when `osConfig` is absent (standalone Home Manager without NixOS). `agent-reap.nix` and `data-retention.nix` still mention `/home/hyperd/...` only inside documentation example strings.

## Hint Feedback
Live end-to-end testing in `live-test-all` before PR creation caught the PostgreSQL 17 vs 18 `pgvector` mismatch (`0.7.4`) immediately; keep live-test-first before PR ceremony.
