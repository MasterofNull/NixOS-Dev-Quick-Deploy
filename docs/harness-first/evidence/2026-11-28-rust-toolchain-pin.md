# Rust toolchain pin: CI and local use the same rustc

## Objective

Fix RUST-TOOLCHAIN-SKEW-LOCAL-VS-CI: local tier0 linted with the flake's rustc/clippy 1.95 while CI (`rust.yml`) floated on dtolnay `stable` (1.100), so new lints (`clippy::chunks_exact_to_as_chunks`, PR #898) failed only after review. CI now pins the same version as the flake, and a tier0.d check fails on skew.

## Workflow/Session IDs

Delegated worktree session agent-a6c821f541a10dee0 (Simurg@claude/sonnet-5.5). Branch from origin/main c4c8538e9. Nothing committed; changes staged only.

## Delegation Decision

Bounded single-slice implementation by a delegated sub-agent. Running cargo through nix in CI was rejected as slower and needing a new nix-installer action; a version pin plus an enforcing check gives the same guarantee (identical rustc release) at lower cost.

## Commands Executed

- `nix develop .#rust -c rustc --version` -> rustc 1.95.0
- `gh api repos/dtolnay/rust-toolchain/git/ref/heads/1.95.0` -> SHA used to pin the action
- `bash scripts/governance/tier0.d/check-rust-toolchain-pin.sh` (real, and with `REPO_ROOT`/`FLAKE_RUSTC_VERSION` overrides on a temp copy)
- `nix develop .#rust -c cargo clippy --workspace --all-targets -- -D warnings`
- YAML parse, `scripts/governance/check-workflow-masks.py`, `tier0-validation-gate.sh --pre-commit`

## Validation Evidence

- Pass: `PASS: CI, rust-toolchain.toml and flake all at rustc 1.95.0`.
- Fail-before (origin/main rust.yml, flake 1.95.0): `FAIL: rust.yml:26 toolchain '<unset, floats>' != flake rustc 1.95.0`, rc=1.
- Fail on mismatch (flake 1.100.0 vs pins 1.95.0): two FAIL lines (rust-toolchain.toml and rust.yml:28), rc=1.
- clippy `-D warnings` under the flake toolchain: Finished, no warnings.
- YAML parses; check-workflow-masks PASS. `scripts/governance/check-workflow-trust.py` does not exist in this repo, so it could not be run.

## Rollback Plan

Revert the change: restore `dtolnay/rust-toolchain@stable` in rust.yml and remove `rust-toolchain.toml` and `tier0.d/check-rust-toolchain-pin.sh`.

## Residual Risk

A nixpkgs bump that changes rustc now fails tier0 until rust.yml and rust-toolchain.toml are bumped together (intended). Without nix the check compares CI to rust-toolchain.toml only and warns. Pinning stops CI discovering new lints early; bumps must be deliberate.

## Hint Feedback

No aq-hints were consulted; the repo search found the devShell and workflow directly.
