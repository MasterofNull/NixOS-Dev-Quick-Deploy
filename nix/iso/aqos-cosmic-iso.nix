{
  modulesPath,
  pkgs,
  lib,
  # Flake source snapshot, passed via specialArgs from flake.nix; null = no embedded repo.
  aqosRepoSrc ? null,
  ...
}: let
  excludedTop = [".git" ".agents" ".agent" ".reports" "result" ".direnv" ".venv" "node_modules" ".understand-anything" ".mypy_cache" ".ruff_cache" ".pytest_cache"];
  aqosRepoSnapshot = lib.cleanSourceWith {
    src = aqosRepoSrc;
    name = "aqos-repo-snapshot";
    filter = path: _type: let
      rel = lib.removePrefix (toString aqosRepoSrc + "/") (toString path);
    in
      !(builtins.elem (builtins.head (lib.splitString "/" rel)) excludedTop)
      && !(lib.hasSuffix "__pycache__" rel);
  };

  aqosInstallFlake = pkgs.writeShellApplication {
    name = "aqos-install-flake";
    runtimeInputs = with pkgs; [git jq curl sops age nix coreutils gnused gnutar gawk util-linux mkpasswd nixos-install-tools disko cryptsetup btrfs-progs parted];
    text = ''
      set -euo pipefail

      usage() {
        cat <<'USAGE'
      Usage: aqos-install-flake [--profile P] [--host H] [--user U] [--disk DEV] [--no-luks] [PROFILE [HOST [USER]]]
        Guided install: partitions DEV with disko (GPT, ESP + LUKS2 + Btrfs zstd
        subvolumes @root @home @nix), then nixos-install from the flake.
        --no-luks skips encryption (throwaway VMs only).
        Missing values are prompted for on a TTY. Non-interactive: use flags,
        positional args, or PROFILE / HOST / USER_NAME / AQOS_DISK env vars.
        Password: prompted (hidden) on a TTY, else AQOS_PASSWORD_FILE=<file>.
        LUKS passphrase: prompted (hidden), else AQOS_LUKS_PASSPHRASE_FILE=<file>.
        Env: AQOS_REPO_URL AQOS_REPO_BRANCH AQOS_OFFLINE_REPO (default /etc/aqos-repo) AQOS_TARGET_ROOT
             AQOS_DRY_RUN=1 (scaffold + validate in a temp root, no install)
             AQOS_SKIP_EVAL=1 (dry run: skip flake evaluation)
      USAGE
      }

      PROFILE="''${PROFILE:-}"
      HOST="''${HOST:-}"
      USER_NAME="''${USER_NAME:-}"
      PASSWORD_FILE="''${AQOS_PASSWORD_FILE:-}"
      DISK="''${AQOS_DISK:-}"
      LUKS=1
      LUKS_PASS_FILE="''${AQOS_LUKS_PASSPHRASE_FILE:-}"
      pos=()
      while [[ $# -gt 0 ]]; do
        case "$1" in
          --profile) PROFILE="''${2:?--profile needs a value}"; shift 2 ;;
          --host) HOST="''${2:?--host needs a value}"; shift 2 ;;
          --user) USER_NAME="''${2:?--user needs a value}"; shift 2 ;;
          --disk) DISK="''${2:?--disk needs a value}"; shift 2 ;;
          --no-luks) LUKS=0; shift ;;
          -h|--help) usage; exit 0 ;;
          --) shift; pos+=("$@"); break ;;
          -*) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
          *) pos+=("$1"); shift ;;
        esac
      done
      [[ -z "$PROFILE" && ''${#pos[@]} -ge 1 ]] && PROFILE="''${pos[0]}"
      [[ -z "$HOST" && ''${#pos[@]} -ge 2 ]] && HOST="''${pos[1]}"
      [[ -z "$USER_NAME" && ''${#pos[@]} -ge 3 ]] && USER_NAME="''${pos[2]}"

      DRY_RUN="''${AQOS_DRY_RUN:-0}"
      INTERACTIVE=0
      [[ -t 0 && -t 1 ]] && INTERACTIVE=1

      ask() { # ask VAR "prompt" [default]
        local __var="$1" __prompt="$2" __def="''${3:-}" __ans=""
        read -r -p "$__prompt''${__def:+ [$__def]}: " __ans
        printf -v "$__var" '%s' "''${__ans:-$__def}"
      }

      if [[ -z "$PROFILE" ]]; then
        if [[ $INTERACTIVE -eq 1 ]]; then ask PROFILE "Profile (ai-dev|aqos-workstation|gaming|minimal|server)" ai-dev; else PROFILE=ai-dev; fi
      fi
      if [[ -z "$HOST" && $INTERACTIVE -eq 1 ]]; then ask HOST "Hostname" aqos; fi
      if [[ -z "$USER_NAME" && $INTERACTIVE -eq 1 ]]; then ask USER_NAME "Username"; fi
      if [[ -z "$HOST" || -z "$USER_NAME" ]]; then
        echo "HOST and USER_NAME are required (flags, positional args, env, or a TTY)." >&2
        exit 2
      fi

      case "$PROFILE" in
        ai-dev|aqos-workstation|gaming|minimal|server) ;;
        *)
          echo "Unsupported profile: $PROFILE (expected: ai-dev|aqos-workstation|gaming|minimal|server)" >&2
          exit 2
          ;;
      esac
      if [[ ! "$HOST" =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ ]]; then
        echo "Invalid hostname: $HOST (lowercase letters, digits, hyphens)" >&2
        exit 2
      fi
      if [[ ! "$USER_NAME" =~ ^[a-z_][a-z0-9_-]{0,31}$ || "$USER_NAME" == "root" ]]; then
        echo "Invalid username: $USER_NAME" >&2
        exit 2
      fi

      # Password: held only in a shell variable; hashed via stdin, never in argv/logs.
      PASSWORD=""
      if [[ -n "$PASSWORD_FILE" ]]; then
        IFS= read -r PASSWORD < "$PASSWORD_FILE" || true
      elif [[ $INTERACTIVE -eq 1 ]]; then
        confirm=""
        read -r -s -p "Password for $USER_NAME: " PASSWORD; echo
        read -r -s -p "Confirm password: " confirm; echo
        if [[ "$PASSWORD" != "$confirm" ]]; then echo "Passwords do not match." >&2; exit 2; fi
        confirm=""
      elif [[ "$DRY_RUN" == "1" ]]; then
        PASSWORD="$(head -c 24 /dev/urandom | base64)"
      fi
      if [[ -z "$PASSWORD" ]]; then
        echo "A password is required (TTY prompt or AQOS_PASSWORD_FILE)." >&2
        exit 2
      fi

      # Disk selection (interactive lsblk menu, flag/env otherwise).
      if [[ -z "$DISK" && $INTERACTIVE -eq 1 && "$DRY_RUN" != "1" ]]; then
        lsblk -dpno NAME,SIZE,MODEL,TRAN -e 7,11
        ask DISK "Target disk to ERASE (e.g. /dev/nvme0n1)"
      fi
      if [[ -z "$DISK" && "$DRY_RUN" == "1" ]]; then DISK=/dev/vda; fi
      if [[ -z "$DISK" ]]; then
        echo "A target disk is required (--disk, AQOS_DISK, or a TTY)." >&2
        exit 2
      fi
      if [[ ! "$DISK" =~ ^/dev/[A-Za-z0-9/_.-]+$ ]]; then
        echo "Invalid disk path: $DISK" >&2
        exit 2
      fi
      if [[ "$DRY_RUN" != "1" && ! -b "$DISK" ]]; then
        echo "Not a block device: $DISK" >&2
        exit 2
      fi

      # LUKS passphrase: hidden prompt or file; never argv, logs, or the Nix store.
      LUKS_PASS=""
      if [[ $LUKS -eq 1 && "$DRY_RUN" != "1" ]]; then
        if [[ -n "$LUKS_PASS_FILE" ]]; then
          IFS= read -r LUKS_PASS < "$LUKS_PASS_FILE" || true
        elif [[ $INTERACTIVE -eq 1 ]]; then
          confirm=""
          read -r -s -p "LUKS disk-encryption passphrase: " LUKS_PASS; echo
          read -r -s -p "Confirm passphrase: " confirm; echo
          if [[ "$LUKS_PASS" != "$confirm" ]]; then echo "Passphrases do not match." >&2; exit 2; fi
          confirm=""
        fi
        if [[ -z "$LUKS_PASS" ]]; then
          echo "A LUKS passphrase is required (TTY prompt or AQOS_LUKS_PASSPHRASE_FILE); pass --no-luks to skip encryption." >&2
          exit 2
        fi
      fi

      REPO_URL="''${AQOS_REPO_URL:-https://github.com/MasterofNull/NixOS-Dev-Quick-Deploy.git}"
      REPO_BRANCH="''${AQOS_REPO_BRANCH:-main}"
      OFFLINE_REPO="''${AQOS_OFFLINE_REPO:-/etc/aqos-repo}"
      TARGET_ROOT="''${AQOS_TARGET_ROOT:-}"
      if [[ -z "$TARGET_ROOT" ]]; then
        if [[ "$DRY_RUN" == "1" ]]; then TARGET_ROOT="$(mktemp -d /tmp/aqos-dry-run.XXXXXX)"; else TARGET_ROOT=/mnt; fi
      fi
      DEST="$TARGET_ROOT/home/$USER_NAME/Documents/NixOS-Dev-Quick-Deploy"
      FLAKE_ATTR="$HOST-$PROFILE"

      echo "[aqos-install-flake] Profile=$PROFILE Host=$HOST User=$USER_NAME Target=$TARGET_ROOT DryRun=$DRY_RUN"

      # 0. Partition + mount with disko (opinionated: GPT, ESP, [LUKS2], Btrfs zstd subvolumes).
      DISKO_NIX="$(mktemp /tmp/aqos-disko.XXXXXX.nix)"
      {
        echo '{'
        echo '  disko.devices.disk.main = {'
        echo '    type = "disk";'
        echo "    device = \"$DISK\";"
        echo '    content = { type = "gpt"; partitions = {'
        echo '      ESP = { size = "512M"; type = "EF00"; content = { type = "filesystem"; format = "vfat"; mountpoint = "/boot"; mountOptions = [ "umask=0077" ]; }; };'
        if [[ $LUKS -eq 1 ]]; then
          echo '      cryptroot = { size = "100%"; content = { type = "luks"; name = "cryptroot"; passwordFile = "/run/aqos-luks.key"; settings = { allowDiscards = true; };'
          echo '        content = {'
        else
          echo '      root = { size = "100%"; content = {'
        fi
        echo '          type = "btrfs"; extraArgs = [ "-f" ];'
        echo '          subvolumes = {'
        echo '            "@root" = { mountpoint = "/"; mountOptions = [ "compress=zstd" "noatime" ]; };'
        echo '            "@home" = { mountpoint = "/home"; mountOptions = [ "compress=zstd" "noatime" ]; };'
        echo '            "@nix" = { mountpoint = "/nix"; mountOptions = [ "compress=zstd" "noatime" ]; };'
        echo '          };'
        if [[ $LUKS -eq 1 ]]; then echo '        }; }; };'; else echo '      }; };'; fi
        echo '    }; };'
        echo '  };'
        echo '}'
      } > "$DISKO_NIX"
      echo "[aqos-install-flake] Disk plan: disk=$DISK luks=$LUKS fs=btrfs(zstd) subvolumes=@root,@home,@nix"
      if [[ "$DRY_RUN" == "1" ]]; then
        echo "[aqos-install-flake] DRY_RUN: would run: disko --mode destroy,format,mount $DISKO_NIX"
      else
        echo "[aqos-install-flake] About to ERASE $DISK."
        if [[ $INTERACTIVE -eq 1 ]]; then
          ask CONFIRM_ERASE "Type YES to erase $DISK and install"
          [[ "$CONFIRM_ERASE" == "YES" ]] || { echo "Aborted." >&2; exit 1; }
        fi
        if [[ $LUKS -eq 1 ]]; then
          trap 'if [[ -f /run/aqos-luks.key ]]; then : > /run/aqos-luks.key; rm -f /run/aqos-luks.key; fi; rm -f "$DISKO_NIX"' EXIT
          (umask 077; printf '%s' "$LUKS_PASS" > /run/aqos-luks.key)
          LUKS_PASS=""
        else
          trap 'rm -f "$DISKO_NIX"' EXIT
        fi
        disko --mode destroy,format,mount "$DISKO_NIX"
        [[ $LUKS -eq 1 ]] && : > /run/aqos-luks.key
        rm -f /run/aqos-luks.key
      fi
      mkdir -p "$TARGET_ROOT/etc/nixos"

      # 1. Password hash -> target-local file (never the Nix store).
      PW_DIR="$TARGET_ROOT/etc/aqos-passwords"
      install -d -m 0700 "$PW_DIR"
      (umask 077; printf '%s\n' "$PASSWORD" | mkpasswd -m sha-512 -s > "$PW_DIR/$USER_NAME.hash")
      chmod 0600 "$PW_DIR/$USER_NAME.hash"
      PASSWORD=""

      # 2. Flake repo into DEST (offline copy preferred, else clone).
      mkdir -p "$DEST"
      if [[ -f "$DEST/flake.nix" ]]; then
        echo "[aqos-install-flake] Reusing existing repo at $DEST"
      elif [[ -n "$OFFLINE_REPO" && -f "$OFFLINE_REPO/flake.nix" ]]; then
        echo "[aqos-install-flake] Copying offline repo $OFFLINE_REPO"
        tar -C "$OFFLINE_REPO" --exclude=.git --exclude=.agents --exclude=result --mode=u+w -cf - . | tar -C "$DEST" -xf -
      else
        rmdir "$DEST" 2>/dev/null || true
        git clone --branch "$REPO_BRANCH" "$REPO_URL" "$DEST"
      fi
      if [[ ! -e "$DEST/.git" ]]; then git -C "$DEST" init -q; fi

      # 3. Hardware config: reuse Calamares/previous output, else generate.
      HW_SRC="$TARGET_ROOT/etc/nixos/hardware-configuration.nix"
      if [[ ! -s "$HW_SRC" ]]; then
        if [[ "$DRY_RUN" == "1" ]]; then
          printf '%s\n' '{ ... }: {}' > "$HW_SRC"
        else
          nixos-generate-config --root "$TARGET_ROOT" --show-hardware-config > "$HW_SRC"
        fi
      fi

      # 4. Scaffold nix/hosts/<host>/ from nix/hosts/_example/.
      HOST_DIR="$DEST/nix/hosts/$HOST"
      SAMPLE="$DEST/nix/hosts/_example"
      if [[ -e "$HOST_DIR/facts.nix" ]]; then
        echo "[aqos-install-flake] Host $HOST already exists in the repo ($HOST_DIR); refusing to overwrite." >&2
        exit 1
      fi
      mkdir -p "$HOST_DIR"
      FW=bios
      [[ -d /sys/firmware/efi ]] && FW=efi
      RAM_GB="$(awk '/^MemTotal:/ {printf "%d", ($2 / 1048576) + 0.5}' /proc/meminfo)"
      sed \
        -e "s|hostName    = \"myhostname\";|hostName    = \"$HOST\";|" \
        -e "s|primaryUser = \"myuser\";|primaryUser = \"$USER_NAME\";|" \
        -e "s|profile     = \"ai-dev\";|profile     = \"$PROFILE\";|" \
        -e "s|firmwareType         = \"efi\";|firmwareType         = \"$FW\";|" \
        -e "s|systemRamGb          = 32;|systemRamGb          = ''${RAM_GB:-8};|" \
        "$SAMPLE/facts.nix.sample" > "$HOST_DIR/facts.nix"
      cp "$HW_SRC" "$HOST_DIR/hardware-configuration.nix"
      cp "$SAMPLE/home.nix.sample" "$HOST_DIR/home.nix"
      cp "$DISKO_NIX" "$HOST_DIR/disko-install.nix"
      cat > "$HOST_DIR/default.nix" <<NIX
      { lib, ... }:
      {
        imports =
          [ ./facts.nix ../../modules/aqos-first-boot.nix ]
          ++ lib.optionals (builtins.pathExists ./hardware-configuration.nix) [ ./hardware-configuration.nix ];

        # Created by aqos-install-flake; the hash lives on the target, not in the Nix store.
        # disko-install.nix records the install-time layout; filesystems come from hardware-configuration.nix.
        users.users.$USER_NAME.hashedPasswordFile = "/etc/aqos-passwords/$USER_NAME.hash";
      }
      NIX
      awk -v want="hostName    = \"$HOST\";" 'index($0, want) {f=1} END {exit !f}' "$HOST_DIR/facts.nix" \
        || { echo "[aqos-install-flake] facts.nix scaffold did not apply hostname" >&2; exit 1; }
      git -C "$DEST" add -f "nix/hosts/$HOST"
      echo "[aqos-install-flake] Scaffolded $HOST_DIR"

      # 5. Validate (dry run) or install.
      if [[ "$DRY_RUN" == "1" ]]; then
        if [[ "''${AQOS_SKIP_EVAL:-0}" != "1" ]]; then
          nix eval --raw "path:$DEST#nixosConfigurations.\"$FLAKE_ATTR\".config.users.users.\"$USER_NAME\".hashedPasswordFile"
          echo
        fi
        echo "[aqos-install-flake] DRY_RUN=1 complete: scaffold OK at $DEST (target root $TARGET_ROOT)"
        exit 0
      fi

      nixos-install --no-root-passwd --flake "path:$DEST#$FLAKE_ATTR"
      nixos-enter --root "$TARGET_ROOT" -c "chown -R $USER_NAME: /home/$USER_NAME" \
        || echo "[aqos-install-flake] WARN: could not chown /home/$USER_NAME; run it after first boot." >&2
    '';
  };

  aqosFirstBoot = pkgs.callPackage ../pkgs/aqos-first-boot.nix {};

  aqosDesktopEntry = pkgs.makeDesktopItem {
    name = "aqos-install-flake";
    desktopName = "Install AQ-OS";
    comment = "Install NixOS AQ-OS directly from the declarative flake (COSMIC + AI-Dev)";
    exec = "cosmic-term -e aqos-install-flake";
    icon = "system-software-install";
    terminal = false;
    categories = ["System" "Utility"];
  };
in {
  imports = [
    (modulesPath + "/installer/cd-dvd/installation-cd-graphical-calamares.nix")
  ];

  isoImage.volumeID = "AQOS_COSMIC_26_11";
  nix.settings.experimental-features = ["nix-command" "flakes"];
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
    aqosFirstBoot
    disko
  ];

  environment.etc."aqos-repo" = lib.mkIf (aqosRepoSrc != null) {source = aqosRepoSnapshot;};

  environment.etc."aqos-installer/select-flake-profile" = {
    mode = "0755";
    text = ''
      #!${pkgs.runtimeShell}
      printf '%s\n' ai-dev aqos-workstation gaming minimal server
    '';
  };
}
