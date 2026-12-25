# Declarative encrypted Restic backups for Ouros / AI-stack state.
# Strictly opt-in (enable = false by default) until the owner configures a
# target repository and provisions the sops-managed encryption password.
{
  config,
  lib,
  pkgs,
  ...
}: let
  cfg = config.mySystem.backups.restic;
  mcp = config.mySystem.mcpServers;
  backupStagingDir = "/var/lib/ai-stack/backups";
  pgDumpPath = "${backupStagingDir}/pg-aidb.sql";
  metaSnapshotPath = "${backupStagingDir}/ai-stack-metadata.json";

  prepareScript = pkgs.writeShellScript "ouros-restic-prepare" ''
    set -euo pipefail
    install -d -m 0750 "${backupStagingDir}"

    ${lib.optionalString config.services.postgresql.enable ''
      rm -f "${pgDumpPath}" "${pgDumpPath}.tmp"
      if ${pkgs.systemd}/bin/systemctl is-active --quiet postgresql.service; then
        tmp_dump="${pgDumpPath}.tmp"
        if ${pkgs.util-linux}/bin/runuser -u postgres -- \
          ${config.services.postgresql.finalPackage}/bin/pg_dump --format=plain --dbname="${mcp.postgres.database}" \
          > "$tmp_dump" 2>/dev/null; then
          mv -f "$tmp_dump" "${pgDumpPath}"
          chmod 0640 "${pgDumpPath}"
        else
          rm -f "$tmp_dump"
          if ${pkgs.util-linux}/bin/runuser -u postgres -- \
            ${config.services.postgresql.finalPackage}/bin/pg_dumpall \
            > "$tmp_dump"; then
            mv -f "$tmp_dump" "${pgDumpPath}"
            chmod 0640 "${pgDumpPath}"
          else
            rm -f "$tmp_dump"
            echo "ERROR: PostgreSQL backup dump failed while postgresql.service is active" >&2
            exit 1
          fi
        fi
      fi
    ''}

    ts="$(${pkgs.coreutils}/bin/date -u +%Y-%m-%dT%H:%M:%SZ)"
    host="$(${pkgs.nettools}/bin/hostname 2>/dev/null || ${pkgs.coreutils}/bin/uname -n)"
    ai_stack_bytes="0"
    if [ -d /var/lib/ai-stack ]; then
      ai_stack_bytes="$(${pkgs.coreutils}/bin/du -sb /var/lib/ai-stack 2>/dev/null | ${pkgs.coreutils}/bin/cut -f1 || echo 0)"
    fi
    cat > "${metaSnapshotPath}.tmp" <<EOF
    {
      "timestamp_utc": "$ts",
      "host": "$host",
      "ai_stack_bytes": $ai_stack_bytes,
      "pg_dump_present": $([ -f "${pgDumpPath}" ] && echo true || echo false)
    }
    EOF
    mv -f "${metaSnapshotPath}.tmp" "${metaSnapshotPath}"
    chmod 0640 "${metaSnapshotPath}"
  '';
in {
  options.mySystem.backups.restic = {
    enable = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Enable declarative encrypted Restic backups for Ouros AI-stack state.
        Opt-in by default until a backup repository and sops password file are configured.
      '';
    };

    repository = lib.mkOption {
      type = lib.types.str;
      default = "";
      description = "Restic repository URL or local path (e.g. s3:..., b2:..., sftp:..., or /mnt/backup/ouros).";
    };

    passwordFile = lib.mkOption {
      type = lib.types.str;
      default = "/run/secrets/restic_backup_password";
      description = "Path to the file containing the Restic repository encryption password.";
    };

    environmentFile = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      description = "Optional path to an environment file supplying backend credentials (e.g. S3/B2 keys).";
    };

    extraPaths = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [];
      description = "Additional filesystem paths to include in the ouros-state Restic backup.";
    };

    onCalendar = lib.mkOption {
      type = lib.types.str;
      default = "daily";
      description = "systemd OnCalendar schedule expression for automated Restic backups.";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = cfg.repository != "";
        message = "mySystem.backups.restic.repository must be non-empty when mySystem.backups.restic.enable = true.";
      }
    ];

    systemd.tmpfiles.rules = [
      "d ${backupStagingDir} 0750 root root -"
    ];

    services.restic.backups.ouros-state =
      {
        repository = cfg.repository;
        passwordFile = cfg.passwordFile;
        initialize = true;
        backupPrepareCommand = "${prepareScript}";
        paths =
          [
            "/var/lib/ai-stack"
            "/var/lib/nixos-system-dashboard"
            "${mcp.repoPath}/.beads"
          ]
          ++ cfg.extraPaths;
        pruneOpts = [
          "--keep-daily 7"
          "--keep-weekly 4"
          "--keep-monthly 6"
        ];
        timerConfig = {
          OnCalendar = cfg.onCalendar;
          Persistent = true;
        };
      }
      // lib.optionalAttrs (cfg.environmentFile != null) {
        environmentFile = cfg.environmentFile;
      };
  };
}
