# Rust toolchain pin: CI and local use the same rustc

## Objective

Fix RUST-TOOLCHAIN-SKEW-LOCAL-VS-CI: local tier0 linted with the flake's rustc/clippy 1.95 while CI (`rust.yml`) floated on dtolnay `stable` (1.100), so new lints (`clippy::chunks_exact_to_as_chunks`, PR #898) failed only after review. CI now pins the flake's version, and a tier0.d check fails on skew.

## Workflow/Session IDs

Delegated worktree session agent-a6c821f541a10dee0 (Simurg@claude/sonnet-5.5). Round 1 committed as 5ca5a09cc; round 2 (Gemini REQUEST_CHANGES on f9dfd0b3b) is staged on top of it.

## Delegation Decision

Bounded single-slice implementation by a delegated sub-agent. Alternative considered: run cargo in CI through `nix develop .#rust` (removes the drift class). The repo already uses `cachix/install-nix-action` (nix-build.yml, test.yml), so the action is not the obstacle. Measured instead: the devShell's rust closures are large (clippy 1.6 GiB, rustc-wrapper 1.6 GiB, cargo 2.2 GiB, rustfmt 2.3 GiB per `nix path-info -Sh`, overlapping), and the flake lock has 25 nodes to fetch on each cold runner. CI wall time was not measured (no CI run was made here), so that cost is unquantified. The pin plus an enforcing gate gives the same version guarantee without those cold downloads; revisit with a measured CI run if the gate proves insufficient.

## Commands Executed

- `nix develop .#rust -c rustc --version` -> rustc 1.95.0 (2.7 s warm)
- `nix eval --raw .#devShells.x86_64-linux.rust.nativeBuildInputs --apply ...` -> 1.95.0 (0.76 s warm; used by the gate)
- `gh api repos/dtolnay/rust-toolchain/git/ref/heads/master` -> SHA pinned in rust.yml (only master honors the `toolchain` input; per-version branches do not)
- `bash scripts/governance/tier0.d/check-rust-toolchain-pin.sh`
- `python3 scripts/testing/test-tier0d-gate-mutation.py`
- YAML parse of rust.yml; `nix develop .#rust -c cargo clippy --workspace --all-targets -- -D warnings`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence

Real tree: `PASS: CI, rust-toolchain.toml and flake all at rustc 1.95.0`.

Mutation suite, final: `gate-mutation: 45/45 passed, 0 skipped, 0 failed`. The gate's cases:

```
PASS good: CI, rust-toolchain.toml and flake agree (rc=0)
PASS good: inline YAML comment after the version (rc=0)
PASS bad: rust-toolchain.toml missing (rc=1)
PASS bad: commented-out toolchain input (rc=1)
PASS bad: job runs cargo with no pinned toolchain (rc=1)
PASS bad: nix present but flake eval fails (rc=1)
PASS bad: CI toolchain floats (no toolchain input) (rc=1)
PASS bad: rust-toolchain.toml differs from flake (rc=1)
```

Fail-before: the same suite against the round-1 gate gave 40/45; five cases failed (inline comment falsely rejected, missing toml exited 2 silently, commented toolchain accepted, cargo job without a pin accepted, broken nix reported as pass). All pass with the round-2 gate.

## Rollback Plan

Revert the change: restore `dtolnay/rust-toolchain@stable` in rust.yml and remove `rust-toolchain.toml` and `tier0.d/check-rust-toolchain-pin.sh` with its mutation cases.

## Residual Risk

A nixpkgs bump that changes rustc fails tier0 until rust.yml and rust-toolchain.toml are bumped together (intended). Without nix installed the gate compares CI against rust-toolchain.toml only and warns; with nix installed an eval failure now fails the gate. Pinning means CI no longer discovers new lints early; bumps must be deliberate. The master SHA of the dtolnay action must be re-chosen deliberately on its own bumps.

## Hint Feedback

No aq-hints were consulted; the repo search found the devShell and workflow directly.
