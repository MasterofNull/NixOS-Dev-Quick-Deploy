{
  lib,
  config,
  pkgs,
  ...
}: let
  cfg = config.mySystem.hardware.batteryCare;

  applyScript = pkgs.writeShellScript "ouros-battery-care-apply" ''
    set -euo pipefail
    bat_dir="/sys/class/power_supply/${cfg.batteryName}"
    start_file="''${bat_dir}/charge_control_start_threshold"
    end_file="''${bat_dir}/charge_control_end_threshold"

    # Graceful no-op on VMs, desktops, or hardware without threshold sysfs nodes.
    if [[ ! -f "''${end_file}" ]]; then
      exit 0
    fi

    target_start="${toString cfg.startThreshold}"
    target_end="${toString cfg.endThreshold}"
    cur_start=0
    if [[ -r "''${start_file}" ]]; then
      cur_start="$(cat "''${start_file}" 2>/dev/null || echo 0)"
      [[ "''${cur_start}" =~ ^[0-9]+$ ]] || cur_start=0
    fi

    # ThinkPad EC rejects EINVAL whenever start >= end at the moment of write.
    # Lowering below current start must write start first; otherwise write end first.
    if (( target_end <= cur_start )) && [[ -f "''${start_file}" ]]; then
      printf '%s\n' "''${target_start}" > "''${start_file}"
      printf '%s\n' "''${target_end}" > "''${end_file}"
    else
      printf '%s\n' "''${target_end}" > "''${end_file}"
      if [[ -f "''${start_file}" ]]; then
        printf '%s\n' "''${target_start}" > "''${start_file}"
      fi
    fi
  '';
in {
  options.mySystem.hardware.batteryCare = {
    enable = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Enable declarative ThinkPad battery charge start/end threshold protection.";
    };

    startThreshold = lib.mkOption {
      type = lib.types.ints.between 0 99;
      default = 75;
      description = "Battery percentage below which charging begins.";
    };

    endThreshold = lib.mkOption {
      type = lib.types.ints.between 1 100;
      default = 80;
      description = "Battery percentage at which charging stops.";
    };

    batteryName = lib.mkOption {
      type = lib.types.str;
      default = "BAT0";
      description = "Power supply sysfs device name under /sys/class/power_supply.";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = cfg.startThreshold < cfg.endThreshold;
        message = "mySystem.hardware.batteryCare.startThreshold (${toString cfg.startThreshold}) must be strictly less than endThreshold (${toString cfg.endThreshold}).";
      }
    ];

    services.udev.extraRules = ''
      ACTION=="add|change", SUBSYSTEM=="power_supply", KERNEL=="${cfg.batteryName}", TEST=="charge_control_end_threshold", RUN+="${applyScript}"
    '';

    systemd.services.ouros-battery-care = {
      description = "Apply ThinkPad battery charge thresholds (${cfg.batteryName}: ${toString cfg.startThreshold}%/${toString cfg.endThreshold}%)";
      after = ["multi-user.target"];
      wantedBy = ["multi-user.target"];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = "${applyScript}";
        NoNewPrivileges = true;
        PrivateTmp = true;
        PrivateNetwork = true;
        ProtectHome = true;
      };
    };
  };
}
