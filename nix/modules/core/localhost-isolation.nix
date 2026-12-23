{
  lib,
  config,
  pkgs,
  ...
}: let
  cfg = config.mySystem;
  ports = cfg.ports;
  primaryGroupName = lib.attrByPath ["users" "users" cfg.primaryUser "group"] null config;
  primaryGroupGid =
    if primaryGroupName == null
    then null
    else lib.attrByPath ["users" "groups" primaryGroupName "gid"] null config;
  prometheusGroupGid =
    lib.attrByPath ["users" "groups" "prometheus" "gid"] null config;
  aiStackGroupGid =
    lib.attrByPath ["users" "groups" "ai-stack" "gid"] null config;

  effectiveAllowedGids = lib.unique (
    cfg.localhostIsolation.allowedServiceGids
    ++ lib.optional (primaryGroupGid != null) primaryGroupGid
    ++ lib.optional (prometheusGroupGid != null) prometheusGroupGid
    ++ lib.optional (aiStackGroupGid != null) aiStackGroupGid
  );

  protectedPorts = lib.unique [
    ports.postgres
    ports.redis
    ports.qdrantHttp
    ports.qdrantGrpc
    ports.mcpAidb
    ports.mcpHybrid
    ports.mcpRalph
  ];

  portSet = lib.concatStringsSep ", " (map toString protectedPorts);
  gidSet = lib.concatStringsSep ", " (map toString effectiveAllowedGids);

  # Dynamic runtime groups (e.g. ai-stack, prometheus, primary user group) may have
  # host-allocated GIDs in /etc/group that differ from static Nix defaults.
  # Restrict to explicitly authorized service groups (do not widen to db/cache daemons).
  dynamicAllowedGroups = lib.unique (
    ["ai-stack" "prometheus"]
    ++ lib.optional (primaryGroupName != null) primaryGroupName
  );
  syncAllowedGids = pkgs.writeShellScript "nftables-sync-ai-localhost-gids" ''
    set -euo pipefail
    for grp in ${lib.concatMapStringsSep " " lib.escapeShellArg dynamicAllowedGroups}; do
      gid="$(${pkgs.glibc.getent}/bin/getent group "$grp" 2>/dev/null | ${pkgs.coreutils}/bin/cut -d: -f3 || true)"
      if [[ -n "$gid" ]]; then
        if ! ${pkgs.nftables}/bin/nft add element inet ai_localhost_isolation allowed_service_gids "{ $gid }"; then
          echo "localhost-isolation: failed to add GID $gid (group $grp) to allowed_service_gids" >&2
          exit 1
        fi
      fi
    done
  '';
in {
  config = lib.mkIf cfg.localhostIsolation.enable {
    networking.nftables.enable = true;

    # Localhost service segmentation for host-network mode.
    # Restricts connection attempts to protected ports to service groups only.
    networking.nftables.ruleset = lib.mkAfter ''
      table inet ai_localhost_isolation {
        set allowed_service_gids {
          type gid
          elements = { ${gidSet} }
        }
        chain output {
          type filter hook output priority 0; policy accept;
          oifname "lo" tcp dport { ${portSet} } meta skgid != @allowed_service_gids counter reject with icmpx type admin-prohibited
        }
      }
    '';

    systemd.services.nftables.serviceConfig = {
      ExecStartPost = lib.mkAfter ["${syncAllowedGids}"];
      ExecReload = lib.mkAfter ["${syncAllowedGids}"];
    };
  };
}
