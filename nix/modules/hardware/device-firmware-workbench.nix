{
  lib,
  config,
  pkgs,
  ...
}: let
  cfg = config.mySystem.hardware.firmwareWorkbench;
  primaryUser = config.mySystem.primaryUser or "";
in {
  options.mySystem.hardware.firmwareWorkbench = {
    enable = lib.mkEnableOption "Open firmware, peripheral longevity, and right-to-repair workbench";

    enableGameControllers = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Install udev rules and input diagnostic tools for game controllers (DualSense, Xbox, 8BitDo, Switch Pro).";
    };

    enablePeripherals = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Install open firmware and configuration tools for keyboards, mice, and USB peripherals (dfu-util, Solaar, libratbag, QMK udev rules, usbutils).";
    };

    enableTabletsAndStreaming = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Install Android/iOS/tablet/streaming device longevity tools (adb, fastboot, Heimdall, scrcpy, libimobiledevice) and Android udev rules.";
    };

    enableEmbedded = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Install embedded, Arduino, ESP, RP2040, and SBC firmware/serial tools (flashrom, openocd, esptool, avrdude, arduino-cli, picotool, tio) and grant dialout/plugdev groups.";
    };

    enableAllFirmware = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Enable hardware.enableAllFirmware for older Wi-Fi, Bluetooth, and NIC chipsets.";
    };
  };

  config = lib.mkIf cfg.enable {
    services.fwupd.enable = lib.mkDefault true;

    services.ratbagd.enable = lib.mkIf cfg.enablePeripherals (lib.mkDefault true);

    hardware.enableAllFirmware = lib.mkIf cfg.enableAllFirmware (lib.mkDefault true);

    services.udev.packages =
      lib.optionals cfg.enableGameControllers [
        pkgs.game-devices-udev-rules
      ]
      ++ lib.optionals cfg.enablePeripherals [
        pkgs.qmk-udev-rules
        pkgs.solaar
        pkgs.libratbag
      ];
      # Note: Android udev access is handled by built-in systemd uaccess rules in nixpkgs.

    environment.systemPackages =
      lib.optionals cfg.enableGameControllers [
        pkgs.evtest
        pkgs.linuxConsoleTools
      ]
      ++ lib.optionals cfg.enablePeripherals [
        pkgs.dfu-util
        pkgs.solaar
        pkgs.libratbag
        pkgs.usbutils
      ]
      ++ lib.optionals cfg.enableTabletsAndStreaming [
        pkgs.android-tools
        pkgs.heimdall
        pkgs.scrcpy
        pkgs.libimobiledevice
      ]
      ++ lib.optionals cfg.enableEmbedded [
        pkgs.flashrom
        pkgs.openocd
        pkgs.esptool
        pkgs.avrdude
        pkgs.arduino-cli
        pkgs.picotool
        pkgs.tio
      ];

    users.groups.plugdev = lib.mkIf cfg.enableEmbedded {};

    users.users = lib.mkIf (cfg.enableEmbedded && primaryUser != "") {
      ${primaryUser}.extraGroups = ["dialout" "plugdev"];
    };
  };
}
