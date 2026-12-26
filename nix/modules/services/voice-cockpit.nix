# Declarative opt-in Ambient Local Voice Cockpit (Moonshot Wave 3.2).
# Provides local whisper.cpp STT (Vulkan-capable) and local TTS
# (wyoming-one / kokoro-fastapi / espeak-ng) with strict systemd hardening.
# Strictly opt-in (mySystem.aiStack.voiceCockpit.enable = false by default)
# so hosts incur zero runtime overhead until explicitly enabled.
{
  config,
  lib,
  pkgs,
  ...
}: let
  cfg = config.mySystem.aiStack.voiceCockpit;

  defaultSttPackage =
    if pkgs ? whisper-cpp-vulkan
    then pkgs.whisper-cpp-vulkan
    else if pkgs ? whisper-cpp
    then pkgs.whisper-cpp
    else null;

  runtimeManifest = {
    schema_version = 1;
    stt = {
      host = cfg.sttHost;
      port = cfg.sttPort;
      endpoint = "http://${cfg.sttHost}:${toString cfg.sttPort}";
      model_path = cfg.sttModelPath;
      gpu_acceleration = cfg.gpuAcceleration;
    };
    tts = {
      engine = cfg.ttsEngine;
      host = cfg.ttsHost;
      port = cfg.ttsPort;
      endpoint = "http://${cfg.ttsHost}:${toString cfg.ttsPort}";
    };
  };

  commonHardening = {
    DynamicUser = true;
    StateDirectory = "ai-voice-cockpit";
    PrivateTmp = true;
    NoNewPrivileges = true;
    MemorySwapMax = 0;
    ProtectSystem = "strict";
    ProtectHome = true;
    ProtectKernelTunables = true;
    ProtectKernelModules = true;
    ProtectControlGroups = true;
    RestrictSUIDSGID = true;
    LockPersonality = true;
  };
in {
  options.mySystem.aiStack.voiceCockpit = {
    enable = lib.mkEnableOption "Local ambient voice cockpit (whisper.cpp STT + Kokoro/Wyoming TTS)";

    sttPackage = lib.mkOption {
      type = lib.types.nullOr lib.types.package;
      default = defaultSttPackage;
      defaultText = lib.literalExpression "pkgs.whisper-cpp-vulkan or pkgs.whisper-cpp or null";
      description = ''
        Package providing whisper.cpp (whisper-cli and whisper-server).
        Defaults to pkgs.whisper-cpp-vulkan when available in nixpkgs.
      '';
    };

    sttModelPath = lib.mkOption {
      type = lib.types.str;
      default = "/var/lib/ai-voice-cockpit/models/ggml-base.en.bin";
      description = "Filesystem path to the local GGML Whisper model file.";
    };

    sttHost = lib.mkOption {
      type = lib.types.str;
      default = "127.0.0.1";
      description = "Loopback bind address for the local whisper.cpp STT server.";
    };

    sttPort = lib.mkOption {
      type = lib.types.port;
      default = 8091;
      description = "TCP port for the local whisper.cpp STT HTTP endpoint.";
    };

    ttsEngine = lib.mkOption {
      type = lib.types.enum ["wyoming-one" "kokoro-fastapi" "espeak-ng"];
      default = "wyoming-one";
      description = "Local TTS backend engine for the ambient voice cockpit.";
    };

    ttsPackage = lib.mkOption {
      type = lib.types.nullOr lib.types.package;
      default = null;
      description = ''
        Optional package providing the selected TTS server binary.
        When null and ttsEngine is "espeak-ng", pkgs.espeak-ng is installed for CLI synthesis.
      '';
    };

    ttsHost = lib.mkOption {
      type = lib.types.str;
      default = "127.0.0.1";
      description = "Loopback bind address for the local TTS endpoint.";
    };

    ttsPort = lib.mkOption {
      type = lib.types.port;
      default = 8092;
      description = "TCP port for the local TTS endpoint.";
    };

    gpuAcceleration = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Grant access to /dev/dri for Vulkan GPU-accelerated whisper.cpp inference.";
    };
  };

  config = lib.mkIf cfg.enable {
    environment.systemPackages =
      lib.optional (cfg.sttPackage != null) cfg.sttPackage
      ++ lib.optional (cfg.ttsPackage != null) cfg.ttsPackage
      ++ lib.optional (cfg.ttsEngine == "espeak-ng") pkgs.espeak-ng;

    environment.etc."ouros/voice-cockpit.json" = {
      mode = "0644";
      text = builtins.toJSON runtimeManifest;
    };

    systemd.services.ai-voice-stt = lib.mkIf (cfg.sttPackage != null) {
      description = "Ambient Local Voice Cockpit — whisper.cpp STT server";
      after = ["network.target"];
      wantedBy = ["multi-user.target"];

      serviceConfig =
        commonHardening
        // {
          Type = "simple";
          Restart = "on-failure";
          RestartSec = "5s";
          ExecStart = "${cfg.sttPackage}/bin/whisper-server --host ${cfg.sttHost} --port ${toString cfg.sttPort} --model ${cfg.sttModelPath}";
          PrivateDevices = !cfg.gpuAcceleration;
        }
        // lib.optionalAttrs cfg.gpuAcceleration {
          SupplementaryGroups = ["video" "render"];
          DeviceAllow = ["char-drm rw"];
        };
    };

    systemd.services.ai-voice-tts = lib.mkIf (cfg.ttsPackage != null) {
      description = "Ambient Local Voice Cockpit — local TTS server (${cfg.ttsEngine})";
      after = ["network.target"];
      wantedBy = ["multi-user.target"];

      serviceConfig =
        commonHardening
        // {
          Type = "simple";
          Restart = "on-failure";
          RestartSec = "5s";
          PrivateDevices = true;
          ExecStart = "${cfg.ttsPackage}/bin/${cfg.ttsEngine} --host ${cfg.ttsHost} --port ${toString cfg.ttsPort}";
        };
    };
  };
}
