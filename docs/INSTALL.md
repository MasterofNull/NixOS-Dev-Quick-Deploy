# Installing AQ-OS

AQ-OS is one opinionated NixOS flake profile, `ai-dev`: COSMIC desktop, gaming/performance tuning, and a local AI stack. This page is the single source of truth for installing it. Pick one path, follow it top to bottom.

| You have | Use |
|----------|-----|
| A blank machine or one you can wipe | [Path 1: bootable ISO](#path-1-recommended-bootable-cosmic-iso) |
| A working NixOS install you want to keep | [Path 2: existing NixOS host](#path-2-existing-nixos-host) |

## Prerequisites and hardware

- **Firmware:** UEFI. Legacy/CSM boot is not supported.
- **Secure Boot:** turn it **off** for the first install. You can enable it afterwards (see [First boot](#first-boot-and-post-install-setup)).
- **TPM2:** optional. Only needed if you want the disk to unlock without typing a passphrase.
- **Keyboard:** use a wired or 2.4 GHz USB keyboard. The LUKS passphrase prompt appears before Bluetooth is available, so a Bluetooth keyboard cannot type into it.
- **Disk:** the ISO installer wipes the target disk. Back up first. 100 GB free is a practical minimum once models are downloaded.
- **Network:** needed for model downloads and updates. The ISO carries an offline copy of the repo, so the base install itself does not need internet.
- **RAM** decides which local models run well:

| RAM | What to expect |
|-----|----------------|
| 8 GB | Desktop and tooling work. Local models are "Limited"; prefer small ones or remote inference. |
| 16 GB | Small and mid-size models run comfortably. |
| 32 GB or more | Large models are "Recommended". |

The dashboard labels each model Recommended, Limited or Not Advised for your hardware, so you do not need to work this out yourself.

## Path 1 (recommended): bootable COSMIC ISO

1. **Get the ISO.** Build it from a checkout with `nix build .#nixosConfigurations.aqos-cosmic-iso.config.system.build.isoImage`, or use a prebuilt image if one is published for your release.
2. **Flash a USB stick** (8 GB or larger). This erases the stick:
   ```bash
   sudo dd if=result/iso/*.iso of=/dev/sdX bs=4M status=progress conv=fsync
   ```
   Check `/dev/sdX` with `lsblk` first. Writing to the wrong device destroys its data.
3. **Boot the stick** (UEFI, Secure Boot off). You land in a live COSMIC desktop. Try it before committing to anything.
4. **Click Install AQ-OS.** The installer asks for a hostname, username, password and target disk, then:
   - partitions the disk with `disko` as one LUKS2-encrypted Btrfs layout,
   - installs from the offline repo copy on the ISO,
   - builds the `<host>-ai-dev` flake target.
5. **Set a LUKS passphrase you will remember.** There is no recovery without it.
6. **Reboot**, remove the USB stick, and continue at [First boot](#first-boot-and-post-install-setup).

If the installer reports the target is not mounted, the disk step did not finish. Re-run the installer rather than mounting by hand.

## Path 2: existing NixOS host

Two commands:

```bash
git clone https://github.com/MasterofNull/NixOS-Dev-Quick-Deploy.git ~/NixOS-Dev-Quick-Deploy
cd ~/NixOS-Dev-Quick-Deploy && bash nixos-quick-deploy.sh --host <name> --user <user>
```

- `<name>` is the hostname for this machine. `<user>` is the account that owns the Home Manager config. Both default to the current host and user, so on a machine you already use you can omit them.
- `sudo` is requested once, in a batch. There is no profile picker: you get `ai-dev`.
- Model downloads happen after the switch, from the dashboard. A large GGUF download can no longer abort the install midway.
- If you run it from a graphical session it stages the next boot generation instead of switching live. Reboot to apply it. Close heavy applications first.

Useful flags: `--build-only` (dry run, changes nothing), `--boot` (apply on next boot), `--help` (everything else).

## First boot and post-install setup

1. **Unlock the disk.** Type the LUKS passphrase at the boot prompt (ISO installs). Log in to COSMIC.
2. **Let first-boot finish.** The one-time `aqos-first-boot` service starts the databases and AI services and seeds the knowledge base. Give it a few minutes on the first login.
3. **Optional: TPM2 unlock.** Enroll the TPM so the disk unlocks without a passphrase:
   ```bash
   sudo systemd-cryptenroll --tpm2-device=auto /dev/<luks-partition>
   ```
   Keep the passphrase as a fallback.
4. **Optional: Secure Boot.** After the system boots correctly, create and enroll keys with `sbctl` (`sudo sbctl create-keys`, then `sudo sbctl enroll-keys --microsoft`), then turn Secure Boot back on in firmware. Do this only after a successful first boot.
5. **Secrets (SOPS/Age).** Create your own age key and `sops` file for API tokens and service credentials. Never put secrets in tracked Nix files. Details: `docs/operations/AQ-UNIVERSAL-INSTALLER-GUIDE.md`.
6. **Download a model.** Open **AI Command Center** at <http://127.0.0.1:8889> and go to **Models**. Pick one marked Recommended for your RAM, click download, then use hot-swap to switch the running model without a reboot.
7. **Verify.**
   ```bash
   aq-qa 0 --json
   aq-live-oracle     # end-to-end check, if installed on your build
   ```
   If a command is not found, run `aq-qa 0` only; it covers the same services.

## Themes and updates

AQ-OS seeds its default theme and wallpaper **once**, on install. After that they are yours: `nixos-rebuild switch` and `home-manager switch` do not overwrite your changes. Change themes in COSMIC Settings freely.

Update the system by pulling the repo and re-running `bash nixos-quick-deploy.sh` (add `--update-lock` to also refresh pinned inputs).

## Troubleshooting and rollback

- **Bad update or won't boot:** every rebuild is a boot-menu entry. Restart, pick the previous generation in the boot menu, and you are back on the last working system. To make it permanent, run `sudo nixos-rebuild switch --rollback` from the working generation.
- **Something feels broken:** `aq-qa 0` runs the health suite and names the failing check. `aq-alerts` lists active alerts.
- **No keyboard at the LUKS prompt:** use a wired/2.4 GHz keyboard (see prerequisites).
- **Dashboard not loading:** wait for first-boot to finish, then check `systemctl status aqos-first-boot`.
- **Installer fails partway:** fix the cause (disk, network), then re-run it. The disk step is the only destructive one.

More detail: `docs/operations/AQ-UNIVERSAL-INSTALLER-GUIDE.md`, `docs/CLEAN-SETUP.md`.
