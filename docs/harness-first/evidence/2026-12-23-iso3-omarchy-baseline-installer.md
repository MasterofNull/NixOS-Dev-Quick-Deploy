# Evidence: ISO-3 Omarchy-Baseline Unified LUKS2/Btrfs `disko` Installer, Embedded Offline Repo & `aqos-first-boot`

## Objective
Upgrade `nix/iso/aqos-cosmic-iso.nix` and `flake.nix` to ship an Omarchy-baseline unified installer (`aqos-install-flake`) featuring LUKS2 + Btrfs (zstd) `disko` partitioning by default (with explicit `--no-luks` opt-out and fail-closed passphrase check), an embedded offline repo snapshot at `/etc/aqos-repo`, and a first-boot convergence helper (`aqos-first-boot`).

## Workflow/Session IDs
- Orchestrator session: `a7345a84-2cb5-4834-86c0-27122d02df9d`
- Implementer delegation: `claude-20261223-111411-97ecql`
- Branch: `feat/iso3-omarchy-baseline-installer`

## Delegation Decision
- Implemented by Claude (`claude-20261223-111411-97ecql`, `--force-budget`) in isolated worktree; folded into `live-test-all` and verified `nix eval` + full dry-run test suite.
- Independent review routed to Gemini (`delegate-to-gemini --role reviewer --mode plan`).

## Commands Executed
- `nix-instantiate --parse nix/iso/aqos-cosmic-iso.nix flake.nix`
- `nix eval --raw .#packages.x86_64-linux.aqos-cosmic-iso.drvPath`
- `bash scripts/testing/test-aqos-cosmic-iso-installer.sh`
- `shellcheck -S warning scripts/testing/test-aqos-cosmic-iso-installer.sh`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- `test-aqos-cosmic-iso-installer.sh` passes: verifies LUKS2/Btrfs `disko` plan parsing, `--no-luks` plain Btrfs opt-out, fail-closed refusal when passphrase missing, `hashedPasswordFile` mode `0600` (dir `0700`), embedded `/etc/aqos-repo` snapshot, `aqos-first-boot` import and non-interactive banner, zero `hyperd`, and zero plaintext password leaks.
- `aqos-cosmic-iso.drvPath` and `hyperd-ai-dev` both evaluate cleanly.

## Rollback Plan
Revert this PR commit. Existing deployed hosts are unaffected.

## Residual Risk
Low: live disk-wiping `disko` + TPM2 enrollment + Secure Boot `sbctl` paths have been dry-run validated rather than run on bare metal.

## Hint Feedback
Embedding `/etc/aqos-repo` directly in the ISO eliminates network/9p dependencies during fresh installs.

## Review Follow-Ups Addressed (Gemini `gemini-20261223-134809-0m0yqp`)
- `nix/iso/aqos-cosmic-iso.nix`: added `EXIT` trap before writing `/run/aqos-luks.key` and `$DISKO_NIX` so plaintext LUKS passphrase is always truncated and removed on failure/interrupt; switched `disko` LUKS config to `passwordFile = "/run/aqos-luks.key"` with `settings = { allowDiscards = true; }`.
- `config/ci-checks.json`: added `nix/iso/aqos-cosmic-iso.nix`, `nix/modules/aqos-first-boot.nix`, `nix/pkgs/aqos-first-boot.nix` to `tests-aqos.paths` and added a 300s `test_timeouts` entry for `scripts/testing/test-aqos-cosmic-iso-installer.sh`.
