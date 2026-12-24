# Evidence: ISO-2 Custom COSMIC + Calamares `aqos-install-flake` Wiring

## Objective
Wire `aqos-install-flake` inside `nix/iso/aqos-cosmic-iso.nix` so the custom COSMIC + Calamares live ISO can scaffold and install a brand-new arbitrary hostname/username/password onto a fresh target root for the `ai-dev` flake profile (with offline repo support and target-local `mkpasswd -m sha-512` `hashedPasswordFile` mode `0600` — never storing plaintext passwords in the Nix store).

## Workflow/Session IDs
- Orchestrator session: `a7345a84-2cb5-4834-86c0-27122d02df9d`
- Implementer delegation: `claude-20261223-102513-am6y4g`
- Branch: `feat/iso-calamares-ai-dev-wiring`

## Delegation Decision
- Implemented by Claude (`claude-20261223-102513-am6y4g`, `--force-budget`) in isolated worktree; folded into `live-test-all`, built into a full 3.6 GB bootable `.iso`, booted in KVM/UEFI (`q35` + OVMF), and verified end-to-end inside the live booted COSMIC ISO VM before PR creation.
- Independent review routed to Codex.

## Commands Executed
- `nix-instantiate --parse nix/iso/aqos-cosmic-iso.nix`
- `nix eval --raw .#packages.x86_64-linux.aqos-cosmic-iso.drvPath`
- `bash scripts/testing/test-aqos-cosmic-iso-installer.sh`
- `nix build path:${PWD}#packages.x86_64-linux.aqos-cosmic-iso -o /tmp/aqos-cosmic-iso-result`
- Live KVM/UEFI VM boot + inside-VM execution of `AQOS_DRY_RUN=1 AQOS_OFFLINE_REPO=/mnt/repo AQOS_PASSWORD_FILE=/tmp/pw aqos-install-flake --profile ai-dev --host vmtest --user alice`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- `test-aqos-cosmic-iso-installer.sh`: `PASS: aqos-install-flake dry-run scaffolded testbox/alice (ai-dev)` (zero `hyperd`, mode `0600` sha-512 hash, zero plaintext password on disk/log, `nix eval` passes).
- Full 3.6 GB ISO built (`nixos-26.11.20261220.1fbe61b-x86_64-linux.iso`), booted to live COSMIC desktop in KVM/UEFI (~25s), and live inside-VM run succeeded (`DRY_RUN=1 complete: scaffold OK`).

## Rollback Plan
Revert this PR commit. No existing host configurations are modified.

## Residual Risk
Low: full disk-formatting `nixos-install` onto a blank VirtIO disk has not yet been run end-to-end (dry-run scaffold + offline repo copy + live ISO boot verified).

## Hint Feedback
Booting the built ISO in KVM/UEFI with a 9p repo share verified the real runtime environment inside COSMIC Terminal without guessing.
