{
  config,
  lib,
  pkgs,
  ...
}: let
  cfg = config.mySystem.aiStack.temporal;
in {
  options.mySystem.aiStack.temporal = {
    enable = lib.mkEnableOption "Local loopback Temporal durable workflow server";

    port = lib.mkOption {
      type = lib.types.port;
      default = 7233;
      description = "Temporal gRPC port.";
    };

    uiPort = lib.mkOption {
      type = lib.types.port;
      default = 8233;
      description = "Temporal web UI port.";
    };

    listenAddress = lib.mkOption {
      type = lib.types.enum ["127.0.0.1" "::1"];
      default = "127.0.0.1";
      description = "Loopback address for the Temporal server.";
    };
  };

  config = lib.mkIf cfg.enable {
    systemd.services.ai-temporal = {
      description = "Local Temporal durable workflow server";
      wantedBy = ["multi-user.target"];

      serviceConfig = {
        ExecStart = "${pkgs.temporal-cli}/bin/temporal server start-dev --ip ${cfg.listenAddress} --port ${toString cfg.port} --ui-port ${toString cfg.uiPort} --db-filename /var/lib/ai-temporal/temporal.db";
        DynamicUser = true;
        NoNewPrivileges = true;
        ProtectSystem = "strict";
        ProtectHome = "read-only";
        PrivateTmp = true;
        IPAddressDeny = "any";
        IPAddressAllow = "localhost";
        StateDirectory = "ai-temporal";
      };
    };
  };
}
