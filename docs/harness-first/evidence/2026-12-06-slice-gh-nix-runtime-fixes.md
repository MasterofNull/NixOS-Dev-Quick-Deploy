# Slice G/H-Nix runtime fixes

## Objective

Expose the configured model name to the coordinator, enable supported llama-server cache settings, run the stack health check hourly, and address the two scoped systemd failures.

## Workflow/Session IDs

- Delegation `codex-20261206-182848-orz7ma`
- Branch `delegate/codex-20261206-182848-orz7ma`

## Delegation Decision

The headless slice covers the two Nix modules, the catalog service template, the existing gap-import regression suite and its CI scope, and this evidence. Tier0, commit, and activation remain with the orchestrator and operator.

## Commands Executed

```bash
git merge --no-edit origin/main
llama_installed=$(systemctl show llama-cpp.service -p ExecStart --value | sed -n 's/^{ path=\([^ ]*\) ;.*/\1/p')
"$llama_installed" --help 2>&1 | rg -A3 -- 'cache-reuse|slot-save-path|cache-prompt'
systemctl --failed --no-legend
systemctl --user --failed --no-legend
systemctl --user show aidb-library-catalog-sync.service -p FragmentPath -p SourcePath
nix-instantiate --parse nix/modules/core/options.nix >/dev/null
nix-instantiate --parse nix/modules/roles/ai-stack.nix >/dev/null
nix eval --offline --no-write-lock-file --json .#nixosConfigurations --apply builtins.attrNames
timeout 45s nix eval --offline --no-write-lock-file --json .#nixosConfigurations.hyperd-ai-dev.config --apply 'c: { model = c.systemd.services.ai-hybrid-coordinator.environment.LLAMA_MODEL_NAME; timer = c.systemd.timers.ai-stack-health-monitor.timerConfig.OnUnitActiveSec; gapState = c.systemd.services.ai-gap-import.serviceConfig.ReadWritePaths; cacheReuse = c.mySystem.aiStack.llamaCpp.cacheReuse; }'
timeout 45s nix eval --offline --no-write-lock-file --json .#nixosConfigurations.hyperd-ai-dev.config --apply 'c: let e = c.systemd.services.llama-cpp.serviceConfig.ExecStart; in { reuse = builtins.match ".*--cache-reuse 256( .*|$)" e != null; savePath = builtins.match ".*--slot-save-path /var/lib/llama-cpp/slots/( .*|$)" e != null; kvType = c.mySystem.aiStack.llamaCpp.kvCacheType; slotRule = builtins.elem "d /var/lib/llama-cpp/slots 0700 llama llama -" c.systemd.tmpfiles.rules; gapStateMode = c.systemd.services.ai-gap-import.serviceConfig.StateDirectoryMode; }'
python3 -m py_compile scripts/testing/test-aq-gap-import.py
python3 scripts/testing/test-aq-gap-import.py -v
bash -n scripts/ai/aq-gap-import
bash -n scripts/ai/aq-knowledge-import.sh
python3 -m json.tool config/ci-checks.json >/dev/null
unit_tmp=$(mktemp -d)
sed "s|__PROJECT_ROOT__|$PWD|g" systemd/aidb-library-catalog-sync.service > "$unit_tmp/aidb-library-catalog-sync.service"
systemd-analyze --user verify "$unit_tmp/aidb-library-catalog-sync.service"
git diff --check
```

## Validation Evidence

- The merge reported `Already up to date`. Both Nix modules parsed. The first host evaluation returned `{"cacheReuse":256,"gapState":["/var/lib/ai-gap-import"],"model":"qwen3.6-35b-mtp","timer":"60min"}`. The second returned `{"gapStateMode":"0700","kvType":"q8_0","reuse":true,"savePath":true,"slotRule":true}`.
- The running llama-server is build `b12503`. Its help lists `--cache-prompt` as enabled by default, `--cache-reuse N` as reusing chunks through KV shifting, and `--slot-save-path PATH` as the path for saving slot KV cache. The existing K and V cache type is `q8_0`.
- The health timer keeps its five-minute first run and changes its recurring interval from 15 to 60 minutes. The timer stagger module leaves this interval intact. That schedules 75% fewer recurring runs.
- The gap importer previously used a delegation directory under the repo, where its service has read-only access. The revised service sets a private writable state directory, adds the import commands to its PATH, and uses configured endpoints and credential paths. The old journal recorded exit status 1 without identifying the failing subcommand.
- The catalog journal recorded curl exit 6 during DNS resolution. The rendered template passed user-unit verification with a 30-second restart delay and at most three starts within 300 seconds.
- All 17 tests in the existing gap-import regression suite passed. Python, shell, JSON, and whitespace checks passed.

## Security and timer follow-up

Delegation `codex-20261206-233648-awt9ul` removed `--slot-save-path` and its tmpfiles directory rule. The confinement design requires the flag to stay unset on the unauthenticated llama-server. In-memory `--cache-reuse` and `q8_0` KV cache settings remain in place. The host evaluation above predates this follow-up.

The timer stagger module now treats the hourly health monitor as a regular timer by removing it from `shortPeriodNames`. Its configured interval remains 60 minutes.

Validation passed for all three Nix files and all 18 Python tests, including a regression check for cache reuse and the absence of slot persistence.

```bash
nix-instantiate --parse nix/modules/core/options.nix nix/modules/roles/ai-stack.nix nix/modules/core/timer-stagger.nix
python3 -m py_compile scripts/testing/test-aq-gap-import.py
python3 scripts/testing/test-aq-gap-import.py
git diff --check
```

## Rollback Plan

Use the normal deployment process to restore the prior Nix generation and prior rendered catalog user unit if activation regresses. The Nix `cacheReuse` setting also accepts `0` to disable chunk reuse independently. Preserve service state directories during rollback.

## Residual Risk

The running catalog unit is loaded directly from `~/.config/systemd/user/aidb-library-catalog-sync.service`. Its template must be rendered into that installation and the user manager reloaded separately. The system manager also reported failed `ai-rsi-sweep.service` and `aq-ledger-sync.service` units outside this slice. A rebuild, successful live gap import, catalog retry on real network recovery, zero failed units, and idle resource savings remain unverified.

## Hint Feedback

Inspecting the binary named by the running unit established the supported flags. Listing `nixosConfigurations` established the flake key `hyperd-ai-dev` for workstation evaluation. The user unit's fragment path identified the separate activation step.

### Review Follow-up
- Set `ai-gap-import.service` `WorkingDirectory = stateDir;` (avoiding `EROFS` when delegates create `.agents/sessions` relative to `$PWD`) and exported `AIDB_URL=http://127.0.0.1:${aidbPort}` for `rebuild-qdrant-collections.sh`.
- Nested `AQ_DELEGATION_DIR=${stateDir}/.agents/delegation` (so `TaskRegistry` `parent.parent` stays inside writable `stateDir`) and pinned `GAP_IMPORT_LANE=local`.
- Wrapped `systemd.services.ai-hybrid-coordinator.environment.LLAMA_MODEL_NAME` in its own `lib.mkIf (roleEnabled && llama.enable && cfg.mcpServers.enable && ai.backend == "llamacpp")` block so disabling `mcpServers` never materializes an empty unit.
