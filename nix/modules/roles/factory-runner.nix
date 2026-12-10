{
  config,
  lib,
  pkgs,
  ...
}: let
  cfg = config.aq.factory.runner;
  root = "/srv/aq-factory/runner";
  identity = name: "aq-ci-${name}";
in {
  options.aq.factory.runner = {
    enable = lib.mkEnableOption "per-repository private factory CI runners";
    instances = lib.mkOption {
      default = {};
      type = lib.types.attrsOf (lib.types.submodule {
        options = {
          url = lib.mkOption {type = lib.types.strMatching "https://github[.]com/[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+";};
          # Path under /run/secrets of the sops-provisioned registration credential.
          tokenFile = lib.mkOption {
            type = lib.types.nullOr (lib.types.strMatching "/run/secrets/[A-Za-z0-9_./-]+");
            default = null;
          };
          labels = lib.mkOption {
            type = lib.types.listOf lib.types.str;
            default = [];
          };
        };
      });
    };
  };

  config = lib.mkIf cfg.enable {
    assertions =
      lib.mapAttrsToList (name: _: {
        assertion = builtins.match "[a-z][a-z0-9-]{0,24}" name != null;
        message = "Factory runner instance names must be short Linux account suffixes.";
      })
      cfg.instances
      ++ lib.mapAttrsToList (name: instance: {
        assertion = instance.tokenFile != null;
        message = "aq.factory.runner.instances.${name}.tokenFile must be set when the runner is enabled.";
      })
      cfg.instances;
    # Declared only while enabled: a secret missing from the encrypted file fails
    # setupSecrets at activation and takes down all of /run/secrets.
    sops.secrets = lib.mapAttrs' (_: instance:
      lib.nameValuePair (lib.removePrefix "/run/secrets/" instance.tokenFile) {mode = "0400";})
    (lib.filterAttrs (_: instance: instance.tokenFile != null) cfg.instances);
    nix.settings.allowed-users = map identity (builtins.attrNames cfg.instances);
    users.groups = lib.mapAttrs' (name: _: lib.nameValuePair (identity name) {}) cfg.instances;
    users.users = lib.mapAttrs' (name: _:
      lib.nameValuePair (identity name) {
        isSystemUser = true;
        group = identity name;
      })
    cfg.instances;

    systemd.tmpfiles.rules = lib.concatLists (lib.mapAttrsToList (name: _: [
        "d ${root}/${name} 0711 root root -"
        "d ${root}/${name}/work 0700 ${identity name} ${identity name} -"
      ])
      cfg.instances);
    services.github-runners =
      lib.mapAttrs (name: instance: {
        inherit (instance) url tokenFile;
        enable = true;
        ephemeral = true;
        user = identity name;
        group = identity name;
        workDir = "${root}/${name}/work";
        # GitHub adds self-hosted, OS and architecture by default.
        extraLabels = lib.unique (["nixos" "aq-factory"] ++ instance.labels);
        extraPackages = [config.nix.package pkgs.git pkgs.bash pkgs.coreutils];
      })
      cfg.instances;
  };
}
