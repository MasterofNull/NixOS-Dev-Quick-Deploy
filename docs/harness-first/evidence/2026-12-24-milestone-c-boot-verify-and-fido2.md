# Harness-First Evidence: Milestone C — Post-Boot Generation Verification & FIDO2/Ed25519 Owner Sign-Off

## Objective
Deliver post-boot generation health verification (`ouros-update --boot-verify` + `ouros-boot-verify` systemd unit with booted-generation comparison and rollback alerting to `aq-alerts` + NATS) and fail-closed OpenSSH FIDO2/Ed25519 cryptographic owner sign-off (`aq-owner-sign` + replay-protected `dev_tracker.record_owner_acceptance`).

## Workflow/Session IDs
- Branch: `feat/milestones-abc-sota-factory` (staged from `feat/milestone-c-boot-verify-and-fido2`)
- PR: `#1032`
- Author lane: `gemini`
- Independent reviewer lane: `claude` (`claude-20261224-214533-z4fgfn`, `claude-20261224-220006-q6ad8i`)

## Delegation Decision
- Implemented in isolated worktree `/tmp/wt-milestone-c-boot-verify`, integrated and live-verified on the switched host via `/tmp/wt-milestones-abc-live-staging`, and independently reviewed by Claude (`delegate-to-claude --role review --model-tier balanced`) per Rules 17/18.

## Commands Executed
- `python3 scripts/testing/test-boot-verify-and-owner-sign.py -v`
- `python3 scripts/governance/check-python-types.py --staged`
- `nix eval --json .#nixosConfigurations.hyperd-ai-dev.config.systemd.services.ouros-boot-verify.environment`
- `bash scripts/governance/tier0.d/check-contracts.sh`
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`
- `bash scripts/governance/tier0.d/check-consumer-sync.sh`
- `bash scripts/governance/tier0.d/check-activation-manifest.sh`
- `bash scripts/governance/tier0.d/check-suspend-resume-contract.sh`
- `nix fmt -- --fail-on-change`

## Validation Evidence
- `python3 scripts/testing/test-boot-verify-and-owner-sign.py -v`: PASS (6/6 tests — noop when idle, pass transition with matching booted generation, fail transition + `aq-alerts` + NATS alert, wrong-generation mismatch failure, `ouros-update --boot-verify` help contract, and real OpenSSH Ed25519 sign/verify/tamper/cross-item-replay/arbitrary-payload rejection).
- `nix eval --json .#nixosConfigurations.hyperd-ai-dev.config.systemd.services.ouros-boot-verify.environment`: confirms `ATTENTION_QUEUE_DIR` points to `/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/attention` with matching `ReadWritePaths`.
- `check-python-types.py --staged`, `check-contracts.sh`, `check-ci-test-coverage.sh`, `check-consumer-sync.sh`, `check-activation-manifest.sh`, `check-suspend-resume-contract.sh`, `nix fmt -- --fail-on-change`: PASS.

## Rollback Plan
- `git revert` of the PR #1032 squash commit removes `scripts/system/ouros-boot-verify`, `scripts/security/aq-owner-sign`, `scripts/testing/test-boot-verify-and-owner-sign.py`, and reverts `scripts/system/ouros-update`, `scripts/ai/lib/dev_tracker.py`, `scripts/ai/aq-dev-tracker`, `nix/modules/core/ouros-branding.nix`, `config/activation-manifest.json`, `config/suspend-resume-workloads.json`, and `config/ci-checks.json`.

## Residual Risk
- Low: `ouros-boot-verify` exits 0 as a no-op when `pending.json` is absent, and rollback on failure is advisory (owner-executed command surfaced via `aq-alerts` and NATS rather than unattended reboot). Follow-ups (probe retries, port env defaults, canonical payload CLI helper) are tracked for subsequent slices.

## Hint Feedback
- Independent Claude review caught `/nix/store` attention-queue fallback, missing `/run/booted-system` target comparison, and cross-item signature replay; all three were fixed with regression tests before merge.
