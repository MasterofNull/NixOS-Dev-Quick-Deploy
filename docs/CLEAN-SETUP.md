# Clean Setup: Deploy Script Reference

First time here? Start with **[INSTALL.md](INSTALL.md)**. This page covers the options of the deploy script for people running AQ-OS on an existing NixOS host.

AQ-OS ships one opinionated profile, `ai-dev` (COSMIC desktop, gaming/performance tuning, local AI stack). The script applies it; there is no profile picker. `scripts/deploy/deploy-clean.sh` is a deprecated shim that forwards to `nixos-quick-deploy.sh`; use the latter.

## 1. Prerequisites

- NixOS already installed and booted
- `nix` and `nixos-rebuild` available
- Repository cloned locally
- `home-manager` is optional (the script falls back to activation-package mode)

## 2. Single command

```bash
bash nixos-quick-deploy.sh --host <name> --user <user>
```

Both flags default to the current host and user. What it does:

- runs hardware discovery (`scripts/governance/discover-system-facts.sh`)
- builds and switches `nixosConfigurations.<host>-ai-dev`
- builds and switches `homeConfigurations.<user>-<host>` (fallback: `<user>`)
- syncs declarative Flatpak apps when `flatpak` is available
- runs the post-switch health check and an installed-vs-intended package comparison

Models are not downloaded by the deploy. After the switch, open the AI Command Center at <http://127.0.0.1:8889>, go to **Models**, and download one marked Recommended for your RAM.

## 3. Common options

```bash
# Build only (no switch)
bash nixos-quick-deploy.sh --build-only

# Stage next generation for reboot (no live switch)
bash nixos-quick-deploy.sh --boot

# Update flake.lock + apply updates
bash nixos-quick-deploy.sh --update-lock

# Validate flake lock compatibility/security and generate report
./scripts/testing/validate-flake-inputs.sh --flake-ref path:.

# Skip health check
bash nixos-quick-deploy.sh --skip-health-check

# Skip Flatpak profile sync
bash nixos-quick-deploy.sh --skip-flatpak-sync

# Optional destructive pre-install disk layout apply (Disko)
DISKO_CONFIRM=YES bash nixos-quick-deploy.sh --phase0-disko

# Optional secure-boot key enrollment (sbctl)
SECUREBOOT_ENROLL_CONFIRM=YES bash nixos-quick-deploy.sh --enroll-secureboot-keys

# Recovery-mode deploy for fsck/emergency-loop incidents (stage, then reboot)
bash nixos-quick-deploy.sh --recovery-mode --boot
```

If the previous boot had root-filesystem fsck failure signatures, live switching is blocked. Run offline `fsck`, or use `--recovery-mode --boot` as a temporary fallback. Run `bash nixos-quick-deploy.sh --help` for every flag.

## 4. Themes survive upgrades

The default theme and wallpaper are seeded once, at install. Re-running the deploy, `nixos-rebuild switch` or `home-manager switch` does not overwrite your changes. See [INSTALL.md](INSTALL.md#themes-and-updates).

## 5. Lifecycle

- Fresh install on an existing host: `bash nixos-quick-deploy.sh`
- Update or change: `bash nixos-quick-deploy.sh --update-lock`
- Optional validation before switching: `./scripts/testing/validate-flake-inputs.sh --flake-ref path:.`

## 6. Rollback

```bash
# System rollback
sudo nixos-rebuild switch --rollback

# Home Manager rollback (if CLI is installed)
home-manager generations
home-manager switch --generation <GENERATION_ID>
```

If the system will not boot, pick the previous generation in the boot menu.

See also: [CONFIGURATION-REFERENCE.md](CONFIGURATION-REFERENCE.md), [BOOT-FS-RESILIENCE-GUARDRAILS.md](BOOT-FS-RESILIENCE-GUARDRAILS.md).
