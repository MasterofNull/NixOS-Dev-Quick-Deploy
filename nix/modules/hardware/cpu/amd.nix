{
  lib,
  config,
  ...
}: let
  cfg = config.mySystem;
  isAmd = cfg.hardware.cpuVendor == "amd";
in {
  # AMD CPU: microcode, P-state, thermal.
  # Owns services.thermald.enable for ALL profiles — Intel cpu/intel.nix sets it true.
  hardware.cpu.amd.updateMicrocode = lib.mkIf isAmd (lib.mkDefault true);

  # Avoid NixOS cpu-freq.nix auto-loading cpufreq_schedutil as a kernel module.
  # On this kernel schedutil is built in, so module load fails at boot.
  powerManagement.cpuFreqGovernor = lib.mkIf isAmd (lib.mkForce null);
  environment.systemPackages = lib.mkIf isAmd [config.boot.kernelPackages.cpupower];
  systemd.services.cpu-governor-amd = lib.mkIf isAmd {
    description = "Set AMD CPU governor to schedutil";
    after = ["systemd-modules-load.service"];
    wantedBy = ["multi-user.target"];
    unitConfig.ConditionVirtualization = false;
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = "${config.boot.kernelPackages.cpupower}/bin/cpupower frequency-set --governor schedutil";
      SuccessExitStatus = ["0" "237"];
    };
  };

  # Single source of truth for the AMD P-state driver mode (upstream
  # nixos-hardware common/cpu/amd/pstate.nix is disabled in flake.nix so
  # boot.kernelParams never carries conflicting amd_pstate= entries).
  boot.kernelParams = lib.mkIf isAmd (lib.mkAfter [
    "amd_pstate=${cfg.hardware.amdPstateMode}"
  ]);

  # thermald is Intel-only; explicitly disable on AMD to prevent crash loops.
  # This is the single owner of services.thermald.enable — do not set it elsewhere.
  services.thermald.enable = lib.mkIf isAmd (lib.mkForce false);

  # ── NIX-ISSUE-006: Blacklist HiSilicon/Huawei kernel modules ───────────────
  # The Linux kernel includes HiSilicon modules compiled as loadable modules.
  # On AMD x86_64 systems these drivers are for absent hardware, add boot
  # noise, and carry known CVEs (CVE-2024-42147, CVE-2024-47730,
  # CVE-2024-38568, CVE-2024-38569). Blacklisting prevents auto-load.
  boot.blacklistedKernelModules = lib.mkIf isAmd (lib.mkAfter [
    "hisi_sec2" # HiSilicon crypto accelerator
    "hisi_hpre" # HiSilicon RSA/DH accelerator
    "hisi_zip" # HiSilicon ZIP/decompress accelerator
    "hisi_trng" # HiSilicon true RNG
    "hisi_qm" # HiSilicon Queue Manager (shared infrastructure)
    "hisi_pcie_pmu" # HiSilicon PCIe performance monitor
    "hns3" # Huawei HNS3 NIC driver
    "hclge" # HNS3 PF driver
    "hnae3" # HNS3 base framework
  ]);
}
