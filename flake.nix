{
  description = "Declarative NixOS AI harness with autonomous optimization, host-local inference, and multi-agent coordination";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.11";
    nixpkgs-unstable.url = "github:NixOS/nixpkgs/nixos-unstable";
    home-manager = {
      url = "github:nix-community/home-manager/release-26.11";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    nixos-hardware = {
      url = "github:NixOS/nixos-hardware";
    };
    disko = {
      url = "github:nix-community/disko";
    };
    lanzaboote = {
      url = "github:nix-community/lanzaboote";
    };
    sops-nix = {
      url = "github:Mic92/sops-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    # Phase 63.4: NixOS impermanence — declarative /persist state paths for AI stack.
    # Enabled per-host via mySystem.aiStack.impermanence.enable = true (default: false).
    # Requires a /persist filesystem to be mounted before nixos-rebuild activates.
    impermanence = {
      url = "github:nix-community/impermanence";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    # Packaged AI coding agents; overlay is applied in mkPkgs. nixpkgs deliberately not followed
    # so its binary-cache-built closures stay valid.
    llm-agents = {
      url = "github:numtide/llm-agents.nix";
    };
    nix-index-database = {
      url = "github:nix-community/nix-index-database";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    nix-openclaw = {
      url = "github:openclaw/nix-openclaw/bfecef4e2ab4";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    treefmt-nix = {
      url = "github:numtide/treefmt-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    cosmic-manager = {
      url = "github:HeitorAugustoLN/cosmic-manager";
      inputs.nixpkgs.follows = "nixpkgs";
      inputs.home-manager.follows = "home-manager";
    };
    nixified-ai = {
      url = "github:nixified-ai/flake";
      # Upstream declares this as a relative path input, which consumers cannot lock.
      inputs.enable-container-tests.url = "github:nixified-ai/flake?dir=flags/container-tests/disabled";
    };
    # Host-local overrides (gitignored nix/hosts/<host>/deploy-options.local.nix). The default is an
    # already-locked nixpkgs rev (same store path as `nixpkgs`, never contains a host override or a `rev` file);
    # a relative path: default cannot be locked in a git flake. scripts/maintenance/aq-deploy-current overrides
    # it with a path: dir so a git-rev-pinned build still applies them. See nix/lib/host-local-modules.nix.
    hostLocal = {
      url = "github:NixOS/nixpkgs/8c3cede7ddc26bd659d2d383b5610efbd2c7a16e";
      flake = false;
    };
    # Deployed git revision, supplied by scripts/maintenance/aq-deploy-current via --override-input as
    # path:<dir containing file `rev`>. Any --override-input makes Nix drop self.rev/self.dirtyRev (the lock
    # no longer matches the pinned commit), so system.configurationRevision would read "unknown" without it.
    deployRev = {
      url = "github:NixOS/nixpkgs/8c3cede7ddc26bd659d2d383b5610efbd2c7a16e";
      flake = false;
    };
    # Apple Silicon (Asahi Linux) — only needed for Apple M-series hosts.
    # When cpuVendor = "apple", set mySystem.hardware.nixosHardwareModule = "apple-m1"
    # (or apple-m2) in facts.nix to pull in the Asahi kernel + Mesa overlay via
    # nixos-hardware.  Alternatively, use the community nixos-apple-silicon flake:
    #   nixos-apple-silicon.url = "github:tpwrules/nixos-apple-silicon";
    # and add its module manually in the host's default.nix.
    # The placeholder below is commented out to avoid unnecessary fetches on
    # non-Apple hardware; uncomment and add to outputs.inputs when needed.
    # nixos-apple-silicon = {
    #   url = "github:tpwrules/nixos-apple-silicon";
    #   inputs.nixpkgs.follows = "nixpkgs";
    # };
  };

  outputs = inputs @ {
    self,
    nixpkgs,
    home-manager,
    ...
  }: let
    lib = nixpkgs.lib;
    hasUnstableInput = builtins.hasAttr "nixpkgs-unstable" inputs;
    nixpkgsForTrack = track:
      if track == "unstable" && hasUnstableInput
      then inputs."nixpkgs-unstable"
      else nixpkgs;
    # nixosConfigurations supports any system declared in a host's facts.nix.
    # Supported system values for mySystem.system:
    #   "x86_64-linux"   — AMD/Intel desktops, laptops, servers
    #   "aarch64-linux"  — ARM64 SBCs (Qualcomm ThinkPad X13s, Raspberry Pi 4/5,
    #                      Rockchip boards) and Apple Silicon (via Asahi Linux)
    #   "riscv64-linux"  — RISC-V boards (SiFive HiFive Unmatched, StarFive VisionFive 2)
    # The system is read from nix/hosts/<host>/facts.nix → mySystem.system.
    # Defaults to defaultSystem when facts.nix is absent.
    defaultSystem = "x86_64-linux";
    # devShell systems: build the developer shell for common cross-compilation hosts.
    devSystems = ["x86_64-linux" "aarch64-linux"];
    profiles = ["ai-dev" "gaming" "minimal"];
    # Split-channel packaging (.agents/plans/split-channel-packaging/DESIGN.md
    # sc-1): every pkgs set built by mkPkgs (mkHost, mkHostHomeConfig, and
    # checks.x86_64-linux's checkPkgs all funnel through here — ONE wiring
    # site) layers the fast-lane overlay on top, so the curated packages in
    # nix/overlays/fast-lane-manifest.nix resolve from nixpkgs-unstable
    # regardless of which nixpkgs input `nixpkgsInput` itself is. This is
    # required even for a host whose OWN nixpkgsTrack is "unstable": unstable
    # renamed antigravity -> antigravity-ide, so without this overlay's
    # rename shim pkgs.antigravity would resolve to nothing on such a host.
    # lib.optional guards on hasUnstableInput so a flake without the
    # nixpkgs-unstable input still evaluates (stable pkgs, unmodified).
    mkPkgs = nixpkgsInput: system':
      import nixpkgsInput {
        system = system';
        config.allowUnfree = true;
        overlays =
          (lib.optional hasUnstableInput (
            import ./nix/overlays/fast-lane.nix {
              unstablePkgs = import inputs."nixpkgs-unstable" {
                system = system';
                config.allowUnfree = true;
              };
            }
          ))
          ++ [
            (import ./nix/overlays/security-fixes.nix)
            # Adds only the `pkgs.llm-agents` namespace; does not touch top-level attrs.
            inputs.llm-agents.overlays.shared-nixpkgs
          ];
      };
    treefmtEval = inputs.treefmt-nix.lib.evalModule (mkPkgs nixpkgs "x86_64-linux") ./nix/treefmt.nix;
    hostPath = hostName: ./. + "/nix/hosts/${hostName}";
    factsPath = hostName: hostPath hostName + "/facts.nix";
    hostDefaultPath = hostName: hostPath hostName + "/default.nix";
    hostHardwarePath = hostName: hostPath hostName + "/hardware-configuration.nix";
    hostDeployOptionsPath = hostName: hostPath hostName + "/deploy-options.nix";
    hostDeployOptionsLocalPath = hostName: hostPath hostName + "/deploy-options.local.nix";
    hostHomePath = hostName: hostPath hostName + "/home.nix";
    hostHomeDeployOptionsPath = hostName: hostPath hostName + "/home-deploy-options.nix";

    hostEntries = builtins.readDir ./nix/hosts;
    isSourceVisibleHost = name:
      hostEntries.${name}
      == "directory"
      && builtins.pathExists (hostDefaultPath name)
      && builtins.pathExists (factsPath name);
    hostDirs = lib.sort builtins.lessThan (
      builtins.filter
      isSourceVisibleHost
      (builtins.attrNames hostEntries)
    );

    resolveHostFacts = hostName:
      if builtins.pathExists (factsPath hostName)
      then let imported = import (factsPath hostName) {}; in imported.mySystem or {}
      else {};

    resolveHostSystem = hostName: let facts = resolveHostFacts hostName; in facts.system or defaultSystem;

    resolveHostUser = hostName: let facts = resolveHostFacts hostName; in facts.primaryUser or "nixos";

    mkHost = {
      hostName,
      profile,
      # s1a (.agents/plans/aqos-installer-experience/END-TO-END-BARE-METAL-PLAN.md):
      # optional extra modules appended after all per-host overrides, so a
      # bare nixosConfigurations override (like aqos-vm below) can select a
      # variant (e.g. LUKS vs plain disk layout) without a second host
      # directory. Empty by default — no behavior change for any existing caller.
      extraModules ? [],
    }: let
      system' = resolveHostSystem hostName;
      hostFacts = resolveHostFacts hostName;
      nixpkgsTrack = hostFacts.nixpkgsTrack or "stable";
      selectedNixpkgs = nixpkgsForTrack nixpkgsTrack;
      hasHostFacts = builtins.pathExists (factsPath hostName);
      requestedNixosHardwareModule = hostFacts.hardware.nixosHardwareModule or null;
      hasHostHardwareConfig = builtins.pathExists (hostHardwarePath hostName);
    in
      lib.nixosSystem {
        system = system';
        specialArgs = {inherit inputs;};
        modules =
          [
            # Layering contract:
            # 1. facts.nix: discovered machine facts only
            # 2. core/roles/services/profiles: reusable policy
            # 3. host-classes/: reusable machine-family overlays
            # 4. nix/hosts/<host>/*.nix: host-only exceptions
            ({lib, ...}: {
              mySystem.nixpkgsTrack = lib.mkDefault nixpkgsTrack;
              nixpkgs.pkgs = mkPkgs selectedNixpkgs system';
              nixpkgs.hostPlatform = lib.mkDefault system';
              # Record the deployed git revision (nixos-version --json -> configurationRevision);
              # read by aq-health-spider to detect deploys from a stale/non-main source.
              system.configurationRevision = lib.mkDefault (
                self.rev or self.dirtyRev or (
                  let
                    revFile = "${inputs.deployRev}/rev";
                    explicitRev =
                      if builtins.pathExists revFile
                      then lib.removeSuffix "\n" (builtins.readFile revFile)
                      else "";
                  in
                    if builtins.match "[0-9a-f]{40}" explicitRev != null
                    then explicitRev
                    else "unknown"
                )
              );
              warnings =
                lib.optional (nixpkgsTrack == "unstable" && !hasUnstableInput)
                "Host '${hostName}' requested mySystem.nixpkgsTrack=unstable, but flake input 'nixpkgs-unstable' is unavailable; falling back to stable nixpkgs.";
            })
            ./nix/modules/core/options.nix
            ./nix/modules/core/base.nix
            ./nix/modules/core/hospital-classified.nix
            ./nix/modules/core/network.nix
            ./nix/modules/core/logging.nix
            ./nix/modules/core/localhost-isolation.nix
            ./nix/modules/core/users.nix
            ./nix/modules/core/secrets.nix
            ./nix/modules/core/guardrail-alerts.nix
            ./nix/modules/core/fs-integrity-monitor.nix
            ./nix/modules/core/disk-health-monitor.nix
            ./nix/modules/core/power-policy.nix
            ./nix/modules/core/timer-stagger.nix
            ./nix/modules/core/custom-kernel.nix
            ./nix/modules/roles/default.nix
            ./nix/modules/services/default.nix
            ./nix/modules/profiles/minimal.nix
            ./nix/modules/profiles/ai-dev.nix
            ./nix/modules/profiles/aqos-workstation.nix
            ./nix/modules/host-classes/p14s-amd-ai-workstation.nix
            ./nix/modules/host-classes/server-headless-worker.nix
            ./nix/modules/host-classes/workstation-gpu-tier3.nix
            ./nix/modules/profiles/gaming.nix
            ./nix/modules/hardware/default.nix
            ./nix/modules/disk/default.nix
            ./nix/modules/secureboot.nix
            inputs.sops-nix.nixosModules.sops
            inputs.nix-index-database.nixosModules.nix-index
            {programs.nix-index-database.comma.enable = true;}
            ({
              lib,
              config,
              ...
            }: let
              moduleName = requestedNixosHardwareModule;
              hasNixosHardwareInput = builtins.hasAttr "nixos-hardware" inputs;
              nixosHardwareModules =
                if hasNixosHardwareInput
                then inputs."nixos-hardware".nixosModules
                else {};
              moduleExists =
                moduleName != null && builtins.hasAttr moduleName nixosHardwareModules;
              hasDiskoInput = builtins.hasAttr "disko" inputs;
              hasDiskoModule =
                hasDiskoInput
                && inputs.disko ? nixosModules
                && inputs.disko.nixosModules ? disko;
              hasLanzabooteInput = builtins.hasAttr "lanzaboote" inputs;
              hasLanzabooteModule =
                hasLanzabooteInput
                && inputs.lanzaboote ? nixosModules
                && inputs.lanzaboote.nixosModules ? lanzaboote;
              hasImpermanenceInput = builtins.hasAttr "impermanence" inputs;
              hasImpermanenceModule =
                hasImpermanenceInput
                && inputs.impermanence ? nixosModules
                && inputs.impermanence.nixosModules ? impermanence;
              wantsDisko = (config.mySystem.disk.layout or "none") != "none";
              wantsSecureboot = config.mySystem.secureboot.enable or false;
            in {
              # Import optional upstream modules unconditionally when available.
              # Their effects are gated by local modules/options (mkIf), which avoids
              # recursive module argument evaluation from config-driven imports.
              imports =
                lib.optional moduleExists nixosHardwareModules.${moduleName}
                ++ lib.optional hasDiskoModule inputs.disko.nixosModules.disko
                ++ lib.optional hasLanzabooteModule inputs.lanzaboote.nixosModules.lanzaboote
                ++ lib.optional hasImpermanenceModule inputs.impermanence.nixosModules.impermanence;
              # nix/modules/hardware/cpu/amd.nix is the SSOT for amd_pstate=<mode>
              # (mySystem.hardware.amdPstateMode); disable upstream nixos-hardware
              # pstate.nix so boot.kernelParams never emits duplicate/conflicting
              # amd_pstate entries.
              disabledModules =
                lib.optional (hasNixosHardwareInput && moduleExists)
                "${inputs."nixos-hardware"}/common/cpu/amd/pstate.nix";
              warnings =
                lib.optional (moduleName != null && !hasNixosHardwareInput)
                "nixos-hardware module '${moduleName}' requested but flake input 'nixos-hardware' is not configured."
                ++ lib.optional (moduleName != null && hasNixosHardwareInput && !moduleExists)
                "nixos-hardware module '${moduleName}' not found in flake input."
                ++ lib.optional (wantsDisko && !hasDiskoInput)
                "Disk layout '${config.mySystem.disk.layout}' requested but flake input 'disko' is not configured."
                ++ lib.optional (wantsDisko && hasDiskoInput && !hasDiskoModule)
                "Disk layout '${config.mySystem.disk.layout}' requested but disko module export is unavailable."
                ++ lib.optional (wantsSecureboot && !hasLanzabooteInput)
                "Secure boot requested but flake input 'lanzaboote' is not configured."
                ++ lib.optional (wantsSecureboot && hasLanzabooteInput && !hasLanzabooteModule)
                "Secure boot requested but lanzaboote module export is unavailable.";
            })
            ({lib, ...}: {
              mySystem.hostName = lib.mkDefault hostName;
              mySystem.profile = lib.mkForce profile;
            })
            # Pass flake self as flakeRepoPath for pure evaluation access to repo files
            ({...}: {
              mySystem.mcpServers.flakeRepoPath = self;
            })
            ({lib, ...}: {
              assertions =
                [
                  {
                    assertion = hasHostFacts;
                    message = "Host '${hostName}' is missing '${toString (factsPath hostName)}'. Run scripts/governance/discover-system-facts.sh before flake evaluation/deploy so hardware/kernel settings are generated from the local machine.";
                  }
                ]
                ++ lib.optional (!hasHostHardwareConfig && (hostFacts.disk.layout or "none") == "none") {
                  assertion = false;
                  message = "Host '${hostName}' uses disk layout 'none' but '${toString (hostHardwarePath hostName)}' is missing. Add host hardware-configuration.nix or set mySystem.disk.layout to a disko layout.";
                };
            })
            (hostDefaultPath hostName)
            ({lib, ...}: {
              imports = lib.optionals (builtins.pathExists (hostDeployOptionsPath hostName)) [(hostDeployOptionsPath hostName)];
            })
            ({lib, ...}: {
              imports = import ./nix/lib/host-local-modules.nix {
                hostLocalSrc = inputs.hostLocal;
                inherit hostName;
                inTreeLocalPath = hostDeployOptionsLocalPath hostName;
              };
            })
          ]
          ++ extraModules;
      };

    mkHostConfigs =
      lib.foldl'
      (acc: hostName: let
        perProfile = lib.listToAttrs (map
          (profile: {
            name = "${hostName}-${profile}";
            value = mkHost {inherit hostName profile;};
          })
          profiles);
      in
        acc // perProfile)
      {}
      hostDirs;

    mkHostHomeConfig = hostName: let
      hostSystem = resolveHostSystem hostName;
      hostFacts = resolveHostFacts hostName;
      nixpkgsTrack = hostFacts.nixpkgsTrack or "stable";
      selectedNixpkgs = nixpkgsForTrack nixpkgsTrack;
      hostUser = resolveHostUser hostName;
      hostModules =
        # Home layering mirrors the system side:
        # 1. nix/home/*.nix: shared Home Manager defaults
        # 2. nix/hosts/<host>/home.nix: host-specific HM behavior
        [./nix/home/base.nix ./nix/home/deploy-common.nix ./nix/home/herdr.nix inputs.cosmic-manager.homeManagerModules.default ./nix/home/cosmic-admin.nix]
        ++ lib.optionals (builtins.pathExists (hostHomePath hostName)) [(hostHomePath hostName)]
        ++ lib.optionals (builtins.pathExists (hostHomeDeployOptionsPath hostName)) [(hostHomeDeployOptionsPath hostName)]
        ++ [
          ({lib, ...}: {
            home.username = lib.mkDefault hostUser;
            home.homeDirectory = lib.mkDefault "/home/${hostUser}";
          })
        ];
    in
      home-manager.lib.homeManagerConfiguration {
        pkgs = mkPkgs selectedNixpkgs hostSystem;
        modules = hostModules;
      };

    mkHomeConfigs =
      lib.foldl'
      (acc: hostName: let
        hostUser = resolveHostUser hostName;
        hostScopedName = "${hostUser}-${hostName}";
        cfg = mkHostHomeConfig hostName;
      in
        acc
        // {"${hostScopedName}" = cfg;}
        // (
          if builtins.hasAttr hostUser acc
          then {}
          else {"${hostUser}" = cfg;}
        ))
      {}
      hostDirs;
  in {
    nixosConfigurations =
      mkHostConfigs
      # P3 VM-dogfood activation gate (scripts/testing/aqos-vm-dogfood.sh):
      # exposes the golden aqos-workstation profile as a single bare
      # `.#aqos-vm` nixosConfiguration (outside the hostDirs x profiles
      # matrix above, which only ever produces "<host>-<profile>" names)
      # so `nixos-rebuild build-vm --flake .#aqos-vm` has a stable target.
      // {
        aqos-vm = mkHost {
          hostName = "aqos-vm";
          profile = "aqos-workstation";
        };
      }
      # s1a (.agents/plans/aqos-installer-experience/END-TO-END-BARE-METAL-PLAN.md):
      # golden aqos-workstation profile + a REAL disko layout (unlike
      # aqos-vm's layout="none"), selectable plain-vs-LUKS purely via
      # extraModules so nix/hosts/aqos-install-vm/ is reused for both. These
      # are the `extendModules` base for checks.x86_64-linux.
      # aqos-install-vm-disko-{plain,luks} below (the actual
      # partition/install/boot proof); evaluating these bare attrs directly
      # is the cheap Step-A gate in
      # scripts/testing/aqos-install-vm-dogfood.sh.
      // {
        aqos-install-vm-plain = mkHost {
          hostName = "aqos-install-vm";
          profile = "aqos-workstation";
        };
        aqos-install-vm-luks = mkHost {
          hostName = "aqos-install-vm";
          profile = "aqos-workstation";
          extraModules = [
            ({lib, ...}: {
              mySystem.disk.layout = lib.mkForce "gpt-luks-ext4";
              mySystem.disk.luks.enable = lib.mkForce true;
            })
          ];
        };
      };
    homeConfigurations = mkHomeConfigs;
    formatter.x86_64-linux = treefmtEval.config.build.wrapper;
    packages = lib.genAttrs devSystems (system': {
      harness-contracts = (mkPkgs nixpkgs system').callPackage ./nix/pkgs/harness-contracts.nix {};
      aqos-cosmic-iso =
        (nixpkgs.lib.nixosSystem {
          system = system';
          modules = [./nix/iso/aqos-cosmic-iso.nix];
          specialArgs = {aqosRepoSrc = self;};
        }).config.system.build.isoImage;
    });
    # s1a disk/install MECHANICS proof (rootless, no sudo — see
    # .agents/plans/aqos-installer-experience/END-TO-END-BARE-METAL-PLAN.md
    # and scripts/testing/aqos-install-vm-dogfood.sh). Uses disko's OWN
    # rootless in-VM test framework (inputs.disko.lib.testLib.makeDiskoTest)
    # to actually PARTITION a virtual disk, install the golden
    # aqos-workstation profile onto it, and boot the result — for both a
    # plain and a LUKS-encrypted layout. `extendModules` is deliberately set
    # to our OWN already-built nixosConfiguration's extendModules (not
    # disko's default eval-config) so the golden profile evaluates against
    # OUR pinned nixos-26.11 nixpkgs, not disko's separately-pinned
    # nixpkgs-unstable; nix/hosts/aqos-install-vm/vm-test-safety.nix
    # restores the disko-test-only settings that trade-off loses.
    checks.x86_64-linux = let
      checkPkgs = mkPkgs nixpkgs "x86_64-linux";
      # disko's exported lib wires its test framework to disko's OWN nixpkgs pin.
      # Rebuild it on OUR nixpkgs so the NixOS test driver and the pkgs/golden
      # profile under test come from one nixpkgs (disko's newer pin made the two
      # disagree: infinite recursion in testScriptString after the 2026-12-03 refresh).
      diskoTestLib =
        (import (inputs.disko + "/lib") {
          inherit (nixpkgs) lib;
          makeTest = import (nixpkgs + "/nixos/tests/make-test-python.nix");
          eval-config = import (nixpkgs + "/nixos/lib/eval-config.nix");
          qemu-common = import (nixpkgs + "/nixos/lib/qemu-common.nix");
        }).testLib;
      diskoConfigs = {
        plain = ./nix/hosts/aqos-install-vm/disko-plain.nix;
        luks = ./nix/hosts/aqos-install-vm/disko-luks.nix;
      };
      mkInstallVmDiskoTest = {
        layout,
        extraTestScript,
      }:
        diskoTestLib.makeDiskoTest {
          pkgs = checkPkgs;
          name = "aqos-install-vm-${layout}";
          disko-config = diskoConfigs.${layout};
          extendModules = (self.nixosConfigurations."aqos-install-vm-${layout}").extendModules;
          extraSystemConfig = ./nix/hosts/aqos-install-vm/vm-test-safety.nix;
          inherit extraTestScript;
          # `machine` here is the REBOOTED (post-install) VM with a real
          # Python test-driver connection — unlike aqos-vm-dogfood.sh's
          # headless `-nographic` qemu, which has to scrape /dev/console.
          bootCommands = ''
            machine.wait_for_unit("aqos-install-vm-dogfood-marker.service")
            machine.succeed("journalctl -u aqos-install-vm-dogfood-marker.service | grep -q 'golden_marker=hyperfine-ok'")
          '';
        };
    in {
      treefmt = treefmtEval.config.build.check self;
      vm-smoke = import ./nix/tests/smoke.nix {pkgs = checkPkgs;};
      aqos-install-vm-disko-plain = mkInstallVmDiskoTest {
        layout = "plain";
        extraTestScript = ''
          machine.succeed("mountpoint /");
        '';
      };
      aqos-install-vm-disko-luks = mkInstallVmDiskoTest {
        layout = "luks";
        extraTestScript = ''
          machine.succeed("cryptsetup isLuks /dev/vda2");
          machine.succeed("mountpoint /");
        '';
      };
    };
    devShells = lib.genAttrs devSystems (system': let
      pkgs' = import nixpkgs {
        system = system';
        config = {
          allowUnfree = true;
          allowUnfreePredicate = pkg:
            builtins.elem (lib.getName pkg) [
              "terraform"
            ];
        };
        overlays = [(import ./nix/lib/overlays/osint-tools.nix)];
      };
      # devSystems includes aarch64-linux, where some tools cannot be evaluated
      # (ghdl-llvm -> gnat-bootstrap throws "Unsupported system", rocmPackages
      # -> clang-rocm is x86_64-only). meta.platforms does not catch these
      # transitive throws, so on non-default systems drop packages whose
      # derivation fails to evaluate. The default system stays strict: a real
      # breakage there must fail evaluation, not silently shrink the shell.
      onHost =
        if system' == defaultSystem
        then lib.id
        else lib.filter (p: (builtins.tryEval (builtins.seq p.drvPath true)).success);
    in {
      default = pkgs'.mkShell {
        packages = with pkgs'; [
          statix
          deadnix
          alejandra
        ];
      };
      rust = pkgs'.mkShell {
        packages = with pkgs'; [
          cargo
          rustc
          clippy
          rustfmt
          cargo-deny
        ];
        shellHook = ''
          export RUST_DOMAIN_SHELL=1
          echo "rust shell: cargo, rustc, clippy, rustfmt, cargo-deny"
        '';
      };
      # ── Polyglot Tier-2 language shells (docs/agent-guides/49-POLYGLOT-TOOLCHAIN.md) ──
      polyglot-java = pkgs'.mkShell {
        packages = with pkgs'; [
          jdk
          gradle
          maven
          jdt-language-server
          kotlin
          kotlin-language-server
          ktlint
        ];
        shellHook = ''
          echo "polyglot-java shell: jdk, gradle, maven, jdtls, kotlin, kotlin-language-server, ktlint"
        '';
      };
      polyglot-dotnet = pkgs'.mkShell {
        packages = with pkgs'; [
          dotnet-sdk
          csharp-ls
          netcoredbg
        ];
        shellHook = ''
          echo "polyglot-dotnet shell: dotnet-sdk, csharp-ls, netcoredbg (dotnet format = formatter/analyzers)"
        '';
      };
      polyglot-lua = pkgs'.mkShell {
        packages = with pkgs'; [
          lua
          lua-language-server
          stylua
        ];
        shellHook = ''
          echo "polyglot-lua shell: lua, lua-language-server, stylua (no luacheck in nixpkgs)"
        '';
      };
      polyglot-php = pkgs'.mkShell {
        packages = with pkgs'; [
          php
          phpPackages.composer
          phpactor
          phpPackages.php-codesniffer
        ];
        shellHook = ''
          echo "polyglot-php shell: php, composer, phpactor (intelephense is unfree, not shipped), phpcs"
        '';
      };
      polyglot-ruby = pkgs'.mkShell {
        packages = with pkgs'; [
          ruby
          solargraph
          rubocop
        ];
        shellHook = ''
          echo "polyglot-ruby shell: ruby, solargraph, rubocop"
        '';
      };
      polyglot-terraform = pkgs'.mkShell {
        packages = with pkgs'; [
          opentofu
          terraform-ls
          tflint
        ];
        shellHook = ''
          echo "polyglot-terraform shell: opentofu (tofu), terraform-ls, tflint; HashiCorp binary: aq-tool terraform"
        '';
      };
      polyglot-sql = pkgs'.mkShell {
        packages = with pkgs'; [
          sqls
          sqlfluff
        ];
        shellHook = ''
          echo "polyglot-sql shell: sqls, sqlfluff"
        '';
      };

      bitnet-benchmark = pkgs'.mkShell {
        packages = with pkgs'; [
          python312
          cmake
          clang
          git
          gnumake
          pkg-config
          zlib
        ];
        shellHook = ''
          export BITNET_BENCHMARK_SHELL=1
          export BITNET_PYTHON_BIN="${pkgs'.python312}/bin/python3.12"
          export LD_LIBRARY_PATH="${pkgs'.lib.makeLibraryPath [pkgs'.zlib pkgs'.stdenv.cc.cc.lib]}:''${LD_LIBRARY_PATH:-}"
          echo "BitNet benchmark shell ready: python3.12, cmake, clang, git, make, pkg-config, zlib"
        '';
      };

      # ── Domain dev shells (Phase 58A capability expansion) ──────────────

      # security-systems domain: static analysis + vulnerability scanning
      security = pkgs'.mkShell {
        packages = with pkgs'; [
          semgrep
          trivy
          shellcheck
          cppcheck
          (python3.withPackages (ps:
            with ps; [
              bandit
              pip-audit
            ]))
        ];
        shellHook = ''
          export SECURITY_DOMAIN_SHELL=1
          export AIDB_NAMESPACE=security-findings
          echo "security-systems shell: semgrep, trivy, shellcheck, cppcheck, bandit, pip-audit"
          echo "AIDB namespace: security-findings | Route: remote-reasoning (policy) / local-tool-calling (scans)"
        '';
      };

      # systems-software domain: Nix static analysis + shell tooling
      # Note: statix/deadnix/alejandra are also in default shell for convenience
      systems = pkgs'.mkShell {
        packages = with pkgs'; [
          statix
          deadnix
          alejandra
          shellcheck
          nix-tree
          nix-diff
          nixpkgs-fmt
        ];
        shellHook = ''
          export SYSTEMS_DOMAIN_SHELL=1
          export AIDB_NAMESPACE=nix-systems-patterns
          echo "systems-software shell: statix, deadnix, alejandra, shellcheck, nix-tree, nix-diff, nixpkgs-fmt"
          echo "AIDB namespace: nix-systems-patterns | Route: local-tool-calling"
          echo "Port SSOT: nix/modules/core/options.nix — never hardcode ports"
        '';
      };

      # embedded-hardware domain: HDL, simulation, cross-compile, debug
      embedded = pkgs'.mkShell {
        packages = onHost (with pkgs'; [
          verilator
          ghdl-llvm
          yosys
          openocd
          gcc-arm-embedded
          dtc
          qemu
          gdb
          minicom
        ]);
        shellHook = ''
          export EMBEDDED_DOMAIN_SHELL=1
          export AIDB_NAMESPACE=embedded-hardware-patterns
          echo "embedded-hardware shell: verilator, ghdl-llvm, yosys, openocd, gcc-arm-embedded, dtc, qemu, gdb, minicom"
          echo "AIDB namespace: embedded-hardware-patterns"
          echo "SAFETY: firmware flash/JTAG ops require explicit user confirmation before execution"
        '';
      };

      # osint-systems domain: reconnaissance + behavioral profiling
      # do not permit insecure PyPDF2 evaluation paths into system profile
      osint = pkgs'.mkShell {
        packages = with pkgs'; [
          (pkgs'.callPackage ./nix/pkgs/maigret.nix {})
          (pkgs'.callPackage ./nix/pkgs/mosaic.nix {})
          holehe
          sherlock
          (writeShellScriptBin "bbot" ''
            echo "BBOT is currently being provisioned. Use the OSINT MCP server's bounded tools for now." >&2
            exit 1
          '')
          # Support tools
          exiftool
          mat2
          theharvester
          h8mail
        ];
        shellHook = ''
          export NIXPKGS_ALLOW_INSECURE=1 # Temporary: allows insecure pypdf2 for maigret
          export OSINT_DOMAIN_SHELL=1
          export AIDB_NAMESPACE=osint-intelligence
          echo "osint-systems shell: maigret, mosaic-osint, sherlock, holehe, bbot-placeholder, exiftool, mat2, theharvester, h8mail"
          echo "AIDB namespace: osint-intelligence | Route: remote-reasoning"
        '';
      };

      # mobile-web domain: Flutter, web tooling, accessibility + security audits
      # Note: lighthouse is installed via npm in shellHook (removed from nodePackages in nixpkgs 25.11)
      mobile-web = pkgs'.mkShell {
        packages = with pkgs'; [
          flutter
          android-tools
          nodejs_22
          chromium
          playwright-driver
        ];
        shellHook = ''
          export MOBILE_WEB_DOMAIN_SHELL=1
          export AIDB_NAMESPACE=mobile-web-patterns
          export CHROME_EXECUTABLE="${pkgs'.chromium}/bin/chromium"
          export PLAYWRIGHT_BROWSERS_PATH="${pkgs'.playwright-driver.browsers}"
          # lighthouse removed from nixpkgs nodePackages in 25.11; install on demand:
          if ! command -v lighthouse &>/dev/null; then
            echo "  hint: npm install -g lighthouse  (to add Lighthouse audit)"
          fi
          echo "mobile-web shell: flutter, android-tools, nodejs_22, chromium, playwright"
          echo "AIDB namespace: mobile-web-patterns | iOS builds NOT supported (no macOS/Xcode)"
        '';
      };

      # scientific-research domain: reproducible pipelines, notebooks, reports
      scientific = pkgs'.mkShell {
        packages = with pkgs'; [
          (python3.withPackages (ps:
            with ps; [
              numpy
              scipy
              matplotlib
              pandas
              jupyterlab
              snakemake
              biopython
            ]))
          pandoc
          texlive.combined.scheme-small
          R
        ];
        shellHook = ''
          export SCIENTIFIC_DOMAIN_SHELL=1
          export AIDB_NAMESPACE=scientific-research-patterns
          echo "scientific-research shell: numpy/scipy/matplotlib/pandas/jupyterlab/snakemake, pandoc, texlive, R"
          echo "AIDB namespace: scientific-research-patterns"
          echo "REPRODUCIBILITY: always set random seeds; pin package versions; record data provenance"
        '';
      };

      # gis-systems domain: GDAL/OGR, spatial analysis, CRS validation
      # Note: postgis is a PostgreSQL server extension, not a standalone CLI tool.
      # For local dev spatial queries without a server, use spatialite-tools instead.
      # PostGIS is available in nixpkgs as postgresqlPackages.postgis for service config.
      gis = pkgs'.mkShell {
        packages = with pkgs'; [
          gdal
          proj
          (python3.withPackages (ps:
            with ps; [
              geopandas
              rasterio
              shapely
              pyproj
              fiona
            ]))
          qgis
          spatialite-tools
        ];
        shellHook = ''
          export GIS_DOMAIN_SHELL=1
          export AIDB_NAMESPACE=gis-systems-patterns
          export CANONICAL_CRS="EPSG:4326"
          echo "gis-systems shell: gdal, proj, geopandas/rasterio/shapely, qgis, spatialite-tools"
          echo "AIDB namespace: gis-systems-patterns | Canonical CRS: EPSG:4326 (WGS84)"
          echo "CRS DISCIPLINE: always validate CRS with 'ogrinfo -al -so <file>' before any spatial operation"
        '';
      };

      # data-eng domain: database, data processing, telemetry
      data-eng = pkgs'.mkShell {
        packages = with pkgs'; [
          postgresql
          redis
          duckdb
          (python3.withPackages (ps:
            with ps; [
              pandas
              sqlalchemy
              psycopg2
              redis
              pyarrow
            ]))
        ];
        shellHook = ''
          export DATA_ENG_DOMAIN_SHELL=1
          export AIDB_NAMESPACE=data-engineering-patterns
          echo "data-eng shell: postgres, redis, duckdb, pandas, sqlalchemy"
        '';
      };

      # qa-auto domain: automated testing, performance, accessibility
      qa-auto = pkgs'.mkShell {
        packages = with pkgs'; [
          playwright-driver
          k6
          (python3.withPackages (ps:
            with ps; [
              pytest
              pytest-asyncio
              pytest-xdist
              locust
            ]))
        ];
        shellHook = ''
          export QA_AUTO_DOMAIN_SHELL=1
          export AIDB_NAMESPACE=qa-automation-patterns
          export PLAYWRIGHT_BROWSERS_PATH="${pkgs'.playwright-driver.browsers}"
          echo "qa-auto shell: playwright, k6, pytest, locust"
        '';
      };

      # frontend domain: modern web development, UI/UX, visualization
      frontend = pkgs'.mkShell {
        packages = with pkgs'; [
          bun
          nodejs_22
          typescript
        ];
        shellHook = ''
          export FRONTEND_DOMAIN_SHELL=1
          export AIDB_NAMESPACE=frontend-uiux-patterns
          echo "frontend shell: bun, nodejs, typescript, tailwind"
        '';
      };

      # ml-ai domain: model training, inference optimization, ROCm/CUDA
      ml-ai = pkgs'.mkShell {
        packages = onHost (with pkgs'; [
          (python3.withPackages (ps:
            with ps; [
              torch
              transformers
              datasets
              huggingface-hub
            ]))
          # ROCm tools for AMD hardware
          rocmPackages.rocminfo
          rocmPackages.rocm-smi
        ]);
        shellHook = ''
          export ML_AI_DOMAIN_SHELL=1
          export AIDB_NAMESPACE=ml-ai-patterns
          echo "ml-ai shell: pytorch, transformers, huggingface, rocm-smi"
        '';
      };

      # cloud-ops domain: infrastructure, orchestration, cloud APIs
      cloud-ops = pkgs'.mkShell {
        packages = with pkgs'; [
          terraform
          kubectl
          kubernetes-helm
          ansible
          awscli2
          google-cloud-sdk
        ];
        shellHook = ''
          export CLOUD_OPS_DOMAIN_SHELL=1
          export AIDB_NAMESPACE=cloud-operations-patterns
          echo "cloud-ops shell: terraform, kubectl, helm, ansible, aws/gcloud"
        '';
      };

      # ── Unified full-stack shell: all 11 domains in one env ──────────────
      # Use this when you want all domain tools in PATH without manually
      # entering per-domain shells. The harness (hybrid-coordinator) reads
      # DOMAIN_SHELL=full and auto-selects tools based on intent classification.
      # Usage: nix develop .#full
      full = pkgs'.mkShell {
        packages = onHost (with pkgs'; [
          # Nix / systems
          statix
          deadnix
          alejandra
          shellcheck
          nix-tree
          nix-diff
          nixpkgs-fmt
          # Security
          semgrep
          trivy
          cppcheck
          # Data / ML / Research
          postgresql
          redis
          duckdb
          (python3.withPackages (ps:
            with ps; [
              # Security
              bandit
              pip-audit
              # Data / ML
              pandas
              sqlalchemy
              psycopg2
              redis
              pyarrow
              torch
              transformers
              datasets
              huggingface-hub
              # Scientific + GIS Python stack
              numpy
              scipy
              matplotlib
              jupyterlab
              snakemake
              biopython
              geopandas
              rasterio
              shapely
              pyproj
              fiona
              # QA
              pytest
              pytest-asyncio
              pytest-xdist
              locust
            ]))
          # Embedded / hardware
          verilator
          ghdl-llvm
          yosys
          openocd
          gcc-arm-embedded
          dtc
          qemu
          gdb
          minicom
          # Mobile / web / frontend
          flutter
          android-tools
          nodejs_22
          chromium
          playwright-driver
          bun
          typescript
          # Scientific / docs
          pandoc
          texlive.combined.scheme-small
          R
          # GIS / spatial
          gdal
          proj
          qgis
          spatialite-tools
          # Cloud / Ops
          terraform
          kubectl
          kubernetes-helm
          ansible
          awscli2
          google-cloud-sdk
          # ROCm
          rocmPackages.rocminfo
          rocmPackages.rocm-smi
          # Phase 66.1: Wasmtime — WASM sandbox tier (L2) below nsjail cost
          # Staged here (devShells.full only); not in hybridPython coordinator env
          wasmtime
        ]);
        shellHook = ''
          export DOMAIN_SHELL=full
          export FULL_STACK_SHELL=1
          # Per-domain namespace hints (harness reads these to route to AIDB)
          export DOMAIN_NAMESPACES="security-findings,nix-systems-patterns,embedded-hardware-patterns,mobile-web-patterns,scientific-research-patterns,gis-systems-patterns,data-engineering-patterns,qa-automation-patterns,frontend-uiux-patterns,ml-ai-patterns,cloud-operations-patterns"
          # Mobile / Web
          export CHROME_EXECUTABLE="${pkgs'.chromium}/bin/chromium"
          export PLAYWRIGHT_BROWSERS_PATH="${pkgs'.playwright-driver.browsers}"
          # GIS
          export CANONICAL_CRS="EPSG:4326"
          echo "=== AI Harness Full-Stack Domain Shell ==="
          echo "All 11 domains active: security | systems | embedded | mobile-web | scientific | gis | data-eng | qa-auto | frontend | ml-ai | cloud-ops"
          echo "Intent routing: hybrid-coordinator classifies task → selects AIDB namespace + profile"
          echo "AIDB namespaces: \$DOMAIN_NAMESPACES"
          echo "Embedded safety: firmware flash/JTAG requires user confirmation"
          echo "GIS CRS: always validate with 'ogrinfo -al -so <file>' before transforms"
          echo "Scientific: always set random seeds; record data provenance"
          if ! command -v lighthouse &>/dev/null; then
            echo "Lighthouse: npm install -g lighthouse (web accessibility auditing)"
          fi
          echo "==========================================="
        '';
      };
    });
  };
}
