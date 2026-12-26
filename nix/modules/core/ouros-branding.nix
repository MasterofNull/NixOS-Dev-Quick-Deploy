{
  config,
  lib,
  pkgs,
  ...
}: let
  cfg = config.mySystem.branding;
  attentionDir = "${config.mySystem.mcpServers.repoPath}/.agents/attention";
  emblem256 = ../../../assets/branding/ouros/ouros-emblem-256.png;
  emblem128 = ../../../assets/branding/ouros/ouros-emblem-128.png;
  bannerTxt = ../../../assets/branding/ouros/ouros-banner.txt;
  sprite56 = ../../../assets/branding/ouros/ouros-sprite-56.rgb;

  ourosPlymouthTheme = pkgs.stdenvNoCC.mkDerivation {
    pname = "ouros-plymouth-theme";
    version = "1.0.0";
    dontUnpack = true;
    installPhase = ''
      mkdir -p "$out/share/plymouth/themes/ouros"
      for frame in ${../../../assets/branding/ouros/spinner}/frame-*.png; do
        name=$(basename "$frame")
        cp "$frame" "$out/share/plymouth/themes/ouros/spinner-${"$"}{name#frame-}"
      done
      cp ${emblem256} "$out/share/plymouth/themes/ouros/logo.png"

      cat > "$out/share/plymouth/themes/ouros/ouros.plymouth" <<EOF
      [Plymouth Theme]
      Name=Ouros
      Description=Ouros Ouroboros Boot Splash
      ModuleName=script

      [script]
      ImageDir=$out/share/plymouth/themes/ouros
      ScriptFile=$out/share/plymouth/themes/ouros/ouros.script
      EOF

      cat > "$out/share/plymouth/themes/ouros/ouros.script" <<'SCRIPT'
      Window.SetBackgroundTopColor(0.05, 0.06, 0.07);
      Window.SetBackgroundBottomColor(0.05, 0.06, 0.07);
      width = Window.GetWidth() - 160;
      height = Window.GetHeight();
      font = "Monospace 11";
      step = Image.Text("Ag",1,1,1,1,font).GetHeight() + 3;
      count = 0;
      while (count < 40 && (count + 1) * step <= height - 64) {
        rows[count] = Sprite();
        rows[count].SetPosition(16, 8 + count * step, 1);
        count++;
      }

      fun log_line(line) {
        if (!line || count < 1 || width < 1) return;
        image = Image.Text(line,0.88,0.91,0.95,1,font);
        if (image.GetWidth() > width)
          image = image.Crop(0,0,width,step);
        for (i = 0; i < count - 1; i++) {
          global.lines[i] = lines[i+1];
          if (lines[i]) rows[i].SetImage(lines[i]);
        }
        global.lines[count-1] = image;
        rows[count-1].SetImage(image);
      }
      Plymouth.SetUpdateStatusFunction(log_line);
      Plymouth.SetMessageFunction(log_line);

      x = Window.GetWidth() - 124;
      for (i = 0; i < 16; i++) {
        prefix = "";
        if (i < 10) prefix = "0";
        frames[i] = Image("spinner-" + prefix + i + ".png");
      }
      spinner = Sprite(frames[0]);
      spinner.SetPosition(x,16,2);
      label = Image.Text("OUROS " + Plymouth.GetMode(),0.2,0.83,0.6,1,"Monospace 9");
      if (label.GetWidth() > 120) label = label.Scale(120,label.GetHeight());
      hud = Sprite(label);
      hud.SetPosition(x,116,2);
      ticks = 0;
      fun refresh_callback() {
        global.ticks = (ticks + 1) % 80;
        spinner.SetImage(frames[Math.Int(ticks / 5)]);
      }
      Plymouth.SetRefreshFunction(refresh_callback);

      password = Sprite();
      password.SetPosition(16,height-40,3);
      fun display_password_callback(prompt, bullets) {
        dots = "";
        for (i = 0; i < bullets; i++) dots = dots + "•";
        image = Image.Text(prompt + "  " + dots,0.88,0.91,0.98,1,font);
        if (image.GetWidth() > Window.GetWidth()-32)
          image = image.Scale(Window.GetWidth()-32,step);
        password.SetImage(image);
        password.SetOpacity(1);
      }
      Plymouth.SetDisplayPasswordFunction(display_password_callback);
      fun display_normal_callback() {
        password.SetOpacity(0);
      }
      Plymouth.SetDisplayNormalFunction(display_normal_callback);
      SCRIPT
    '';
  };

  ourosAssetsPkg = pkgs.stdenvNoCC.mkDerivation {
    pname = "ouros-branding-assets";
    version = "1.0.0";
    dontUnpack = true;
    installPhase = ''
      mkdir -p "$out/bin" \
               "$out/share/icons/hicolor/256x256/apps" \
               "$out/share/icons/hicolor/128x128/apps" \
               "$out/share/pixmaps" \
               "$out/share/ouros"
      cp ${emblem256} "$out/share/icons/hicolor/256x256/apps/ouros.png"
      cp ${emblem128} "$out/share/icons/hicolor/128x128/apps/ouros.png"
      cp ${emblem256} "$out/share/pixmaps/ouros.png"
      cp -r ${../../../assets/branding/ouros/spinner} "$out/share/ouros/spinner"
      cp ${bannerTxt} "$out/share/ouros/banner.txt"
      cp ${sprite56} "$out/share/ouros/sprite-56.rgb"
      install -m 0755 ${../../../scripts/system/ouros} "$out/bin/ouros"
      install -m 0755 ${../../../scripts/system/ouros-update} "$out/bin/ouros-update"
      install -m 0755 ${../../../scripts/system/ouros-boot-verify} "$out/bin/ouros-boot-verify"
      install -m 0755 ${../../../scripts/system/ouros-update-available} "$out/bin/ouros-update-available"
      install -m 0755 ${../../../scripts/system/ouros-menu} "$out/bin/ouros-menu"
      install -m 0755 ${../../../scripts/system/ouros-credits} "$out/bin/ouros-credits"
      mkdir -p "$out/share/ouros/credits"
      cp ${../../../flake.lock} "$out/share/ouros/credits/flake.lock"
      cp ${../../../nix/pins/nvfetcher.toml} "$out/share/ouros/credits/nvfetcher.toml"
      install -m 0755 ${../../../scripts/system/ouros-keybindings} "$out/bin/ouros-keybindings"
      install -m 0755 ${../../../scripts/system/ouros-screensaver} "$out/bin/ouros-screensaver"
      install -m 0755 ${../../../scripts/system/ouros-spinner} "$out/bin/ouros-spinner"
      install -m 0755 ${../../../scripts/system/ouros-dns} "$out/bin/ouros-dns"
      install -m 0755 ${../../../scripts/system/ouros-power} "$out/bin/ouros-power"
      install -m 0755 ${../../../scripts/system/aq-battery-mode} "$out/bin/aq-battery-mode"
      install -m 0755 ${../../../scripts/system/ouros-init} "$out/bin/ouros-init"
      install -m 0755 ${../../../scripts/deploy/ouros-host-init} "$out/bin/ouros-host-init"
      mkdir -p "$out/share/ouros/host-init/_example"
      install -m 0755 ${../../../scripts/deploy/aq-hw-profile} "$out/share/ouros/host-init/aq-hw-profile"
      cp ${../../../nix/hosts/_example/default.nix.sample} "$out/share/ouros/host-init/_example/default.nix.sample"
      cp ${../../../nix/hosts/_example/facts.nix.sample} "$out/share/ouros/host-init/_example/facts.nix.sample"
      cp ${../../../nix/hosts/_example/home.nix.sample} "$out/share/ouros/host-init/_example/home.nix.sample"
      install -m 0755 ${../../../scripts/system/ouros-doctor} "$out/bin/ouros-doctor"
      install -m 0755 ${../../../scripts/system/ouros-setup} "$out/bin/ouros-setup"
      install -m 0755 ${../../../scripts/system/ouros-waybar-weather} "$out/bin/ouros-waybar-weather"
      install -m 0755 ${../../../scripts/system/ouros-quickshell-telemetry} "$out/bin/ouros-quickshell-telemetry"
      install -m 0755 ${../../../scripts/system/ouros-notification-tap} "$out/bin/ouros-notification-tap"
      install -m 0755 ${../../../scripts/system/ouros-hud-switch} "$out/bin/ouros-hud-switch"
      install -m 0755 ${../../../scripts/ai/aq-research} "$out/bin/aq-research"
      install -m 0755 ${../../../scripts/ai/aq-skill-audit} "$out/bin/aq-skill-audit"
      install -m 0755 ${../../../scripts/security/aq-bwrap-sandbox} "$out/bin/aq-bwrap-sandbox"
      install -m 0755 ${../../../scripts/governance/aq-guard-fast} "$out/bin/aq-guard-fast"
      install -m 0755 ${../../../scripts/testing/ouros-vet} "$out/bin/ouros-vet"
      install -m 0755 ${../../../scripts/testing/aq-live-oracle} "$out/bin/aq-live-oracle"
      install -m 0755 ${../../../scripts/testing/aq-dr-drill} "$out/bin/aq-dr-drill"
      install -m 0755 ${../../../scripts/ai/aq-alert-to-drop} "$out/bin/aq-alert-to-drop"
      install -m 0755 ${../../../scripts/ai/aq-notify-rsi-watch} "$out/bin/aq-notify-rsi-watch"
      install -m 0755 ${../../../scripts/ai/aq-boot-reconcile} "$out/bin/aq-boot-reconcile"
      install -m 0755 ${../../../scripts/ai/aq-worktree-gc} "$out/bin/aq-worktree-gc"
      install -m 0755 ${../../../scripts/ai/aq-pkg-upgrade} "$out/bin/aq-pkg-upgrade"
      cat > "$out/bin/aq-llama-warm" <<'EOF'
      #!${pkgs.bash}/bin/bash
      export PYTHONPATH="${../../../ai-stack/mcp-servers}''${PYTHONPATH:+:$PYTHONPATH}"
      export HARNESS_GROUNDING_FILE="''${HARNESS_GROUNDING_FILE:-${../../../config/local-agent-grounding-micro.md}}"
      exec ${pkgs.python3}/bin/python3 ${../../../scripts/ai/aq-llama-warm} "$@"
      EOF
      chmod 0755 "$out/bin/aq-llama-warm"
      install -m 0755 ${../../../scripts/security/aq-advisory-sync} "$out/bin/aq-advisory-sync"
      install -m 0755 ${../../../scripts/security/aq-cred-radar} "$out/bin/aq-cred-radar"
      install -m 0755 ${../../../scripts/security/aq-foundation-c-audit} "$out/bin/aq-foundation-c-audit"
      install -m 0755 ${../../../scripts/security/aq-owner-sign} "$out/bin/aq-owner-sign"
      install -m 0755 ${../../../scripts/deploy/aq-backup-verify} "$out/bin/aq-backup-verify"
      mkdir -p "$out/bin/lib" "$out/bin/lib/telemetry"
      install -m 0755 ${../../../scripts/ai/aq-dev-tracker} "$out/bin/aq-dev-tracker"
      install -m 0644 ${../../../scripts/ai/lib/dev_tracker.py} "$out/bin/lib/dev_tracker.py"
      install -m 0755 ${../../../scripts/ai/aq-owner-brief} "$out/bin/aq-owner-brief"
      install -m 0644 ${../../../scripts/ai/lib/owner_brief.py} "$out/bin/lib/owner_brief.py"
      install -m 0755 ${../../../scripts/ai/aq-model-bench} "$out/bin/aq-model-bench"
      install -m 0755 ${../../../scripts/ai/aq-model-adopt} "$out/bin/aq-model-adopt"
      install -m 0644 ${../../../scripts/ai/lib/model_registry.py} "$out/bin/lib/model_registry.py"
      mkdir -p "$out/share/ouros"
      install -m 0644 ${../../../config/model-registry.json} "$out/share/ouros/model-registry.json"
      install -m 0644 ${../../../scripts/ai/lib/attention_queue.py} "$out/bin/lib/attention_queue.py"
      install -m 0644 ${../../../scripts/ai/lib/nats_events.py} "$out/bin/lib/nats_events.py"
      install -m 0755 ${../../../scripts/ai/aq-context-packet} "$out/bin/aq-context-packet"
      install -m 0644 ${../../../scripts/ai/lib/causal_context.py} "$out/bin/lib/causal_context.py"
      install -m 0755 ${../../../scripts/ai/aq-temporal-run} "$out/bin/aq-temporal-run"
      install -m 0644 ${../../../scripts/ai/lib/temporal_runner.py} "$out/bin/lib/temporal_runner.py"
      install -m 0644 ${../../../scripts/ai/lib/durable_step_journal.py} "$out/bin/lib/durable_step_journal.py"
      install -m 0755 ${../../../scripts/ai/aq-trajectory-collect} "$out/bin/aq-trajectory-collect"
      install -m 0644 ${../../../scripts/ai/lib/trajectory_collector.py} "$out/bin/lib/trajectory_collector.py"
      install -m 0755 ${../../../scripts/ai/aq-replay-run} "$out/bin/aq-replay-run"
      install -m 0644 ${../../../scripts/ai/lib/tape_recorder.py} "$out/bin/lib/tape_recorder.py"
      install -m 0644 ${../../../ai-stack/mcp-servers/hybrid-coordinator/telemetry/otel_genai.py} "$out/bin/lib/telemetry/otel_genai.py"
      install -m 0755 ${../../../scripts/data/aq-qdrant-optimize} "$out/bin/aq-qdrant-optimize"
      install -m 0755 ${../../../scripts/deploy/aq-hw-profile} "$out/bin/aq-hw-profile"
      install -m 0755 ${../../../scripts/deploy/aq-install-remote} "$out/bin/aq-install-remote"
      mkdir -p "$out/share/ouros/opa"
      install -m 0755 ${../../../scripts/ai/aq-autonomy} "$out/bin/aq-autonomy"
      install -m 0755 ${../../../scripts/ai/aq-flywheels} "$out/bin/aq-flywheels"
      install -m 0644 ${../../../config/opa/autonomy-tiers.rego} "$out/share/ouros/opa/autonomy-tiers.rego"
      install -m 0755 ${../../../scripts/ai/aq-race} "$out/bin/aq-race"
      install -m 0644 ${../../../scripts/ai/lib/speculative_race.py} "$out/bin/lib/speculative_race.py"
      install -m 0755 ${../../../scripts/system/aq-firmware} "$out/bin/aq-firmware"
      install -m 0755 ${../../../scripts/ai/aq-voice} "$out/bin/aq-voice"
      install -m 0755 ${../../../scripts/security/aq-redteam-drill} "$out/bin/aq-redteam-drill"
      install -m 0755 ${../../../scripts/ai/aq-mtp-autotune} "$out/bin/aq-mtp-autotune"
      install -m 0755 ${../../../scripts/ai/aq-win-harvest} "$out/bin/aq-win-harvest"
      install -m 0755 ${../../../scripts/ai/aq-scaffold} "$out/bin/aq-scaffold"
      install -m 0755 ${../../../scripts/ai/aq-lora-manager} "$out/bin/aq-lora-manager"
      install -m 0755 ${../../../scripts/ai/aq-inference-sweep} "$out/bin/aq-inference-sweep"
      install -m 0755 ${../../../scripts/security/aq-landlock-probe} "$out/bin/aq-landlock-probe"
      install -m 0755 ${../../../scripts/testing/aq-mutate-gate} "$out/bin/aq-mutate-gate"

      for bin in "$out"/bin/aq-*; do
        base=''${bin##*/}
        alias="$out/bin/ouros-''${base#aq-}"
        if [ ! -e "$alias" ] && [ ! -L "$alias" ]; then
          ln -s "$(basename "$bin")" "$alias"
        fi
      done
    '';
  };
in {
  options.mySystem.branding = {
    enable = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Enable Ouros OS branding (Ouroboros Plymouth boot splash, OS identity, icons, and TUI banner).";
    };

    plymouth = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Enable Plymouth with the Ouros theme and verbose boot output.";
    };
  };

  config = lib.mkIf cfg.enable {
    system.nixos.distroName = lib.mkDefault "Ouros";

    environment.etc."ouros/banner.txt".source = bannerTxt;
    environment.etc."ouros/emblem.png".source = emblem256;
    environment.etc."ouros/sprite-56.rgb".source = sprite56;

    environment.systemPackages = [
      ourosAssetsPkg
      pkgs.adwaita-icon-theme
      pkgs.brightnessctl
      pkgs.nvd
      pkgs.nix-output-monitor
      pkgs.vhs
      pkgs.grim
    ];

    systemd.tmpfiles.rules = [
      "d /var/lib/ouros-boot-verify 0755 root root -"
      "d /var/lib/ai-stack/autonomy 0755 root root -"
      "d /var/lib/ai-stack/races 0755 root root -"
    ];

    systemd.services.ouros-boot-verify = {
      description = "Ouros Atomic A/B Post-Boot Health Verification";
      after = [
        "multi-user.target"
        "command-center-dashboard-api.service"
        "ai-hybrid-coordinator.service"
        "llama-cpp.service"
      ];
      wantedBy = ["multi-user.target"];
      path = [pkgs.python3 ourosAssetsPkg];
      environment = {
        ATTENTION_QUEUE_DIR = attentionDir;
      };
      serviceConfig = {
        Type = "oneshot";
        Restart = "no";
        StateDirectory = "ouros-boot-verify";
        ExecStart = "${ourosAssetsPkg}/bin/ouros-boot-verify --state-dir /var/lib/ouros-boot-verify";
        NoNewPrivileges = true;
        PrivateTmp = true;
        ProtectSystem = "strict";
        ReadWritePaths = [
          "/var/lib/ouros-boot-verify"
          attentionDir
        ];
      };
    };

    boot = {
      plymouth = lib.mkIf cfg.plymouth {
        enable = lib.mkDefault true;
        theme = lib.mkDefault "ouros";
        themePackages = [ourosPlymouthTheme];
        logo = lib.mkDefault emblem128;
      };
      consoleLogLevel = lib.mkDefault 5;
      kernelParams =
        [
          "udev.log_level=3"
          "systemd.show_status=true"
          "rd.systemd.show_status=true"
        ]
        ++ lib.optionals cfg.plymouth [
          "plymouth.use-simpledrm"
        ];
    };
  };
}
