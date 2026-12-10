# Factory CI runner module (per-repository, ouroboros first)

Implemented by Codex; committed and revised by Claude Sonnet 5.5 after Opus review (Codex sandbox could not stage).

## Owner decision
Personal account, per-repository runner instances.

## What shipped
Per-repository NixOS runner module (nix/modules/roles/factory-runner.nix), default OFF. The ouroboros instance (url, tokenFile) is defined only in the owner host config nix/hosts/hyperd/default.nix with enable left false; the shared ai-dev profile no longer mentions it. Runner state stays at the upstream StateDirectory; only workDir is relocated. Guide: docs/agent-guides/factory-ci-runner.md.

## Evaluation (run 2026-12-09 on the staged tree, flake hyperd-ai-dev)

Default (module disabled): `nix-instantiate --eval --strict --json --impure /tmp/fr-default.nix` (reads config.services.github-runners and the factory-runner sops secret names):
```json
{"factorySopsSecrets":[],"runners":{}}
```

Enabled (extendModules with aq.factory.runner.enable = true; same command shape, reads runner options and sops secret names):
```json
{"runners":{"ouroboros":{"ephemeral":true,"extraLabels":["nixos","aq-factory"],"tokenFile":"/run/secrets/factory-runner-ouroboros","url":"https://github.com/MasterofNull/ouroboros","user":"aq-ci-ouroboros","workDir":"/srv/aq-factory/runner/ouroboros/work"}},"sopsSecrets":["factory-runner-ouroboros"]}
```

Toplevel dry-run: `nix build --dry-run .#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel` evaluates and ends by listing the derivations to build, last line `/nix/store/6m8dznhmp2dwyxv2sg1lv42h3llr91py-nixos-system-hyperd-26.05.20261116.f684076.drv`.

tier0 --pre-commit on the staged tree: see the commit message for the summary line.

## Module-catalog MAC re-pin
The pinned receipt MAC in scripts/testing/test-aqos-install-execution.py changed 78c96d54...db1db -> 291e36b8...ee8c; the only cause is the role.factory-runner catalog entry (catalog bytes are a MAC input). The orchestrator probe .agents/delegation/probe-mac-repin.py reported: "main catalog -> 78c96d54...db1db == old pin / runner catalog -> 291e36b8...ee8c == new pin". Same precedent as the 2026-09-20 re-pin.

## Security posture
- Private repositories only; runners are ephemeral.
- Per-instance dedicated user (aq-ci-ouroboros), added to nix allowed-users.
- Registration credential only in sops (key factory-runner-ouroboros), declared only while the runner is enabled; an assertion requires tokenFile when enabled. The upstream module already hides .current-token from jobs.

## Activation status
Not activated. Owner steps: a fine-grained PAT scoped to ouroboros only, Administration RW, 90-day expiry, stored in sops key factory-runner-ouroboros; set aq.factory.runner.enable = true in nix/hosts/hyperd/default.nix in the same cycle; rebuild; verify two consecutive jobs.
