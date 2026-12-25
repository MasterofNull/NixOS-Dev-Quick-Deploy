# Opt-in Fleet GitOps & Attic Binary Cache module (Wave H2/H3).
# Both features default to disabled (enable = false) until explicitly configured
# per host or fleet profile.
{
  config,
  lib,
  ...
}: let
  atticCfg = config.mySystem.fleet.atticCache;
  cominCfg = config.mySystem.fleet.cominGitOps;
  normalizedEndpoint = lib.removeSuffix "/" atticCfg.endpoint;
  gitopsPolicy = {
    schema_version = 1;
    enabled = true;
    engine = "comin";
    repo_url = cominCfg.repoUrl;
    branch = cominCfg.branch;
    poll_interval = cominCfg.pollInterval;
    rollback_guard = {
      unit = "ouros-boot-verify.service";
      binary = "ouros-boot-verify";
      state_dir = "/var/lib/ouros-boot-verify";
      fail_action = "rollback-previous-generation";
    };
    attic_cache = {
      enabled = atticCfg.enable;
      endpoint = atticCfg.endpoint;
      cache_name = atticCfg.cacheName;
    };
  };
in {
  options.mySystem.fleet = {
    atticCache = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = ''
          Enable an Attic binary cache substituter for NixOS fleet builds.
          Opt-in by default until endpoint and publicKey are configured.
        '';
      };

      endpoint = lib.mkOption {
        type = lib.types.str;
        default = "";
        description = "Base URL of the Attic binary cache server (e.g. https://cache.example.internal).";
      };

      cacheName = lib.mkOption {
        type = lib.types.str;
        default = "ouros";
        description = "Attic cache name appended to the endpoint URL.";
      };

      publicKey = lib.mkOption {
        type = lib.types.str;
        default = "";
        description = "Nix trusted public key for the Attic binary cache (e.g. ouros:...).";
      };
    };

    cominGitOps = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = ''
          Enable declarative Comin GitOps fleet pull policy bound to
          ouros-boot-verify rollback verification (/etc/ouros/fleet-gitops.json).
        '';
      };

      repoUrl = lib.mkOption {
        type = lib.types.str;
        default = "";
        description = "Git repository URL watched by Comin GitOps.";
      };

      branch = lib.mkOption {
        type = lib.types.str;
        default = "main";
        description = "Git branch tracked by Comin GitOps.";
      };

      pollInterval = lib.mkOption {
        type = lib.types.either lib.types.ints.positive lib.types.str;
        default = 300;
        description = "Polling interval for Comin GitOps (seconds or duration string).";
      };
    };
  };

  config = lib.mkMerge [
    (lib.mkIf atticCfg.enable {
      assertions = [
        {
          assertion = atticCfg.endpoint != "";
          message = "mySystem.fleet.atticCache.endpoint must be non-empty when enabled.";
        }
        {
          assertion = atticCfg.cacheName != "";
          message = "mySystem.fleet.atticCache.cacheName must be non-empty when enabled.";
        }
        {
          assertion = atticCfg.publicKey != "";
          message = "mySystem.fleet.atticCache.publicKey must be non-empty when enabled.";
        }
      ];

      nix.settings = {
        extra-substituters = ["${normalizedEndpoint}/${atticCfg.cacheName}"];
        extra-trusted-public-keys = [atticCfg.publicKey];
      };
    })

    (lib.mkIf cominCfg.enable {
      assertions = [
        {
          assertion = cominCfg.repoUrl != "";
          message = "mySystem.fleet.cominGitOps.repoUrl must be non-empty when enabled.";
        }
        {
          assertion = cominCfg.branch != "";
          message = "mySystem.fleet.cominGitOps.branch must be non-empty when enabled.";
        }
      ];

      environment.etc."ouros/fleet-gitops.json".text = builtins.toJSON gitopsPolicy;
    })
  ];
}
