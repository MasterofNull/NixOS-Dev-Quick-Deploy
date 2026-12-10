# Factory CI runner module (per-repository, ouroboros first)

Source: Codex implementer report (out-codex-factory-runner.md). Committed by Claude Sonnet 5.5 because the Codex sandbox had a read-only git index and could not stage.

## Owner decision
Personal account, per-repository runner instances.

## What shipped
Per-repository NixOS runner module (nix/modules/roles/factory-runner.nix) with `MasterofNull/ouroboros` configured as the first ephemeral runner. Guide: docs/agent-guides/factory-ci-runner.md.

## Evaluation (verbatim; GitHub supplies `self-hosted` because default labels are enabled)
```json
{"disabled":{},"enabled":{"ouroboros":{"ephemeral":true,"extraLabels":["nixos","aq-factory"],"noDefaultLabels":false,"user":"aq-ci-ouroboros"}}}
```

## Validation
- Host toplevel dry-run: passed.
- tier0 (Codex run, writable Nix cache): 77 passed, 0 failed. Rerun against the staged tree by the committer.
- Live registration and job execution: not run (await activation).

## Security posture
- Private repositories only; runners are ephemeral.
- Per-instance dedicated user (aq-ci-ouroboros), added to nix allowed-users.
- Registration token only in sops (key factory-runner-ouroboros), read via a /run/secrets path; the current-token file is made inaccessible to the job service.

## Activation status
Not activated. Owner steps: a fine-grained PAT scoped to ouroboros only, Administration RW, 90-day expiry, stored in sops key factory-runner-ouroboros; rebuild; verify two consecutive jobs.
