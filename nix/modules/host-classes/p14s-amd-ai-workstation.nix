{
  lib,
  config,
  ...
}: let
  cfg = config.mySystem;
  isP14sAmdAiDev =
    cfg.profile
    == "ai-dev"
    && cfg.hardware.nixosHardwareModule == "lenovo-thinkpad-p14s-amd-gen2";
in {
  config = lib.mkIf isP14sAmdAiDev {
    mySystem.roles.mobile.enable = lib.mkDefault true;
    mySystem.hardware.batteryCare.enable = lib.mkDefault true;
    mySystem.aiStack.rocmGfxOverride = lib.mkDefault "9.0.0";

    # Prefer stability over manual GPU power tuning on this workstation.
    # This removes the recurring amdgpu overdrive boot warning and narrows the
    # remaining DMCUB diagnostics to core display/firmware behavior.
    hardware.amdgpu.overdrive.enable = lib.mkForce false;

    # No NOPASSWD sudo rules for the primary user (owner decision 2026-10-29).
    # nixos-rebuild, systemctl, journalctl, flatpak, the checkout's
    # nixos-quick-deploy.sh and scripts/ai/aq-model-switch are each
    # root-equivalent for a same-user process (agent-editable flake/scripts,
    # arbitrary unit files, pager shell-out), so they require the owner's
    # password. Unattended privilege goes through exact store-path rules only
    # (see command-center-dashboard.nix).

    # Disable 2-second USB autosuspend on the Realtek RTL8852AE (0bda:4852)
    # Bluetooth radio immediately on activation so BT links do not freeze/drop.
    services.udev.extraRules = ''
      ACTION=="add", SUBSYSTEM=="usb", ATTR{idVendor}=="0bda", ATTR{idProduct}=="4852", ATTR{power/control}="on"
    '';

    # Keep Realtek RTL8852AE Wi-Fi/BT combo radio out of aggressive USB
    # autosuspend and PCIe ASPM L1/L1SS states that stall btusb/rtw89_pci.
    boot.extraModprobeConfig = ''
      options btusb enable_autosuspend=0
      options rtw89_pci disable_aspm_l1=y disable_aspm_l1ss=y
    '';

    boot.kernelParams = lib.mkAfter (
      # Opt-in HPET fallback if a BIOS S3 resume quirk causes TSC instability;
      # defaults to false so Zen 3 constant_tsc/nonstop_tsc keeps fast vDSO TSC.
      lib.optional cfg.hardware.forceHpetClocksource "tsc=unstable"
      ++ [
        # Genesys Logic GL9750 [17a0:9750]: its DMA/ADMA path produces tuning
        # timeouts and card I/O errors on this host. Disable SDHCI DMA + ADMA
        # (0x20 | 0x40) so the reader uses the slower, data-safe PIO path.
        # Remove only after a replacement upstream fix is verified on this device.
        "sdhci.debug_quirks=0x60"
      ]
    );

    environment.sessionVariables = {
      # Keep the desktop stack on the conservative display path here. Recent
      # freezes on this Renoir/COSMIC workstation line up with amdgpu DMUB/DC
      # faults, so do not force the experimental HDR path globally.
      ENABLE_HDR_WSI = lib.mkForce "0";
      DXVK_HDR = lib.mkForce "0";
    };
  };
}
