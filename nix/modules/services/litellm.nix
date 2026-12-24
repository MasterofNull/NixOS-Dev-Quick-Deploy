# Sandboxed Loopback LiteLLM Proxy Service
# Provides a unified OpenAI-compatible gateway over local llama.cpp / switchboard lanes.
{
  config,
  lib,
  pkgs,
  ...
}: let
  cfg = config.mySystem.aiStack.litellm;
  ports = config.mySystem.ports;

  litellmConfig = pkgs.writeText "ai-litellm-config.yaml" (builtins.toJSON {
    model_list =
      [
        {
          model_name = "local-switchboard";
          litellm_params = {
            model = "openai/local-chat";
            api_base = "http://127.0.0.1:${toString ports.switchboard}/v1";
            api_key = "local-loopback-only";
          };
        }
      ]
      ++ lib.optionals config.mySystem.aiStack.smallResident.enable [
        {
          model_name = "local-fast";
          litellm_params = {
            model = "openai/local-fast";
            api_base = "http://127.0.0.1:${toString config.mySystem.aiStack.smallResident.port}/v1";
            api_key = "local-loopback-only";
          };
        }
      ]
      ++ [
        {
          model_name = "local-default";
          litellm_params = {
            model = "openai/local-chat";
            api_base = "http://127.0.0.1:${toString ports.llamaCpp}/v1";
            api_key = "local-loopback-only";
          };
        }
        {
          model_name = "qwen";
          litellm_params = {
            model = "openai/local-chat";
            api_base = "http://127.0.0.1:${toString ports.llamaCpp}/v1";
            api_key = "local-loopback-only";
          };
        }
        {
          model_name = "local-chat";
          litellm_params = {
            model = "openai/local-chat";
            api_base = "http://127.0.0.1:${toString ports.llamaCpp}/v1";
            api_key = "local-loopback-only";
          };
        }
        {
          model_name = "local-embed";
          litellm_params = {
            model = "openai/local-embed";
            api_base = "http://127.0.0.1:${toString config.mySystem.aiStack.embeddingServer.port}/v1";
            api_key = "local-loopback-only";
          };
        }
      ];
    router_settings = lib.optionalAttrs config.mySystem.aiStack.smallResident.enable {
      fallbacks = [
        {"local-fast" = ["local-default"];}
      ];
    };
    general_settings = {
      store_model_in_db = false;
      disable_spend_logs = true;
    };
  });
in {
  options.mySystem.aiStack.litellm = {
    enable = lib.mkEnableOption "Sandboxed loopback LiteLLM proxy over local AI lanes";

    listenAddress = lib.mkOption {
      type = lib.types.str;
      default = "127.0.0.1";
      description = "Loopback listen address for LiteLLM.";
    };

    port = lib.mkOption {
      type = lib.types.port;
      default = 4000;
      description = "Loopback port for LiteLLM.";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = builtins.elem cfg.listenAddress ["127.0.0.1" "::1"];
        message = "mySystem.aiStack.litellm.listenAddress must be a loopback address.";
      }
    ];

    systemd.services.ai-litellm = {
      description = "Sandboxed loopback LiteLLM proxy";
      wantedBy = ["multi-user.target"];
      after = ["network.target" "ai-switchboard.service"];
      wants = ["ai-switchboard.service"];

      environment = {
        HOME = "/var/lib/ai-litellm";
        LITELLM_TELEMETRY = "False";
        OTEL_EXPORTER_OTLP_ENDPOINT = "http://127.0.0.1:${toString ports.otlpHttp}/v1/traces";
        OTEL_EXPORTER_OTLP_PROTOCOL = "http/protobuf";
        OTEL_SERVICE_NAME = "ai-litellm";
      };

      serviceConfig = {
        ExecStart = pkgs.writeShellScript "ai-litellm-start" ''
          set -euo pipefail
          KEY_FILE="/var/lib/ai-litellm/master.key"
          if [[ ! -s "$KEY_FILE" ]]; then
            umask 077
            printf 'sk-%s\n' "$(${pkgs.openssl}/bin/openssl rand -hex 32)" > "$KEY_FILE"
          fi
          export LITELLM_MASTER_KEY
          LITELLM_MASTER_KEY="$(tr -d '[:space:]' < "$KEY_FILE")"
          exec ${lib.getExe pkgs.litellm} --config ${litellmConfig} --host ${cfg.listenAddress} --port ${toString cfg.port}
        '';
        DynamicUser = true;
        StateDirectory = "ai-litellm";
        StateDirectoryMode = "0750";
        WorkingDirectory = "/var/lib/ai-litellm";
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
