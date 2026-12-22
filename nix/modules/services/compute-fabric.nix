# Distributed Compute Fabric — Multi-Machine AI Inference & Nix Remote-Builder Topology
# Pairs a mobile control plane (e.g. hyperd) with a desktop GPU worker (e.g. hptower)
# over Tailscale/WireGuard without hardcoding LAN IPs or credentials.
{
  config,
  lib,
  pkgs,
  ...
}: let
  cfg = config.mySystem.aiStack.computeFabric;
  hostName = config.networking.hostName;
  topologyJson = builtins.toJSON {
    schema_version = "aq.fabric.v1";
    local_host = hostName;
    role = cfg.role;
    peer_host = cfg.peerHost;
    peer_inference_port = cfg.peerInferencePort;
    peer_switchboard_port = cfg.peerSwitchboardPort;
    remote_builder_enabled = cfg.enableRemoteBuilder && (cfg.peerHost != null);
    max_remote_jobs = cfg.maxRemoteJobs;
  };
in {
  options.mySystem.aiStack.computeFabric = {
    enable = lib.mkEnableOption "Distributed AQ-OS compute fabric (multi-machine GPU offload + Nix remote builder)";

    role = lib.mkOption {
      type = lib.types.enum ["control-plane" "gpu-worker" "hybrid"];
      default = "hybrid";
      description = "Role of this host in the AQ-OS compute fabric.";
    };

    peerHost = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      description = "Optional peer hostname or Tailscale/WireGuard IP (e.g. hptower) for GPU inference and Nix remote builds.";
    };

    peerInferencePort = lib.mkOption {
      type = lib.types.port;
      default = config.mySystem.ports.llamaCpp;
      description = "Inference port on the peer GPU worker.";
    };

    peerSwitchboardPort = lib.mkOption {
      type = lib.types.port;
      default = config.mySystem.ports.switchboard;
      description = "Switchboard port on the peer GPU worker.";
    };

    enableRemoteBuilder = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "When true and peerHost is set, register peerHost in nix.buildMachines for distributed Nix builds.";
    };

    remoteBuilderUser = lib.mkOption {
      type = lib.types.str;
      default = config.mySystem.primaryUser;
      description = "SSH user for remote Nix builds on peerHost.";
    };

    maxRemoteJobs = lib.mkOption {
      type = lib.types.ints.positive;
      default = 8;
      description = "Maximum concurrent remote Nix build jobs on peerHost.";
    };
  };

  config = lib.mkIf cfg.enable {
    environment.etc."aq-fabric/topology.json".text = topologyJson + "\n";

    nix.distributedBuilds = lib.mkIf (cfg.enableRemoteBuilder && cfg.peerHost != null) true;
    nix.buildMachines = lib.mkIf (cfg.enableRemoteBuilder && cfg.peerHost != null) [
      {
        hostName = cfg.peerHost;
        system = "x86_64-linux";
        protocol = "ssh-ng";
        sshUser = cfg.remoteBuilderUser;
        maxJobs = cfg.maxRemoteJobs;
        speedFactor = 4;
        supportedFeatures = ["nixos-test" "benchmark" "big-parallel" "kvm"];
      }
    ];
  };
}
