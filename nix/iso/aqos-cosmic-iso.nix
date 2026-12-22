{ modulesPath, pkgs, ... }:

let
  aqosInstallFlake = pkgs.writeShellApplication {
    name = "aqos-install-flake";
    runtimeInputs = with pkgs; [ git jq curl sops age nix coreutils ];
    text = ''
      set -euo pipefail
      PROFILE="''${1:-ai-dev}"
      HOST="''${2:-$(hostname)}"
      USER_NAME="''${3:-$(whoami)}"
      REPO_URL="''${AQOS_REPO_URL:-https://github.com/MasterofNull/NixOS-Dev-Quick-Deploy.git}"
      REPO_BRANCH="''${AQOS_REPO_BRANCH:-main}"
      TARGET_ROOT="''${AQOS_TARGET_ROOT:-/mnt}"
      DEST="''${TARGET_ROOT}/home/''${USER_NAME}/Documents/NixOS-Dev-Quick-Deploy"

      case "$PROFILE" in
        ai-dev|aqos-workstation|gaming|minimal|server) ;;
        *)
          echo "Unsupported profile: $PROFILE (expected: ai-dev|aqos-workstation|gaming|minimal|server)" >&2
          exit 2
          ;;
      esac

      echo "[aqos-install-flake] Profile=$PROFILE Host=$HOST User=$USER_NAME Branch=$REPO_BRANCH Target=$TARGET_ROOT"
      if [[ "''${AQOS_DRY_RUN:-0}" == "1" ]]; then
        echo "[aqos-install-flake] DRY_RUN=1: would clone $REPO_URL ($REPO_BRANCH) -> $DEST and run nixos-install --flake path:$DEST#$HOST-$PROFILE"
        exit 0
      fi

      if [[ ! -d "$TARGET_ROOT/etc/nixos" && ! -d "$TARGET_ROOT/boot" ]]; then
        echo "[aqos-install-flake] Target $TARGET_ROOT is not mounted. Partition and mount your target root at $TARGET_ROOT (or run Calamares first)." >&2
        exit 1
      fi

      mkdir -p "$(dirname "$DEST")"
      if [[ ! -d "$DEST/.git" ]]; then
        git clone --branch "$REPO_BRANCH" "$REPO_URL" "$DEST"
      fi
      nixos-install --no-root-passwd --flake "path:''${DEST}#''${HOST}-''${PROFILE}"
    '';
  };

  aqosDesktopEntry = pkgs.makeDesktopItem {
    name = "aqos-install-flake";
    desktopName = "Install AQ-OS (Flake)";
    comment = "Install NixOS AQ-OS directly from the declarative flake (COSMIC + AI-Dev)";
    exec = "cosmic-term -e aqos-install-flake";
    icon = "system-software-install";
    terminal = false;
    categories = [ "System" "Utility" ];
  };
in
{
  imports = [
    (modulesPath + "/installer/cd-dvd/installation-cd-graphical-calamares.nix")
  ];

  isoImage.volumeID = "AQOS_COSMIC_26_11";
  nix.settings.experimental-features = [ "nix-command" "flakes" ];
  services.desktopManager.cosmic.enable = true;
  services.displayManager.cosmic-greeter.enable = true;

  environment.systemPackages = with pkgs; [
    git
    gh
    jq
    curl
    sops
    age
    parted
    gptfdisk
    btrfs-progs
    nvme-cli
    pciutils
    usbutils
    dmidecode
    python3
    aqosInstallFlake
    aqosDesktopEntry
  ];

  environment.etc."aqos-installer/select-flake-profile" = {
    mode = "0755";
    text = ''
      #!${pkgs.runtimeShell}
      printf '%s\n' ai-dev aqos-workstation gaming minimal server
    '';
  };
}
