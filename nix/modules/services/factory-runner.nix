# Sandboxed Durable Factory Runner Service (Temporal :7233 + NATS :4222 + factory/factory.yaml)
{ config, lib, pkgs, ... }:

let
  cfg = config.mySystem.aiStack.factoryRunner;
  factoryYaml = ../../../factory/factory.yaml;
  runnerScript = ../../../scripts/ai/aq-factory-runner;
in
{
  options.mySystem.aiStack.factoryRunner = {
    enable = lib.mkEnableOption "Durable SOTA Factory Runner bridging factory.yaml, Temporal, and NATS";

    listenAddress = lib.mkOption {
      type = lib.types.str;
      default = "127.0.0.1";
      description = "Loopback address for the factory runner HTTP API.";
    };

    port = lib.mkOption {
      type = lib.types.port;
      default = 8098;
      description = "Loopback port for the factory runner HTTP API.";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = builtins.elem cfg.listenAddress [ "127.0.0.1" "::1" ];
        message = "mySystem.aiStack.factoryRunner.listenAddress must be a loopback address.";
      }
    ];

    systemd.services.ai-factory-runner = {
      description = "Sandboxed Durable Factory Runner (Temporal + NATS + factory.yaml)";
      wantedBy = [ "multi-user.target" ];
      after = [ "network.target" "ai-nats.service" "ai-temporal.service" ];
      wants = [ "ai-nats.service" "ai-temporal.service" ];

      environment = {
        AQ_FACTORY_RUNNER_STATE = "/var/lib/ai-factory-runner";
      };

      serviceConfig = {
        ExecStart = "${pkgs.python3}/bin/python3 ${runnerScript} --serve --host ${cfg.listenAddress} --port ${toString cfg.port} --factory-yaml ${factoryYaml} --state-dir /var/lib/ai-factory-runner";
        DynamicUser = true;
        StateDirectory = "ai-factory-runner";
        StateDirectoryMode = "0750";
        WorkingDirectory = "/var/lib/ai-factory-runner";
        NoNewPrivileges = true;
        PrivateTmp = true;
        ProtectSystem = "strict";
        ProtectHome = "read-only";
        IPAddressDeny = "any";
        IPAddressAllow = "localhost";
        Restart = "on-failure";
        RestartSec = "5s";
      };
    };
  };
}
