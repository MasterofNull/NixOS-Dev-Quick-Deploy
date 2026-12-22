{ modulesPath, pkgs, ... }:

{
  imports = [
    (modulesPath + "/installer/cd-dvd/installation-cd-graphical-calamares.nix")
  ];

  nix.settings.experimental-features = [ "nix-command" "flakes" ];
  services.desktopManager.cosmic.enable = true;
  services.displayManager.cosmic-greeter.enable = true;

  environment.systemPackages = with pkgs; [
    git
    jq
    curl
    sops
    age
    pciutils
    usbutils
    dmidecode
    python3
  ];

  environment.etc."aqos-installer/select-flake-profile" = {
    mode = "0755";
    text = ''
      #!${pkgs.runtimeShell}
      printf '%s\n' ai-dev aqos-workstation gaming minimal server
    '';
  };
}
