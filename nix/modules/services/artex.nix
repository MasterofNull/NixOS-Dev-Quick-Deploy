{
  config,
  lib,
  pkgs,
  ...
}: let
  cfg = config.mySystem.aiStack.artex;
in {
  options.mySystem.aiStack.artex = {
    enable = lib.mkEnableOption "Sandboxed defensive BaaRai/ARTEX self-audit runner (allowlist-only, propose-not-push)";

    package = lib.mkOption {
      type = lib.types.nullOr lib.types.package;
      default = pkgs.callPackage ../../pkgs/artex.nix {};
      description = "ARTEX package to run when enabled.";
    };

    listenAddress = lib.mkOption {
      type = lib.types.str;
      default = "127.0.0.1";
      description = "Loopback address for the ARTEX listener.";
    };

    port = lib.mkOption {
      type = lib.types.port;
      default = 8097;
      description = "Port for the ARTEX listener.";
    };

    allowLiveNetworkTargets = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Whether to permit live network targets. Must remain false.";
    };
  };

  config = {
    assertions = [
      {
        assertion = !cfg.allowLiveNetworkTargets;
        message = "mySystem.aiStack.artex.allowLiveNetworkTargets must remain false.";
      }
      {
        assertion = builtins.elem cfg.listenAddress ["127.0.0.1" "::1"];
        message = "mySystem.aiStack.artex.listenAddress must be a loopback address.";
      }
    ];

    environment.systemPackages = lib.mkIf (cfg.enable && cfg.package != null) [cfg.package];

    users.users.artex = lib.mkIf (cfg.enable && cfg.package != null) {
      isSystemUser = true;
      group = "artex";
      home = "/var/lib/ai-artex";
    };
    users.groups.artex = lib.mkIf (cfg.enable && cfg.package != null) {};

    services.postgresql = lib.mkIf (cfg.enable && cfg.package != null) {
      enable = lib.mkDefault true;
      ensureDatabases = ["artex"];
      ensureUsers = [
        {
          name = "artex";
          ensureDBOwnership = true;
        }
      ];
      authentication = lib.mkAfter ''
        local artex artex peer
      '';
    };

    systemd.services.ai-artex = lib.mkIf (cfg.enable && cfg.package != null) {
      description = "Sandboxed ARTEX self-audit runner";
      wantedBy = ["multi-user.target"];
      after = ["postgresql.service" "postgresql-setup.service"];
      wants = ["postgresql.service"];

      environment = {
        ARTEX_MODE = "defensive_only";
        ARTEX_RECIPROCITY = "propose_not_push";
        ARTEX_LISTEN_ADDRESS = cfg.listenAddress;
        ARTEX_PORT = toString cfg.port;
        ARTEX_DATA = "/var/lib/ai-artex";
        ARTEX_JWT_KEY_DIR = "/var/lib/ai-artex/keys";
        ARTEX_SKILL_DIR = "/var/lib/ai-artex/skills";
        # Kernel-level isolation is enforced by systemd (User=artex, NoNewPrivileges,
        # ProtectSystem=strict, IPAddressDeny=any, IPAddressAllow=localhost).
        ARTEX_ALLOW_UNISOLATED = "1";
        ARTEX_PG_DSN = "postgres://artex@/artex?host=/run/postgresql&port=${toString config.mySystem.ports.postgres}&sslmode=disable";
      };

      serviceConfig = {
        User = "artex";
        Group = "artex";
        WorkingDirectory = "/var/lib/ai-artex";
        ExecStart = let
          bindHost =
            if cfg.listenAddress == "::1"
            then "[::1]"
            else cfg.listenAddress;
        in "${lib.getExe cfg.package} -addr ${bindHost}:${toString cfg.port} -data /var/lib/ai-artex -proxy \"\"";
        NoNewPrivileges = true;
        PrivateTmp = true;
        ProtectSystem = "strict";
        ProtectHome = "read-only";
        IPAddressDeny = "any";
        IPAddressAllow = "localhost";
        StateDirectory = "ai-artex";
        StateDirectoryMode = "0750";
        Restart = "on-failure";
        RestartSec = "5s";
      };
    };
  };
}
