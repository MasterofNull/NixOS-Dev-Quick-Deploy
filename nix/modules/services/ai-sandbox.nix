{
  config,
  lib,
  ...
}: let
  system = config.mySystem;
  cfg = system.aiStack.sandbox;
  aidbPort = system.mcpServers.aidbPort;
  loopbackPorts =
    lib.filter (port: cfg.allowAidbForBuilders || port != aidbPort)
    cfg.allowedLoopbackPorts;
in {
  options.mySystem.aiStack.sandbox = {
    enable =
      lib.mkEnableOption "the AI sandbox worker profile"
      // {
        default = system.roles.aiStack.enable;
      };
    allowAidbForBuilders = lib.mkEnableOption "advertising AIDB to sandbox builders";
    allowedLoopbackPorts = lib.mkOption {
      type = lib.types.listOf lib.types.port;
      default = [system.aiStack.switchboard.port aidbPort];
      description = "Loopback service ports advertised to sandbox workers.";
    };
  };

  config = lib.mkIf cfg.enable {
    environment.etc."aq-sandbox/workers/probe" = {
      mode = "0755";
      text = ''
        #!/bin/sh
        set -eu
        if [ -f /var/lib/ai-stack/halt/halt-state.json ]; then
          echo "aq-sandbox-worker@probe: halt state present" >&2
          exit 2
        fi
        echo "aq-sandbox-worker@probe: ok ports=''${AQ_SANDBOX_LOOPBACK_PORTS:-}"
      '';
    };
    systemd.slices.aq-sandbox.description = "AI sandbox workers";
    systemd.services."aq-sandbox-worker@" = {
      description = "AI sandbox worker %i";
      unitConfig.ConditionPathIsExecutable = "/etc/aq-sandbox/workers/%i";
      environment.AQ_SANDBOX_LOOPBACK_PORTS = lib.concatMapStringsSep "," toString loopbackPorts;
      serviceConfig = {
        ExecStart = "/etc/aq-sandbox/workers/%i";
        Slice = "aq-sandbox.slice";
        DynamicUser = true;
        NoNewPrivileges = true;
        PrivateTmp = true;
        ProtectSystem = "strict";
        ProtectHome = "read-only";
        MemoryDenyWriteExecute = true;
        PrivateUsers = true;
        RestrictNamespaces = true;
        RestrictAddressFamilies = ["AF_INET" "AF_INET6"];
        IPAddressDeny = "any";
        IPAddressAllow = "localhost";
        SystemCallFilter = [
          "@system-service"
          "~@privileged"
          "~@resources"
          "~io_uring_setup"
          "~io_uring_enter"
          "~io_uring_register"
        ];
        InaccessiblePaths = ["-/run/secrets"];
      };
    };
  };
}
