{ config, lib, pkgs, ... }:

let
  cfg = config.mySystem.aiStack.artex;
in
{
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
        assertion = builtins.elem cfg.listenAddress [ "127.0.0.1" "::1" ];
        message = "mySystem.aiStack.artex.listenAddress must be a loopback address.";
      }
    ];

    environment.systemPackages = lib.mkIf (cfg.enable && cfg.package != null) [ cfg.package ];

    systemd.services.ai-artex = lib.mkIf (cfg.enable && cfg.package != null) {
      description = "Sandboxed ARTEX self-audit runner";
      wantedBy = [ "multi-user.target" ];

      environment = {
        ARTEX_MODE = "defensive_only";
        ARTEX_RECIPROCITY = "propose_not_push";
        ARTEX_LISTEN_ADDRESS = cfg.listenAddress;
        ARTEX_PORT = toString cfg.port;
      };

      serviceConfig = {
        ExecStart = "${lib.getExe cfg.package} -addr ${cfg.listenAddress}:${toString cfg.port} -data /var/lib/ai-artex";
        DynamicUser = true;
        NoNewPrivileges = true;
        PrivateTmp = true;
        ProtectSystem = "strict";
        ProtectHome = "read-only";
        IPAddressDeny = "any";
        IPAddressAllow = "localhost";
        StateDirectory = "ai-artex";
      };
    };
  };
}
