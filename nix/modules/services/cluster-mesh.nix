# Declarative opt-in multi-host cluster mesh, remote GPU burst, and distributed
# Nix build module (Wave G1).
# Strictly opt-in (mySystem.cluster.enable = false by default) so single-host
# laptops incur zero runtime overhead until configured.
{
  config,
  lib,
  ...
}: let
  cfg = config.mySystem.cluster;

  remoteGpuNodeSubmodule = lib.types.submodule {
    options = {
      name = lib.mkOption {
        type = lib.types.str;
        description = "Logical identifier for the remote GPU node (e.g. desktop-4090, homelab-gpu).";
      };

      host = lib.mkOption {
        type = lib.types.str;
        description = "Hostname or Tailscale IP address of the remote GPU node.";
      };

      port = lib.mkOption {
        type = lib.types.port;
        default = 8080;
        description = "OpenAI-compatible inference API port on the remote GPU node.";
      };

      modelName = lib.mkOption {
        type = lib.types.str;
        description = "Model name served by the remote GPU node.";
      };
    };
  };

  gpuNodesPayload = {
    schema_version = 1;
    fallback_local_model = "Qwen3.6-35B";
    failover_policy = "remote-first-local-fallback";
    nodes =
      map (node: {
        inherit (node) name host port modelName;
        endpoint = "http://${node.host}:${toString node.port}/v1";
      })
      cfg.remoteGpuNodes;
  };
in {
  options.mySystem.cluster = {
    enable = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Enable declarative multi-host cluster mesh, remote GPU burst routing
        manifest generation, and optional distributed Nix builds.
      '';
    };

    tailscale.enable = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Enable Tailscale mesh networking (services.tailscale.enable = true)
        when mySystem.cluster.enable is also true.
      '';
    };

    remoteGpuNodes = lib.mkOption {
      type = lib.types.listOf remoteGpuNodeSubmodule;
      default = [];
      description = ''
        Remote GPU inference nodes serialized to /etc/ouros/cluster-gpu-nodes.json
        for LiteLLM / switchboard failover back to local Qwen3.6-35B when mobile.
      '';
    };

    nixBuildMachines = lib.mkOption {
      type = lib.types.listOf lib.types.attrs;
      default = [];
      description = ''
        Remote Nix builder definitions wired into nix.buildMachines with
        nix.distributedBuilds = true whenever non-empty.
      '';
    };
  };

  config = lib.mkIf cfg.enable {
    services.tailscale.enable = lib.mkIf cfg.tailscale.enable true;

    environment.etc."ouros/cluster-gpu-nodes.json" = {
      mode = "0644";
      text = builtins.toJSON gpuNodesPayload;
    };

    nix.distributedBuilds = lib.mkIf (cfg.nixBuildMachines != []) true;
    nix.buildMachines = lib.mkIf (cfg.nixBuildMachines != []) cfg.nixBuildMachines;
  };
}
