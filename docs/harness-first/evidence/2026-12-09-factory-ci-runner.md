# Factory CI runner module (per-repository, ouroboros first)

Implemented by Codex; committed and revised by Claude Sonnet 5.5 after Opus review (Codex sandbox could not stage).

## Owner decision
Personal account, per-repository runner instances.

## What shipped
Per-repository NixOS runner module (nix/modules/roles/factory-runner.nix), default OFF. The ouroboros instance (url, tokenFile) is defined only in the owner host config nix/hosts/hyperd/default.nix with enable left false; the shared ai-dev profile no longer mentions it. Runner state stays at the upstream StateDirectory; only workDir is relocated. Guide: docs/agent-guides/factory-ci-runner.md.

## Evaluation (run 2026-12-10 on the staged tree, from the repo root; PWD is the flake)

Default, module disabled:
```
nix-instantiate --eval --strict --json --impure --expr 'let c = (builtins.getFlake (builtins.getEnv "PWD")).nixosConfigurations.hyperd-ai-dev.config; in { runners = c.services.github-runners; factorySopsSecrets = builtins.filter (n: builtins.match "factory-runner.*" n != null) (builtins.attrNames c.sops.secrets); }'
{"factorySopsSecrets":[],"runners":{}}
```

Enabled, valid tokenFile:
```
nix-instantiate --eval --strict --json --impure --expr 'let c = ((builtins.getFlake (builtins.getEnv "PWD")).nixosConfigurations.hyperd-ai-dev.extendModules { modules = [ { aq.factory.runner.enable = true; } ]; }).config; in { runners = builtins.mapAttrs (n: v: { inherit (v) ephemeral extraLabels user workDir url tokenFile; }) c.services.github-runners; sopsSecrets = builtins.filter (n: builtins.match "factory-runner.*" n != null) (builtins.attrNames c.sops.secrets); }'
{"runners":{"ouroboros":{"ephemeral":true,"extraLabels":["nixos","aq-factory"],"tokenFile":"/run/secrets/factory-runner-ouroboros","url":"https://github.com/MasterofNull/ouroboros","user":"aq-ci-ouroboros","workDir":"/srv/aq-factory/runner/ouroboros/work"}},"sopsSecrets":["factory-runner-ouroboros"]}
```

Enabled, tokenFile escaping /run/secrets with a .. component must fail the assertion:
```
nix-instantiate --eval --impure --expr 'let f = builtins.getFlake (builtins.getEnv "PWD"); lib = f.inputs.nixpkgs.lib; c = f.nixosConfigurations.hyperd-ai-dev.extendModules { modules = [ { aq.factory.runner.enable = true; aq.factory.runner.instances.ouroboros.tokenFile = lib.mkForce "/run/secrets/../etc/shadow"; } ]; }; in c.config.system.build.toplevel.drvPath'
error: Failed assertions:
- aq.factory.runner.instances.ouroboros.tokenFile must be set to a path under /run/secrets with no empty, . or .. components.
```

Toplevel dry-run: `nix build --dry-run .#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel` exits 0 and lists `/nix/store/9z128kp28pisk97bnlc7iv0m9wy7yvcv-nixos-system-hyperd-26.05.20261116.f684076.drv`.

tier0 --pre-commit on the staged tree: see the commit message for the summary line.

## Observability
aq-qa check 0.10.72 (harness_qa phase 0, bash fallback delegates to scripts/ai/lib/factory_runner_qa.py): SKIP when no instance is configured in /etc/aq-factory/runner-instances; each configured instance must have an installed, active unit and a journal showing Listening for Jobs (unreadable journal = WARN unverified SKIP). Dashboard panel: dated deferral in config/activation-manifest.json (dashboard_panel_deferral, 2026-12-10, review by 2026-12-24).

## Module-catalog MAC re-pin
The pinned receipt MAC in scripts/testing/test-aqos-install-execution.py changed 78c96d54...db1db -> 291e36b8...ee8c; the only cause is the role.factory-runner catalog entry (catalog bytes are a MAC input). The orchestrator probe .agents/delegation/probe-mac-repin.py reported: "main catalog -> 78c96d54...db1db == old pin / runner catalog -> 291e36b8...ee8c == new pin". Same precedent as the 2026-09-20 re-pin.

## Security posture
- Private repositories only; runners are ephemeral.
- Per-instance dedicated user (aq-ci-ouroboros), added to nix allowed-users.
- Registration credential only in sops (key factory-runner-ouroboros), declared only while the runner is enabled; an assertion requires tokenFile when enabled. The upstream module already hides .current-token from jobs.

## Activation status
Not activated. Owner steps: a fine-grained PAT scoped to ouroboros only, Administration RW, 90-day expiry, stored in sops key factory-runner-ouroboros; set aq.factory.runner.enable = true in nix/hosts/hyperd/default.nix in the same cycle; rebuild; verify two consecutive jobs.

