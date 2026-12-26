# nix/modules/hardware/system-maintenance-health.nix
#
# Unified System Maintenance Health module (Moonshot Wave 3.6):
#   - NVMe/SATA SMART monitoring via smartd
#   - Automatic Nix store hard-link optimisation
#   - Daily hardened systemd oneshot + timer generating an 8-layer maintenance
#     brief JSON report at /var/lib/ai-stack/maintenance/latest-brief.json
#
# Opt-in via mySystem.hardware.maintenanceHealth.enable (default: false).
{
  lib,
  config,
  pkgs,
  ...
}: let
  cfg = config.mySystem.hardware.maintenanceHealth;

  aqMaintBriefPkg =
    pkgs.runCommand "aq-maint-brief" {
      nativeBuildInputs = [pkgs.python3];
    } ''
      install -Dm755 ${../../../scripts/system/aq-maint-brief} "$out/bin/aq-maint-brief"
      install -Dm644 ${../../../flake.lock} "$out/share/ouros/flake.lock"
      patchShebangs "$out/bin/aq-maint-brief"
    '';
in {
  options.mySystem.hardware.maintenanceHealth = {
    enable = lib.mkEnableOption "Unified NVMe SMART, Nix store optimisation, and maintenance brief timer";
  };

  config = lib.mkIf cfg.enable {
    services.smartd.enable = lib.mkDefault true;
    services.smartd.autodetect = lib.mkDefault true;

    nix.optimise.automatic = lib.mkDefault true;

    environment.systemPackages = [aqMaintBriefPkg];

    systemd.tmpfiles.rules = [
      "d /var/lib/ai-stack/maintenance 0755 root root -"
    ];

    systemd.services.ai-maintenance-brief = {
      description = "Generate unified 8-layer system maintenance health brief";
      after = ["multi-user.target" "fwupd.service"];
      wants = ["fwupd.service"];
      path = with pkgs; [
        python3
        fwupd
        systemd
        usbutils
        bluez
        coreutils
      ];
      serviceConfig = {
        Type = "oneshot";
        ExecStart = "${aqMaintBriefPkg}/bin/aq-maint-brief --write-report /var/lib/ai-stack/maintenance/latest-brief.json";
        Environment = [
          "HOME=/var/lib/ai-stack/maintenance"
          "XDG_STATE_HOME=/var/lib/ai-stack/maintenance"
          "AQ_FLAKE_LOCK=${aqMaintBriefPkg}/share/ouros/flake.lock"
        ];
        NoNewPrivileges = true;
        PrivateTmp = true;
        PrivateNetwork = true;
        ProtectSystem = "strict";
        ProtectHome = true;
        ProtectControlGroups = true;
        ProtectKernelLogs = true;
        ProtectKernelModules = true;
        ProtectKernelTunables = true;
        LockPersonality = true;
        MemoryDenyWriteExecute = true;
        RestrictNamespaces = true;
        RestrictRealtime = true;
        RestrictSUIDSGID = true;
        RestrictAddressFamilies = ["AF_UNIX" "AF_NETLINK"];
        ReadWritePaths = ["/var/lib/ai-stack/maintenance"];
        UMask = "0022";
      };
    };

    systemd.timers.ai-maintenance-brief = {
      description = "Daily timer for unified system maintenance health brief";
      wantedBy = ["timers.target"];
      timerConfig = {
        OnCalendar = "daily";
        RandomizedDelaySec = "15m";
        Persistent = true;
      };
    };
  };
}
