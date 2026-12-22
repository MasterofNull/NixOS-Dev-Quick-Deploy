{
  config,
  lib,
  pkgs,
  inputs ? {},
  ...
}: let
  cfg = config.mySystem.aiStack.openclaw;
in {
  options.mySystem.aiStack.openclaw = {
    enable = lib.mkEnableOption "OpenClaw sandboxed agent runtime (OPENCLAW_NIX_MODE=1)";

    package = lib.mkOption {
      type = lib.types.nullOr lib.types.package;
      default =
        if
          inputs ? nix-openclaw
          && inputs.nix-openclaw ? packages
          && builtins.hasAttr pkgs.stdenv.hostPlatform.system inputs.nix-openclaw.packages
          && inputs.nix-openclaw.packages.${pkgs.stdenv.hostPlatform.system} ? openclaw
        then inputs.nix-openclaw.packages.${pkgs.stdenv.hostPlatform.system}.openclaw
        else null;
      description = "OpenClaw package to run in the sandboxed service.";
    };

    port = lib.mkOption {
      type = lib.types.port;
      default = 18789;
      description = "Loopback WebSocket gateway port for OpenClaw.";
    };
  };

  config = lib.mkIf (cfg.enable && cfg.package != null) {
    environment.systemPackages = [cfg.package];

    systemd.services.ai-openclaw = {
      description = "Sandboxed OpenClaw agent runtime";
      wantedBy = ["multi-user.target"];
      environment = {
        OPENCLAW_NIX_MODE = "1";
        HOME = "/var/lib/ai-openclaw";
        OPENCLAW_HOME = "/var/lib/ai-openclaw";
      };

      serviceConfig = {
        ExecStart = "${lib.getExe cfg.package} gateway --bind loopback --port ${toString cfg.port} --allow-unconfigured --tailscale off";
        DynamicUser = true;
        StateDirectory = "ai-openclaw";
        StateDirectoryMode = "0750";
        WorkingDirectory = "/var/lib/ai-openclaw";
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
