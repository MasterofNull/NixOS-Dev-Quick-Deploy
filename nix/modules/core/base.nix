{
  lib,
  pkgs,
  config,
  ...
}: let
  cfg = config.mySystem;
  ports = cfg.ports;
  bootFsType = lib.attrByPath ["fileSystems" "/boot" "fsType"] null config;
  useSystemdBoot = (!cfg.secureboot.enable) && (cfg.hardware.firmwareType == "efi" || bootFsType == "vfat");
  selectedKernelPackages =
    if cfg.kernel.track == "lts" && pkgs ? linuxPackages_6_18
    then pkgs.linuxPackages_6_18
    else if cfg.kernel.track == "latest-stable" && pkgs ? linuxPackages_latest
    then pkgs.linuxPackages_latest
    else pkgs.linuxPackages;
  usersCfg = config.users.users or {};
  hasPrimaryUserDecl = builtins.hasAttr cfg.primaryUser usersCfg;
  primaryUserCfg =
    if hasPrimaryUserDecl
    then usersCfg.${cfg.primaryUser}
    else {};
  primaryGroup = lib.attrByPath ["users" "users" cfg.primaryUser "group"] "users" config;
  hasRootDecl = builtins.hasAttr "root" usersCfg;
  rootUserCfg =
    if hasRootDecl
    then usersCfg.root
    else {};
  hasPasswordDirective = userCfg:
    (userCfg ? hashedPassword)
    || (userCfg ? hashedPasswordFile)
    || (userCfg ? initialPassword)
    || (userCfg ? initialHashedPassword)
    || (userCfg ? passwordFile);
  hashedPasswordLocked = userCfg:
    (userCfg ? hashedPassword)
    && (userCfg.hashedPassword != null)
    && builtins.isString userCfg.hashedPassword
    && (lib.hasPrefix "!" userCfg.hashedPassword || lib.hasPrefix "*" userCfg.hashedPassword);
  basePackageNames = [
    "curl"
    "flatpak"
    "git"
    "jq"
    "ripgrep"
    "psmisc"
    "nodejs"
    "go"
    "rustc"
    "cargo"
    "ruby"
    "neovim"
    "opencode"
    "antigravity"
    "google-cloud-sdk"
  ];
  # aq-agent-loop / aq-loop and several aq-* CLIs run under the SYSTEM python
  # (#!/usr/bin/env python3 -> /run/current-system/sw/bin/python3), NOT the
  # home-manager withPackages python (which is not exposed as python3 on PATH).
  # The local-agent tool infrastructure imports httpx (required) + redis (lazy in
  # collective_memory); governance gates parse yaml; the tier0 canon-compiler +
  # evidence-collector gates import pydantic (without it tier0 --pre-commit FAILs
  # "No module named 'pydantic'" and BLOCKS all commits — see issues-backlog
  # tier0-gates-blocked-missing-pydantic). Bare `pkgs.python3` lacks these, so the
  # agentic loop / gates fast-fail. Provision a withPackages python and replace the
  # bare one below.
  cliPython = pkgs.python3.withPackages (ps: with ps; [
    httpx
    psycopg # aq-triage advisory catalog
    pyyaml
    redis
    # Governance/QA gate + Foundation-C crypto dep set. Without these, tier0
    # --pre-commit FAILs and BLOCKS all commits (recurring "missing dep across
    # rebuilds" churn — see issues-backlog tier0-gates-blocked-missing-pydantic):
    #   pydantic     — canon-compiler + evidence-collector gates
    #   jsonschema   — 28 governance/QA validators (canon, evidence, phase0 L1A/L2A, ledger, projections)
    #   pytest       — pytest-driven phase0 checks (round-decision authz, scheduler/backpressure suites)
    #   cryptography — Ed25519 sign/verify in the crypto CLIs (aq-epoch-bump, aq-provision-signer-key) + lease/epoch libs
    pydantic
    jsonschema
    pytest
    ps."pytest-asyncio"
    cryptography
    # Service modules the phase0 QA suite imports to test flag-off/wiring behavior
    # (switchboard, dashboard api, aq-tui-dashboard, local-inference contracts)
    # pull these; without them phase0 checks 0.10.29/30/37-39/42/44 error on import:
    #   fastapi + uvicorn — switchboard + command-center dashboard api
    #   aiohttp           — local-inference contract clients
    #   rich              — aq-tui-dashboard (agent-ops projection test)
    fastapi
    uvicorn
    aiohttp
    rich
    # ACP-P1 WebAuthn signing service: server-side FIDO2/WebAuthn assertion
    # verification + the software-authenticator test suite run under system
    # python. Without it the ACP-P1 build + test-approval-signer.py fail on
    # `import fido2` (nixpkgs has the derivation but it wasn't realized/linked).
    fido2
    # dashboard compatibility-route + visibility-card governance checks import
    # psutil (via the dashboard backend); without it the focused-ci
    # dashboard-compat check FAILs whenever a dashboard file is staged.
    psutil
    # pyflakes — the local-agent post-edit verify/coach gate (AQ_EDIT_VERIFY,
    # agent_executor._lint_check_edited_file) uses it for precise undefined-name
    # detection so a would-crash edit (e.g. `re.match` without `import re`) is caught
    # and coached. Without it the Python path degrades to compile-only (syntax) and
    # misses undefined names. Added 2026-08-26 (motivated by the re-without-import
    # edit the coach let through). Requires a rebuild to take effect.
    pyflakes
  ]);
  cliPythonNames = [ "python3" "python3Full" "python312" "python313" ];
  mergedPackageNames = lib.unique (basePackageNames ++ cfg.profileData.systemPackageNames);
  # Drop bare python3 names: replaced by cliPython (withPackages) in
  # environment.systemPackages to avoid a bin/python3 buildEnv collision.
  filteredPackageNames = builtins.filter (n: !(builtins.elem n cliPythonNames)) mergedPackageNames;
  missingPackageNames = builtins.filter (name: !(builtins.hasAttr name pkgs)) filteredPackageNames;
  resolvedPackages = builtins.filter (pkg: pkg != null) (
    map (
      name:
        if (pkgs.fastLaneLeaf or {}) ? ${name}
        then pkgs.fastLaneLeaf.${name}
        else if builtins.hasAttr name pkgs
        then pkgs.${name}
        else null
    )
    filteredPackageNames
  );
  prismLauncherDevPackages = with pkgs; [
    binutils
    ccache
    kdePackages.extra-cmake-modules # 26.05: libsForQt5/top-level alias removed (KDE5 EOL)
    ninja
    pkg-config
    # python3 intentionally omitted here: the system cliPython (python3 +
    # httpx/pyyaml/redis) already provides bin/python3 and satisfies the
    # PrismLauncher build. Re-adding bare python3 causes a buildEnv collision.
    llvmPackages.clang-tools
    qt6.qtbase
    qt6.qtbase.dev
    qt6.qtdeclarative
    qt6.qtdeclarative.dev
    qt6.qtimageformats
    qt6.qtnetworkauth
    qt6.qtnetworkauth.dev
    qt6.qtshadertools
    qt6.qtshadertools.dev
    qt6.qtsvg
    qt6.qtsvg.dev
    qt6.qtwayland
    qt6.qtwayland.dev
    kdePackages.wrapQtAppsHook
    jdk8
    jdk17
    jdk21
    jdk25
  ];
  profileDevPackages =
    lib.optionals (cfg.profile == "ai-dev") prismLauncherDevPackages;
  # Phase 16.1.1 — tier computed by shared library function.
  _computeTier = import ../../lib/hardware-tier.nix {inherit lib;};
  hardwareTier = _computeTier {
    systemRamGb = cfg.hardware.systemRamGb;
    hasDiscreteGpu =
      cfg.hardware.gpuVendor
      != "none"
      && cfg.hardware.gpuVendor != "integrated";
    cpuArchitecture =
      if pkgs.stdenv.hostPlatform.isx86_64
      then "x86_64"
      else if pkgs.stdenv.hostPlatform.isAarch64
      then "aarch64"
      else "other";
  };
  mutableStateDir = cfg.deployment.mutableSpaces.aiStackStateDir;
  mutableOptimizerDir = cfg.deployment.mutableSpaces.aiStackOptimizerDir;
  mutableLogDir = cfg.deployment.mutableSpaces.aiStackLogDir;
  mutableUserPaths = cfg.deployment.mutableSpaces.userWritablePaths;
  mutableSharedTraversePaths = [mutableStateDir];
  mutableProgramPaths = lib.unique (
    cfg.deployment.mutableSpaces.programWritablePaths
    ++ [mutableStateDir mutableOptimizerDir mutableLogDir]
  );
  # The AI-stack role (nix/modules/services/mcp-servers.nix) owns mutableLogDir as
  # root:ai-stack 0770 so service UIDs can write; declaring it here too yields duplicate
  # tmpfiles lines where the first one wins by ordering luck (Rule 19).
  mutableUserServicePaths = lib.unique (
    [mutableOptimizerDir]
    ++ lib.optional (!cfg.roles.aiStack.enable) mutableLogDir
  );
  mutableRootProgramPaths =
    builtins.filter (
      path:
        !(builtins.elem path mutableUserServicePaths)
        && !(cfg.roles.aiStack.enable && path == mutableLogDir)
        && !(builtins.elem path mutableSharedTraversePaths)
    )
    mutableProgramPaths;
  mutableAllPaths = mutableUserPaths ++ mutableProgramPaths;

  # ── Dev testing helper scripts (referenced by system-health-check.sh) ──────
  # These are minimal wrappers installed as system commands so they appear in
  # PATH for all users without a project-local virtualenv.
  devHelperPackages = with pkgs; [
    watchexec # file-watcher for pytest-watch; also useful standalone
    (writeShellScriptBin "pytest-init" ''
      set -euo pipefail
      mkdir -p tests
      [[ -f tests/__init__.py ]] || touch tests/__init__.py
      [[ -f tests/conftest.py ]] || printf '%s\n' \
        'import pytest' \
        "" \
        '@pytest.fixture' \
        'def tmp_data():' \
        '    return {}' \
        > tests/conftest.py
      if [[ ! -f pytest.ini ]] && [[ ! -f pyproject.toml ]]; then
        printf '%s\n' \
          '[pytest]' \
          'testpaths = tests' \
          'python_files = test_*.py *_test.py' \
          'python_classes = Test*' \
          'python_functions = test_*' \
          'addopts = -v --tb=short' \
          > pytest.ini
      fi
      echo "pytest structure initialized in $(pwd)" >&2
    '')
    (writeShellScriptBin "pytest-watch" ''
      exec ${watchexec}/bin/watchexec --exts py --restart -- pytest "$@"
    '')
    (writeShellScriptBin "pytest-report" ''
      exec pytest --tb=short --cov=. --cov-report=term-missing --cov-report=html "$@"
    '')
    (writeShellScriptBin "pytest-quick" ''
      exec pytest -x -q --no-header "$@"
    '')
  ];