## Observability review round (0.10.72 rework)
Codex review found the first 0.10.72 only in the bash fallback, with discovery inferred from installed units. Rework: one shared implementation `scripts/ai/lib/factory_runner_qa.py` called by harness_qa phase 0 (canonical `aq-qa 0` path) and by `_aq-qa-bash`; expected runners come from `/etc/aq-factory/runner-instances` (written by the Nix module from `aq.factory.runner.instances`); discovery errors are a FAIL with the diagnostic; connectivity is read from the unit journal ("Listening for Jobs" after the last registration error), needing no token. A journal that is unreadable or inconclusive reports SKIP with "WARN unverified: <reason>" (the QA framework has PASS/FAIL/SKIP only), never PASS.

Pre-fix behaviour, old block extracted from b9632818a `scripts/ai/_aq-qa-bash` lines 1758-1772 and run under `set -euo pipefail` with a stub systemctl:

```
$ PATH=/tmp/oldb:$PATH bash /tmp/old-harness.sh      # stub: list-unit-files exits 5 "Failed to list unit files"
exit=5                                              # aborted, no result and no report line

$ PATH=/tmp/oldb2:$PATH bash /tmp/old-harness.sh     # stub: list-unit-files lists nothing (instance configured, unit missing)
SKIP 0.10.72 (aq.factory.runner disabled on this host (no github-runner-* units installed))
report reached                                      # configured-but-missing runner read as disabled
```

Post-fix the same two stubs report FAIL (see scripts/testing/test-factory-runner-qa.py: test_discovery_error_is_reported_as_fail_with_diagnostic, test_configured_but_unit_missing_fails). Running that test file against a b9632818a export (module absent) gives `Ran 16 tests ... FAILED (failures=3, errors=13)`; on the fixed tree it gives `Ran 16 tests ... OK`.

Second review round: the journal query is scoped to the active invocation (systemctl show -p InvocationID, journalctl _SYSTEMD_INVOCATION_ID=<id>), so a Listening for Jobs line from a previous run cannot pass a freshly restarted runner; the sandbox SKIP is reserved for explicit permission errors (EACCES/EPERM, Permission denied, Access denied, Interactive authentication required), and Failed to connect to bus is a discovery FAIL with the diagnostic. Tests: scripts/testing/test-factory-runner-qa.py (20 tests; 2 fail on a161fb38d: old-invocation PASS and bus-as-SKIP).

## Runner reconnect recovery and InvocationID recheck (2026-12-10)

`factory_runner_qa.py` treated a journal that ended with `Runner reconnected` after a `Runner connect error` as down. The connected check now counts `Runner reconnected` as up
(events are read in journal order, last one wins; a connect error after a reconnect is still down). It also re-reads the unit InvocationID after the journal read and reports
`WARN unverified` when it changed, so a journal fetched for a superseded invocation cannot vouch for a restarted runner. Tests (stubbed systemctl/journalctl, no sleeps):
reconnect recovered, connect error after reconnect still down, invocation change mid-probe is SKIP and never PASS; `FACTORY_RUNNER_QA_LIB` lets a test point at another copy of the lib.
`scripts/testing/test-factory-runner-qa.py`: 23 tests OK.

### Review round fixes (anchored journal records, strict discovery) and pre-fix proof

- Journal rows: a row containing a failure marker is never connected; only a whole status record (optionally prefixed `YYYY-MM-DD HH:MM:SSZ: `) of `Listening for Jobs` or `Runner reconnected` counts as up.
  `Failed to connect; retrying before Listening for Jobs` is down.
- Discovery: unit is installed only if `list-unit-files` exited 0 and a result row's first field is exactly the unit name; a nonzero exit whose diagnostic merely names the unit is a FAIL.
- Tests run against the PRIOR implementation (`git show 317cdf362~1:scripts/ai/lib/factory_runner_qa.py`, copied to an untracked `.agents/tmp/factory_runner_qa_prior.py`):
  `FACTORY_RUNNER_QA_LIB=.agents/tmp/factory_runner_qa_prior.py python3 scripts/testing/test-factory-runner-qa.py` -> `Ran 26 tests`, `FAILED (failures=4)`:
  `test_reconnect_after_connect_error_is_recovered`, `test_invocation_change_during_probe_is_unverified_never_pass`,
  `test_ambiguous_failure_line_mentioning_listening_is_never_connected`, `test_nonzero_discovery_naming_the_unit_is_a_fail_not_installed`.
  (`test_timestamped_runner_status_record_is_connected` passes on both; it guards the anchored pattern against rejecting real runner records.)
- Fixed tree: same command without the override -> `Ran 26 tests`, `OK`.
