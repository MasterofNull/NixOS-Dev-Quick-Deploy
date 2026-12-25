{
  lib,
  config,
  pkgs,
  ...
}:
# ---------------------------------------------------------------------------
# Desktop role — COSMIC desktop environment with cosmic-greeter.
#
# Activated when: mySystem.roles.desktop.enable = true
#
# Provisions:
#   - COSMIC desktop + cosmic-greeter (replaces GDM/GNOME)
#   - Hyprland (available alongside COSMIC)
#   - Wayland session environment variables
#   - PipeWire audio, NetworkManager, Bluetooth
#   - GNOME keyring (secrets + SSH unlock, PAM-integrated)
#   - XDG portals: COSMIC → Hyprland → GNOME fallback (NIX-ISSUE-013)
#   - Flatpak + Flathub remote (idempotent oneshot)
#   - Printing, core fonts
#
# Auto-login is intentionally OFF by default (security).
# Enable in per-host default.nix for personal single-user workstations.
# ---------------------------------------------------------------------------
let
  cfg = config.mySystem;
  desktopEnabled = cfg.roles.desktop.enable;
  primaryGroup = lib.attrByPath ["users" "users" cfg.primaryUser "group"] "users" config;
  cosmicThemeDarkPalette = builtins.readFile (../../../templates + "/Royal Wine-inner.ron");

  # XDG portal backend selection.
  # services.desktopManager.cosmic.enable and programs.hyprland.enable already
  # register xdg-desktop-portal-cosmic / xdg-desktop-portal-hyprland upstream;
  # adding them manually here creates duplicate D-Bus service files
  # (dbus-broker-launch: "Ignoring duplicate name"). Only add GNOME portal as a
  # fallback when neither COSMIC nor Hyprland is active (NIX-ISSUE-013).
  hasCosmicPortal = builtins.hasAttr "xdg-desktop-portal-cosmic" pkgs;
  hasGnomePortal = builtins.hasAttr "xdg-desktop-portal-gnome" pkgs;

  extraPortals =
    lib.optional (!config.services.desktopManager.cosmic.enable && !config.programs.hyprland.enable && !hasCosmicPortal && hasGnomePortal)
    pkgs.xdg-desktop-portal-gnome;
