{
  lib,
  config,
  pkgs,
  ...
}: let
  cfg = config.mySystem.security.activeDefense;
in {
  # ---------------------------------------------------------------------------
  # Active Defense & Cyber Deception (Wave 17):
  # - Sandboxed endlessh-go SSH tarpit with Prometheus telemetry
  # - Kernel auditd-monitored honey-token canary vault (/var/lib/aq-canary)
  # All listeners bind to loopback by default; owner explicitly widens bind
  # address if exposing the tarpit on a LAN/WAN interface.
  # ---------------------------------------------------------------------------

  options.mySystem.security.activeDefense = {
    enable = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Enable active defense & cyber deception (SSH tarpit + auditd honey-token canary vault).";
    };

    tarpitBindAddress = lib.mkOption {
      type = lib.types.str;
      default = "127.0.0.1";
      description = "Bind address for the endlessh-go SSH tarpit (loopback by default).";
    };

    tarpitPort = lib.mkOption {
      type = lib.types.port;
      default = 2222;
      description = "TCP port for the endlessh-go SSH tarpit.";
    };

    tarpitMetricsPort = lib.mkOption {
      type = lib.types.port;
      default = 9228;
      description = "Loopback TCP port for endlessh-go Prometheus metrics.";
    };

    tarpitDelayMs = lib.mkOption {
      type = lib.types.ints.positive;
      default = 10000;
      description = "Milliseconds between tarpit SSH banner lines.";
    };

    tarpitMaxClients = lib.mkOption {
      type = lib.types.ints.positive;
      default = 4096;
      description = "Maximum simultaneous trapped SSH clients.";
    };

    canaryDir = lib.mkOption {
      type = lib.types.str;
      default = "/var/lib/aq-canary";
      description = "Directory holding auditd-monitored honey-token decoy files.";
    };
  };

  config = lib.mkIf cfg.enable {
    # Kernel auditd watch on the honey-token canary vault: any read/write/exec/attr
    # access emits an immediate audit event tagged with key `aq_canary_trip`.
    # Ordered after systemd-tmpfiles-setup.service and placed last via lib.mkAfter
    # so a missing canary directory on first boot cannot block earlier audit rules.
    security.auditd.enable = lib.mkDefault true;
    security.audit.enable = lib.mkDefault true;
    security.audit.rules = lib.mkAfter [
      "-w ${cfg.canaryDir} -p rwxa -k aq_canary_trip"
    ];
    systemd.services.audit-rules-nixos = {
      after = ["systemd-tmpfiles-setup.service"];
      wants = ["systemd-tmpfiles-setup.service"];
    };

    # Declarative decoy honey-token vault (clearly marked non-functional decoys).
    # Mode 0755/0644 lets unprivileged processes reach the decoy files and trip
    # the kernel auditd watch rather than getting EACCES on the parent directory.
    systemd.tmpfiles.rules = [
      "d ${cfg.canaryDir} 0755 root root -"
      "f ${cfg.canaryDir}/aws_prod_credentials.decoy 0644 root root - [default]\\n# CANARY-DECOY-DO-NOT-USE\\naws_access_key_id = DECOY_CANARY_KEY_000000\\n"
      "f ${cfg.canaryDir}/stripe_live_key.decoy 0644 root root - # CANARY-DECOY-DO-NOT-USE\\nSTRIPE_DECOY_TOKEN=decoy_canary_placeholder_0000\\n"
      "f ${cfg.canaryDir}/env_production.decoy 0644 root root - # CANARY-DECOY-DO-NOT-USE\\nDATABASE_URL=postgres://decoy:canary@127.0.0.1:5432/decoy\\n"
    ];

    # Sandboxed endlessh-go SSH tarpit with Prometheus metrics on loopback
    systemd.services.ai-ssh-tarpit = {
      description = "Sandboxed endlessh-go SSH tarpit with Prometheus telemetry";
      wantedBy = ["multi-user.target"];
      after = ["network.target"];
      serviceConfig = {
        Type = "simple";
        DynamicUser = true;
        ExecStart = lib.concatStringsSep " " [
          "${pkgs.endlessh-go}/bin/endlessh-go"
          "-host ${cfg.tarpitBindAddress}"
          "-port ${toString cfg.tarpitPort}"
          "-interval_ms ${toString cfg.tarpitDelayMs}"
          "-max_clients ${toString cfg.tarpitMaxClients}"
          "-enable_prometheus"
          "-prometheus_host 127.0.0.1"
          "-prometheus_port ${toString cfg.tarpitMetricsPort}"
          "-logtostderr"
        ];
        Restart = "on-failure";
        RestartSec = "5s";
        # Defense-in-depth systemd sandboxing
        NoNewPrivileges = true;
        ProtectSystem = "strict";
        ProtectHome = true;
        PrivateTmp = true;
        PrivateDevices = true;
        ProtectKernelTunables = true;
        ProtectKernelModules = true;
        ProtectControlGroups = true;
        RestrictNamespaces = true;
        RestrictRealtime = true;
        LockPersonality = true;
        CapabilityBoundingSet = "";
        AmbientCapabilities = "";
        MemoryMax = "128M";
      };
    };

    # Automated Active Defense Monitor: polls SSH tarpit metrics, auditd
    # aq_canary_trip events, and CrowdSec bans every 30s; publishes Dashboard
    # status JSON and writes alerts into its own root-owned state directory.
    # Runs as root (required for ausearch /var/log/audit and cscli /etc/crowdsec)
    # with ProtectHome=true, ProtectSystem=strict, and immutable Nix-store-only
    # Python imports so user-writable checkouts can never execute as root.
    systemd.services.ai-active-defense-monitor = let
      storeLibDir = pkgs.runCommand "aq-active-defense-lib" {} ''
        mkdir -p "$out"
        cp ${../../../scripts/ai/lib/attention_queue.py} "$out/attention_queue.py"
        cp ${../../../scripts/ai/lib/nats_events.py} "$out/nats_events.py"
      '';
    in {
      description = "Active Defense sensor monitor (tarpit + auditd canary + CrowdSec -> Dashboard)";
      after = ["ai-ssh-tarpit.service" "auditd.service"];
      path = [pkgs.audit pkgs.crowdsec pkgs.systemd pkgs.python3];
      environment = {
        AQ_LIB_DIR = "${storeLibDir}";
        ATTENTION_QUEUE_DIR = "/var/lib/aq-active-defense/attention";
        AQ_TARPIT_METRICS_URL = "http://127.0.0.1:${toString cfg.tarpitMetricsPort}/metrics";
        AQ_CANARY_DIR = cfg.canaryDir;
        AQ_ACTIVE_DEFENSE_STATE_DIR = "/var/lib/aq-active-defense";
      };
      serviceConfig = {
        Type = "oneshot";
        StateDirectory = "aq-active-defense";
        StateDirectoryMode = "0755";
        ExecStart = "${pkgs.python3}/bin/python3 ${../../../scripts/security/aq-active-defense-monitor.py}";
        NoNewPrivileges = true;
        ProtectSystem = "strict";
        ProtectHome = true;
        PrivateTmp = true;
        PrivateDevices = true;
        ProtectKernelTunables = true;
        ProtectKernelModules = true;
        ProtectControlGroups = true;
        RestrictNamespaces = true;
        RestrictRealtime = true;
        LockPersonality = true;
        MemoryMax = "128M";
      };
    };

    # Unprivileged alert forwarder: copies pending alerts from the root collector's
    # read-only StateDirectory into the operator's repo attention queue without
    # ever letting root touch user-writable directories. Tracks forwarded alert
    # keys in a local state file so operator-resolved alerts are never re-created.
    systemd.services.ai-active-defense-alert-forwarder = let
      primaryUser = config.mySystem.primaryUser;
      repoDir = config.mySystem.mcpServers.repoPath or "/home/${primaryUser}/Documents/NixOS-Dev-Quick-Deploy";
      storeLibDir = pkgs.runCommand "aq-active-defense-forwarder-lib" {} ''
        mkdir -p "$out"
        cp ${../../../scripts/ai/lib/attention_queue.py} "$out/attention_queue.py"
      '';
      forwarderScript = pkgs.writeScript "aq-active-defense-forwarder.py" ''
        #!${pkgs.python3}/bin/python3
        import json, os, sys
        from pathlib import Path
        sys.path.insert(0, os.environ["AQ_LIB_DIR"])
        import attention_queue as aq
        src = Path(os.environ.get("AQ_SOURCE_ATTENTION_FILE", "/var/lib/aq-active-defense/attention/ATTENTION.json"))
        if not src.exists():
            sys.exit(0)
        data = json.loads(src.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("alerts"), list):
            items = data["alerts"]
        elif isinstance(data, list):
            items = data
        else:
            print("[active-defense-forwarder] unexpected ATTENTION.json shape: " + type(data).__name__, file=sys.stderr)
            sys.exit(1)
        state_path = Path(os.environ["ATTENTION_QUEUE_DIR"]) / ".active-defense-forwarded.json"
        seen = set()
        if state_path.is_file():
            try:
                loaded = json.loads(state_path.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    seen = set(str(x) for x in loaded)
            except Exception:
                seen = set()
        changed = False
        for item in items:
            if not isinstance(item, dict) or item.get("status", "pending") != "pending":
                continue
            token = str(item.get("id", "")) + ":" + str(item.get("updated_at") or item.get("created_at") or item.get("ts") or "")
            if token in seen:
                continue
            aq.push(
                source=str(item.get("source") or "ai-active-defense-monitor"),
                severity=str(item.get("severity") or "high"),
                autonomy_boundary=str(item.get("autonomy_boundary") or "human_gate"),
                title=str(item.get("title") or "Active Defense alert")[:80],
                detail=str(item.get("detail") or ""),
                proposed_action=str(item.get("proposed_action") or ""),
                payload=item.get("payload") if isinstance(item.get("payload"), dict) else {},
                dedup_key=str(item.get("dedup_key") or ""),
                why=str(item.get("why") or ""),
                next_step=str(item.get("next_step") or ""),
                command=str(item.get("command") or ""),
            )
            seen.add(token)
            changed = True
        if changed:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(json.dumps(sorted(seen)[-500:], indent=2) + "\n", encoding="utf-8")
      '';
    in {
      description = "Unprivileged Active Defense alert forwarder (/var/lib/aq-active-defense -> repo attention queue)";
      after = ["ai-active-defense-monitor.service"];
      environment = {
        AQ_LIB_DIR = "${storeLibDir}";
        ATTENTION_QUEUE_DIR = "${repoDir}/.agents/attention";
      };
      serviceConfig = {
        Type = "oneshot";
        User = primaryUser;
        ExecStart = "${forwarderScript}";
        NoNewPrivileges = true;
        PrivateTmp = true;
        MemoryMax = "64M";
      };
    };

    systemd.paths.ai-active-defense-alert-forwarder = {
      description = "Watch /var/lib/aq-active-defense/attention/ATTENTION.json for new alerts";
      wantedBy = ["multi-user.target"];
      pathConfig = {
        PathChanged = "/var/lib/aq-active-defense/attention/ATTENTION.json";
        Unit = "ai-active-defense-alert-forwarder.service";
      };
    };

    systemd.timers.ai-active-defense-monitor = {
      description = "Periodic Active Defense monitor (every 30s)";
      wantedBy = ["timers.target"];
      timerConfig = {
        OnActiveSec = "5s";
        OnUnitActiveSec = "30s";
        AccuracySec = "5s";
        RandomizedDelaySec = lib.mkForce "0s";
      };
    };
  };
}
