{
  lib,
  config,
  pkgs,
  ...
}: let
  cfg = config.mySystem;
  flatpakProfiles = import ../../data/flatpak-profiles.nix;
  profilePackages = import ../../data/profile-system-packages.nix;
in {
  config = lib.mkIf (cfg.profile == "ai-dev") {
    # ── Role Activation ─────────────────────────────────────────────────────────
    mySystem.roles.aiStack.enable = lib.mkDefault true;
    mySystem.roles.server.enable = lib.mkDefault false;
    mySystem.roles.cppDev.enable = lib.mkDefault true;
    mySystem.roles.virtualization.enable = lib.mkDefault true;
    # Owner 2026-12-23: ai-dev is the one opinionated base — gaming/performance
    # stack (Steam, gamescope, gamemode, 32-bit graphics) is ON by default;
    # hosts may still override with mySystem.roles.gaming.enable = false.
    mySystem.roles.gaming.enable = lib.mkDefault true;
    programs.gamemode.enable = lib.mkDefault true;
    mySystem.roles.desktop.enable = lib.mkDefault true;
    # Factory shared toolchain (ST-1, .agents/plans/factory-shared-toolchain/
    # DESIGN.md): baseline agentic dev toolchain (Playwright driver +
    # pre-fetched browsers) enabled by default for ai-dev profile per owner
    # activation direction (2026-09-26).
    mySystem.roles.agenticToolchain.enable = lib.mkDefault true;
    # Owner 2026-12-09: polyglot Tier-1 LSPs/formatters resident for all agent lanes.
    mySystem.roles.agenticToolchain.profiles = lib.mkDefault ["rust" "polyglot"];
    # Omarchy-grade developer TUI suite (Slice D). impala is skipped: it drives
    # iwd, which conflicts with the NetworkManager stack on COSMIC; nmtui ships
    # with networkmanager. bluetui/wiremix come from roles/desktop.nix.
    environment.systemPackages = with pkgs; [
      btop
      lazygit
      lazydocker
      pulsemixer
      fastfetch
      bat
      eza
      fd
      fzf
      ripgrep
      zoxide
      tmux
      starship
    ];
    mySystem.mcpServers.enable = lib.mkDefault true;
    mySystem.mcpServers.repoPath =
      lib.mkDefault "/home/${cfg.primaryUser}/Documents/NixOS-Dev-Quick-Deploy";
    # Owner 2026-11-18: lean-ctx logs and compresses but never blocks harness tools.
    mySystem.leanCtx.shellSecurity = lib.mkDefault "warn";
    mySystem.monitoring.enable = lib.mkDefault true;
    # Owner 2026-11-13: daily notify-only update check ON; activation run (build/switch) stays OFF.
    mySystem.autoUpdate.enable = lib.mkDefault true;
    mySystem.autoUpdate.run.enable = lib.mkDefault false;
    mySystem.monitoring.commandCenter.enable = lib.mkDefault true;
    # Owner 2026-11-26: repoPath units run the live checkout; keep it ff-synced to origin/main.
    mySystem.deployment.mainSync.enable = lib.mkDefault true;
    mySystem.deployment.ledgerSync.enable = lib.mkDefault true;
    mySystem.localhostIsolation.enable = lib.mkDefault true;
    # Enabled 2026-12-18 (26.11 bring-up): passive DNS/network health projection ON; mode stays legacy (never changes DNS).
    mySystem.networkPolicyObservability.enable = lib.mkDefault true;
    mySystem.aiStack.backend = lib.mkDefault "llamacpp";
    mySystem.aiStack.acceleration = lib.mkDefault "auto";
    mySystem.aiStack.switchboard = {
      enable = lib.mkDefault true;
      localConcurrency = lib.mkDefault 4;
      reservedSlots = lib.mkDefault 1;
      inactivityTimeoutSeconds = lib.mkDefault 600;
      maxTotalTimeoutSeconds = lib.mkDefault 7200;
      rateLimitDelegateRpm = lib.mkDefault 5;
      rateLimitResearchRpm = lib.mkDefault 10;
      continueLocal = {
        # Increased limits for high-end interactive use.
        maxInputTokens = lib.mkDefault 4000;
        maxMessages = lib.mkDefault 12;
      };
    };
    mySystem.aiStack.llamaCpp = {
      # Qwen3.6-35B-A3B-MTP Q5_K_S (~24.5GB): 35B total / 3B active MoE with MTP
      # draft heads (matches --spec-type draft-mtp for speculative decoding). Chosen
      # over the smaller gemma4-e4b for capability; the A3B MoE keeps it fast despite
      # 35B total. Roadmap: move to Qwen3.8-35B once its GGUF lands.
      # systemRamGb is floored from MemTotal; hosts below 32GB get Q4, below
      # 24GB the small gemma. Pin activeModel in host facts to override.
      activeModel = lib.mkDefault (
        if cfg.hardware.systemRamGb >= 32
        then "qwen3.6-35b-mtp-q5"
        else if cfg.hardware.systemRamGb >= 24
        then "qwen3.6-35b-mtp"
        else "gemma4-e4b"
      );
      modelArchitecture = lib.mkDefault (
        if cfg.hardware.systemRamGb >= 24
        then "moe_hybrid_ssm"
        else "dense"
      );
      # Keep routed MoE experts in system RAM while all attention, router,
      # shared-expert, and KV tensors reside in GPU VRAM via gpuLayers = 99.
      cpuMoeLayers = lib.mkDefault "all";
      gpuLayers = lib.mkDefault 99;
      # Baked MTP speculative decoding on Qwen3.6-35B-A3B (blk.40.nextn.*);
      # zero-VRAM ngram-mod fallback on smaller dense models.
      specType = lib.mkDefault (
        if cfg.hardware.systemRamGb >= 24
        then "draft-mtp"
        else "ngram-mod"
      );
      specDraftNMax = lib.mkDefault 2;
      specDraftNMin = lib.mkDefault 1;
      inferenceTimeoutSeconds = lib.mkDefault 3600;
      # Large MoE on limited RAM is tight: model + KV + OS/services must fit.
      # 8192 is the proven ctx for the 35B (KV ~1GB at q8_0+flash-attn); the prior
      # 16384 was sized for the ~3GB gemma. Raising ctx requires first freeing RAM
      # (trim always-on observability) — deferred to a MEASURED follow-up, not
      # bundled onto an unvalidated 24.5GB load.
      ctxSize = lib.mkDefault 8192;
      # --flash-attn and --cache-type-{k,v} are emitted by roles/ai-stack.nix from kvCacheType.
      extraArgs = lib.mkDefault [
        "--timeout"
        "3600"
        "--parallel"
        "2"
        "--batch-size"
        "512"
        "--ubatch-size"
        "256"
        "--threads"
        "8"
        "--threads-batch"
        "8"
      ];
    };

    mySystem.aiStack.embeddingServer = {
      enable = lib.mkDefault true;
      activeModel = lib.mkDefault "bge-m3";
      gpuLayers = lib.mkDefault 0;
      extraArgs = lib.mkDefault [
        "--threads"
        "4"
        "--batch-size"
        "2048"
        "--flash-attn"
        "on"
      ];
    };

    mySystem.aiStack.ui.enable = lib.mkDefault true;
    mySystem.aiStack.vectorDb.enable = lib.mkDefault true;
    mySystem.aiStack.listenOnLan = lib.mkDefault false;
    # Wave 6-8b loopback event bus, durable workflow, sandboxed defensive ARTEX, and OpenClaw ON by default for ai-dev
    mySystem.aiStack.nats.enable = lib.mkDefault true;
    mySystem.aiStack.temporal.enable = lib.mkDefault true;
    mySystem.aiStack.artex.enable = lib.mkDefault true;
    mySystem.aiStack.openclaw.enable = lib.mkDefault true;
    mySystem.aiStack.containerRuntime.enable = lib.mkDefault true;
    mySystem.aiStack.litellm.enable = lib.mkDefault true;
    mySystem.aiStack.factoryRunner.enable = lib.mkDefault true;
    mySystem.aiStack.gameDevCell.enable = lib.mkDefault true;
    mySystem.aiStack.computeFabric.enable = lib.mkDefault true;

    mySystem.secrets.enable = lib.mkDefault true;
    mySystem.secrets.sopsFile =
      lib.mkDefault "/home/${cfg.primaryUser}/.local/share/nixos-quick-deploy/secrets/${cfg.hostName}/secrets.sops.yaml";
    mySystem.secrets.ageKeyFile =
      lib.mkDefault "/home/${cfg.primaryUser}/.config/sops/age/keys.txt";

    # Phase 63.5 — AI stack state paths under /persist (impermanence).
    # Only active when mySystem.aiStack.impermanence.enable = true AND
    # the impermanence NixOS module is available in the flake inputs.
    # /persist must be a mounted filesystem before nixos-rebuild switch.
    environment.persistence = lib.mkIf cfg.aiStack.impermanence.enable {
      "${cfg.aiStack.impermanence.persistPath}" = {
        hideMounts = true;
        directories = [
          "/var/lib/ai-stack"
          "/var/lib/nixos-system-dashboard"
          "/var/lib/qdrant"
          "/var/lib/redis-ai"
        ];
        users.${cfg.primaryUser} = {
          directories = [
            ".config/Continue"
            ".local/share/nixos-system-dashboard"
          ];
        };
      };
    };

    # agent-auth AUTH-S2: shadow-only (never blocks); expiry is a runtime health signal.
    mySystem.aiStack.agentAuth.mode = lib.mkDefault "shadow";
    mySystem.aiStack.agentAuth.shadowUntil = lib.mkDefault "2026-12-15";
    # Dormant-feature batch B (owner 2026-11-19): aq-decide System 1 engine, SHADOW stage. T0a rules + exact cache +
    # T0.5 hashed TF-IDF run in-process and are logged beside the caller's own answer; nothing is acted on (promotion
    # to advise/enforce is gated on DEC section 4.3 data gates). Only task_profile has a live caller (dispatch.py).
    # embedder (superseded by the shared embeddingServer) and train.timer (no consumer) stay off.
    # Owner 2026-12-03: SMALL_RESIDENT tier (Qwen2.5-1.5B Q6_K, CPU-only, :ports.smallResident) ON; consumer is
    # dispatch.py DirectRunner. aq-decide shares embeddingServer (one embedding instance): the dedicated
    # aqDecide.embedder unit stays off (asserted exclusive in ai-stack.nix).
    mySystem.aiStack.smallResident.enable = lib.mkDefault true;
    mySystem.aiStack.aqDecide.enable = lib.mkDefault true;
    mySystem.aiStack.aqDecide.mode = lib.mkDefault "shadow";
    mySystem.aiStack.aqDecide.integrations.taskProfile.mode = lib.mkDefault "shadow";
    # Foundation C — R6 activation STEP 1 (2026-08-02, owner-authorized). The
    # runner-deployment-hardening slice (rev4, accepted + integrated 0cf1192e) fixed
    # the 5 R5-shadow deploy bugs: it now adopts the systemd socket-activation fd
    # (preserving SocketGroup=aq-execution-cell-clients) and authenticates the
    # switchboard's effective UID via AQ_EXECUTION_CELL_RUNNER_CLIENT_USER. This turns
    # the runner ON (socket-activated, bwrap-confined) WITHOUT the switchboard shadow
    # adapter — CAPABILITY_CELL_ADAPTER stays 0 (switchboard.nix). Nothing submits to
    # the runner yet; this step is the DEPLOY-EXERCISE: prove the runner starts clean,
    # the socket keeps its client group after start, and a client passes SO_PEERCRED.
    # Step 2 (a separate owner act) flips CAPABILITY_CELL_ADAPTER=1 for the full
    # mint->sign->UDS->bwrap-cell->validator shadow round-trip. REVERT: both to false.
    mySystem.aiStack.executionCellRunner.enable = true;
    mySystem.aiStack.executionCellRunner.flagOn = true;
    # ALA activation Phase 1 (2026-08-06): enable the confined lease-signing authority so its
    # dedicated user + UDS + SOPS-provisioned Ed25519 private key come up, but leave the switchboard
    # flag CAPABILITY_ASYMMETRIC_LEASE=0 (Phase 2) — the gate keeps in-process HMAC, so this rebuild
    # is a no-behavior-change canary (prove the signer is healthy before any first-party lease flows
    # through it). REVERT: enable=false. Runbook: ASYMMETRIC-LEASE-AUTHORITY-ACTIVATION-RUNBOOK-20260806.md.
    mySystem.aiStack.leaseSigningAuthority.enable = true;
    # C2-SCI (Foundation C Q-C6-1): confined scheduler-lease-context issuer. Activated 2026-08-15 with the
    # real owner-provisioned SOPS signer key + verifier-allowlist public key. Pairs with the switchboard
    # CAPABILITY_SCHEDULER_CONTEXT_ISSUER=1 flag. REVERT: enable=false → default-OFF byte-parity.
    mySystem.aiStack.c2SchedulerContextIssuer.enable = true;
    # Revocation-epoch authority (C6-B2): the SSOT epoch source. `3d45e03c` rewired ALA + C2-SCI epoch
    # resolution to resolve ONLY through this authority's UDS (fail-closed, no config/env fallback), so
    # the whole lease chain is epoch-blocked (epoch-authority-unavailable) until this SERVES the epoch.
    # It holds NO private key (SOPS-free; serves the genesis epoch 0 read-only; bumps are owner-signed
    # offline). Required for C2-SCI's live mint. REVERT: enable=false.
    mySystem.aiStack.revocationEpochAuthority.enable = true;
    # SAFETY — dead-man auto-revert guard (default-OFF/AVAILABLE, owner-directed 2026-09-24).
    # Adds a bounded self-heal layer on top of (never replacing) the manual kill-switches +
    # health-spider capability-enforcement check: `aq-activation-guard arm <control-id>
    # --window <minutes> --health-check <cmd> --revert-cmd <the documented kill action>`
    # arms a deadline; if health isn't GREEN by then (or is unreadable), the sweep timer
    # executes that revert-cmd itself + emits a LOUD aq-event alert. Owner sets this to true
    # to turn the sweep timer on; arming any specific activation is always a separate,
    # explicit act — this line arms nothing. See
    # nix/modules/services/activation-auto-revert-guard.nix.
    mySystem.aiStack.activationAutoRevert.enable = lib.mkDefault false;
    # Activation signing MVP (owner-bound grants): provisions signer, key bootstrap and verifier inputs.
    # Nothing verifies until the owner pins the generated public key in mySystem.activation.signing.signerPublicKeys.
    mySystem.activation.signing.enable = lib.mkDefault true;
    mySystem.profileData.flatpakApps = lib.mkDefault flatpakProfiles.ai_workstation;
    mySystem.profileData.systemPackageNames = lib.mkDefault profilePackages.ai-dev;

    # ── System Improvement Plan March 2026 ──────────────────────────────────────
    # These features are profile-driven: any host using ai-dev gets them.
    # Override in host/default.nix with lib.mkForce if needed.

    # Kernel: track the newest supported stable kernel for workstation-class AI workloads.
    mySystem.kernel.track = lib.mkDefault "latest-stable";

    # Security: Maximum kernel hardening (CFI, shadow call stack, lockdown)
    mySystem.kernel.hardening = {
      enable = lib.mkDefault true;
      level = lib.mkDefault "maximum";
      mitigations = {
        spectre = lib.mkDefault true;
        meltdown = lib.mkDefault true;
        mds = lib.mkDefault true;
        srso = lib.mkDefault true; # AMD Zen specific
      };
    };

    # Security: Kernel CVE tracking - auto-scan on boot
    mySystem.kernel.cveTracking = {
      enable = lib.mkDefault true;
      autoScan = lib.mkDefault true;
    };

    # Security: CrowdSec IPS - community threat intelligence
    # Watches SSH and Nginx logs for malicious patterns, blocks via nftables bouncer.
    # Firewall bouncer only enabled when secrets are configured.
    mySystem.security.crowdsec = {
      enable = lib.mkDefault true;
      watchSshd = lib.mkDefault true;
      watchNginx = lib.mkDefault true;
      # Bouncer requires API key from sops - only enable when secrets are available
      enableFirewallBouncer = lib.mkDefault config.mySystem.secrets.enable;
      apiKeyFile =
        lib.mkIf config.mySystem.secrets.enable
        (lib.mkDefault "/run/secrets/${config.mySystem.secrets.names.crowdsecBouncerApiKey}");
    };

    # Security: Active Defense & Cyber Deception (Wave 17)
    # Sandboxed endlessh-go SSH tarpit (loopback by default) + auditd honey-token canary vault.
    mySystem.security.activeDefense.enable = lib.mkDefault true;

    # Security: Secure Boot via lanzaboote
    mySystem.secureboot.enable = lib.mkDefault true;

    # CVE tracking: daily NVD sync
    services.nvd-sync = {
      enable = lib.mkDefault true;
      interval = lib.mkDefault "daily";
      onBoot = lib.mkDefault true;
    };

    # Kernel development: lore.kernel.org patch monitoring
    services.lore-sync = {
      enable = lib.mkDefault true;
      subsystems = lib.mkDefault ["dri-devel" "netdev" "linux-hardening" "rust-for-linux"];
      interval = lib.mkDefault "6h";
    };

    # ── Desktop Environment Polish ──────────────────────────────────────────────

    # Polkit rules for COSMIC/desktop power settings - password-free power mgmt
    security.polkit.extraConfig = ''
      polkit.addRule(function(action, subject) {
        if ((action.id == "org.freedesktop.UPower.PowerProfiles.switch-profile" ||
             action.id == "org.freedesktop.UPower.PowerProfiles.hold-profile" ||
             action.id == "org.freedesktop.UPower.PowerProfiles.configure-action" ||
             action.id == "org.freedesktop.login1.suspend" ||
             action.id == "org.freedesktop.login1.hibernate" ||
             action.id == "org.freedesktop.login1.power-off") &&
            subject.isInGroup("wheel")) {
          return polkit.Result.YES;
        }
      });
    '';

    # Firmware updates for hardware stability
    hardware.enableRedistributableFirmware = lib.mkDefault true;
    services.fwupd.enable = lib.mkDefault true;

    # Developer fonts baseline
    fonts = {
      fontconfig.enable = true;
      fontDir.enable = true;
      packages = with pkgs; [
        nerd-fonts.meslo-lg
        nerd-fonts.jetbrains-mono
        nerd-fonts.fira-code
        nerd-fonts.hack
        noto-fonts
        noto-fonts-color-emoji
      ];
    };

    # ── AGI Scaffold — Phases 16–20 ─────────────────────────────────────────────
    # Any host running the ai-dev profile gets the full AGI scaffold.
    # Override with lib.mkForce false in host/default.nix to disable.
    mySystem.aiStack.identityKernel.enable = lib.mkDefault true;
    mySystem.aiStack.agentMesh.enable = lib.mkDefault true;
    mySystem.aiStack.affectiveEngine.enable = lib.mkDefault true;
    mySystem.aiStack.worldModel.enable = lib.mkDefault true;
    # Meta-optimization: daily analysis writes proposals only (autoApplyProposals stays false).
    # Tables come from alembic aidb@head (20261010_01), applied in ai-aidb preStart.
    mySystem.aiStack.metaOptimization.enable = lib.mkDefault true;

    # MVP activation (enabled for MVP testing -- development continues): aq-* tab completion
    # and the stale-report login digest. Kill switch: set false (lib.mkForce) in the host file.
    mySystem.aiStack.shellCompletions = lib.mkDefault true;
    mySystem.aiStack.motdReport = lib.mkDefault true;

    # ── Touchpad defaults for modern laptops ────────────────────────────────────
    # clickfinger eliminates accidental middle-click on ClickPads
    services.libinput.touchpad = {
      middleEmulation = lib.mkDefault false;
      clickMethod = lib.mkDefault "clickfinger";
      disableWhileTyping = lib.mkDefault true;
      tapping = lib.mkDefault true;
      scrollMethod = lib.mkDefault "twofinger";
      naturalScrolling = lib.mkDefault false;
    };
  };
}