in {
  config = lib.mkIf desktopEnabled {
    # Shorten user-session stop timeout so hung GUI app scopes (for example
    # codium descendants) do not block shutdown for the default 90s.
    systemd.user.settings.Manager.DefaultTimeoutStopSec = lib.mkDefault "20s";

    # ---- Boot target -------------------------------------------------------
    systemd.defaultUnit = lib.mkDefault "graphical.target";

    # ---- Desktop environment: COSMIC + cosmic-greeter ----------------------
    # GDM/GNOME are intentionally omitted; cosmic-greeter handles the login
    # screen and COSMIC handles the session.
    services.desktopManager.cosmic.enable = lib.mkDefault true;
    services.displayManager.cosmic-greeter.enable = lib.mkDefault true;
    services.displayManager.defaultSession = lib.mkDefault "cosmic";

    # Hyprland is opt-in per host (COSMIC is the primary desktop; enabling
    # Hyprland by default pulls xdg-desktop-portal-hyprland into COSMIC sessions
    # and causes duplicate D-Bus portal registrations).
    programs.hyprland.enable = lib.mkDefault false;

    # Auto-login: off by default. Override in per-host default.nix:
    #   services.displayManager.autoLogin = { enable = true; user = "alice"; };
    services.displayManager.autoLogin.enable = lib.mkDefault false;
    services.displayManager.autoLogin.user = lib.mkDefault cfg.primaryUser;

    # ---- Wayland session environment ---------------------------------------
    environment.sessionVariables = {
      QT_QPA_PLATFORM = lib.mkDefault "wayland";
      MOZ_ENABLE_WAYLAND = lib.mkDefault "1";
      NIXOS_OZONE_WL = lib.mkDefault "1";
      COSMIC_DATA_CONTROL_ENABLED = lib.mkDefault "1";
      XDG_DATA_HOME = lib.mkDefault "$HOME/.local/share";
      # XDG_DATA_DIRS is NOT set here.  services.flatpak.enable handles
      # adding /var/lib/flatpak/exports/share and the per-user export path
      # via /etc/profile.d/flatpak.sh.  Hardcoding it here caused both paths
      # to be inserted TWICE, making every Flatpak app appear twice in the
      # COSMIC launcher (NIX-ISSUE: fix-duplicate-flatpaks-whq2y).

      # HDR support (Linux 6.19+ with DRM Color Pipeline API)
      # Enables hardware HDR for games and video; COSMIC Epoch 2 will use this.
      ENABLE_HDR_WSI = lib.mkDefault "1";
      DXVK_HDR = lib.mkDefault "1";
    };

    # ---- Audio -------------------------------------------------------------
    security.rtkit.enable = lib.mkDefault true;
    services.pulseaudio.enable = lib.mkDefault false;
    services.pipewire = {
      enable = lib.mkDefault true;
      package = lib.mkDefault (pkgs.fastLaneLeaf.pipewire or pkgs.pipewire);
      alsa.enable = lib.mkDefault true;
      alsa.support32Bit = lib.mkDefault true;
      pulse.enable = lib.mkDefault true;
      wireplumber.enable = lib.mkDefault true;
    };
    # NixOS 26.11 deprecated services.pipewire.jack.enable (global LD_LIBRARY_PATH
    # impurity). JACK clients run via the `pw-jack <app>` wrapper instead.
    environment.systemPackages =
      [config.services.pipewire.package.jack]
      # Monitoring/network TUIs launched by `sysmenu` (nix/home/cosmic-admin.nix).
      # bandwhich and trippy come from the capability wrappers below.
      ++ (with pkgs; [
        fuzzel
        wl-clipboard
        amdgpu_top
        nvtopPackages.amd
        systemctl-tui
        bluetui
        wiremix
        sniffnet
        cosmic-ext-applet-minimon
      ]);

    # Raw-socket capture without setuid: file capabilities only, wheel-only exec.
    security.wrappers = let
      rawNet = source: {
        inherit source;
        capabilities = "cap_net_raw,cap_net_admin+eip";
        owner = "root";
        group = "wheel";
        permissions = "u+rx,g+rx";
      };
    in {
      bandwhich = rawNet "${pkgs.bandwhich}/bin/bandwhich";
      trip = rawNet "${pkgs.trippy}/bin/trip";
    };

    # Disable wireplumber's libcamera UVC monitor to prevent SIGABRT crash.
    # Root cause: libcamera's PipelineHandlerUVC::match() calls LOG(Fatal) when
    # the UVC pipeline cannot bind, which invokes abort() via LogMessage dtor.
    # wireplumber then receives SIGABRT and core-dumps.
    # Fix: disable the "monitor.libcamera" component in the main wireplumber profile.
    # This has no effect on USB webcams through the kernel V4L2 path, which
    # wireplumber's "monitor.v4l2" handles independently.
    # Reference: NIX-ISSUE-010 / CLAUDE.md recurring errors table.
    services.pipewire.wireplumber.extraConfig."10-disable-libcamera" = {
      "wireplumber.profiles".main."monitor.libcamera" = "disabled";
    };

    # ---- Networking --------------------------------------------------------
    networking.networkmanager.enable = lib.mkDefault true;

    # ---- Bluetooth ---------------------------------------------------------
    hardware.bluetooth = {
      enable = lib.mkDefault true;
      powerOnBoot = lib.mkDefault true;
      settings = {
        General = {
          FastConnectable = lib.mkDefault true;
          Experimental = lib.mkDefault true;
          JustWorksRepairing = lib.mkDefault "always";
        };
        Policy = {
          AutoEnable = lib.mkDefault true;
          ReconnectAttempts = lib.mkDefault 7;
          ReconnectIntervals = lib.mkDefault "1,2,4,8,16,32,64";
        };
      };
    };
    # COSMIC ships native CosmicAppletBluetooth (+ bluetui for power users);
    # keep blueman off on COSMIC so it does not spawn duplicate tray icons.
    services.blueman.enable = lib.mkDefault (!(config.services.desktopManager.cosmic.enable or false));

    # Qt6 apps & qt6ct expect QT_QPA_PLATFORMTHEME=qt6ct (COSMIC/NixOS qt.nix
    # defaults to qt5ct, causing qt6ct to warn "The application is not configured correctly").
    environment.variables.QT_QPA_PLATFORMTHEME = lib.mkForce "qt6ct";

    # ---- GNOME keyring (secrets / SSH key unlock) -------------------------
    # gnome-keyring unlocks SSH keys and stores secrets (GPG, passwords).
    # PAM integration ensures the keyring is unlocked automatically at login.
    # gcr-ssh-agent replaces the keyring SSH component in nixpkgs ≥ 26.05;
    # guard it so 25.11 builds don't fail on a missing option.
    services.gnome.gnome-keyring.enable = lib.mkDefault true;
    services.gnome.gcr-ssh-agent.enable =
      lib.mkIf (lib.versionAtLeast lib.version "26.05") (lib.mkDefault true);

    # Disable Tracker/tinysparql on COSMIC — not needed, adds startup weight.
    services.gnome.tinysparql.enable =
      lib.mkIf (lib.versionAtLeast lib.version "25.11") (lib.mkDefault false);

    security.pam.services = {
      greetd.enableGnomeKeyring = lib.mkDefault true;
      login.enableGnomeKeyring = lib.mkDefault true;
      passwd.enableGnomeKeyring = lib.mkDefault true;
    };

    # ---- XDG desktop portals -----------------------------------------------
    # Required for Flatpak file-picker, screenshot, screen-cast, etc.
    xdg.portal = {
      enable = lib.mkDefault true;
      extraPortals = lib.mkDefault extraPortals;
      config.common.default = lib.mkDefault "*";
    };

    # ---- Flatpak -----------------------------------------------------------
    # Only the system Flatpak daemon is enabled here (required for portal
    # infrastructure and xdg-desktop-portal integration).  All app installs
    # are done at user-scope via home.activation.addFlathubUserRemote in
    # nix/home/base.nix and scripts/data/sync-flatpak-profile.sh --scope user.
    # This prevents every app from appearing twice in the COSMIC launcher:
    # the launcher scans both system and user export paths, so installing the
    # same app at both levels creates duplicates.
    services.flatpak.enable = lib.mkDefault true;

    # ---- Geolocation (GeoClue2) --------------------------------------------
    # Required by COSMIC settings daemon for automatic day/night theme switching
    # and timezone detection.  Privacy note: location is only exposed to apps
    # that have been granted access (see services.geoclue2.appConfig).
    services.geoclue2 = {
      enable = lib.mkDefault true;
      enableWifi = lib.mkDefault true;
      submitData = lib.mkDefault false;
      geoProviderUrl = lib.mkDefault "https://api.beacondb.net/v1/geolocate";
      appConfig."com.system76.CosmicSettings" = {
        isAllowed = true;
        isSystem = true;
        users = [];
      };
    };

    services.upower.enable = lib.mkDefault true;
    programs.wireshark.enable = lib.mkDefault true;

    # ---- cosmic-greeter runtime directories --------------------------------
    # cosmic-greeter requires several config subdirectories to exist under
    # /var/lib/cosmic-greeter at first boot, otherwise the greeter silently
    # falls back to a blank session or fails to start.
    # Created via systemd-tmpfiles so they survive across nixos-rebuild.
    systemd.tmpfiles.rules = lib.mkAfter [
      "d /var/lib/cosmic-greeter                                             0750 cosmic-greeter cosmic-greeter -"
      "d /var/lib/cosmic-greeter/.config                                     0750 cosmic-greeter cosmic-greeter -"
      "d /var/lib/cosmic-greeter/.config/cosmic                              0750 cosmic-greeter cosmic-greeter -"
      "d /var/lib/cosmic-greeter/.config/cosmic/com.system76.CosmicComp      0750 cosmic-greeter cosmic-greeter -"
      "d /var/lib/cosmic-greeter/.config/cosmic/com.system76.CosmicComp/v1   0750 cosmic-greeter cosmic-greeter -"
      "d /var/lib/cosmic-greeter/.config/cosmic/com.system76.CosmicTheme.Dark 0750 cosmic-greeter cosmic-greeter -"
      "d /var/lib/cosmic-greeter/.config/cosmic/com.system76.CosmicTheme.Dark/v1 0750 cosmic-greeter cosmic-greeter -"
      "d /var/lib/cosmic-greeter/.config/cosmic/com.system76.CosmicTheme.Dark.Builder 0750 cosmic-greeter cosmic-greeter -"
      "d /var/lib/cosmic-greeter/.config/cosmic/com.system76.CosmicTheme.Dark.Builder/v1 0750 cosmic-greeter cosmic-greeter -"
      "d /var/lib/cosmic-greeter/.config/cosmic/com.system76.CosmicTheme.Mode 0750 cosmic-greeter cosmic-greeter -"
      "d /var/lib/cosmic-greeter/.config/cosmic/com.system76.CosmicTheme.Mode/v1 0750 cosmic-greeter cosmic-greeter -"
      "d /var/lib/cosmic-greeter/.config/cosmic/com.system76.CosmicTk        0750 cosmic-greeter cosmic-greeter -"
      "d /var/lib/cosmic-greeter/.config/cosmic/com.system76.CosmicTk/v1     0750 cosmic-greeter cosmic-greeter -"
      # Keep user Flatpak exports writable so per-user app sync can update icons/desktop exports.
      "d /home/${cfg.primaryUser}/.local/share/flatpak/exports                 0755 ${cfg.primaryUser} ${primaryGroup} -"
      "d /home/${cfg.primaryUser}/.local/share/flatpak/exports/share           0755 ${cfg.primaryUser} ${primaryGroup} -"
      "d /home/${cfg.primaryUser}/.local/share/flatpak/exports/share/icons     0755 ${cfg.primaryUser} ${primaryGroup} -"
      "d /home/${cfg.primaryUser}/.local/share/flatpak/exports/share/icons/hicolor 0755 ${cfg.primaryUser} ${primaryGroup} -"
      "z /home/${cfg.primaryUser}/.local/share/flatpak/exports                 - ${cfg.primaryUser} ${primaryGroup} -"
    ];

    systemd.services.cosmic-greeter-config-seed = {
      description = "Seed minimal COSMIC greeter config to avoid parser and watcher churn";
      wantedBy = ["graphical.target"];
      before = ["greetd.service" "cosmic-greeter-daemon.service"];
      after = ["systemd-tmpfiles-setup.service"];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
      };
      script = let
        palettePath = pkgs.writeText "cosmic-greeter-dark-palette.ron" cosmicThemeDarkPalette;
      in ''
        set -eu
        base="/var/lib/cosmic-greeter/.config/cosmic"

        install -d -o cosmic-greeter -g cosmic-greeter -m 0750 \
          "$base/com.system76.CosmicComp/v1" \
          "$base/com.system76.CosmicTheme.Dark/v1" \
          "$base/com.system76.CosmicTheme.Dark.Builder/v1" \
          "$base/com.system76.CosmicTheme.Mode/v1" \
          "$base/com.system76.CosmicTk/v1"

        seed_file() {
          target="$1"
          shift
          if [ ! -s "$target" ]; then
            printf '%s\n' "$1" >"$target"
            chown cosmic-greeter:cosmic-greeter "$target"
            chmod 0640 "$target"
          fi
        }

        if [ ! -s "$base/com.system76.CosmicTheme.Dark/v1/palette" ]; then
          install -o cosmic-greeter -g cosmic-greeter -m 0640 "${palettePath}" "$base/com.system76.CosmicTheme.Dark/v1/palette"
        fi
        # The builder namespace stores a full ThemeBuilder config, not the raw
        # per-palette fragment used in earlier recovery attempts. Wipe any stale
        # builder files and leave the namespace empty so COSMIC falls back to
        # its built-in defaults without parse errors.
        rm -rf "$base/com.system76.CosmicTheme.Dark.Builder/v1"
        install -d -o cosmic-greeter -g cosmic-greeter -m 0750 \
          "$base/com.system76.CosmicTheme.Dark.Builder/v1"

        seed_file "$base/com.system76.CosmicTheme.Dark/v1/name" '"cosmic-dark"'
        seed_file "$base/com.system76.CosmicTheme.Dark/v1/is_dark" 'true'
        seed_file "$base/com.system76.CosmicTheme.Mode/v1/is_dark" 'true'
        seed_file "$base/com.system76.CosmicTk/v1/apply_theme_global" 'true'
        seed_file "$base/com.system76.CosmicTk/v1/header_size" 'Spacious'
        seed_file "$base/com.system76.CosmicTk/v1/interface_density" 'Spacious'
        seed_file "$base/com.system76.CosmicComp/v1/pinned_workspaces" '[]'
        seed_file "$base/com.system76.CosmicComp/v1/input_default" '()'
        seed_file "$base/com.system76.CosmicComp/v1/input_touchpad_override" 'None'
        seed_file "$base/com.system76.CosmicComp/v1/input_devices" '{}'
        seed_file "$base/com.system76.CosmicComp/v1/keyboard_config" '(
            rules: "",
            model: "pc104",
            layout: "us",
            variant: "",
            options: Some("terminate:ctrl_alt_bksp"),
            repeat_delay: 600,
            repeat_rate: 25,
        )'
        seed_file "$base/com.system76.CosmicComp/v1/autotile" 'false'
        seed_file "$base/com.system76.CosmicComp/v1/cursor_follows_focus" 'false'
        seed_file "$base/com.system76.CosmicComp/v1/focus_follows_cursor_delay" '250'
        seed_file "$base/com.system76.CosmicComp/v1/descale_xwayland" 'false'
        seed_file "$base/com.system76.CosmicComp/v1/xwayland_eavesdropping" 'false'
        seed_file "$base/com.system76.CosmicComp/v1/edge_snap_threshold" '10'
        seed_file "$base/com.system76.CosmicComp/v1/accessibility_zoom" '1.0'
        seed_file "$base/com.system76.CosmicComp/v1/focus_follows_cursor" 'false'
        seed_file "$base/com.system76.CosmicComp/v1/workspaces" '(
            workspace_mode: OutputBound,
            workspace_layout: Vertical,
        )'
        seed_file "$base/com.system76.CosmicComp/v1/xkb_config" '(
            rules: "",
            model: "pc104",
            layout: "us",
            variant: "",
            options: None,
            repeat_delay: 600,
            repeat_rate: 25,
        )'
      '';
    };

    # ---- Printing ----------------------------------------------------------
    services.printing.enable = lib.mkDefault true;

    # ---- Fonts -------------------------------------------------------------
    fonts.fontconfig.enable = lib.mkDefault true;
    fonts.fontDir.enable = lib.mkDefault true;
    fonts.packages = lib.mkDefault (with pkgs; [
      noto-fonts
      noto-fonts-cjk-sans
      noto-fonts-color-emoji
      liberation_ttf
      # Popular Nerd Fonts for terminal/prompt tooling (p10k, starship, etc).
      nerd-fonts.meslo-lg
      nerd-fonts.jetbrains-mono
      nerd-fonts.fira-code
      nerd-fonts.hack
    ]);
  };
}
