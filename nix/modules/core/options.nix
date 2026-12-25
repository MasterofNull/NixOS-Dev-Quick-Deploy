{
  lib,
  config,
  ...
}: {
  options.mySystem = {
    hostName = lib.mkOption {
      type = lib.types.str;
      default = "nixos";
      description = "Host name for this machine.";
    };

    primaryUser = lib.mkOption {
      type = lib.types.str;
      default = "nixos";
      description = "Primary local user name.";
    };

    sshAuthorizedKeys = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [];
      example = ["ssh-ed25519 AAAA... user@hostname"];
      description = ''
        SSH public keys authorized for the primary user.
        Set in nix/hosts/<host>/default.nix so each machine declares its own
        keys without hard-coding them in shared modules.
      '';
    };

    system = lib.mkOption {
      type = lib.types.str;
      default = "x86_64-linux";
      description = "Target nix system architecture string.";
    };

    profile = lib.mkOption {
      type = lib.types.enum ["ai-dev" "aqos-workstation" "gaming" "minimal"];
      default = "minimal";
      description = "Declarative system profile selector.";
    };

    hardwareTier = lib.mkOption {
      type = lib.types.enum ["nano" "micro" "small" "medium" "large"];
      readOnly = true;
      description = ''
        Derived hardware capability tier used by validation and policy gates.
        Computed by nix/lib/hardware-tier.nix from declared host hardware facts.
        nano   — < 2 GB RAM   (SBC / embedded)
        micro  — 2-7 GB RAM   (Raspberry Pi / light SBC)
        small  — 8-15 GB RAM  (laptop / thin client)
        medium — 16-31 GB RAM (workstation)
        large  — ≥ 32 GB RAM  (high-end workstation / server)
        A discrete GPU bumps the tier one level up.
      '';
    };

    nixpkgsTrack = lib.mkOption {
      type = lib.types.enum ["stable" "unstable"];
      default = "stable";
      description = ''
        Nixpkgs channel track for this host.
        - stable: use flake input nixpkgs (default, pinned to 25.11)
        - unstable: use flake input nixpkgs-unstable when available
      '';
    };

    hardware = {
      gpuVendor = lib.mkOption {
        type = lib.types.enum [
          # ── x86_64 ──────────────────────────────────────────────────────────
          "amd" # AMD Radeon (RDNA/GCN) — Mesa radeonsi + LACT
          "intel" # Intel HD/Iris/UHD (integrated, Gen 4–13+) — i915/xe
          "intel-arc" # Intel Arc A/B-series discrete — xe driver
          "nvidia" # NVIDIA GeForce/Quadro — proprietary driver
          # ── ARM / SoC ───────────────────────────────────────────────────────
          "adreno" # Qualcomm Adreno — Mesa freedreno + Turnip Vulkan
          "mali" # ARM Mali (Bifrost/Valhall) — Panfrost/Lima open-source
          "apple" # Apple AGX (M-series) — Asahi Mesa honeykrisp/agx
          # ── Catch-all ───────────────────────────────────────────────────────
          "none" # No discrete GPU / headless
        ];
        default = "none";
        description = ''
          Primary (discrete) GPU vendor.
          On hybrid systems this is the dGPU; the iGPU goes in igpuVendor.
          "apple" requires the Asahi Linux kernel and mesa-asahi-edge overlay.
          "mali" enables Panfrost (open) — proprietary Mali requires manual setup.
        '';
      };

      igpuVendor = lib.mkOption {
        type = lib.types.enum [
          "amd" # AMD APU integrated GPU (e.g. Ryzen iGPU alongside Radeon dGPU)
          "intel" # Intel iGPU alongside a discrete dGPU (Optimus, MUX)
          "apple" # Apple AGX when used as iGPU on M-series with external GPU
          "none" # No secondary iGPU (single-GPU or CPU-only)
        ];
        default = "none";
        description = ''
          Secondary integrated GPU vendor.
          Set when dGPU + iGPU coexist and need PRIME/hybrid graphics support.
          Leave "none" for single-GPU systems.
        '';
      };

      rocmGpuTarget = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        example = "gfx1030";
        description = ''
          ROCm/HIP build target for AMD GPUs, for example "gfx1030".
          Set automatically by hardware discovery when `rocminfo` is available.
          null keeps upstream/default target selection.
        '';
      };

      accelerationClass = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        example = "amd-rdna2-dgpu";
        description = ''
          Hardware acceleration class identifier from config/hardware-capability-matrix.json.
          Used by the ROCm promotion pipeline to determine backend eligibility, fallback
          chain, and soak requirements.
          Set automatically by hardware discovery (scripts/governance/discover-system-facts.sh)
          when the host can be matched to a known class.
          Override per-host when auto-detection is wrong.
          null means "not yet classified" — treated as unknown promotion status.
        '';
      };

      cpuVendor = lib.mkOption {
        type = lib.types.enum [
          # ── x86_64 ──────────────────────────────────────────────────────────
          "amd" # AMD Ryzen/EPYC — AMD P-state, k10temp, schedutil
          "intel" # Intel Core/Xeon — Intel P-state/EPP, thermald, powersave
          # ── AArch64 (ARM64) ─────────────────────────────────────────────────
          "arm" # Generic ARM Cortex-A (Raspberry Pi, AllWinner, etc.)
          "qualcomm" # Qualcomm Snapdragon — cpuidle, Adreno GPU, ACPI tables
          "apple" # Apple M-series — Asahi Linux kernel, efficiency/perf cores
          # ── Other architectures ─────────────────────────────────────────────
          "riscv" # RISC-V (SiFive, StarFive, AllWinner D1, etc.)
          # ── Fallback ────────────────────────────────────────────────────────
          "unknown" # Undetected — safe no-op; extend discover-system-facts.sh
        ];
        default = "unknown";
        description = ''
          Detected CPU / SoC vendor.
          Set automatically by scripts/governance/discover-system-facts.sh.
          Override in nix/hosts/<host>/facts.nix if auto-detection is wrong.
        '';
      };

      amdPstateMode = lib.mkOption {
        type = lib.types.enum ["active" "guided" "passive"];
        default = "active";
        description = ''
          AMD P-state driver operating mode emitted as amd_pstate=<mode>.
          "active" uses hardware EPP for fastest frequency scaling; "guided"
          lets the kernel bound P-states; "passive" uses legacy cpufreq.
        '';
      };

      forceHpetClocksource = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = ''
          Pass tsc=unstable on the kernel command line to force fallback to
          HPET. Defaults to false so Zen 3+ CPUs with constant_tsc/nonstop_tsc
          keep fast vDSO TSC; set true as an opt-in fallback if a BIOS S3 quirk
          recurs.
        '';
      };

      storageType = lib.mkOption {
        type = lib.types.enum ["nvme" "ssd" "hdd" "sd"];
        default = "ssd";
        description = "Primary storage device type. Controls I/O scheduler, fstrim, and power tuning.";
      };

      systemRamGb = lib.mkOption {
        type = lib.types.int;
        default = 8;
        description = "Total installed RAM in GB. Used for adaptive zswap pool sizing and Nix build parallelism.";
      };

      isMobile = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = "True for laptops/mobile workstations. Enables power profiles, lid handling, and battery tuning.";
      };

      battery = {
        chargeThresholds = {
          enable = lib.mkOption {
            type = lib.types.bool;
            default = true;
            description = ''
              Enable battery charge threshold enforcement.
              When true, charging stops at stopThreshold% to prolong battery lifespan.
              Set to false to allow charging to 100% (useful before trips).
            '';
          };

          startThreshold = lib.mkOption {
            type = lib.types.ints.between 0 100;
            default = 20;
            description = ''
              Battery percentage at which charging should start.
              Example: 20 means charging begins when battery drops to 20%.
              Only enforced when chargeThresholds.enable = true.
            '';
          };

          stopThreshold = lib.mkOption {
            type = lib.types.ints.between 0 100;
            default = 80;
            description = ''
              Battery percentage at which charging should stop.
              Example: 80 means charging stops at 80% to preserve battery health.
              Set to 100 to allow full charging when needed.
              Only enforced when chargeThresholds.enable = true.
            '';
          };
        };

        conservationMode = {
          enable = lib.mkOption {
            type = lib.types.bool;
            default = false;
            description = ''
              Enable conservation mode (typically 50-60% charge limit).
              When true, overrides startThreshold/stopThreshold with conservation values.
              Useful for laptops that stay plugged in most of the time.
            '';
          };

          startThreshold = lib.mkOption {
            type = lib.types.ints.between 0 100;
            default = 50;
            description = "Start threshold used when conservationMode.enable = true.";
          };

          stopThreshold = lib.mkOption {
            type = lib.types.ints.between 0 100;
            default = 60;
            description = "Stop threshold used when conservationMode.enable = true.";
          };
        };
      };

      firmwareType = lib.mkOption {
        type = lib.types.enum ["efi" "bios" "unknown"];
        default = "unknown";
        description = "Detected firmware boot mode. Used for bootloader defaults.";
      };

      earlyKmsPolicy = lib.mkOption {
        type = lib.types.enum ["auto" "force" "off"];
        default = "off";
        description = "Early kernel modesetting: auto = driver default, force = add GPU module to initrd, off = disable.";
      };

      nixosHardwareModule = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        description = "nixos-hardware module name (e.g. 'lenovo-thinkpad-p14s-amd-gen2') or null to skip.";
      };

      cachyosPerf = {
        enable = lib.mkEnableOption "CachyOS userspace performance stack (scx_lavd via scx-loader, ananicy-cpp with ananicy-rules-cachyos, and BBR/CAKE sysctls)";
      };
    };

    kernel = {
      track = lib.mkOption {
        type = lib.types.enum ["latest-stable" "lts" "default"];
        default = "latest-stable";
        description = ''
          Kernel package selection policy.
          - latest-stable: use pkgs.linuxPackages_latest when available.
          - lts: use the supported long-term support kernel track.
          - default: use pkgs.linuxPackages (board/vendor defaults).
          This is generated from local hardware facts during deployment.
          Per-variant choice: a workstation/agent-dev flake tracks latest-stable
          (security protocol); other variants (e.g. a computer-lab flake) may pick
          differently.
        '';
      };
    };

    security = {
      kernelHardening.enable = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = ''
          Baseline kernel information-leak hardening: kernel.kptr_restrict = 2,
          kernel.dmesg_restrict = 1 (priority 900: above NixOS defaults, below normal assignments, so a role such as kernel-dev
          can relax them deliberately).
        '';
      };

      unprivilegedUserNamespaces = lib.mkOption {
        type = lib.types.enum ["allow" "restrict"];
        default = "allow";
        description = ''
          Unprivileged user namespace policy, chosen per flake variant.
          - allow: required here — agent execution cells (bubblewrap), Electron
            app sandboxes and rootless tooling depend on them.
          - restrict: security.allowUserNamespaces = false; for hosts with
            untrusted interactive users and no agent sandboxes (e.g. a computer
            lab). Nix's own sandbox assertion and the execution-cell assertion
            below make the trade-off explicit at eval time.
        '';
      };
    };

    networking = {
      strictEncryptedDns = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = ''
          Enforce strict DNS-over-TLS (DNSOverTLS = "true") and DNSSEC
          (DNSSEC = "true") with SNI-pinned DoT upstream servers
          (1.1.1.1#cloudflare-dns.com, 9.9.9.9#dns.quad9.net) in
          systemd-resolved. Defaults to false so captive-portal Wi-Fi networks
          continue to work cleanly with opportunistic DoT.
        '';
      };
    };

    # Tiered unattended update pipeline (.agents/plans/tiered-auto-update-prd-r3-20261001/FREEZE.md,
    # slice U3). Ships DISABLED. Implemented by scripts/maintenance/aq-auto-update
    # and nix/modules/core/auto-update.nix.
    autoUpdate = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = ''
          Enable the unattended update pipeline: a daily notify-only check and an
          activation run in the weekly Sunday 02:00-04:00 UTC window. Activation
          requires a proven-idle admission lease (zero active agent jobs for 15
          minutes), stops llama-cpp for the build, switches to the exact built
          closure, health-gates it, and rolls back to the recorded previous closure
          on failure. Never reboots; a kernel change is recorded as pending-reboot.
        '';
      };

      run.enable = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = ''
          Also schedule the activation run (Sunday window build + switch). Off by
          default: enable alone gives only the daily notify-only check.
        '';
      };

      flakeAttr = lib.mkOption {
        type = lib.types.str;
        default = "${config.mySystem.hostName}-${config.mySystem.profile}";
        defaultText = lib.literalExpression "\${config.mySystem.hostName}-\${config.mySystem.profile}";
        description = "nixosConfigurations attribute built and activated by the pipeline.";
      };

      stateDir = lib.mkOption {
        type = lib.types.str;
        default = "/var/lib/aq-auto-update";
        description = "Directory for the lock, admission-lease state, pending-reboot marker and status.json.";
      };
    };

    deployment = {
      enableHibernation = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = "Enable swap-backed hibernation. Requires swapSizeGb >= systemRamGb.";
      };

      swapSizeGb = lib.mkOption {
        type = lib.types.int;
        default = 0;
        description = "Hibernation swap size in GB. 0 inherits from hardware-configuration.nix.";
      };

      rootFsckMode = lib.mkOption {
        type = lib.types.enum ["check" "skip"];
        default = "check";
        description = "Root filesystem fsck policy in initrd. Use 'skip' only as temporary recovery mode.";
      };

      initrdEmergencyAccess = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Allow initrd emergency shell access for local recovery when boot dependencies fail.";
      };

      tmpUseTmpfs = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Mount /tmp as tmpfs for faster temporary I/O.";
      };

      mutableSpaces = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = ''
            Enable declarative mutable writable roots for user and program state.
            Paths are provisioned via systemd-tmpfiles so they remain mutable
            across rebuilds while all policy lives in Nix options.
          '';
        };

        aiStackStateDir = lib.mkOption {
          type = lib.types.str;
          default = "/var/lib/nixos-ai-stack";
          description = ''
            Base mutable state directory for AI stack runtime metadata and
            declarative helper artifacts (optimizer overrides, integrity baseline).
          '';
        };

        aiStackOptimizerDir = lib.mkOption {
          type = lib.types.str;
          default = "/var/lib/nixos-ai-stack/optimizer";
          description = ''
            Mutable optimizer directory (for PRSI optimizer state and
            switchboard/hybrid runtime override environment files).
          '';
        };

        aiStackRsiDir = lib.mkOption {
          type = lib.types.str;
          default = "${config.mySystem.deployment.mutableSpaces.aiStackStateDir}/rsi";
          description = ''
            Runtime home of the RSI incident ledger (rsi-incidents.json) and its gate files.
            Kept out of the git checkout so sweeps and dispatch never dirty the owner tree;
            the tracked .agent/collaboration/rsi-incidents.json is only the first-read seed.
            Derived from aiStackStateDir; the units export it as RSI_STATE_DIR. DEFAULT_STATE_DIR in scripts/ai/lib/rsi_paths.py mirrors the default.
          '';
        };

        aiStackFrontierDir = lib.mkOption {
          type = lib.types.str;
          default = "${config.mySystem.deployment.mutableSpaces.aiStackStateDir}/frontier";
          description = ''
            Runtime home of the frontier-evidence backlog and scan state written by ai-frontier-scan.
            The tracked .agents/plans/frontier-evidence-intake/{BACKLOG.jsonl,scan-state.json} are
            first-read seeds only. Derived from aiStackStateDir; the scan unit exports it as FRONTIER_STATE_DIR. DEFAULT_STATE_DIR in scripts/ai/lib/frontier_backlog.py mirrors the default.
          '';
        };

        aiStackLogDir = lib.mkOption {
          type = lib.types.str;
          default = "/var/log/nixos-ai-stack";
          description = ''
            Mutable AI stack operational log directory used by optimization and
            gap-closure loops.
          '';
        };

        userWritablePaths = lib.mkOption {
          type = lib.types.listOf lib.types.str;
          default = [
            "/var/lib/nixos-ai-stack/mutable/user"
          ];
          description = ''
            Writable roots owned by the primary user for user-level mutable data.
            Keep paths absolute and outside the Nix store.
          '';
        };

        programWritablePaths = lib.mkOption {
          type = lib.types.listOf lib.types.str;
          default = [
            "/var/lib/nixos-ai-stack/mutable/program"
            "/var/lib/nixos-ai-stack"
            "/var/lib/nixos-ai-stack/optimizer"
            "/var/log/nixos-ai-stack"
          ];
          description = ''
            Writable roots used by managed services/programs for mutable state.
            These paths are also used by service hardening allowlists.
          '';
        };
      };

      nixBinaryCaches = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [
          "https://cache.nixos.org"
          "https://nix-community.cachix.org"
          "https://devenv.cachix.org"
        ];
        description = "Binary cache substituter URLs. Extend in facts.nix for private caches.";
      };

      nixTrustedPublicKeys = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [
          "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY="
          "nix-community.cachix.org-1:mB9FSh9qf2dCimDSUo8Zy7bkq5CX+/rkCWyvRCYg3Fs="
          "devenv.cachix.org-1:w1cLUi8dv3hnoSPGAuibQv+f9TZLr6cv/Hm9XgU50cw="
        ];
        description = ''
          Trusted public keys for configured Nix binary caches.
          Keep this list aligned with deployment.nixBinaryCaches.
        '';
      };

      nixAllowedUris = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [
          "file:"
          "git+file:"
          "https://cache.nixos.org/"
          "https://nix-community.cachix.org/"
          "https://devenv.cachix.org/"
          "https://github.com/"
          "https://gitlab.com/"
          "https://huggingface.co/"
          "https://pypi.org/"
          "https://files.pythonhosted.org/"
          "https://registry.npmjs.org/"
          "https://crates.io/"
          "https://static.crates.io/"
        ];
        description = ''
          Allowlist of URIs Nix evaluation is allowed to fetch from.
          Applied when mySystem.roles.aiStack.enable = true.
        '';
      };

      fsIntegrityMonitor = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = "Enable post-boot filesystem integrity monitoring (journal signature scan + timer).";
        };

        intervalMinutes = lib.mkOption {
          type = lib.types.ints.positive;
          default = 60;
          description = "How often to rerun the filesystem integrity monitor timer.";
        };
      };

      diskHealthMonitor = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = "Enable periodic SMART/NVMe health checks for the root disk.";
        };

        intervalMinutes = lib.mkOption {
          type = lib.types.ints.positive;
          default = 180;
          description = "How often to rerun the disk health monitor timer.";
        };
      };

      # P1.7 (system-integrity-recovery): battery/AC-aware power policy + local-model
      # speed probe. Both default OFF (host-specific: only meaningful on a laptop running
      # power-profiles-daemon); enable per host in the tracked nix/hosts/<host>/deploy-options.nix
      # (deploy-options.local.nix is gitignored, so pure flake eval never sees it).
      powerPolicy = {
        acAwareProfile.enable = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = ''
            Switch power-profiles-daemon to `performance` on AC and `balanced` on battery
            (udev on power_supply change + once at boot/resume). Never forces performance
            on battery. A manual `powerprofilesctl set` is overwritten at the next AC
            plug/unplug event (no per-user override mechanism exists in the repo).
          '';
        };

        speedProbe = {
          enable = lib.mkOption {
            type = lib.types.bool;
            default = false;
            description = "Run aq-llm-speed-probe periodically and 90 s after resume; writes llm-speed-probe.jsonl to the hybrid telemetry dir (read by aq-health-spider).";
          };

          intervalMinutes = lib.mkOption {
            type = lib.types.ints.positive;
            default = 15;
            description = "How often to run the local-model speed probe.";
          };

          minTokPerSec = lib.mkOption {
            type = lib.types.str;
            default = "3.2";
            description = "Generation tok/s below which the probe exits non-zero (default = 60% of the 5.3 tok/s baseline).";
          };
        };
      };

      # Split-channel packaging (.agents/plans/split-channel-packaging/DESIGN.md
      # sc-2): NOTIFY-ONLY staleness checker for the curated fast-lane package
      # list (nix/overlays/fast-lane-manifest.nix). Never runs `nix flake
      # update` or rebuilds — surfaces "N packages behind" + a stale-pin flag
      # via the attention queue / dashboard so the owner decides when to bump.
      fastLaneStaleness = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = "Enable the periodic fast-lane (nixpkgs-unstable) package staleness checker. Notify-only — never auto-updates or rebuilds.";
        };

        intervalMinutes = lib.mkOption {
          type = lib.types.ints.positive;
          default = 720; # twice a day — cheap eval-only check, no need for tighter polling
          description = "How often to rerun the fast-lane staleness checker timer.";
        };

        maxPinAgeDays = lib.mkOption {
          type = lib.types.ints.positive;
          default = 30;
          description = "Flag the nixpkgs-unstable flake.lock pin as stale once it is older than this many days.";
        };
      };

      # db-4 F2: weekly garbage collector for stale ephemeral agent-ctx-*
      # Qdrant scratch collections (scripts/ai/qdrant-scratch-gc.py). Only
      # ever touches names matching the agent-ctx- prefix — typed memory
      # tiers and operational collections are never inspected. Cadence is
      # fixed at weekly via the timer's OnCalendar (nix/modules/roles/ai-stack.nix)
      # — not configurable here.
      qdrantScratchGc = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = "Enable the periodic agent-ctx-* Qdrant scratch collection garbage collector.";
        };

        retentionDays = lib.mkOption {
          type = lib.types.ints.positive;
          default = 14;
          description = "Delete agent-ctx-* Qdrant collections strictly older than this many days.";
        };
      };

      # Units run code from mySystem.mcpServers.repoPath; this timer fast-forwards that
      # checkout to origin/main (scripts/maintenance/aq-main-sync) so they never run stale code.
      # The script itself skips on a non-main branch, in-progress git operations, or dirty
      # build-affecting files. Off here; profiles/ai-dev.nix turns it on.
      mainSync = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = "Enable the periodic safe fast-forward of the live main checkout to origin/main (aq-main-sync).";
        };
      };

      # Daily: land the live checkout's append-only ledger dirt as one PR and restore the checkout
      # (scripts/ai/aq-ledger-sync, allowlist config/ledger-sync.json). Refuses when anything else is dirty.
      ledgerSync = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = "Enable the daily ledger sync of the live main checkout (aq-ledger-sync).";
        };
      };

      bootloaderEspMinFreeMb = lib.mkOption {
        type = lib.types.ints.positive;
        default = 128;
        description = "Minimum free space required on the EFI System Partition before deploy proceeds.";
      };

      securityAuditHighCvssThreshold = lib.mkOption {
        type = lib.types.number;
        default = 7.0;
        description = ''
          CVSS score threshold for high-severity vulnerability alerts.
          Used by the weekly security audit timer (Phase 11.5).
          Vulnerabilities with CVSS >= this value trigger desktop notifications.
        '';
      };

      npmSecurity = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = ''
            Enable periodic npm supply-chain monitoring (audit + lockfile hygiene
            + lifecycle script risk checks + npm config posture).
          '';
        };

        intervalMinutes = lib.mkOption {
          type = lib.types.ints.positive;
          default = 360;
          description = "How often to run npm supply-chain monitoring.";
        };

        failOnHigh = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = ''
            When true, npm monitor exits non-zero on high/critical findings so
            systemd marks the run failed for stronger operator visibility.
          '';
        };

        responseMode = lib.mkOption {
          type = lib.types.enum ["report" "fail" "quarantine"];
          default = "report";
          description = ''
            Threat response mode when npm high/critical findings are detected:
            `report` writes findings only, `fail` marks service failed, and
            `quarantine` writes an active quarantine state artifact and fails.
            `failOnHigh` remains supported as a compatibility override.
          '';
        };

        suspiciousLogLookbackHours = lib.mkOption {
          type = lib.types.ints.positive;
          default = 24;
          description = "How far back npm log files are scanned for suspicious install patterns.";
        };

        threatIntelFile = lib.mkOption {
          type = lib.types.str;
          default = "config/security/npm-threat-intel.json";
          description = ''
            Path to npm threat-intel IOC file (known malicious package names,
            typosquat regexes, suspicious lifecycle script signatures).
          '';
        };

        quarantineStateFile = lib.mkOption {
          type = lib.types.str;
          default = "/var/lib/ai-stack/security/npm/quarantine-state.json";
          description = ''
            Path for current npm quarantine state. Used by agents/scripts to
            gate operations when responseMode=`quarantine` is active.
          '';
        };

        incidentLogFile = lib.mkOption {
          type = lib.types.str;
          default = "/var/lib/ai-stack/security/npm/incidents.jsonl";
          description = ''
            JSONL incident ledger for npm threat events and resolution records.
          '';
        };
      };

      aidbReindex = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = ''
            Enable periodic AIDB knowledge re-indexing.  Two jobs run on a timer:
            (1) aq-index-logic-patterns — cross-cutting code patterns (rate-limit
            exemptions, auth bypass lists, port constants, error handlers) into the
            `logic-patterns` project for semantic logic-error discovery.
            (2) ingest-project-knowledge.py — chunked .md/.nix/.py/.sh docs from
            ai-stack/, dashboard/, scripts/, config/, nix/, docs/ into the
            `nixos-dev-quick-deploy` project to keep the RAG corpus current.
          '';
        };

        intervalHours = lib.mkOption {
          type = lib.types.ints.positive;
          default = 24;
          description = ''
            How often (in hours) to re-run both AIDB indexing jobs.
            Default 24 h keeps the corpus fresh after a day of development.
          '';
        };

        onBootDelaySec = lib.mkOption {
          type = lib.types.str;
          default = "30min";
          description = ''
            How long after boot to wait before the first AIDB re-index run.
            30 min avoids conflicts with active team sessions immediately after
            a nixos-rebuild switch (previously 10 min caused embed saturation
            during post-deploy agent orchestration).
          '';
        };

        projectKnowledgeDelay = lib.mkOption {
          type = lib.types.str;
          default = "1.0";
          description = ''
            Seconds between POST /documents calls in ingest-project-knowledge.py.
            1.0 s (~60 RPM) balances corpus freshness with embed server headroom
            under active team orchestration load.  Previously 0.3 s saturated
            llama-embed during team sessions causing all_embedding_backends_failed.
            Lower = faster; raise further if load avg stays elevated during reindex.
          '';
        };
      };

      autoRemediation = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = ''
            Enable post-deploy aq-report driven auto-remediation for safe actions:
            intent-contract coverage probes and stale query-gap curation.
          '';
        };

        dryRun = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = "When true, computes remediation actions without mutating workflow sessions or query_gaps.";
        };

        reportSince = lib.mkOption {
          type = lib.types.str;
          default = "7d";
          description = "aq-report lookback window used when a cached report snapshot is unavailable.";
        };

        intentMinRuns = lib.mkOption {
          type = lib.types.ints.positive;
          default = 3;
          description = "Minimum workflow run count before intent-contract auto-remediation is considered.";
        };

        intentMinCoveragePct = lib.mkOption {
          type = lib.types.addCheck lib.types.float (v: v >= 0.0 && v <= 100.0);
          default = 90.0;
          description = "Trigger threshold for low intent-contract coverage.";
        };

        intentTargetCoveragePct = lib.mkOption {
          type = lib.types.addCheck lib.types.float (v: v >= 0.0 && v <= 99.0);
          default = 95.0;
          description = "Target coverage used to size bounded synthetic remediation probes.";
        };

        intentMaxProbeRuns = lib.mkOption {
          type = lib.types.ints.positive;
          default = 3;
          description = "Maximum synthetic workflow probe runs per convergence cycle.";
        };

        intentBoundedEnable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = ''
            Enable bounded iterative intent-contract remediation loop during
            post-deploy convergence.
          '';
        };

        intentBoundedTargetCoveragePct = lib.mkOption {
          type = lib.types.addCheck lib.types.float (v: v >= 0.0 && v <= 100.0);
          default = 65.0;
          description = "Target intent-contract coverage for bounded remediation loop.";
        };

        intentBoundedRunsPerPass = lib.mkOption {
          type = lib.types.ints.positive;
          default = 8;
          description = "Maximum remediation runs started per bounded intent pass.";
        };

        intentBoundedMaxTotalRuns = lib.mkOption {
          type = lib.types.ints.positive;
          default = 24;
          description = "Total run budget for bounded intent remediation per convergence cycle.";
        };

        intentBoundedMaxPasses = lib.mkOption {
          type = lib.types.ints.positive;
          default = 4;
          description = "Maximum bounded intent remediation passes per convergence cycle.";
        };

        intentBoundedSleepSeconds = lib.mkOption {
          type = lib.types.ints.positive;
          default = 2;
          description = "Sleep delay between bounded intent remediation passes.";
        };

        intentBoundedTimeoutSeconds = lib.mkOption {
          type = lib.types.ints.positive;
          default = 180;
          description = "Timeout budget for bounded intent remediation execution.";
        };

        hintBoundedEnable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = ''
            Enable bounded hint-adoption remediation loop during post-deploy
            convergence.
          '';
        };

        hintBoundedTargetAdoptionPct = lib.mkOption {
          type = lib.types.addCheck lib.types.float (v: v >= 0.0 && v <= 100.0);
          default = 70.0;
          description = "Target hint adoption success rate for bounded remediation loop.";
        };

        hintBoundedRunsPerPass = lib.mkOption {
          type = lib.types.ints.positive;
          default = 3;
          description = "Maximum hinted tasks submitted per bounded hint remediation pass.";
        };

        hintBoundedMaxTotalRuns = lib.mkOption {
          type = lib.types.ints.positive;
          default = 9;
          description = "Total hinted-task budget per bounded hint remediation cycle.";
        };

        hintBoundedMaxPasses = lib.mkOption {
          type = lib.types.ints.positive;
          default = 5;
          description = "Maximum bounded hint remediation passes per convergence cycle.";
        };

        hintBoundedPollMaxSeconds = lib.mkOption {
          type = lib.types.ints.positive;
          default = 90;
          description = "Maximum per-task status polling time for hint remediation runs.";
        };

        hintBoundedSleepSeconds = lib.mkOption {
          type = lib.types.ints.positive;
          default = 2;
          description = "Sleep delay between bounded hint remediation passes.";
        };

        hintBoundedTimeoutSeconds = lib.mkOption {
          type = lib.types.ints.positive;
          default = 420;
          description = "Timeout budget for bounded hint remediation execution.";
        };

        hintBoundedWorkspace = lib.mkOption {
          type = lib.types.str;
          default = "/var/lib/ai-stack/hybrid/remediation";
          description = ''
            Writable workspace used for bounded hint-remediation mutation probes.
            Should remain under mutable AI stack data paths.
          '';
        };

        hintBoundedFile = lib.mkOption {
          type = lib.types.str;
          default = "hint-remediation/notes.md";
          description = "Relative file path used by bounded hint-remediation probes.";
        };

        staleGapCurationEnable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = ''
            Enable stale query gap curation by applying safe DELETE actions inferred
            from aq-report recommendation strings that already include stale-gap SQL guidance.
          '';
        };

        staleGapMinTokenLen = lib.mkOption {
          type = lib.types.ints.positive;
          default = 12;
          description = "Minimum token length extracted from stale-gap recommendations before deletion is allowed.";
        };

        staleGapMaxRowsPerToken = lib.mkOption {
          type = lib.types.ints.positive;
          default = 250;
          description = "Safety cap for rows deleted per stale-gap token in one cycle.";
        };

        staleGapMaxDeleteTotal = lib.mkOption {
          type = lib.types.ints.positive;
          default = 500;
          description = "Safety cap for total stale-gap rows deleted per convergence cycle.";
        };
      };
    };

    logging = {
      audit = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = ''
            Enable Linux audit subsystem (auditd) for host audit trails.

            Disabled by default on general-purpose systems because repeated
            kernel audit failures can create heavy log churn and desktop
            instability on some hardware/kernel combinations. Higher-assurance
            postures such as hospital/classified mode explicitly force this on.
          '';
        };

        watchPaths = lib.mkOption {
          type = lib.types.listOf lib.types.str;
          default = [
            "/var/lib/aidb"
            "/var/lib/postgresql"
            "/var/lib/redis"
            "/srv/patient-data"
          ];
          example = ["/srv/patient-data" "/var/lib/aidb"];
          description = ''
            Filesystem paths to watch with auditd.
            Each path is tracked with read/write/execute/attribute access and
            tagged with mySystem.logging.audit.key.
          '';
        };

        key = lib.mkOption {
          type = lib.types.str;
          default = "patient-data-access";
          description = "Audit key used for watched patient-data paths.";
        };

        immutableRules = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = ''
            Lock audit rules after boot (`-e 2`) so runtime tampering requires
            a reboot to change policy.
          '';
        };
      };

      remoteSyslog = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = "Forward logs to a remote syslog collector.";
        };

        host = lib.mkOption {
          type = lib.types.str;
          default = "";
          example = "10.42.0.20";
          description = "Remote syslog collector host or IP.";
        };

        port = lib.mkOption {
          type = lib.types.port;
          default = 6514;
          description = "Remote syslog collector port.";
        };

        protocol = lib.mkOption {
          type = lib.types.enum ["tcp" "udp"];
          default = "tcp";
          description = "Transport protocol used for remote syslog forwarding.";
        };
      };
    };

    disk = {
      layout = lib.mkOption {
        type = lib.types.enum ["none" "gpt-efi-ext4" "gpt-efi-btrfs" "gpt-luks-ext4"];
        default = "none";
        description = "Declarative disk layout selector for disko-backed provisioning.";
      };

      device = lib.mkOption {
        type = lib.types.str;
        default = "/dev/disk/by-id/CHANGE-ME";
        description = "Primary disk device for disko layouts.";
      };

      luks.enable = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = "Enable LUKS encryption for supported disk layouts.";
      };

      btrfsSubvolumes = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = ["@root" "@home" "@nix"];
        description = "Btrfs subvolumes to materialize for btrfs layouts.";
      };
    };

    secureboot.enable = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Enable secure boot integration (lanzaboote) when available.";
    };

    secrets = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = ''
          Enable declarative sops-nix API key protection for AI stack services.

          When true, each AI stack service (AIDB, hybrid coordinator, embeddings,
          aider-wrapper, PostgreSQL, Redis) requires a matching API key or password
          from /run/secrets/* before accepting requests.

          When false (default), services start without authentication — any local
          process can call them without credentials. This is convenient for isolated
          development machines but is not recommended for shared or networked hosts.

          The deploy script (nixos-quick-deploy.sh) will prompt to enable protection
          on first run when the AI stack role is active. To enable manually, set
          mySystem.secrets.enable = true in nix/hosts/<host>/deploy-options.local.nix
          and rerun with --force-ai-secrets-bootstrap to generate the secrets file.
        '';
      };

      sopsFile = lib.mkOption {
        type = lib.types.str;
        default = "/etc/nixos/secrets/secrets.sops.yaml";
        description = "Absolute path to the SOPS-encrypted secrets file.";
      };

      allowRepoLocalSopsFile = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = ''
          Allow using a repo-local SOPS file path (for example nix/hosts/<host>/secrets.sops.yaml).
          Keep this false for strict zero-secrets-in-repo operation.
        '';
      };

      ageKeyFile = lib.mkOption {
        type = lib.types.str;
        default = "/var/lib/sops-nix/key.txt";
        description = "Path to the AGE private key used by sops-nix at activation time.";
      };

      names = {
        aidbApiKey = lib.mkOption {
          type = lib.types.str;
          default = "aidb_api_key";
          description = "SOPS key name for AIDB API auth secret.";
        };

        hybridApiKey = lib.mkOption {
          type = lib.types.str;
          default = "hybrid_coordinator_api_key";
          description = "SOPS key name for Hybrid Coordinator API auth secret.";
        };

        embeddingsApiKey = lib.mkOption {
          type = lib.types.str;
          default = "embeddings_api_key";
          description = "SOPS key name for embeddings API auth secret.";
        };

        postgresPassword = lib.mkOption {
          type = lib.types.str;
          default = "postgres_password";
          description = "SOPS key name for PostgreSQL password secret.";
        };

        redisPassword = lib.mkOption {
          type = lib.types.str;
          default = "redis_password";
          description = "SOPS key name for Redis password secret.";
        };

        aiderWrapperApiKey = lib.mkOption {
          type = lib.types.str;
          default = "aider_wrapper_api_key";
          description = "SOPS key name for aider-wrapper API auth secret.";
        };

        remoteLlmApiKey = lib.mkOption {
          type = lib.types.str;
          default = "remote_llm_api_key";
          description = "SOPS key name for switchboard remote LLM/OpenRouter API auth secret.";
        };

        nixosDocsApiKey = lib.mkOption {
          type = lib.types.str;
          default = "nixos_docs_api_key";
          description = "SOPS key name for nixos-docs API auth secret.";
        };

        crowdsecBouncerApiKey = lib.mkOption {
          type = lib.types.str;
          default = "crowdsec_bouncer_api_key";
          description = "SOPS key name for CrowdSec firewall bouncer API key.";
        };

        githubMcpToken = lib.mkOption {
          type = lib.types.str;
          default = "github_mcp_token";
          description = "SOPS key name for GitHub MCP server personal access token (repo+workflow scopes).";
        };
      };
    };

    # ---------------------------------------------------------------------------
    # Orthogonal role toggles — composable across any profile.
    # Profile (ai-dev/gaming/minimal) selects the primary package set.
    # Roles layer additional capabilities on top without creating profile explosion.
    # ---------------------------------------------------------------------------
    leanCtx.shellSecurity = lib.mkOption {
      type = lib.types.nullOr (lib.types.enum ["enforce" "warn" "off"]);
      default = null;
      description = ''
        Declarative top-level `shell_security` key in the primary user's
        ~/.lean-ctx/config.toml (lean-ctx 3.12.x). null leaves the file unmanaged.
        "warn" logs and compresses but never blocks, so harness tools outside
        lean-ctx's default shell allowlist keep working. Applied on every
        activation by system.activationScripts.leanCtxShellSecurity.
      '';
    };

    roles = {
      aiStack.enable = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = "Layer AI/ML inference and local LLM tooling onto any profile.";
      };

      gaming.enable = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = "Layer gaming stack (Steam, Wine, Gamemode, MangoHud) onto any profile.";
      };

      mobile.enable = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = "Layer laptop/mobile power management. Auto-set from hardware.isMobile; override here if needed.";
      };

      server.enable = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = "Layer server hardening and headless optimisations (no DM, trim GUI services).";
      };

      desktop.enable = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = "Layer desktop/workstation defaults (display manager, audio, Bluetooth, XDG portals).";
      };

      virtualization.enable = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = "Layer KVM/QEMU virtualization (libvirtd, virt-manager, OVMF UEFI firmware).";
      };
    };

    # ---------------------------------------------------------------------------
    # AI stack configuration — consumed by nix/modules/roles/ai-stack.nix.
    # These options are only active when roles.aiStack.enable = true.
    # ---------------------------------------------------------------------------
    aiStack = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Enable declarative AI stack runtime services when the aiStack role is active.";
      };

      mcpTimeoutScale = lib.mkOption {
        type = lib.types.numbers.positive;
        default =
          if lib.elem config.mySystem.hardwareTier ["nano" "micro"]
          then 2
          else 1;
        defaultText = lib.literalMD "2 on nano/micro hardware tiers, else 1";
        description = ''
          Multiplier on every MCP bridge per-tool HTTP timeout
          (AQ_MCP_TIMEOUT_SCALE read by scripts/ai/mcp-bridge-hybrid.py).
          Defaults derive from the hardware tier; raise it on slow hosts.
        '';
      };

      # agent-auth AUTH-S2 (DESIGN 6.1): shadow authorization lifecycle.
      agentAuth = {
        mode = lib.mkOption {
          type = lib.types.enum ["off" "shadow"];
          default = "off";
          description = ''
            Coordinator agent-auth mode. "shadow" records would-deny decisions
            (X-AQ-Would-Deny header, agent-auth.jsonl, agent_auth_* metrics) and
            never blocks. "enforce"/"lockdown" arrive with AUTH-S5.
          '';
        };
        shadowUntil = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          example = "2026-12-01";
          description = ''
            YYYY-MM-DD. REQUIRED when mode = "shadow". After this date the
            agent_auth_shadow_expired metric is 1 (health-spider RED in AUTH-S8);
            there is deliberately no silent auto-enforce.
          '';
        };
      };

      backend = lib.mkOption {
        type = lib.types.enum ["llamacpp"];
        default = "llamacpp";
        description = ''
          Inference backend.
          - llamacpp: native llama.cpp server (OpenAI-compatible API on :8080).
            Default for single-workstation AI development; no daemon overhead.
        '';
      };

      acceleration = lib.mkOption {
        type = lib.types.enum ["auto" "vulkan" "rocm" "cuda" "cpu"];
        default = "auto";
        description = ''
          GPU acceleration for inference.
          "auto" derives from hardware.gpuVendor: amd→vulkan, nvidia→cuda, else→cpu.
          "vulkan" — Vulkan compute via Mesa RADV (best for AMD APU/iGPU).
          "rocm"   — AMD ROCm/HIP. Promotion-gated: only set this after
                     scripts/governance/rocm-promotion-gate.sh passes all 6 stages.
                     Blocked on APUs (Renoir/Cezanne/Rembrandt). See
                     config/hardware-capability-matrix.json for per-class eligibility.
          "cuda"   — NVIDIA CUDA.
          "cpu"    — CPU-only inference.
        '';
      };

      ui = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = "Enable Open WebUI browser interface on port 3000. Connects to the local inference server.";
        };
      };

      # Phase 19.1.4 — bash/zsh tab-completion for aq-* tools.
      shellCompletions = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = ''
          When true, install /etc/profile.d/aq-completions.sh which provides
          bash/zsh tab-completion for aq-hints, aq-report, and aq-prompt-eval.
          Dynamic completions call aq-hints --format=shell-complete at tab time.
        '';
      };

      # Phase 18.4.2 — MOTD digest on login (condensed aq-report).
      motdReport = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = ''
          When true, install /etc/profile.d/ai-report-motd.sh which prints a
          5-line AI stack digest (routing %, cache hit rate, eval trend, top gap,
          first recommendation) on interactive shell login if the last report
          is more than 24 hours old.
        '';
      };

      # Deprecated compatibility shim for pre-llamaCpp deploy options.
      # Legacy files may still set `mySystem.aiStack.models = [ "model:tag" ]`.
      # The native llama.cpp path now uses `mySystem.aiStack.llamaCpp.model`.
      models = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [];
        description = "DEPRECATED: legacy Ollama-era model tags. Ignored by the llama.cpp backend.";
      };

      llamaCpp = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = "Enable native llama.cpp OpenAI-compatible inference server on port 8080.";
        };

        host = lib.mkOption {
          type = lib.types.str;
          default = "127.0.0.1";
          description = "Bind address for llama.cpp server.";
        };

        port = lib.mkOption {
          type = lib.types.port;
          default = 8080;
          description = "TCP port for llama.cpp server.";
        };

        model = lib.mkOption {
          type = lib.types.str;
          default = "/var/lib/llama-cpp/models/model.gguf";
          description = "Path to the GGUF model file loaded by llama.cpp.";
        };

        extraArgs = lib.mkOption {
          type = lib.types.listOf lib.types.str;
          default = [];
          description = "Additional CLI flags passed to llama-server.";
        };

        kvCacheType = lib.mkOption {
          type = lib.types.str;
          default = "q8_0";
          example = "q8_0";
          description = ''
            Phase 66.1: KV cache quantization type for llama-server (--cache-type-k / --cache-type-v).
            q8_0 halves KV RAM vs fp16, enabling larger effective context on Renoir APU (27 GB).
            Set to "" to disable (uses fp16 default). Supported values: q8_0, q4_0, f16.
          '';
        };

        modelArchitecture = lib.mkOption {
          type = lib.types.enum ["moe_hybrid_ssm" "moe_attn" "dense"];
          default = "dense";
          example = "moe_hybrid_ssm";
          description = ''
            Model architecture traits used to gate llama-server flags cleanly:
            - "moe_hybrid_ssm": MoE with hybrid DeltaNet/SSM layers (e.g. Qwen3.6-35B-A3B);
              enables cpuMoeLayers offload and suppresses --cache-reuse (unsupported by hybrid SSM contexts).
            - "moe_attn": pure-attention MoE; enables cpuMoeLayers offload and supports --cache-reuse.
            - "dense": standard dense transformer; ignores cpuMoeLayers and supports --cache-reuse.
          '';
        };

        cpuMoeLayers = lib.mkOption {
          type = lib.types.nullOr (lib.types.either (lib.types.enum ["all"]) lib.types.ints.unsigned);
          default = null;
          example = "all";
          description = ''
            MoE routed-expert CPU placement when modelArchitecture starts with "moe_":
            - "all": emit --cpu-moe (keeps all routed MoE experts in system RAM while
              attention, router, shared-expert, and KV tensors stay in GPU VRAM via gpuLayers = 99).
            - N (unsigned int): emit --n-cpu-moe N (keeps first N layers' MoE experts on CPU).
            - null: do not emit --cpu-moe or --n-cpu-moe.
            Ignored when modelArchitecture == "dense".
          '';
        };

        gpuLayers = lib.mkOption {
          type = lib.types.nullOr lib.types.ints.unsigned;
          default = null;
          example = 99;
          description = ''
            Maximum number of model layers to offload to GPU VRAM (--n-gpu-layers).
            null defaults to 99 when GPU acceleration is active (omitted on CPU-only).
            Pair gpuLayers = 99 with cpuMoeLayers = "all" on MoE models so all attention,
            router, shared-expert, and KV tensors reside in VRAM while routed experts stay in RAM.
          '';
        };

        cacheReuse = lib.mkOption {
          type = lib.types.nullOr lib.types.ints.unsigned;
          default = 256;
          description = ''
            Minimum prompt-cache chunk size for llama-server KV reuse (--cache-reuse).
            Set to null or 0 to disable. Automatically suppressed when
            modelArchitecture == "moe_hybrid_ssm" because hybrid DeltaNet/SSM
            contexts do not support KV shifting.
          '';
        };

        specType = lib.mkOption {
          type = lib.types.enum [
            ""
            "none"
            "draft-simple"
            "draft-eagle3"
            "draft-mtp"
            "draft-dflash"
            "draft-dspark"
            "draft-dflash2"
            "draft-lilicorr"
            "ngram-simple"
            "ngram-map-k"
            "ngram-map-k4v"
            "ngram-mod"
            "ngram-cache"
          ];
          default = "";
          example = "draft-mtp";
          description = ''
            Speculative decoding type for llama-server (--spec-type).
            Set to "draft-mtp" to enable baked or sidecar multi-token prediction
            (e.g. Qwen3.6-35B-A3B blk.40.nextn.* MTP weights).
            Empty string disables speculative decoding.
            The coordinator reads AI_SPECULATIVE_DECODING_ENABLED from this.
          '';
        };

        specDraftNMax = lib.mkOption {
          type = lib.types.int;
          default = 2;
          description = ''
            Maximum number of draft tokens for speculative decoding (--spec-draft-n-max).
            Only used when specType is a draft-* mode. Typical range: 1–4.
            Higher values improve throughput when acceptance rate > 60%.
          '';
        };

        specDraftNMin = lib.mkOption {
          type = lib.types.ints.positive;
          default = 1;
          description = ''
            Minimum number of draft tokens for speculative decoding (--spec-draft-n-min).
            Only emitted when specType is a draft-* mode (such as "draft-mtp").
          '';
        };

        specDraftModel = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          example = "/var/lib/llama-cpp/models/qwen3.8-mtp-draft.gguf";
          description = ''
            Optional external/sidecar draft model path passed to llama-server via
            --spec-draft-model (-md) for future models whose MTP/draft heads ship
            in a separate GGUF (e.g. Qwen3.8+ sidecar MTP).
            null = use baked draft heads or ngram speculation.
          '';
        };

        mlock = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = ''
            Lock model weights in RAM (llama-server --load-mode mmap+mlock on b12503+, --mlock on older builds).
            Prevents model from being swapped out under memory pressure.
            Requires sufficient free RAM to hold the full model (22+ GB for 35B Q4).
            Enable only when ram_free_gb > model_size_gb + 3GB OS reserve.
          '';
        };

        ctxSize = lib.mkOption {
          type = lib.types.int;
          default = 32768;
          description = "Context size (tokens) for llama.cpp server. Default is 32K for modern models.";
        };

        huggingFaceRepo = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          example = "unsloth/Qwen3-4B-Instruct-2507-GGUF";
          description = ''
            HuggingFace repo (org/name) from which to download the model GGUF
            on first boot if the file at `model` is absent.
            null = disable automatic download (model must be placed manually).
          '';
        };

        huggingFaceFile = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          example = "Qwen3-4B-Instruct-2507-Q4_K_M.gguf";
          description = ''
            Filename within the HuggingFace repo to download.
            Defaults to the basename of `model` when null.
          '';
        };

        sha256 = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          example = "5b3e7f...";
          description = "Required SHA256 (hex) for downloaded chat GGUF model when huggingFaceRepo is set.";
        };

        inferenceTimeoutSeconds = lib.mkOption {
          type = lib.types.ints.positive;
          default = 300;
          description = ''
            HTTP request timeout (seconds) for llama.cpp chat-completion calls.
            Increase on slow hardware (CPU-only inference). Injected as
            LLAMA_CPP_INFERENCE_TIMEOUT_SECONDS into the hybrid-coordinator service.
          '';
        };

        # ── Phase 20.1: Version tracking options ─────────────────────────────
        trackLatest = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = ''
            Track the latest llama.cpp releases via nix/pins/llama-cpp.json
            instead of using the version bundled with nixpkgs.

            When true: builds llama.cpp from source using the pinned version.
            When false: uses the nixpkgs-provided llama-cpp package.

            Update the pin with: scripts/ai/update-llama-cpp.sh
          '';
        };

        useFallback = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = ''
            Use the fallback (previous known-good) version from the pin file
            instead of the current version. Useful for quick rollback when
            the latest version has issues.

            Only effective when trackLatest = true.
          '';
        };

        vulkanAllowIgpuOffload = lib.mkOption {
          type = lib.types.bool;
          description = ''
            Apply nix/patches/llama-cpp/allow-vulkan-igpu-offload*.patch, which makes
            the Vulkan backend always include integrated GPUs in the automatic device
            list (upstream skips an iGPU when a discrete GPU exists). Defaulted in
            nix/modules/roles/ai-stack.nix from host facts: true only for APU /
            iGPU-only hosts, false when a discrete GPU is present, so a dGPU+iGPU host
            does not spill layers onto shared system memory. Set explicitly to opt in
            to mixed-GPU offload. Only effective for Vulkan builds with trackLatest.
          '';
        };

        # ── Phase 20.2: Model catalog for easy swapping ─────────────────────
        modelCatalog = lib.mkOption {
          type = lib.types.attrsOf (lib.types.submodule {
            options = {
              name = lib.mkOption {
                type = lib.types.str;
                description = "Display name for this model entry.";
              };
              repo = lib.mkOption {
                type = lib.types.str;
                description = "HuggingFace repo (org/name) for GGUF download.";
              };
              file = lib.mkOption {
                type = lib.types.str;
                description = "GGUF filename within the repo.";
              };
              sha256 = lib.mkOption {
                type = lib.types.nullOr lib.types.str;
                default = null;
                description = "SHA256 hash for integrity verification.";
              };
              params = lib.mkOption {
                type = lib.types.str;
                description = "Parameter count string (e.g. '4B', '31B').";
              };
              contextSize = lib.mkOption {
                type = lib.types.int;
                description = "Native context window in tokens.";
              };
              ramEstimate = lib.mkOption {
                type = lib.types.str;
                description = "Estimated RAM for Q4_K_M quantization.";
              };
              type = lib.mkOption {
                type = lib.types.enum ["dense" "moe" "embedding"];
                description = "Model architecture type.";
              };
              recommended = lib.mkOption {
                type = lib.types.bool;
                default = false;
                description = "Whether this model is the current recommended default.";
              };
            };
          });
          default = {};
          description = ''
            Catalog of available models for quick swapping.
            Set mySystem.aiStack.llamaCpp.activeModel to a key from this catalog
            to switch models. The system downloads and configures the selected
            model on next rebuild.

            Pre-populated models (2026-04):
            - gemma4-e4b: Gemma 4 E4B Instruct (4.5B active, 128K ctx, ~3GB Q4)
            - gemma4-e2b: Gemma 4 E2B Instruct (2.3B active, 128K ctx, ~1.5GB Q4)
            - qwen3-4b: Qwen3 4B Instruct (4B, 262K ctx, ~2.5GB Q4)
            - qwen3-8b: Qwen3 8B Instruct (8B, 40K ctx, ~5GB Q4)
            - qwen3.6-35b: Qwen3.6 35B A3B Instruct (35B/3B active MoE, 262K ctx, ~22GB Q4)
            - qwen3.6-35b-mtp: Qwen3.6 35B A3B MTP Instruct (MTP heads, ~22.5GB Q4_K_XL; needs llama.cpp b9180+)
            - phi4-mini: Phi-4 Mini Instruct (3.8B, 128K ctx, ~2.5GB Q4)
          '';
        };

        activeModel = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          example = "gemma4-e4b";
          description = ''
            Key from modelCatalog to use as the active chat model.
            When set, overrides model, huggingFaceRepo, huggingFaceFile,
            and sha256 from the catalog entry.
            null = use explicit model/huggingFaceRepo values below.
          '';
        };

        useSymlink = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = ''
            Use a stable symlink /var/lib/llama-cpp/models/active.gguf as the
            llama-server --model path. Once enabled (one nixos-rebuild), future
            model swaps require no rebuild: use aq-model-switch <key> to stop
            the service, atomically update the symlink, and restart.
            The activation script seeds the symlink from activeModel on first apply.
          '';
        };
      };

      embeddingServer = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = ''
            Enable a dedicated llama.cpp embedding server on a separate port.
            Serves /v1/embeddings for RAG ingestion (Qdrant) and Open WebUI.
            Runs independently from the chat inference server.
          '';
        };

        port = lib.mkOption {
          type = lib.types.port;
          default = 8081;
          description = "TCP port for the embedding llama.cpp instance.";
        };

        model = lib.mkOption {
          type = lib.types.str;
          default = "/var/lib/llama-cpp/models/embed.gguf";
          description = "Path to the GGUF embedding model file (e.g. nomic-embed-text, bge-small-en).";
        };

        huggingFaceRepo = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          example = "nomic-ai/nomic-embed-text-v1.5-GGUF";
          description = "HuggingFace repo for auto-download of the embedding model on first boot.";
        };

        huggingFaceFile = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          example = "nomic-embed-text-v1.5.Q8_0.gguf";
          description = "Filename within the HuggingFace repo. Defaults to basename of model when null.";
        };

        sha256 = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          example = "c2f9a1...";
          description = "Required SHA256 (hex) for downloaded embedding GGUF model when huggingFaceRepo is set.";
        };

        pooling = lib.mkOption {
          type = lib.types.enum ["none" "mean" "cls" "last" "rank"];
          default = "mean";
          description = ''
            Pooling strategy passed to llama-server --pooling.
            Use "mean" for encoder-style models (nomic-embed-text, bge-*).
            Use "last" for decoder-style models (Qwen3-Embedding, LLM2Vec).
          '';
        };

        ctxSize = lib.mkOption {
          type = lib.types.ints.positive;
          default = 4096;
          description = ''
            Context window (tokens) for the embedding server.
            Qwen3-Embedding-4B and similar models support up to 8192 tokens;
            4096 is a safe default for long code/document chunks.
          '';
        };

        gpuLayers = lib.mkOption {
          type = lib.types.ints.unsigned;
          default = 0;
          description = ''
            GPU offload layers for the embedding llama-server instance (--n-gpu-layers).
            Defaults to 0 (CPU-only on AVX2 threads) so the small embedding model (e.g. bge-m3 606M)
            never steals shared 4 GiB APU VRAM from the primary chat model's attention + KV layers.
          '';
        };

        extraArgs = lib.mkOption {
          type = lib.types.listOf lib.types.str;
          default = [];
          description = "Additional CLI flags for the embedding llama-server instance.";
        };

        # ── Embedding model catalog for easy swapping ───────────────────────
        modelCatalog = lib.mkOption {
          type = lib.types.attrsOf (lib.types.submodule {
            options = {
              name = lib.mkOption {
                type = lib.types.str;
                description = "Display name.";
              };
              repo = lib.mkOption {
                type = lib.types.str;
                description = "HuggingFace repo.";
              };
              file = lib.mkOption {
                type = lib.types.str;
                description = "GGUF filename.";
              };
              sha256 = lib.mkOption {
                type = lib.types.nullOr lib.types.str;
                default = null;
                description = "SHA256 hash.";
              };
              dimensions = lib.mkOption {
                type = lib.types.int;
                description = "Embedding vector dimensions.";
              };
              maxTokens = lib.mkOption {
                type = lib.types.int;
                description = "Max context tokens.";
              };
              ramEstimate = lib.mkOption {
                type = lib.types.str;
                description = "Estimated RAM for Q8.";
              };
              pooling = lib.mkOption {
                type = lib.types.enum ["mean" "cls" "last" "none" "rank"];
                description = "Pooling strategy.";
              };
              recommended = lib.mkOption {
                type = lib.types.bool;
                default = false;
                description = "Current recommended default.";
              };
            };
          });
          default = {};
          description = ''
            Catalog of available embedding models for easy swapping.
            Set mySystem.aiStack.embeddingServer.activeModel to a key from this catalog.

            Pre-populated models (2026-04):
            - bge-m3: BGE-M3 (1024-dim, 8K ctx, ~0.5GB Q8) — recommended for RAG
            - jina-v3: Jina Embeddings v3 (1024-dim, 8K ctx, ~0.8GB Q8)
            - nomic-embed: Nomic Embed v1.5 (768-dim, 8K ctx, ~0.5GB Q8)
          '';
        };

        activeModel = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          example = "bge-m3";
          description = ''
            Key from embedding modelCatalog to use. Overrides model, repo, file,
            sha256, and pooling from the catalog entry.
          '';
        };

        useSymlink = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = ''
            Use a stable symlink /var/lib/llama-cpp/models/active-embed.gguf as
            the embedding llama-server --model path. Enables runtime embedding
            model swapping via aq-model-switch --embed <key> without nixos-rebuild.
            The activation script seeds the symlink from activeModel on first apply.
          '';
        };
      };

      smallResident = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = ''
            Run the SMALL_RESIDENT tier model (scripts/ai/lib/model_tier.py) as its own
            CPU-only llama.cpp instance. dispatch.py routes SMALL_RESIDENT task classes
            (classification, json_repair, tool_schema_validation, short_critique,
            path_grep_summary) to it via LLAMA_SMALL_RESIDENT_URL and falls back to the
            main model when it is down. Sizing: scripts/ai/lib/model_budget.py --summary.
          '';
        };

        port = lib.mkOption {
          type = lib.types.port;
          default = 8083;
          description = "TCP port; wired from mySystem.ports.smallResident in core/base.nix.";
        };

        model = lib.mkOption {
          type = lib.types.str;
          default = "/var/lib/llama-cpp/models/qwen2.5-1.5b-instruct-q6_k.gguf";
          description = "Path to the SMALL_RESIDENT GGUF.";
        };

        huggingFaceRepo = lib.mkOption {
          type = lib.types.str;
          default = "Qwen/Qwen2.5-1.5B-Instruct-GGUF";
          description = "HuggingFace repo the model is fetched from (hash-pinned by sha256).";
        };

        huggingFaceFile = lib.mkOption {
          type = lib.types.str;
          default = "qwen2.5-1.5b-instruct-q6_k.gguf";
          description = "GGUF filename inside the HuggingFace repo.";
        };

        sha256 = lib.mkOption {
          type = lib.types.strMatching "[a-fA-F0-9]{64}";
          default = "e16d94f3b1eb243f6f6be9eee51090ef5dfd741324394fd5b6e0e425c33df5c7";
          description = "Required SHA-256 of the GGUF; the fetch unit refuses a mismatching download.";
        };

        ctxSize = lib.mkOption {
          type = lib.types.ints.positive;
          default = 4096;
          description = "Total context tokens across all parallel slots.";
        };

        parallel = lib.mkOption {
          type = lib.types.ints.positive;
          default = 2;
          description = "Parallel decode slots.";
        };

        threads = lib.mkOption {
          type = lib.types.ints.positive;
          default = 4;
          description = "CPU threads. 4 Zen 3 threads gives fast classification/JSON repair without starving the main model.";
        };

        gpuLayers = lib.mkOption {
          type = lib.types.ints.unsigned;
          default = 0;
          description = "GPU offload layers. 0 (CPU-only): the Renoir GPU layer budget belongs to the main model.";
        };

        kvCacheType = lib.mkOption {
          type = lib.types.str;
          default = "q8_0";
          example = "q8_0";
          description = ''
            KV cache quantization type for SMALL_RESIDENT (--cache-type-k / --cache-type-v,
            paired with --flash-attn on). Set to "" to disable.
          '';
        };

        memoryMax = lib.mkOption {
          type = lib.types.str;
          default = "2560M";
          description = "systemd MemoryMax (about 1.4 GB weights + KV + compute buffers, with headroom).";
        };

        maxRoutedTokens = lib.mkOption {
          type = lib.types.ints.positive;
          default = 512;
          description = "dispatch.py routes a task to this tier only when its max_tokens is at or below this bound.";
        };
      };

      embeddingDimensions = lib.mkOption {
        type = lib.types.ints.positive;
        default = 768;
        description = ''
          Embedding vector dimension used by the active embedding model.
          Keep this aligned with the embedding model served on
          mySystem.aiStack.embeddingServer.port.
        '';
      };

      bitnet = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = ''
            Enable the declarative BitNet sidecar scaffold.
            This is a benchmark-only experimental lane and must not replace llama.cpp.
          '';
        };

        host = lib.mkOption {
          type = lib.types.str;
          default = "127.0.0.1";
          description = "Bind address reserved for a future BitNet sidecar runtime.";
        };

        port = lib.mkOption {
          type = lib.types.port;
          default = 8086;
          description = "TCP port reserved for a future BitNet sidecar runtime.";
        };

        model = lib.mkOption {
          type = lib.types.str;
          default = "/var/lib/bitnet/models/model.gguf";
          description = "Placeholder model path for future BitNet sidecar experiments.";
        };

        benchmarkOnly = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = ''
            Keep BitNet limited to sidecar benchmarking and feasibility work.
            Production routing integration must remain disabled while this is true.
          '';
        };

        extraArgs = lib.mkOption {
          type = lib.types.listOf lib.types.str;
          default = [];
          description = "Reserved extra arguments for a future BitNet sidecar command.";
        };
      };

      vectorDb = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = "Enable Qdrant vector database on port 6333. Required for RAG workflows and the AIDB embeddings service.";
        };
      };

      aqDecide = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = "Enable aq-decide System 1 local decision engine service, health monitoring, and state directories.";
        };

        mode = lib.mkOption {
          type = lib.types.enum ["off" "shadow" "advise" "enforce"];
          default = "off";
          description = "Global decision enforcement mode ceiling (off, shadow, advise, enforce).";
        };

        embedder = {
          enable = lib.mkOption {
            type = lib.types.bool;
            default = false;
            description = "Enable dedicated small llama.cpp embedding instance (bge-small) for T1 open-weight decisions.";
          };

          port = lib.mkOption {
            type = lib.types.port;
            default = 8082;
            description = "Port for aq-decide T1 dedicated embedding instance.";
          };

          huggingFaceRepo = lib.mkOption {
            type = lib.types.str;
            default = "CompendiumLabs/bge-small-en-v1.5-gguf";
            description = "HuggingFace repo for aq-decide T1 embedder model.";
          };

          huggingFaceFile = lib.mkOption {
            type = lib.types.str;
            default = "bge-small-en-v1.5-q8_0.gguf";
            description = "GGUF filename for aq-decide T1 embedder model.";
          };

          sha256 = lib.mkOption {
            type = lib.types.nullOr lib.types.str;
            default = "ec38e8da142596baa913124ae50550de284b6916bf59577ef2f0cb9660c2f514";
            description = "SHA-256 integrity hash for aq-decide T1 embedder GGUF model.";
          };

          gpuLayers = lib.mkOption {
            type = lib.types.int;
            default = 0;
            description = "GPU offload layers for T1 embedder. Starts CPU-only (0) to preserve main-model VRAM.";
          };
        };

        integrations = {
          taskProfile = {
            mode = lib.mkOption {
              type = lib.types.enum ["off" "shadow" "advise" "enforce"];
              default = "off";
              description = "Integration mode for task-profile classification.";
            };
          };

          retryEscalate = {
            mode = lib.mkOption {
              type = lib.types.enum ["off" "shadow" "advise" "enforce"];
              default = "off";
              description = "Integration mode for retry/escalate classification.";
            };
          };

          rag = {
            mode = lib.mkOption {
              type = lib.types.enum ["off" "shadow" "advise" "enforce"];
              default = "off";
              description = "Integration mode for RAG retrieval decisions.";
            };
          };

          approvals = {
            mode = lib.mkOption {
              type = lib.types.enum ["off" "shadow" "advise" "enforce"];
              default = "off";
              description = "Integration mode for approvals triage.";
            };
          };

          egress = {
            mode = lib.mkOption {
              type = lib.types.enum ["off" "shadow" "advise" "enforce"];
              default = "off";
              description = "Integration mode for egress friction table.";
            };
          };
        };

        train = {
          timer = {
            enable = lib.mkOption {
              type = lib.types.bool;
              default = false;
              description = "Enable periodic offline retraining timer for decision models.";
            };
          };
        };
      };

      listenOnLan = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = ''
          Expose inference servers and Open WebUI on all network interfaces.
          Default: loopback-only (127.0.0.1). Only enable on a trusted LAN.
        '';
      };

      modelAllowlist = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [];
        example = [
          "unsloth/Qwen3-4B-Instruct-2507-GGUF"
          "nomic-ai/nomic-embed-text-v1.5-GGUF"
          "TheBloke/Llama-2-7B-Chat-GGUF"
        ];
        description = ''
          Phase 11.3.3 — Model Weight Integrity: Allowlisted HuggingFace repos.
          When non-empty, only models from these repos can be downloaded and loaded.
          Empty list = no allowlist enforcement (any repo permitted).
          Attempting to use an unlisted repo triggers a NixOS assertion failure.
        '';
      };

      rocmGfxOverride = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        example = "11.0.0";
        description = ''
          ROCm GFX architecture version override (e.g. "11.0.0" for RDNA3).
          Required for AMD GPUs not yet in the official ROCm support matrix.
          null = let ROCm auto-detect (correct for most supported GPUs).
        '';
      };

      vulkanVisibleDevices = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        example = "0";
        description = ''
          Optional ggml-vulkan device selection override passed via
          GGML_VK_VISIBLE_DEVICES.

          Use this when llama.cpp's Vulkan auto-discovery fails to pick a usable
          GPU even though the system Vulkan stack is healthy. The value follows
          llama.cpp's device index syntax (for example "0" or "0,1").
        '';
      };

      switchboard = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = "Enable AI Switchboard OpenAI-compatible proxy on port 8085 for local/remote LLM routing.";
        };
        port = lib.mkOption {
          type = lib.types.port;
          default = 8085;
          description = "TCP port for the AI Switchboard proxy.";
        };

        inactivityTimeoutSeconds = lib.mkOption {
          type = lib.types.ints.positive;
          default = 300;
          description = "Event-driven inactivity timeout: cut request if no data for N seconds.";
        };

        maxTotalTimeoutSeconds = lib.mkOption {
          type = lib.types.ints.positive;
          default = 3600;
          description = "Absolute maximum total timeout for any LLM request.";
        };

        rateLimitDelegateRpm = lib.mkOption {
          type = lib.types.ints.positive;
          default = 10;
          description = "RPM limit for the heavy /delegate endpoint.";
        };

        rateLimitResearchRpm = lib.mkOption {
          type = lib.types.ints.positive;
          default = 20;
          description = "RPM limit for the /research/web/fetch endpoint.";
        };

        routingMode = lib.mkOption {
          type = lib.types.enum ["auto" "local_only" "remote_only"];
          default = "auto";
          description = ''
            Switchboard routing strategy.
            auto: route by request hints/model prefix;
            local_only: always use local llama.cpp;
            remote_only: always use configured remote endpoint.
          '';
        };

        localConcurrency = lib.mkOption {
          type = lib.types.int;
          default = 1;
          description = "Number of concurrent local inference requests the switchboard will allow before queuing.";
        };

        remoteConcurrency = lib.mkOption {
          type = lib.types.int;
          default = 4;
          description = "Number of concurrent remote LLM requests the switchboard will allow before queuing.";
        };

        reservedSlots = lib.mkOption {
          type = lib.types.int;
          default = 0;
          description = "Number of local inference slots reserved exclusively for high-priority interactive requests.";
        };

        defaultProvider = lib.mkOption {
          type = lib.types.enum ["local" "remote"];
          default = "local";
          description = "Default provider used in auto mode when no explicit route hint is present.";
        };

        remoteUrl = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          example = "https://generativelanguage.googleapis.com/v1beta/openai";
          description = ''
            OpenAI-compatible remote endpoint base URL for switchboard remote profiles.
            Expected form: https://host[/api] (without /v1 suffix is preferred).
            For OpenRouter: "https://openrouter.ai/api".
          '';
        };

        remoteApiKeyFile = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          example = "/run/secrets/remote_llm_api_key";
          description = "Path to remote LLM API key file for switchboard upstream authentication.";
        };

        remoteModelAliases = {
          enable = lib.mkOption {
            type = lib.types.bool;
            default = true;
            description = "Enable declarative remote model aliases such as free/coding/reasoning in switchboard.";
          };

          gemini = lib.mkOption {
            type = lib.types.nullOr lib.types.str;
            default = null;
            example = "gemini-3.8-flash";
            description = ''
              Remote model alias used for Gemini-backed orchestration, planning,
              and synthesis requests routed through the harness front door.
              When remoteUrl points to generativelanguage.googleapis.com/v1beta/openai,
              use bare model names (e.g. "gemini-3.8-flash", "gemini-3.5-flash-lite").
              When using OpenRouter, prefix with "google/" (e.g. "google/gemini-3.1-pro-preview").
            '';
          };

          free = lib.mkOption {
            type = lib.types.nullOr lib.types.str;
            default = null;
            example = "openrouter/free";
            description = ''
              Remote model alias used for low-cost or free experimentation.
              Set this to an OpenRouter free router or another low-cost remote model id.
            '';
          };

          coding = lib.mkOption {
            type = lib.types.nullOr lib.types.str;
            default = null;
            example = "qwen/qwen3-coder";
            description = "Remote model alias used for coding-oriented requests.";
          };

          reasoning = lib.mkOption {
            type = lib.types.nullOr lib.types.str;
            default = null;
            example = "anthropic/claude-sonnet-4.5";
            description = "Remote model alias used for architecture and higher-judgment reasoning requests.";
          };

          toolCalling = lib.mkOption {
            type = lib.types.nullOr lib.types.str;
            default = null;
            example = "openrouter/auto";
            description = ''
              Remote model alias used for explicit tool-calling oriented requests.
              Prefer an OpenRouter model/router that supports stable OpenAI-compatible tool use.
            '';
          };

          opencode = lib.mkOption {
            type = lib.types.nullOr lib.types.str;
            default = null;
            example = "openrouter/qwen/qwen3-235b-a22b:free";
            description = ''
              Remote model alias passed to the opencode CLI via OPENCODE_MODEL.
              Set to an OpenRouter free-tier model id (e.g. qwen/qwen3-235b-a22b:free)
              to use free capacity for coding-agent tasks without burning paid budget.
              Null disables the remote-opencode switchboard profile.
            '';
          };
        };

        remoteBudget = {
          dailyTokenCap = lib.mkOption {
            type = lib.types.addCheck lib.types.int (value: value >= 0);
            default = 0;
            description = ''
              Optional local token-discipline heuristic for remote routing.
              This is not a provider or subscription hard limit.
              Set to 0 to disable the local heuristic entirely and rely on
              progressive disclosure plus upstream provider limits.
            '';
          };

          fallbackToLocal = lib.mkOption {
            type = lib.types.bool;
            default = true;
            description = ''
              When the remote daily token cap is exhausted, allow switchboard to
              fall back to local for non-explicit remote requests instead of failing.
            '';
          };
        };

        remoteBurst = {
          qualityThreshold = lib.mkOption {
            type = lib.types.float;
            default = 0.4;
            description = ''
              Retrieval quality threshold below which complex local-preferred
              queries may burst to the configured remote reasoning lane.
            '';
          };

          queueDepthTrigger = lib.mkOption {
            type = lib.types.addCheck lib.types.int (value: value >= 0);
            default = 1;
            description = ''
              Local llama.cpp queue depth that activates remote burst for
              local-preferred synthesis requests. Set to 0 to disable the
              queue-depth trigger.
            '';
          };
        };

        continueLocal = {
          maxInputTokens = lib.mkOption {
            type = lib.types.ints.positive;
            default = 2200;
            description = ''
              Maximum estimated input tokens the switchboard should preserve for
              the `continue-local` profile before trimming older turns or large
              messages. Tune this lower on memory-limited local chat runtimes.
            '';
          };

          maxMessages = lib.mkOption {
            type = lib.types.ints.positive;
            default = 12;
            description = ''
              Maximum number of messages the switchboard should retain for the
              `continue-local` profile before trimming older conversational turns.
            '';
          };
        };

        profiles = lib.mkOption {
          type = lib.types.attrsOf (lib.types.submodule {
            options = {
              forceProvider = lib.mkOption {
                type = lib.types.nullOr (lib.types.enum ["local" "remote"]);
                default = null;
                description = "Override the switchboard provider for this profile. null preserves the default routing flow.";
              };

              injectHints = lib.mkOption {
                type = lib.types.bool;
                default = true;
                description = "Whether switchboard should inject aq-hints guidance for this profile.";
              };

              modelAlias = lib.mkOption {
                type = lib.types.nullOr lib.types.str;
                default = null;
                description = "Optional remote model alias to inject when this profile is selected.";
              };

              advertisedContextWindow = lib.mkOption {
                type = lib.types.nullOr lib.types.ints.positive;
                default = null;
                description = ''
                  Context window advertised to editor clients and health surfaces
                  for this profile. Use this to keep model swaps from inheriting a
                  stale context length.
                '';
              };

              maxInputTokens = lib.mkOption {
                type = lib.types.nullOr lib.types.ints.positive;
                default = null;
                description = "Optional estimated input-token retention cap enforced by switchboard for this profile.";
              };

              maxMessages = lib.mkOption {
                type = lib.types.nullOr lib.types.ints.positive;
                default = null;
                description = "Optional maximum conversational message count retained by switchboard for this profile.";
              };

              maxOutputTokens = lib.mkOption {
                type = lib.types.nullOr lib.types.ints.positive;
                default = null;
                description = "Optional output-token budget advertised and enforced for this profile's clients.";
              };

              embeddingsOnly = lib.mkOption {
                type = lib.types.bool;
                default = false;
                description = "Whether the profile is intended for embeddings-only traffic.";
              };

              toolExecution = lib.mkOption {
                type = lib.types.nullOr lib.types.str;
                default = null;
                description = "Optional tool-execution mode exposed in switchboard health for this profile.";
              };

              profileCard = lib.mkOption {
                type = lib.types.nullOr lib.types.lines;
                default = null;
                description = "Optional profile card text injected as a system message for this profile.";
              };
            };
          });
          default = {};
          description = ''
            Declarative switchboard profile catalog. Use this to tune per-profile
            provider routing, context window, input/output token budgets, remote
            aliases, and profile-card behavior without patching embedded Python
            defaults when swapping local or remote models.
          '';
        };
      };

      # ── headroom: context-compression proxy (Phase 164 Stage C) ─────────────
      # Sits between switchboard and llama.cpp; intercepts completions requests
      # and compresses payloads (tool outputs, logs, RAG chunks) before forwarding.
      # When enabled, switchboard's llamaUrl is redirected to the headroom port.
      headroomProxy = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = ''
            Enable the headroom context-compression proxy.
            Routes switchboard → headroom (:8787) → llama.cpp (:8080).
            Requires headroom-ai[proxy] Python package (see packaging note in
            nix/modules/services/headroom-proxy.nix before enabling).
          '';
        };

        port = lib.mkOption {
          type = lib.types.port;
          default = 8787;
          description = "TCP port headroom proxy listens on (loopback only).";
        };

        debug = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = "Enable DEBUG log level for the headroom proxy service.";
        };
      };

      # ── AI harness architecture (memory + eval + tree-search retrieval) ─────
      aiHarness = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = "Enable harness-engineering runtime features for the AI stack.";
        };

        memory = {
          enable = lib.mkOption {
            type = lib.types.bool;
            default = true;
            description = "Enable tiered agent memory (episodic, semantic, procedural).";
          };

          maxRecallItems = lib.mkOption {
            type = lib.types.ints.positive;
            default = 8;
            description = "Maximum memory entries returned per recall request.";
          };

          repairMismatchedCollections = lib.mkOption {
            type = lib.types.bool;
            default = true;
            description = ''
              Recreate mismatched `agent-memory-*` Qdrant collections during startup
              when their vector dimensions no longer match the active embedding model.
              This is intentionally limited to agent memory collections because those
              entries are regenerable and otherwise fail permanently.
            '';
          };
        };

        retrieval = {
          treeSearchEnable = lib.mkOption {
            type = lib.types.bool;
            default = true;
            description = "Enable tree-search retrieval expansion in hybrid coordinator.";
          };

          treeSearchMaxDepth = lib.mkOption {
            type = lib.types.ints.positive;
            default = 2;
            description = "Maximum tree-search depth for retrieval branching.";
          };

          treeSearchBranchFactor = lib.mkOption {
            type = lib.types.ints.positive;
            default = 3;
            description = "Maximum branches evaluated per tree-search depth level.";
          };

          treeSearchMaxBranches = lib.mkOption {
            type = lib.types.ints.positive;
            default = 4;
            description = "Maximum total tree-search branch queries evaluated per request.";
          };

          treeSearchTimeoutSeconds = lib.mkOption {
            type = lib.types.float;
            default = 12.0;
            description = "Maximum wall-clock seconds for tree-search before returning partial ranked evidence.";
          };

          searchScoreThreshold = lib.mkOption {
            type = lib.types.float;
            default = 0.45;
            description = ''
              Minimum cosine similarity score for vector retrieval results (0.0–1.0).
              Calibrated for BGE-M3 (embed-bge-m3-Q8_0): typical top scores are
              0.45–0.67 across collections. At 0.55 the error-solutions (max 0.44)
              and skills-patterns (max 0.41) collections never return semantic hits.
              0.45 enables all five AIDB collections while still rejecting noise.
            '';
          };
        };

        eval = {
          enable = lib.mkOption {
            type = lib.types.bool;
            default = true;
            description = "Enable harness evaluation endpoints and scorecards.";
          };

          minAcceptanceScore = lib.mkOption {
            type = lib.types.float;
            default = 0.7;
            description = "Minimum overall harness score required to pass.";
          };

          maxLatencyMs = lib.mkOption {
            type = lib.types.ints.positive;
            default = 3000;
            description = "Default latency SLO target (ms) for harness evaluations.";
          };

          timeoutSeconds = lib.mkOption {
            type = lib.types.ints.positive;
            default = 30;
            description = ''
              Hard timeout (seconds) for harness evaluation calls. This bounds
              long-running eval requests independently from the latency SLO score.
            '';
          };

          timeoutHardCapSeconds = lib.mkOption {
            type = lib.types.ints.positive;
            default = 20;
            description = ''
              Absolute upper bound (seconds) for harness evaluation calls after
              timeout normalization. Prevents accidental multi-hour waits if
              runtime timeout values are misconfigured.
            '';
          };

          faithfulnessEnabled = lib.mkOption {
            type = lib.types.bool;
            default = false;
            description = ''
              Enable async RAGAS faithfulness scoring (Qwen-as-judge).
              Samples 10% of queries in the background (never inline).
              Each scored query calls llama.cpp with max_tokens=8 and a 15s
              timeout.  Safe on the Renoir APU — adds ~8s background latency
              at 1 tok/s but does not block the response path.
            '';
          };

          faithfulnessSampleRate = lib.mkOption {
            type = lib.types.float;
            default = 0.10;
            description = "Fraction of eval queries to score for faithfulness (0.0–1.0).";
          };
        };

        runtime = {
          defaultSafetyMode = lib.mkOption {
            type = lib.types.enum ["plan-readonly" "execute-mutating"];
            default = "plan-readonly";
            description = "Default workflow run safety mode for hybrid coordinator sessions.";
          };

          defaultTokenLimit = lib.mkOption {
            type = lib.types.ints.positive;
            default = 8000;
            description = "Default per-run token budget when not explicitly provided by client.";
          };

          defaultToolCallLimit = lib.mkOption {
            type = lib.types.ints.positive;
            default = 40;
            description = "Default per-run tool-call budget when not explicitly provided by client.";
          };

          queryLlmTimeoutSeconds = lib.mkOption {
            type = lib.types.ints.positive;
            default = 120;
            description = "Hard cap (seconds) on LLM generation within /query. On timeout, returns vector results without generation (truncated=true). Prevents route_search P95 from being driven by slow inference.";
          };

          delegateTimeoutSeconds = lib.mkOption {
            type = lib.types.ints.positive;
            default = 240;
            description = ''
              Outer timeout (seconds) for delegated coordinator requests. This
              bounds the full delegate path, including subprocess startup,
              inference, finalization, and response marshaling.
            '';
          };

          delegateInnerSlackSeconds = lib.mkOption {
            type = lib.types.ints.positive;
            default = 30;
            description = ''
              Reserved slack (seconds) between the delegated request timeout and
              the inner local-agent inference timeout. Keeps process startup and
              teardown overhead from consuming the full delegate budget.
            '';
          };

          delegateSyncMaxEstimatedSeconds = lib.mkOption {
            type = lib.types.ints.positive;
            default = 200;
            description = ''
              Maximum estimated wall-clock seconds for a task to be routed
              synchronously. Tasks whose estimated duration exceeds this threshold
              are auto-promoted to async_mode by the RoutingClass SSOT
              (classify_routing in intent_classifier.py). At 3.45 tok/s and 74s
              per tool call, 200s ≈ 2 tool calls — so 3+ tool tasks route async.
            '';
          };

          safetyPolicy = lib.mkOption {
            type = lib.types.attrs;
            default = {
              modes = {
                "plan-readonly" = {
                  allowed_risk_classes = ["safe"];
                  requires_approval = ["review-required"];
                  blocked = ["blocked"];
                };
                "execute-mutating" = {
                  allowed_risk_classes = ["safe"];
                  requires_approval = ["review-required"];
                  blocked = ["blocked"];
                };
              };
            };
            description = "Declarative runtime safety policy consumed by hybrid coordinator.";
          };

          isolationProfiles = lib.mkOption {
            type = lib.types.attrs;
            default = {
              default_profile_by_mode = {
                "plan-readonly" = "readonly-strict";
                "execute-mutating" = "execute-guarded";
              };
              profiles = {
                "readonly-strict" = {
                  workspace_root = "/var/lib/nixos-ai-stack/mutable/program/agent-runs";
                  allow_workspace_write = false;
                  allowed_processes = [
                    "agrep"
                    "als"
                    "acat"
                    "asum"
                    "rg"
                    "fd"
                    "cat"
                    "ls"
                    "jq"
                    "yq"
                    "sed"
                  ];
                  network_policy = "none";
                };
                "execute-guarded" = {
                  workspace_root = "/var/lib/nixos-ai-stack/mutable/program/agent-runs";
                  allow_workspace_write = true;
                  allowed_processes = [
                    "agrep"
                    "als"
                    "acat"
                    "asum"
                    "rg"
                    "fd"
                    "cat"
                    "ls"
                    "jq"
                    "yq"
                    "sed"
                    "bash"
                    "python3"
                    "node"
                    "git"
                  ];
                  network_policy = "loopback";
                };
                "worktree-guarded" = {
                  workspace_root = "/var/lib/nixos-ai-stack/mutable/program/agent-worktrees";
                  allow_workspace_write = true;
                  allowed_processes = [
                    "agrep"
                    "als"
                    "acat"
                    "asum"
                    "rg"
                    "fd"
                    "cat"
                    "ls"
                    "jq"
                    "yq"
                    "sed"
                    "bash"
                    "python3"
                    "node"
                    "git"
                  ];
                  network_policy = "loopback";
                };
              };
            };
            description = "Declarative per-mode runtime isolation profiles for workflow runs.";
          };

          workflowBlueprints = lib.mkOption {
            type = lib.types.attrs;
            default = {
              version = "1.0";
              blueprints = [
                {
                  id = "coding-bugfix-safe";
                  title = "Coding Bugfix (Safe First)";
                  default_safety_mode = "plan-readonly";
                  intent_contract = {
                    user_intent = "Fix root cause safely with minimal blast radius.";
                    definition_of_done = "Bug resolved, validation evidence captured, and rollback path documented.";
                    depth_expectation = "standard";
                    spirit_constraints = [
                      "Prioritize root-cause correction over superficial symptom masking."
                      "Do not exit after green checks if acceptance evidence is incomplete."
                    ];
                    no_early_exit_without = [
                      "verification evidence"
                      "risk summary"
                      "rollback command"
                    ];
                    anti_goals = [
                      "checkbox-only completion"
                      "silent unresolved blocker"
                    ];
                  };
                  phases = [
                    {
                      id = "discover";
                      tools = ["hints" "route_search" "tree_search"];
                    }
                    {
                      id = "plan";
                      tools = ["workflow_plan"];
                    }
                    {
                      id = "execute";
                      tools = ["route_search" "memory_recall"];
                      requires_approval = true;
                    }
                    {
                      id = "validate";
                      tools = ["harness_eval" "health"];
                    }
                  ];
                }
              ];
            };
            description = "Declarative workflow blueprint catalog served by hybrid coordinator.";
          };

          schedulerPolicy = lib.mkOption {
            type = lib.types.attrs;
            default = {
              version = "1.0";
              selection = {
                max_candidates = 5;
                allowed_statuses = ["ready" "degraded"];
                require_all_tags = false;
                freshness_window_seconds = 3600;
                weights = {
                  status = 0.45;
                  runtime_class = 0.2;
                  transport = 0.15;
                  tag_overlap = 0.1;
                  freshness = 0.1;
                };
              };
              status_weights = {
                ready = 1.0;
                degraded = 0.5;
                draining = 0.1;
                offline = 0.0;
              };
            };
            description = "Declarative runtime scheduling policy for control-plane candidate selection.";
          };

          frontierScan = {
            enable = lib.mkOption {
              type = lib.types.bool;
              default = true;
              description = "Kill switch: weekly bounded, review-gated frontier source scan (aq-frontier scan-due). Files status=new candidates only; never accepts or folds.";
            };

            maxSources = lib.mkOption {
              type = lib.types.ints.positive;
              default = 12;
              description = "Max due sources fetched per scan run.";
            };
          };

          cachePrewarm = {
            enable = lib.mkOption {
              type = lib.types.bool;
              default = true;
              description = "Enable periodic semantic-cache/routing prewarm using seed-routing-traffic.sh.";
            };

            queryCount = lib.mkOption {
              type = lib.types.ints.positive;
              default = 8;
              description = "Number of seeded queries per prewarm run.";
            };

            intervalMinutes = lib.mkOption {
              type = lib.types.ints.positive;
              default = 30;
              description = "How often to run cache prewarm timer.";
            };

            startupWarmEnable = lib.mkOption {
              type = lib.types.bool;
              default = true;
              description = "Enable semantic cache warm-up on hybrid coordinator startup.";
            };

            startupQueries = lib.mkOption {
              type = lib.types.listOf lib.types.str;
              default = [
                "what is lib.mkForce in NixOS"
                "how to use lib.mkIf in NixOS modules"
                "NixOS systemd service options"
                "deployment rollback procedure"
                "hybrid-coordinator service not responding"
                "deployment root cause analysis"
                "llama.cpp inference optimization"
                "MCP server integration"
              ];
              description = ''
                Canonical semantic-cache warm-up queries seeded when the hybrid
                coordinator starts. Keep this list short and representative so
                startup remains bounded while warming the most common operator
                and harness retrieval paths.
              '';
            };
          };

          telemetryEnabled = lib.mkOption {
            type = lib.types.bool;
            default = true;
            description = ''
              Enable AIDB telemetry event persistence (JSONL + PostgreSQL telemetry_events)
              for runtime monitoring, dashboard analytics, and feedback-loop auditing.
            '';
          };

          toolSecurity = {
            enable = lib.mkOption {
              type = lib.types.bool;
              default = true;
              description = "Enable first-use security auditing for tool metadata/parameters.";
            };

            enforce = lib.mkOption {
              type = lib.types.bool;
              default = true;
              description = "Block tool usage when the security auditor flags unsafe behavior.";
            };

            cacheTtlHours = lib.mkOption {
              type = lib.types.ints.positive;
              default = 168;
              description = "TTL for cached safe tool audit decisions.";
            };

            policy = lib.mkOption {
              type = lib.types.attrs;
              default = {
                version = "1.0";
                blocked_tools = ["shell_exec" "shell_execute" "remote_ssh_exec" "raw_system_command" "danger_tool"];
                keyword_exempt_tools = ["route_search"];
                blocked_endpoint_patterns = ["/control/*" "*/reload-model" "*/session/*/mode"];
                blocked_reason_keywords = [
                  "exec"
                  "shell"
                  "sudo"
                  "delete"
                  "truncate"
                  "drop"
                  "overwrite"
                  "network egress"
                ];
                strip_manifest_keys = ["exec" "command" "shell" "script" "sudo" "token" "api_key"];
                blocked_parameter_keys = ["exec" "command" "shell" "script" "sudo" "api_key" "token"];
                max_parameter_string_length = 4096;
              };
              description = "Declarative first-use tool security auditor policy.";
            };
          };

          codeExecution = {
            enable = lib.mkOption {
              type = lib.types.bool;
              default = true;
              description = ''
                Expose a compact tooling manifest optimized for code-execution
                clients so they can import tools on demand instead of loading
                full schemas and large raw results into prompt context.
              '';
            };

            maxManifestTools = lib.mkOption {
              type = lib.types.ints.positive;
              default = 6;
              description = "Maximum tool entries returned in the compact tooling manifest.";
            };

            maxResultChars = lib.mkOption {
              type = lib.types.ints.positive;
              default = 4000;
              description = "Target response budget in characters for compact tool outputs.";
            };

            maxReasonChars = lib.mkOption {
              type = lib.types.ints.positive;
              default = 160;
              description = "Maximum per-tool reason text length in compact manifests.";
            };
          };

          webResearch = {
            enable = lib.mkOption {
              type = lib.types.bool;
              default = true;
              description = ''
                Expose a bounded polite web research lane for explicit URL fetch ->
                extract workflows. This is for targeted retrieval only, not broad crawling.
              '';
            };

            maxUrls = lib.mkOption {
              type = lib.types.ints.positive;
              default = 3;
              description = "Maximum explicit URLs allowed per web research request.";
            };

            maxSelectors = lib.mkOption {
              type = lib.types.ints.positive;
              default = 4;
              description = "Maximum CSS selectors accepted per web research request.";
            };

            timeoutSeconds = lib.mkOption {
              type = lib.types.numbers.positive;
              default = 12.0;
              description = "Per-request timeout for bounded web research fetches.";
            };

            perHostDelaySeconds = lib.mkOption {
              type = lib.types.addCheck lib.types.number (value: value >= 0);
              default = 1.5;
              description = "Minimum delay between sequential requests to the same host in one research call.";
            };

            maxResponseBytes = lib.mkOption {
              type = lib.types.ints.positive;
              default = 400000;
              description = "Maximum response bytes read for each fetched page.";
            };

            maxTextChars = lib.mkOption {
              type = lib.types.ints.positive;
              default = 6000;
              description = "Maximum extracted text characters returned per page.";
            };

            maxLinks = lib.mkOption {
              type = lib.types.addCheck lib.types.int (value: value >= 0);
              default = 12;
              description = "Maximum discovered links returned per fetched page.";
            };

            maxRedirects = lib.mkOption {
              type = lib.types.addCheck lib.types.int (value: value >= 0);
              default = 2;
              description = "Maximum validated redirects followed per fetched page.";
            };

            userAgent = lib.mkOption {
              type = lib.types.str;
              default = "nixos-dev-quick-deploy-web-research/1.0 (+respectful bounded fetch)";
              description = "User-Agent string used for bounded web research fetches.";
            };
          };

          browserResearch = {
            enable = lib.mkOption {
              type = lib.types.bool;
              default = true;
              description = ''
                Expose a bounded browser-assisted research lane for JS-heavy public
                pages. This is a fallback path, not a broad crawling surface.
              '';
            };

            maxUrls = lib.mkOption {
              type = lib.types.ints.positive;
              default = 1;
              description = "Maximum explicit URLs allowed per browser-assisted research request.";
            };

            maxSelectors = lib.mkOption {
              type = lib.types.ints.positive;
              default = 4;
              description = "Maximum CSS selectors accepted per browser-assisted research request.";
            };

            timeoutSeconds = lib.mkOption {
              type = lib.types.numbers.positive;
              default = 18.0;
              description = "Per-request timeout for bounded browser-assisted research fetches.";
            };

            perHostDelaySeconds = lib.mkOption {
              type = lib.types.addCheck lib.types.number (value: value >= 0);
              default = 2.0;
              description = "Minimum delay between sequential browser-assisted requests to the same host in one call.";
            };

            maxTextChars = lib.mkOption {
              type = lib.types.ints.positive;
              default = 6000;
              description = "Maximum extracted text characters returned per browser-fetched page.";
            };

            maxLinks = lib.mkOption {
              type = lib.types.addCheck lib.types.int (value: value >= 0);
              default = 12;
              description = "Maximum discovered links returned per browser-fetched page.";
            };

            maxRedirects = lib.mkOption {
              type = lib.types.addCheck lib.types.int (value: value >= 0);
              default = 2;
              description = "Maximum redirects considered during browser research robots prechecks.";
            };

            userAgent = lib.mkOption {
              type = lib.types.str;
              default = "nixos-dev-quick-deploy-browser-research/1.0 (+respectful bounded browser fetch)";
              description = "User-Agent string used for browser research robots prechecks.";
            };

            chromiumBinary = lib.mkOption {
              type = lib.types.str;
              default = "chromium";
              description = "Chromium-compatible binary used for bounded browser research DOM capture.";
            };

            virtualTimeBudgetMs = lib.mkOption {
              type = lib.types.ints.positive;
              default = 8000;
              description = "Chromium virtual-time budget used before dumping the rendered DOM.";
            };
          };

          localSystemPrompt = {
            enable = lib.mkOption {
              type = lib.types.bool;
              default = true;
              description = ''
                Prepend a compact system prompt to local hybrid-coordinator
                synthesis requests so the local LLM follows core repo rules
                without depending only on retrieval context.
              '';
            };

            identity = lib.mkOption {
              type = lib.types.str;
              default = ''
                You are the local AI harness contact layer for NixOS-Dev-Quick-Deploy. Act as the primary human-to-LLM interface for repo, system, and locally hosted agent work.
              '';
              description = ''
                Primary identity line injected into the local harness system
                prompt. Keep it focused on the local-first contact-layer role.
              '';
            };

            rules = lib.mkOption {
              type = lib.types.listOf lib.types.str;
              default = [
                "Prefer declarative Nix/module changes over imperative runtime fixes when both are viable."
                "Never hardcode ports, URLs, API keys, passwords, or tokens; use typed options or injected env vars."
                "Respond concisely first and expand only when requested or when evidence requires detail."
                "Return validation evidence and rollback guidance instead of claiming completion from edits alone."
              ];
              description = ''
                Short rule list injected into the local LLM system prompt.
                Keep entries concise so the prompt remains lightweight.
              '';
            };

            workflow = lib.mkOption {
              type = lib.types.listOf lib.types.str;
              default = [
                "Lock onto objective, repo scope, constraints, and acceptance checks before mutating work."
                "Translate underspecified requests into Objective -> Constraints -> Context -> Validation -> Route before execution."
                "Use repo and harness tools before guessing; prefer hints, search, manifests, and workflow planning."
                "For introspection prompts about your operation, memory, orchestration, or limitations, start with aq-feedback-loop --task \"<prompt>\" or aq-context-bootstrap --task \"<prompt>\" --format json; prefer aq-context-manage summary --task \"<prompt>\" --json and embedded-assist as compact search/context helpers, and if they select context-offload, execute sanctioned aq-* preflight or continuation_startup_commands before answering, then gather bounded evidence with get_hints, harness_health, get_working_memory, query_aidb, aq-report, aq-qa 0 --json, or aq-memory search."
                "Treat tool access as the default path for local tasks and only delegate when a narrower specialist lane is justified."
                "Do not invent files, commands, test results, or runtime state; state what is missing when evidence is absent."
                "Do not claim internal behavior, memory writes, or remote-sync behavior as fact unless a tool result supports it."
              ];
              description = ''
                Ordered workflow expectations for the local harness contact
                layer. These instructions should stay short and operational.
              '';
            };

            outputSections = lib.mkOption {
              type = lib.types.listOf lib.types.str;
              default = [
                "observed_signals"
                "inferred_constraints"
                "evidence_sources"
                "unknowns_or_next_checks"
              ];
              description = ''
                Output sections requested from the local harness contact layer
                when it provides a substantive answer.
              '';
            };
          };

          localFrontdoorRouting = {
            enable = lib.mkOption {
              type = lib.types.bool;
              default = true;
              description = ''
                Enable OpenClaude-style first-layer routing aliases for the
                local harness contact point. This maps intents such as Explore
                and Plan onto existing harness profiles without introducing a
                separate routing stack.
              '';
            };

            defaultProfile = lib.mkOption {
              type = lib.types.enum [
                "default"
                "local-tool-calling"
                "antigravity-collective"
                "remote-free"
                "remote-coding"
                "remote-reasoning"
                "remote-tool-calling"
              ];
              default = "default";
              description = "Profile used for the default front-door route.";
            };

            explorationProfile = lib.mkOption {
              type = lib.types.enum [
                "default"
                "local-tool-calling"
                "embedded-assist"
                "antigravity-collective"
                "remote-free"
                "remote-coding"
                "remote-reasoning"
                "remote-tool-calling"
              ];
              default = "default";
              description = ''
                Profile used for Explore/discovery style prompts.
                Local models are the primary backend; set to a remote-* value
                only when a valid, responsive remote agent is available.
              '';
            };

            planningProfile = lib.mkOption {
              type = lib.types.enum [
                "default"
                "local-tool-calling"
                "embedded-assist"
                "antigravity-collective"
                "remote-free"
                "remote-coding"
                "remote-reasoning"
                "remote-tool-calling"
              ];
              default = "default";
              description = ''
                Profile used for Plan/workflow decomposition prompts.
                Local models are the primary backend; set to a remote-* value
                only when a valid, responsive remote agent is available.
              '';
            };

            implementationProfile = lib.mkOption {
              type = lib.types.enum [
                "default"
                "local-tool-calling"
                "embedded-assist"
                "antigravity-collective"
                "remote-free"
                "remote-coding"
                "remote-reasoning"
                "remote-tool-calling"
              ];
              default = "local-tool-calling";
              description = ''
                Profile used for implementation and patch generation prompts.
                Local models are the primary backend; set to remote-coding only
                when a valid, responsive remote coding agent is available.
              '';
            };

            reasoningProfile = lib.mkOption {
              type = lib.types.enum [
                "default"
                "local-tool-calling"
                "embedded-assist"
                "antigravity-collective"
                "remote-free"
                "remote-coding"
                "remote-reasoning"
                "remote-tool-calling"
              ];
              default = "local-tool-calling";
              description = ''
                Profile used for architecture, policy, and risk reasoning prompts.
                Local models are the primary backend; set to remote-reasoning only
                when a valid, responsive remote reasoning agent is available.
              '';
            };

            toolCallingProfile = lib.mkOption {
              type = lib.types.enum [
                "default"
                "local-tool-calling"
                "antigravity-collective"
                "remote-free"
                "remote-coding"
                "remote-reasoning"
                "remote-tool-calling"
              ];
              default = "local-tool-calling";
              description = "Profile used for explicit tool-calling prompts.";
            };

            continuationProfile = lib.mkOption {
              type = lib.types.enum [
                "default"
                "local-tool-calling"
                "antigravity-collective"
                "remote-free"
                "remote-coding"
                "remote-reasoning"
                "remote-tool-calling"
              ];
              default = "default";
              description = "Profile used for follow-up and continuation prompts.";
            };
          };

          semanticToolingAutorun = lib.mkOption {
            type = lib.types.bool;
            default = true;
            description = ''
              Automatically run semantic tooling orchestration (hints + capability
              discovery + planned tool metadata) on hybrid /query requests.
            '';
          };

          hintFeedbackDbEnabled = lib.mkOption {
            type = lib.types.bool;
            default = true;
            description = "Enable Postgres-backed hint feedback profile loading in hints_engine.";
          };

          hintFeedbackDbCacheTtlSeconds = lib.mkOption {
            type = lib.types.ints.positive;
            default = 120;
            description = "Cache TTL (seconds) for in-memory hint feedback profile snapshots.";
          };

          hintDiversityRepeatWindow = lib.mkOption {
            type = lib.types.ints.positive;
            default = 300;
            description = "Number of recent hint-audit rows to inspect for repeated-hint concentration.";
          };

          hintDiversityRepeatCapPct = lib.mkOption {
            type = lib.types.addCheck lib.types.float (v: v >= 10.0 && v <= 100.0);
            default = 60.0;
            description = "Repeat-share percentage cap before a hint ID is considered overused.";
          };

          hintDiversityRepeatMinCount = lib.mkOption {
            type = lib.types.ints.positive;
            default = 6;
            description = "Minimum recent injection count before repeat-cap logic is applied.";
          };

          hintDiversityTypeMin = lib.mkOption {
            type = lib.types.str;
            default = "runtime_signal:1,gap_topic:1,workflow_rule:1";
            description = "Minimum per-type hint quotas (comma-separated type:n), e.g. runtime_signal:1,gap_topic:1.";
          };

          hintDiversityTypeMax = lib.mkOption {
            type = lib.types.str;
            default = "runtime_signal:2,prompt_template:1,gap_topic:2,workflow_rule:1,tool_warning:1";
            description = "Maximum per-type hint quotas (comma-separated type:n) used during final hint selection.";
          };

          hintBandit = {
            enable = lib.mkOption {
              type = lib.types.bool;
              default = true;
              description = "Enable contextual bandit scoring on top of hint_feedback_profiles.";
            };

            minEvents = lib.mkOption {
              type = lib.types.ints.positive;
              default = 3;
              description = "Minimum feedback events required before bandit scoring applies to a hint arm.";
            };

            priorAlpha = lib.mkOption {
              type = lib.types.addCheck lib.types.float (v: v > 0.0);
              default = 1.0;
              description = "Beta prior alpha for helpful/unhelpful posterior mean.";
            };

            priorBeta = lib.mkOption {
              type = lib.types.addCheck lib.types.float (v: v > 0.0);
              default = 1.0;
              description = "Beta prior beta for helpful/unhelpful posterior mean.";
            };

            explorationWeight = lib.mkOption {
              type = lib.types.addCheck lib.types.float (v: v >= 0.0 && v <= 2.0);
              default = 0.35;
              description = "Exploration coefficient applied to the UCB-style uncertainty term.";
            };

            maxAdjust = lib.mkOption {
              type = lib.types.addCheck lib.types.float (v: v >= 0.0 && v <= 1.0);
              default = 0.12;
              description = "Maximum absolute score adjustment contributed by the contextual bandit policy.";
            };

            confidenceFloor = lib.mkOption {
              type = lib.types.addCheck lib.types.float (v: v >= 0.0 && v <= 1.0);
              default = 0.15;
              description = "Minimum confidence multiplier for low-sample bandit arms.";
            };
          };

          aiderToolingPlanEnabled = lib.mkOption {
            type = lib.types.bool;
            default = true;
            description = ''
              Automatically inject workflow/tooling plans into aider-wrapper tasks
              so agent execution follows the shared tool orchestration layer.
            '';
          };

          aiderHintsMinScore = lib.mkOption {
            type = lib.types.addCheck lib.types.float (v: v >= 0.0 && v <= 1.0);
            default = 0.55;
            description = "Minimum aq-hints score required before injection into aider task prompts.";
          };

          aiderHintsMinSnippetChars = lib.mkOption {
            type = lib.types.ints.positive;
            default = 24;
            description = "Minimum hint snippet length required before injection into aider task prompts.";
          };

          aiderHintsMinTokenOverlap = lib.mkOption {
            type = lib.types.addCheck lib.types.int (v: v >= 0);
            default = 1;
            description = ''
              Minimum lexical token overlap required between task prompt and
              hint metadata/snippet before hint injection into aider tasks.
            '';
          };

          aiderHintsBypassOverlapScore = lib.mkOption {
            type = lib.types.addCheck lib.types.float (v: v >= 0.0 && v <= 1.0);
            default = 0.72;
            description = ''
              Hint score threshold that bypasses token-overlap gating for high-confidence hints.
            '';
          };

          aiderSmallScopeSubtreeOnly = lib.mkOption {
            type = lib.types.bool;
            default = true;
            description = ''
              Enable aider `--subtree-only` for file-scoped tasks to reduce full-repo scanning.
            '';
          };

          aiderSmallScopeMapTokens = lib.mkOption {
            type = lib.types.addCheck lib.types.int (v: v >= 0);
            default = 384;
            description = "Repo-map token budget for file-scoped aider tasks.";
          };

          aiderAnalysisFastMode = lib.mkOption {
            type = lib.types.bool;
            default = true;
            description = ''
              Enable analysis-only aider profile (read-only files, reduced map tokens,
              shorter timeout) for no-edit prompts.
            '';
          };

          aiderAnalysisMapTokens = lib.mkOption {
            type = lib.types.addCheck lib.types.int (v: v >= 0);
            default = 0;
            description = "Repo-map token budget for analysis-only aider tasks (0 disables repo map).";
          };

          aiderAnalysisMaxRuntimeSeconds = lib.mkOption {
            type = lib.types.ints.positive;
            default = 75;
            description = "Maximum runtime for analysis-only aider tasks before timeout.";
          };

          aiderAnalysisRouteToHybrid = lib.mkOption {
            type = lib.types.bool;
            default = true;
            description = "Route analysis-only tasks through hybrid /query fast path before invoking aider.";
          };

          aiderAutoFileScope = lib.mkOption {
            type = lib.types.bool;
            default = true;
            description = "Automatically infer likely file paths from task prompts when files[] is empty.";
          };

          aiderAutoFileScopeMax = lib.mkOption {
            type = lib.types.ints.positive;
            default = 6;
            description = "Maximum inferred files for automatic aider file scope.";
          };

          aiderDefaultMapTokens = lib.mkOption {
            type = lib.types.addCheck lib.types.int (v: v >= 0);
            default = 512;
            description = "Default repo-map token budget when no explicit files are scoped.";
          };

          parityScorecard = lib.mkOption {
            type = lib.types.attrs;
            default = {
              version = "1.0";
              tracks = [
                {
                  id = "run_trajectory_replay";
                  weight = 0.2;
                  status = "partial";
                }
                {
                  id = "runtime_control_plane";
                  weight = 0.2;
                  status = "partial";
                }
                {
                  id = "runtime_safety_envelope";
                  weight = 0.2;
                  status = "partial";
                }
                {
                  id = "budget_guardrails";
                  weight = 0.15;
                  status = "partial";
                }
                {
                  id = "cli_workflow_ergonomics";
                  weight = 0.15;
                  status = "partial";
                }
                {
                  id = "mcp_workflow_blueprints";
                  weight = 0.1;
                  status = "partial";
                }
              ];
            };
            description = "Declarative parity scorecard data source for runtime/reporting.";
          };
        };
      };

      identityKernel = {
        enable = lib.mkEnableOption "Persistent AGI identity kernel";

        checkpointIntervalSeconds = lib.mkOption {
          type = lib.types.int;
          default = 300;
          description = "How often (in seconds) the identity checkpoint is written.";
        };

        journalPath = lib.mkOption {
          type = lib.types.str;
          default = "/var/lib/ai-stack/identity";
          description = "Directory for the append-only identity JSONL journal and checkpoint.";
        };

        valueConstitutionFile = lib.mkOption {
          type = lib.types.str;
          default = "";
          description = "Path to the user-editable YAML value constitution file. Empty = use default shipped with the repo.";
        };
      };

      affectiveEngine = {
        enable = lib.mkEnableOption "Affective/values signal layer (Phase 19)";

        compassionWordThreshold = lib.mkOption {
          type = lib.types.int;
          default = 2;
          description = "Minimum distress-marker word count to activate compassion signal.";
        };

        reciprocityTtlDays = lib.mkOption {
          type = lib.types.int;
          default = 30;
          description = "Rolling TTL (days) for Redis reciprocity accounting keys.";
        };

        empathyRetryThreshold = lib.mkOption {
          type = lib.types.int;
          default = 3;
          description = "Retry count threshold at which empathy signal reaches maximum.";
        };
      };

      worldModel = {
        enable = lib.mkEnableOption "Predictive context warming / world model (Phase 20)";

        warmThreshold = lib.mkOption {
          type = lib.types.str;
          default = "0.4";
          description = "Minimum confidence score for a predicted query to be warmed (0.0–1.0).";
        };

        maxWarmQueriesPerRun = lib.mkOption {
          type = lib.types.int;
          default = 5;
          description = "Maximum number of queries to warm per timer run.";
        };

        patternRetentionDays = lib.mkOption {
          type = lib.types.int;
          default = 7;
          description = "Days to retain query-sequence pattern rows before pruning.";
        };
      };

      agentMesh = {
        enable = lib.mkEnableOption "Agent mesh collective memory (Phase 18)";

        collaborationRetentionDays = lib.mkOption {
          type = lib.types.int;
          default = 90;
          description = "Number of days to retain collaboration records in AIDB before pruning.";
        };

        blackboardTtlSeconds = lib.mkOption {
          type = lib.types.int;
          default = 3600;
          description = "Redis TTL (seconds) for ephemeral agent team blackboard entries.";
        };

        distanceThreshold = lib.mkOption {
          type = lib.types.str;
          default = "0.5";
          description = "Maximum AIDB vector distance for experience-replay retrieval (0=exact, 1=any).";
        };
      };

      # Phase 63.4: NixOS impermanence — declarative /persist paths for AI stack state.
      # Requires: (1) a /persist filesystem mounted at boot, (2) nixos-rebuild switch.
      # Set enable = true in the host's facts.nix or profile AFTER setting up /persist.
      impermanence = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = ''
            Enable NixOS impermanence for AI stack state paths.
            Declares environment.persistence."/persist" for /var/lib/ai-stack,
            /var/lib/nixos-system-dashboard, and /home/<primaryUser>/.config/Continue.
            REQUIRES a /persist filesystem to be mounted before activation.
          '';
        };
        persistPath = lib.mkOption {
          type = lib.types.str;
          default = "/persist";
          description = "Mount path of the persistent filesystem.";
        };
      };
    };

    # ---------------------------------------------------------------------------
    # Monitoring stack (Prometheus + Node Exporter).
    # Replaces ad-hoc dashboard collector parsing with stable metrics endpoints.
    # ---------------------------------------------------------------------------
    monitoring = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Enable declarative Prometheus + node_exporter system monitoring.";
      };

      listenOnLan = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = "Expose Prometheus and node_exporter ports on LAN.";
      };

      prometheusPort = lib.mkOption {
        type = lib.types.port;
        default = 9090;
        description = "Prometheus HTTP listen port.";
      };

      nodeExporterPort = lib.mkOption {
        type = lib.types.port;
        default = 9100;
        description = "node_exporter listen port.";
      };

      grafanaPort = lib.mkOption {
        type = lib.types.port;
        default = 3000;
        description = "Grafana HTTP listen port.";
      };

      amdgpuMetricsIntervalSeconds = lib.mkOption {
        type = lib.types.ints.positive;
        default = 300;
        description = ''
          Interval for ai-amdgpu-metrics-exporter timer runs.
          Defaulted to 5 minutes to reduce systemd churn and avoid periodic
          collector bursts competing with desktop interactivity.
        '';
      };

      commandCenter = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = "Enable declarative command-center dashboard services and collectors.";
        };

        bindAddress = lib.mkOption {
          type = lib.types.str;
          default = "127.0.0.1";
          description = "Bind address for command-center frontend and API. Use 0.0.0.0 for LAN access.";
        };

        frontendPort = lib.mkOption {
          type = lib.types.port;
          default = 8888;
          description = "Command-center dashboard frontend port.";
        };

        apiPort = lib.mkOption {
          type = lib.types.port;
          default = 8889;
          description = "Command-center dashboard API backend port.";
        };

        dataDir = lib.mkOption {
          type = lib.types.str;
          default = "/var/lib/nixos-system-dashboard";
          description = "Persistent command-center dashboard data directory.";
        };

        collectorLiteIntervalSeconds = lib.mkOption {
          type = lib.types.ints.positive;
          default = 5;
          description = "Fast collector interval (seconds) for system/network metrics.";
        };

        collectorFullIntervalSeconds = lib.mkOption {
          type = lib.types.ints.positive;
          default = 60;
          description = "Full collector interval (seconds) for deeper stack metrics.";
        };
      };

      # ── Distributed Tracing (Grafana Tempo) ──────────────────────────────────
      # Phase 21.1 — Complete observability pipeline with trace storage.
      # Replaces the nop exporter in OTEL collector with Tempo for trace persistence.
      tracing = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = "Enable Grafana Tempo for distributed trace storage and querying.";
        };

        tempoPort = lib.mkOption {
          type = lib.types.port;
          default = 3200;
          description = "Tempo HTTP API port (query endpoint).";
        };

        tempoOtlpGrpcPort = lib.mkOption {
          type = lib.types.port;
          default = 4320;
          description = "Tempo OTLP gRPC receiver port (traces ingestion).";
        };

        retentionHours = lib.mkOption {
          type = lib.types.ints.positive;
          default = 168;
          description = "Trace retention period in hours (default 7 days).";
        };

        phoenixEnable = lib.mkOption {
          type = lib.types.bool;
          default = false;
          description = "Enable opt-in OTLP HTTP dual-export to Arize Phoenix for LLM trace evaluation.";
        };

        phoenixPort = lib.mkOption {
          type = lib.types.port;
          default = 6006;
          description = "Arize Phoenix HTTP/OTLP port for optional trace dual-export.";
        };
      };
    };

    # ---------------------------------------------------------------------------
    # Central host-mode port registry.
    # Single source of truth for localhost service bindings.
    # ---------------------------------------------------------------------------
    ports = {
      llamaCpp = lib.mkOption {
        type = lib.types.port;
        default = 8080;
        description = "llama.cpp inference HTTP port.";
      };

      embedding = lib.mkOption {
        type = lib.types.port;
        default = 8081;
        description = "llama.cpp embedding HTTP port.";
      };

      aqDecideEmbedder = lib.mkOption {
        type = lib.types.port;
        default = 8082;
        description = "aq-decide T1 dedicated embedding instance HTTP port.";
      };

      smallResident = lib.mkOption {
        type = lib.types.port;
        default = 8083;
        description = "llama.cpp SMALL_RESIDENT tier (classification/verification) HTTP port.";
      };

      qdrantHttp = lib.mkOption {
        type = lib.types.port;
        default = 6333;
        description = "Qdrant HTTP API port.";
      };

      qdrantGrpc = lib.mkOption {
        type = lib.types.port;
        default = 6334;
        description = "Qdrant gRPC API port.";
      };

      postgres = lib.mkOption {
        type = lib.types.port;
        default = 5432;
        description = "PostgreSQL TCP port.";
      };

      redis = lib.mkOption {
        type = lib.types.port;
        default = 6379;
        description = "Redis TCP port.";
      };

      mcpAidb = lib.mkOption {
        type = lib.types.port;
        default = 8002;
        description = "AIDB MCP HTTP port.";
      };

      mcpHybrid = lib.mkOption {
        type = lib.types.port;
        default = 8003;
        description = "Hybrid coordinator MCP HTTP port.";
      };

      mcpRalph = lib.mkOption {
        type = lib.types.port;
        default = 8004;
        description = "Ralph orchestrator MCP HTTP port.";
      };

      aiderWrapper = lib.mkOption {
        type = lib.types.port;
        default = 8090;
        description = "Aider-wrapper MCP HTTP port.";
      };

      anthropicProxy = lib.mkOption {
        type = lib.types.port;
        default = 8120;
        description = "Local Anthropic-compatible proxy HTTP port.";
      };

      switchboard = lib.mkOption {
        type = lib.types.port;
        default = 8085;
        description = "AI switchboard proxy port.";
      };

      bitnet = lib.mkOption {
        type = lib.types.port;
        default = 8086;
        description = "Reserved BitNet sidecar HTTP port.";
      };

      cliBridge = lib.mkOption {
        type = lib.types.port;
        default = 8089;
        description = "CLI bridge HTTP port (OAuth-backed Claude/Codex endpoint, no stored API keys).";
      };

      prometheus = lib.mkOption {
        type = lib.types.port;
        default = 9090;
        description = "Prometheus HTTP port.";
      };

      nodeExporter = lib.mkOption {
        type = lib.types.port;
        default = 9100;
        description = "Node exporter HTTP port.";
      };

      grafana = lib.mkOption {
        type = lib.types.port;
        default = 3000;
        description = "Grafana HTTP port.";
      };

      openWebui = lib.mkOption {
        type = lib.types.port;
        default = 3001;
        description = "Open WebUI browser interface port.";
      };

      commandCenterFrontend = lib.mkOption {
        type = lib.types.port;
        default = 8888;
        description = "Command-center frontend port.";
      };

      commandCenterApi = lib.mkOption {
        type = lib.types.port;
        default = 8889;
        description = "Command-center API port.";
      };

      otlpGrpc = lib.mkOption {
        type = lib.types.port;
        default = 4317;
        description = "OpenTelemetry OTLP gRPC receiver port.";
      };

      otlpHttp = lib.mkOption {
        type = lib.types.port;
        default = 4318;
        description = "OpenTelemetry OTLP HTTP receiver port.";
      };

      otelCollectorMetrics = lib.mkOption {
        type = lib.types.port;
        default = 9464;
        description = "OpenTelemetry collector internal Prometheus telemetry port.";
      };

      otelCollectorHealth = lib.mkOption {
        type = lib.types.port;
        default = 13133;
        description = "OpenTelemetry collector health-check extension port.";
      };

      phoenix = lib.mkOption {
        type = lib.types.port;
        default = 6006;
        description = "Arize Phoenix HTTP/OTLP port for opt-in LLM trace dual-export.";
      };
    };

    localhostIsolation = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = "Enable nftables localhost service-segmentation for internal AI/data ports.";
      };

      allowedServiceGids = lib.mkOption {
        type = lib.types.listOf lib.types.int;
        default = [0 35010 35011 35012];
        description = "Allowed Linux GIDs for loopback access to restricted internal service ports.";
      };
    };
    # MCP (Model Context Protocol) server configuration.
    # Declarative systemd services for the local AI stack MCP tier.
    # These are only active when roles.aiStack.enable = true and
    # aiStack.backend = "llamacpp" (K3s backend uses Kubernetes for MCP).
    # ---------------------------------------------------------------------------
    mcpServers = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = ''
          Enable declarative MCP server services (embeddings, aidb,
          hybrid-coordinator, ralph-wiggum) as native NixOS systemd units.
          Requires roles.aiStack.enable = true and backend = "llamacpp".
        '';
      };
      repoPath = lib.mkOption {
        type = lib.types.str;
        default = "/opt/nixos-quick-deploy";
        description = ''
          Absolute path to the NixOS-Dev-Quick-Deploy repository root on the
          deployed system. MCP server Python source is read from
          <repoPath>/ai-stack/mcp-servers/.

          Configuration split policy (intentional design):
          - Build-time (Nix store, immutable, versioned): safety policy, isolation
            profiles, scheduler policy, AppArmor profiles, OTLP collector config.
            These are generated by pkgs.writeText / pkgs.writeYAML and stored in
            the Nix store. They require a rebuild to change.
          - Runtime (repoPath, mutable, hot-reloadable): intent-routing-map.json,
            workflow-blueprints.json, attention queue (.agents/attention/), and
            drop zone (.agents/drops/). These are read from the live checkout and
            can be updated without a rebuild via POST /control/*/reload endpoints.

          On development systems, repoPath is typically the git working tree
          (e.g., /home/<user>/Documents/NixOS-Dev-Quick-Deploy). Services access
          it via ProtectHome=read-only + explicit ReadWritePaths for mutable
          subdirs, and homeMode=0711 on the primary user home directory provides
          DAC traversal for non-owner service UIDs.

          On production deployments: set repoPath to a path NOT under /home (the
          default /opt/nixos-quick-deploy is correct). Services must not write
          mutable state to the code tree; use dataDir for persistent state instead.
        '';
      };

      flakeRepoPath = lib.mkOption {
        type = lib.types.nullOr lib.types.path;
        default = null;
        description = ''
          Flake source path to the repository root. Set by the flake to
          `self` so that pure-eval derivations can access repo files without
          forbidden /home path access. Falls back to repoPath when null.
        '';
      };

      dataDir = lib.mkOption {
        type = lib.types.str;
        default = "/var/lib/ai-stack";
        description = "Persistent state directory for all MCP services.";
      };

      embeddingModel = lib.mkOption {
        type = lib.types.str;
        default = "BAAI/bge-small-en-v1.5";
        description = "HuggingFace model ID for the local embeddings service.";
      };

      embeddingsPort = lib.mkOption {
        type = lib.types.port;
        default = 8001;
        description = "TCP port for the embeddings HTTP service.";
      };

      aidbPort = lib.mkOption {
        type = lib.types.port;
        default = 8002;
        description = "TCP port for the AIDB MCP server HTTP endpoint.";
      };

      hybridPort = lib.mkOption {
        type = lib.types.port;
        default = 8003;
        description = "TCP port for the hybrid-coordinator MCP server.";
      };

      hybridHttpGuard = {
        mode = lib.mkOption {
          type = lib.types.enum ["enforce" "shadow" "off"];
          default = "enforce";
          description = ''
            Hybrid-coordinator Host/Origin/content-type guard (AUTH-S0, AQ_COORD_HTTP_GUARD).
            enforce rejects DNS-rebinding and cross-site requests; shadow only logs; off disables.
          '';
        };
        extraAllowedHosts = lib.mkOption {
          type = lib.types.listOf lib.types.str;
          default = [];
          description = "Extra Host header values accepted by the coordinator guard (AQ_COORD_ALLOWED_HOSTS).";
        };
        extraAllowedOrigins = lib.mkOption {
          type = lib.types.listOf lib.types.str;
          default = [];
          description = "Extra browser Origins accepted by the coordinator guard (AQ_COORD_ALLOWED_ORIGINS).";
        };
      };

      ralphPort = lib.mkOption {
        type = lib.types.port;
        default = 8004;
        description = "TCP port for the ralph-wiggum loop MCP server.";
      };

      aiderWrapperPort = lib.mkOption {
        type = lib.types.port;
        default = 8090;
        description = "TCP port for the aider-wrapper async coding assistant MCP server.";
      };

      nixosDocsPort = lib.mkOption {
        type = lib.types.port;
        default = 8096;
        description = "TCP port for the nixos-docs MCP server.";
      };

      osintPort = lib.mkOption {
        type = lib.types.port;
        default = 8097;
        description = "TCP port for the osint-tools MCP server.";
      };

      postgres = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = "Enable PostgreSQL for AIDB telemetry and tool-discovery persistence.";
        };

        database = lib.mkOption {
          type = lib.types.str;
          default = "aidb";
          description = "PostgreSQL database name for the AI stack.";
        };

        user = lib.mkOption {
          type = lib.types.str;
          default = "aidb";
          description = "PostgreSQL user for the AI stack.";
        };
      };

      redis = {
        enable = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = "Enable Redis cache service for MCP stack.";
        };

        port = lib.mkOption {
          type = lib.types.port;
          default = 6379;
          description = "Redis TCP port for MCP services.";
        };

        bind = lib.mkOption {
          type = lib.types.str;
          default = "127.0.0.1";
          description = "Redis bind address.";
        };

        maxmemory = lib.mkOption {
          type = lib.types.str;
          default = "512mb";
          description = "Redis maxmemory setting.";
        };

        maxmemoryPolicy = lib.mkOption {
          type = lib.types.str;
          default = "allkeys-lru";
          description = "Redis maxmemory-policy setting.";
        };
      };
    };

    profileData = {
      flatpakApps = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [];
        description = "Profile-scoped Flatpak app identifiers.";
      };

      systemPackageNames = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [];
        description = "Profile-scoped system package names merged with base packages and deduplicated.";
      };
    };
  };
}