in {
  # Split-channel packaging sc-2 (.agents/plans/split-channel-packaging/DESIGN.md):
  # imported here (rather than added to flake.nix's mkHost module list) to keep
  # flake.nix edits confined to the inputs/overlay/pkgs-construction region for
  # the concurrently-in-flight s1c slice. base.nix already owns antigravity's
  # package resolution (basePackageNames below), so this is a natural home for
  # the checker that watches its fast-lane freshness.
  imports = [./fast-lane-staleness-monitor.nix ./auto-update.nix ./kernel-hardening.nix ./microarchitectural-isolation.nix];

  config = {
    networking.hostName = lib.mkDefault cfg.hostName;
    mySystem.hardwareTier = lib.mkDefault hardwareTier;

    # Centralized port registry wiring
    mySystem.aiStack.llamaCpp.port = lib.mkDefault ports.llamaCpp;
    mySystem.aiStack.embeddingServer.port = lib.mkDefault ports.embedding;
    mySystem.aiStack.smallResident.port = lib.mkDefault ports.smallResident;
    mySystem.aiStack.bitnet.port = lib.mkDefault ports.bitnet;
    mySystem.aiStack.switchboard.port = lib.mkDefault ports.switchboard;
    mySystem.mcpServers.aidbPort = lib.mkDefault ports.mcpAidb;
    mySystem.mcpServers.hybridPort = lib.mkDefault ports.mcpHybrid;
    mySystem.mcpServers.ralphPort = lib.mkDefault ports.mcpRalph;
    mySystem.mcpServers.aiderWrapperPort = lib.mkDefault ports.aiderWrapper;
    mySystem.mcpServers.redis.port = lib.mkDefault ports.redis;
    mySystem.monitoring.prometheusPort = lib.mkDefault ports.prometheus;
    mySystem.monitoring.nodeExporterPort = lib.mkDefault ports.nodeExporter;
    mySystem.monitoring.grafanaPort = lib.mkDefault ports.grafana;
    mySystem.monitoring.commandCenter.frontendPort = lib.mkDefault ports.commandCenterFrontend;
    mySystem.monitoring.commandCenter.apiPort = lib.mkDefault ports.commandCenterApi;

    nix.settings = {
      experimental-features = ["nix-command" "flakes"];
      auto-optimise-store = lib.mkDefault true;
      # Explicit policy (not mkDefault) to prevent regressions where only
      # root is trusted after a generation switch.
      trusted-users = ["root" "@wheel" cfg.primaryUser];
      allowed-users = ["@wheel" cfg.primaryUser];
      # Build from source when binary cache is unreachable (DNS outage, network change).
      fallback = lib.mkDefault true;
      # Disable HTTP/2 for downloads. cache.nixos.org NAR fetches AND npm fixed-output
      # fetches intermittently die with "Stream error in the HTTP/2 framing layer" on some
      # networks (observed during the 26.05 upgrade); HTTP/1.1 is stable. Pair with more
      # download attempts + a sane connect timeout for resilience over a flaky link.
      # NOTE: takes effect only AFTER a successful switch — for the FAILING switch pass, add
      # `--option http2 false` on the nixos-rebuild command line.
      http2 = lib.mkDefault false;
      download-attempts = lib.mkDefault 5;
      connect-timeout = lib.mkDefault 30;
      substituters = lib.mkDefault cfg.deployment.nixBinaryCaches;
      # Phase 11.2.1 — audited cache keys (verified in-repo on 2026-02-26)
      # cache.nixos.org: official NixOS binary cache
      # nix-community.cachix.org: community-maintained cache (overlays/tools)
      # devenv.cachix.org: devenv cache used by developer environments
      trusted-public-keys = lib.mkDefault cfg.deployment.nixTrustedPublicKeys;
      # Phase 11.2.3 — restrict eval-time fetch URLs for AI stack hosts.
      # Keep this allowlist centralized in mySystem.deployment.nixAllowedUris.
      allowed-uris = lib.mkDefault (
        if cfg.roles.aiStack.enable
        then cfg.deployment.nixAllowedUris
        else []
      );
      # Phase 11.2.2 — require cryptographic signatures on all substituted
      # store paths.  This is the NixOS default (true) but we set it
      # explicitly here so no host config can accidentally override it to
      # false and silently weaken supply-chain integrity.
      require-sigs = lib.mkForce true;
    };
    nix.gc = {
      automatic = lib.mkDefault true;
      dates = lib.mkDefault "weekly";
      options = lib.mkDefault "--delete-older-than 7d";
    };
    nix.optimise = {
      automatic = lib.mkDefault true;
      dates = lib.mkDefault ["weekly"];
    };
    boot.kernelPackages = lib.mkDefault selectedKernelPackages;

    # Default to systemd-boot on EFI hosts so flake builds remain bootable
    # even when only hardware-configuration.nix is imported.
    boot.loader.systemd-boot.enable = lib.mkIf useSystemdBoot (lib.mkDefault true);
    boot.loader.efi.canTouchEfiVariables = lib.mkIf useSystemdBoot (lib.mkDefault true);
    boot.loader.systemd-boot.configurationLimit = lib.mkIf useSystemdBoot (lib.mkDefault 20);
    boot.loader.systemd-boot.graceful = lib.mkIf useSystemdBoot (lib.mkDefault true);
    boot.loader.grub.enable = lib.mkDefault false;

    # Systemd-based initrd: no bash in initrd, ~20-30% faster boot.
    # Available on all supported kernels in 25.11. Safe default for EFI hosts;
    # BIOS hosts may need to set this false in local-overrides.nix.
    boot.initrd.systemd.enable = lib.mkDefault true;

    # Keep /tmp on tmpfs by default (legacy template parity, opt-out via facts).
    boot.tmp.useTmpfs = lib.mkDefault cfg.deployment.tmpUseTmpfs;

    # nix-ld: compatibility layer enabling pre-compiled generic Linux ELF binaries
    # (Claude Code installer, commercial AI CLI tools) to run on NixOS without
    # patchelf. Provides /lib64/ld-linux-x86-64.so.2 and basic glibc stub.
    programs.nix-ld = {
      enable = lib.mkDefault true;
      libraries = with pkgs; [
        stdenv.cc.cc.lib
        zlib
        glibc
        gcc-unwrapped.lib
        mesa
        libglvnd
        openssl
        curl
        libxml2
        libxcrypt
      ];
    };

    programs.appimage = {
      enable = lib.mkDefault true;
      binfmt = lib.mkDefault true;
    };

    environment.systemPackages = resolvedPackages ++ [ cliPython ] ++ profileDevPackages ++ devHelperPackages;

    systemd.tmpfiles.rules = lib.mkIf cfg.deployment.mutableSpaces.enable (
      (map (path: "d ${path} 0750 ${cfg.primaryUser} ${primaryGroup} -") mutableUserPaths)
      ++ (map (path: "d ${path} 0711 root root -") mutableSharedTraversePaths)
      ++ (map (path: "z ${path} 0711 root root -") mutableSharedTraversePaths)
      ++ (map (path: "d ${path} 0750 root root -") mutableRootProgramPaths)
      ++ (map (path: "z ${path} 0750 root root -") mutableRootProgramPaths)
      ++ (map (path: "d ${path} 0750 ${cfg.primaryUser} ${primaryGroup} -") mutableUserServicePaths)
      ++ (map (path: "z ${path} 0750 ${cfg.primaryUser} ${primaryGroup} -") mutableUserServicePaths)
    );

    # ---- Security hardening (system-wide baseline) -------------------------
    # These mirror the security block in templates/configuration.nix so that
    # the flake-first path provides equivalent hardening without the template.

    # polkit: privilege escalation daemon required by GUI apps (e.g. COSMIC
    # settings, NetworkManager applet, package managers).
    security.polkit.enable = lib.mkDefault true;

    # sudo: restrict to wheel group; require password for every invocation.
    security.sudo = {
      enable = lib.mkDefault true;
      execWheelOnly = lib.mkDefault true; # wheel group only — no free sudo
      wheelNeedsPassword = lib.mkDefault true; # no passwordless sudo by default

      # No credential caching (owner decision 2026-10-29): agents launched from
      # the owner's terminal share its tty ticket, so every sudo must prompt.
      # timestamp_type stays tty. Deliberately NOT mkDefault: the nixpkgs sudo
      # module defines extraConfig at normal priority, which silently discarded
      # the previous mkDefault (the old 60-minute value never applied).
      extraConfig = ''
        Defaults timestamp_timeout=0
        Defaults timestamp_type=tty
      '';

      # Allow wheel members to run bootctl status without a password.
      # deploy-clean.sh calls bootctl status as the non-root operator user to
      # validate the bootloader before switching; without this rule the preflight
      # silently skips all bootloader checks.
      extraRules = lib.mkDefault [
        {
          groups = ["wheel"];
          commands = [
            {
              command = "${pkgs.systemd}/bin/bootctl";
              options = ["NOPASSWD"];
            }
          ];
        }
      ];
    };

    # AppArmor: mandatory access control — defence-in-depth for confined
    # services. Does not interfere with normal user operations.
    security.apparmor.enable = lib.mkDefault true;

    # Fonts: always provide popular Nerd Fonts system-wide so terminal
    # font pickers (including COSMIC) can discover them reliably.
    fonts.fontconfig.enable = lib.mkDefault true;
    fonts.fontDir.enable = lib.mkDefault true;
    fonts.packages = lib.mkAfter (with pkgs; [
      nerd-fonts.meslo-lg
      nerd-fonts.jetbrains-mono
      nerd-fonts.fira-code
      nerd-fonts.hack
      noto-fonts
      noto-fonts-color-emoji
    ]);

    warnings =
      lib.optionals (missingPackageNames != []) [
        "Ignoring unknown package names in mySystem.profileData.systemPackageNames: ${lib.concatStringsSep ", " missingPackageNames}"
      ]
      ++ lib.optionals (cfg.kernel.track == "latest-stable" && !(pkgs ? linuxPackages_latest)) [
        "mySystem.kernel.track=latest-stable requested, but pkgs.linuxPackages_latest is unavailable for this platform. Falling back to pkgs.linuxPackages."
      ]
      ++ lib.optionals (cfg.kernel.track == "lts" && !(pkgs ? linuxPackages_6_18)) [
        "mySystem.kernel.track=lts requested, but pkgs.linuxPackages_6_18 is unavailable for this platform. Falling back to pkgs.linuxPackages."
      ];

    assertions = [
      {
        assertion = !(hashedPasswordLocked primaryUserCfg);
        message = "Primary user '${cfg.primaryUser}' has a locked hashedPassword in declarative config. Refusing build to prevent account lockout.";
      }
      {
        assertion = !(cfg.deployment.initrdEmergencyAccess && hasRootDecl && hashedPasswordLocked rootUserCfg);
        message = "Root user has a locked hashedPassword while mySystem.deployment.initrdEmergencyAccess=true. Refusing build to preserve recovery login.";
      }
      {
        assertion = !(!config.users.mutableUsers && hasPrimaryUserDecl && !hasPasswordDirective primaryUserCfg);
        message = "users.mutableUsers=false requires a password directive for users.users.${cfg.primaryUser}.";
      }
      {
        assertion = !(!config.users.mutableUsers && !hasPrimaryUserDecl);
        message = "users.mutableUsers=false requires declaring users.users.${cfg.primaryUser}.";
      }
      {
        assertion =
          !(cfg.deployment.mutableSpaces.enable)
          || builtins.all (path: lib.hasPrefix "/" path) mutableAllPaths;
        message = "mySystem.deployment.mutableSpaces.* paths must be absolute.";
      }
      {
        assertion =
          !(cfg.deployment.mutableSpaces.enable)
          || builtins.all (path: !(lib.hasPrefix "/nix/store" path)) mutableAllPaths;
        message = "mySystem.deployment.mutableSpaces.* paths cannot be inside /nix/store.";
      }
      {
        assertion = !(cfg.deployment.initrdEmergencyAccess && hasRootDecl && !hasPasswordDirective rootUserCfg);
        message = "mySystem.deployment.initrdEmergencyAccess=true requires a password directive on users.users.root when root is declared.";
      }

      # ── Phase 18.3: Configuration schema validation ───────────────────────
      # These assertions catch common misconfiguration at eval time,
      # preventing broken deployments from reaching nixos-rebuild.

      # AI stack: K3s backend cannot have llamaCpp.enable with conflicting port settings.
      # (No hard conflict; this is a guard against accidental port collisions.)
      {
        assertion =
          !(cfg.roles.aiStack.enable
            && cfg.aiStack.backend == "llamacpp"
            && cfg.mcpServers.enable
            && cfg.mcpServers.embeddingsPort == cfg.aiStack.llamaCpp.port);
        message = "Port conflict: mcpServers.embeddingsPort (${toString cfg.mcpServers.embeddingsPort}) must not equal aiStack.llamaCpp.port (${toString cfg.aiStack.llamaCpp.port}).";
      }

      # MCP server ports must all be distinct.
      {
        assertion =
          cfg.mcpServers.embeddingsPort
          != cfg.mcpServers.aidbPort
          && cfg.mcpServers.embeddingsPort != cfg.mcpServers.hybridPort
          && cfg.mcpServers.embeddingsPort != cfg.mcpServers.ralphPort
          && cfg.mcpServers.aidbPort != cfg.mcpServers.hybridPort
          && cfg.mcpServers.aidbPort != cfg.mcpServers.ralphPort
          && cfg.mcpServers.hybridPort != cfg.mcpServers.ralphPort;
        message = "mcpServers port conflict: embeddingsPort=${toString cfg.mcpServers.embeddingsPort}, aidbPort=${toString cfg.mcpServers.aidbPort}, hybridPort=${toString cfg.mcpServers.hybridPort}, ralphPort=${toString cfg.mcpServers.ralphPort} — all must be distinct.";
      }

      # Central ports registry: internal service ports must be unique.
      {
        assertion =
          ports.postgres
          != ports.redis
          && ports.postgres != ports.qdrantHttp
          && ports.postgres != ports.mcpAidb
          && ports.redis != ports.qdrantHttp
          && ports.redis != ports.mcpAidb
          && ports.qdrantHttp != ports.mcpAidb
          && ports.mcpAidb != ports.mcpHybrid
          && ports.mcpAidb != ports.mcpRalph
          && ports.mcpHybrid != ports.mcpRalph
          && ports.mcpAidb != ports.aiderWrapper
          && ports.mcpHybrid != ports.aiderWrapper
          && ports.mcpRalph != ports.aiderWrapper
          && ports.otelCollectorMetrics != ports.commandCenterFrontend
          && ports.otelCollectorMetrics != ports.commandCenterApi
          && ports.otelCollectorMetrics != ports.prometheus
          && ports.otelCollectorMetrics != ports.nodeExporter
          && ports.otelCollectorMetrics != ports.grafana
          && ports.otelCollectorMetrics != ports.otlpGrpc
          && ports.otelCollectorMetrics != ports.otlpHttp
          && ports.aiderWrapper != ports.anthropicProxy
          && ports.prometheus != ports.grafana
          && ports.nodeExporter != ports.grafana
          && ports.otlpGrpc != ports.otlpHttp;
        message = "ports registry conflict: postgres=${toString ports.postgres}, redis=${toString ports.redis}, qdrantHttp=${toString ports.qdrantHttp}, mcpAidb=${toString ports.mcpAidb}, mcpHybrid=${toString ports.mcpHybrid}, mcpRalph=${toString ports.mcpRalph}, aiderWrapper=${toString ports.aiderWrapper}, anthropicProxy=${toString ports.anthropicProxy}, otelCollectorMetrics=${toString ports.otelCollectorMetrics}, otlpGrpc=${toString ports.otlpGrpc}, otlpHttp=${toString ports.otlpHttp}, commandCenterFrontend=${toString ports.commandCenterFrontend}, commandCenterApi=${toString ports.commandCenterApi}, prometheus=${toString ports.prometheus}, nodeExporter=${toString ports.nodeExporter}, grafana=${toString ports.grafana} — all constrained ports must be distinct.";
      }

      # MCP servers require the AI stack role to be enabled.
      {
        assertion = !(cfg.mcpServers.enable && !cfg.roles.aiStack.enable);
        message = "mcpServers.enable = true requires roles.aiStack.enable = true.";
      }

      # Hibernation requires swap.
      {
        assertion = !(cfg.deployment.enableHibernation && cfg.deployment.swapSizeGb == 0);
        message = "deployment.enableHibernation = true requires deployment.swapSizeGb > 0 (currently 0). Set swapSizeGb >= systemRamGb (${toString cfg.hardware.systemRamGb}).";
      }

      # Secure boot requires EFI firmware.
      {
        assertion = !(cfg.secureboot.enable && cfg.hardware.firmwareType != "efi");
        message = "secureboot.enable = true requires hardware.firmwareType = \"efi\" (currently \"${cfg.hardware.firmwareType}\").";
      }

      # LUKS disk encryption requires a supported layout.
      {
        assertion = !(cfg.disk.luks.enable && cfg.disk.layout == "none");
        message = "disk.luks.enable = true requires disk.layout != \"none\". Set disk.layout to \"gpt-luks-ext4\" or another LUKS-capable layout.";
      }
    ];

    # This keeps the scaffold evaluable while migration progresses.
    system.stateVersion = lib.mkDefault "25.11";
  };
}
