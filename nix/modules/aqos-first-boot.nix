{pkgs, ...}: let
  aqosFirstBoot = pkgs.callPackage ../pkgs/aqos-first-boot.nix {};
in {
  environment.systemPackages = [aqosFirstBoot];

  # Runs at first COSMIC login; the script writes a marker and is a no-op afterwards.
  environment.etc."xdg/autostart/aqos-first-boot.desktop".text = ''
    [Desktop Entry]
    Type=Application
    Name=AQ-OS First Boot
    Comment=One-time welcome and convergence helper
    Exec=cosmic-term -e aqos-first-boot
    Terminal=false
    X-GNOME-Autostart-enabled=true
  '';
}
