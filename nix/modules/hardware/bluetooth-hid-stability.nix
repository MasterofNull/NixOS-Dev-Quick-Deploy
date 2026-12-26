{
  config,
  ...
}: {
  # Keep Bluetooth HID peripherals (e.g. RD 75-1 keyboard, BT5.4 Mouse) active
  # across idle windows and disable USB autosuspend on the Realtek 0bda:4852
  # Bluetooth controller immediately on activation and on udev add/change.
  environment.etc."bluetooth/input.conf".text = ''
    [General]
    IdleTimeout=0
    UserspaceHID=true
  '';

  systemd.services.bluetooth.restartTriggers = [
    config.environment.etc."bluetooth/input.conf".source
  ];

  services.udev.extraRules = ''
    ACTION=="add|change", SUBSYSTEM=="usb", ATTR{idVendor}=="0bda", ATTR{idProduct}=="4852", ATTR{power/control}="on", ATTR{power/autosuspend_delay_ms}="-1"
  '';

  system.activationScripts.disableRealtekBtAutosuspend = {
    deps = [];
    text = ''
      for dev in /sys/bus/usb/devices/*; do
        [ -f "$dev/idVendor" ] && [ -f "$dev/idProduct" ] || continue
        vendor=$(cat "$dev/idVendor" 2>/dev/null || true)
        product=$(cat "$dev/idProduct" 2>/dev/null || true)
        if [ "$vendor" = "0bda" ] && [ "$product" = "4852" ]; then
          if [ -w "$dev/power/control" ]; then
            echo on > "$dev/power/control" 2>/dev/null || true
          fi
          if [ -w "$dev/power/autosuspend_delay_ms" ]; then
            echo -1 > "$dev/power/autosuspend_delay_ms" 2>/dev/null || true
          fi
        fi
      done
    '';
  };
}
