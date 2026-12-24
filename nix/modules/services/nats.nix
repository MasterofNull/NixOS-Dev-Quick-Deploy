{
  config,
  lib,
  pkgs,
  ...
}: let
  cfg = config.mySystem.aiStack.nats;
in {
  options.mySystem.aiStack.nats = {
    enable = lib.mkEnableOption "Local loopback NATS JetStream event bus";
    port = lib.mkOption {
      type = lib.types.port;
      default = 4222;
      description = "Local NATS client port.";
    };
    httpMonitorPort = lib.mkOption {
      type = lib.types.port;
      default = 8222;
      description = "Loopback HTTP monitoring port (/varz, /jsz) for live Dashboard telemetry.";
    };
    listenAddress = lib.mkOption {
      type = lib.types.enum ["127.0.0.1" "::1"];
      default = "127.0.0.1";
      description = "Loopback address for NATS client connections.";
    };
  };

  config = lib.mkIf cfg.enable {
    systemd.services.ai-nats = {
      description = "Local NATS JetStream event bus";
      wantedBy = ["multi-user.target"];
      serviceConfig = {
        ExecStart = "${pkgs.nats-server}/bin/nats-server --addr ${cfg.listenAddress} --port ${toString cfg.port} --http_port ${toString cfg.httpMonitorPort} --jetstream --store_dir %S/ai-nats";
        DynamicUser = true;
        NoNewPrivileges = true;
        ProtectSystem = "strict";
        ProtectHome = "read-only";
        PrivateTmp = true;
        IPAddressDeny = "any";
        IPAddressAllow = "localhost";
        StateDirectory = "ai-nats";
      };
    };
  };
}
