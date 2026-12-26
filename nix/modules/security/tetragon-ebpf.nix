{
  config,
  lib,
  pkgs,
  ...
}: let
  cfg = config.mySystem.security.tetragon;

  matchActionLines =
    if cfg.enforceMode == "enforce"
    then "            - action: Post\n            - action: Sigkill"
    else "            - action: Post";

  enforceBinaryScope =
    if cfg.enforceMode == "enforce"
    then
      "          matchBinaries:\n"
      + "            - operator: \"In\"\n"
      + "              values:\n"
      + lib.concatMapStrings (bin: "                - \"${bin}\"\n") cfg.enforceBinaries
    else "";

  tracingPolicyYaml = ''
    apiVersion: cilium.io/v1alpha1
    kind: TracingPolicy
    metadata:
      name: ouros-agent-containment
    spec:
      kprobes:
        - call: "security_file_open"
          syscall: false
          args:
            - index: 0
              type: "file"
          selectors:
            - matchArgs:
                - index: 0
                  operator: "Prefix"
                  values:
                    - "/run/secrets"
                    - "/etc/shadow"
    ${enforceBinaryScope}          matchActions:
    ${matchActionLines}
            - matchArgs:
                - index: 0
                  operator: "Prefix"
                  values:
                    - "/home/"
                - index: 0
                  operator: "Postfix"
                  values:
                    - "/.ssh"
                    - "/.ssh/id_rsa"
                    - "/.ssh/id_ed25519"
                    - "/.ssh/id_ecdsa"
                    - "/.ssh/config"
                    - "/.ssh/authorized_keys"
    ${enforceBinaryScope}          matchActions:
    ${matchActionLines}
  '';
in {
  options.mySystem.security.tetragon = {
    enable = lib.mkEnableOption "Cilium Tetragon eBPF runtime containment for agent workloads";

    enforceMode = lib.mkOption {
      type = lib.types.enum ["audit" "enforce"];
      default = "audit";
      description = ''
        Runtime policy enforcement mode for the ouros-agent-containment TracingPolicy.
        - audit: emit eBPF audit events (Post) without terminating processes.
        - enforce: emit audit events and terminate offending processes (Sigkill).
      '';
    };

    enforceBinaries = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [];
      description = ''
        Explicit list of resolved binary paths (e.g. /nix/store/.../bin/agent) to scope
        Sigkill enforcement to when enforceMode = "enforce". Required non-empty in enforce
        mode so system daemons (sshd, sudo, login, systemd) are never terminated.
      '';
    };

    package = lib.mkOption {
      type = lib.types.package;
      default = pkgs.tetragon;
      defaultText = lib.literalExpression "pkgs.tetragon";
      description = "Cilium Tetragon package providing the tetragon eBPF daemon.";
    };

    policyDir = lib.mkOption {
      type = lib.types.str;
      default = "/etc/tetragon/tetragon.tp.d";
      description = "Directory containing declarative Tetragon TracingPolicy YAML files.";
    };

    exportFile = lib.mkOption {
      type = lib.types.str;
      default = "/var/log/tetragon/tetragon.log";
      description = "Path where Tetragon writes JSON eBPF event exports.";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = cfg.enforceMode != "enforce" || cfg.enforceBinaries != [];
        message = "mySystem.security.tetragon.enforceBinaries must be non-empty when enforceMode = \"enforce\" to prevent terminating system daemons.";
      }
    ];

    environment.systemPackages = [cfg.package];

    environment.etc."tetragon/tetragon.tp.d/ouros-agent-containment.yaml" = {
      mode = "0640";
      text = tracingPolicyYaml;
    };

    systemd.tmpfiles.rules = [
      "d /var/log/tetragon 0750 root root -"
      "d /var/run/tetragon 0755 root root -"
    ];

    systemd.services.tetragon = {
      description = "Cilium Tetragon eBPF Runtime Security & Agent Containment";
      wantedBy = ["multi-user.target"];
      after = ["network.target" "local-fs.target"];
      serviceConfig = {
        Type = "simple";
        ExecStart = "${lib.getExe cfg.package} --tracing-policy-dir ${cfg.policyDir} --export-filename ${cfg.exportFile}";
        Restart = "on-failure";
        RestartSec = "5s";
        CapabilityBoundingSet =
          [
            "CAP_BPF"
            "CAP_PERFMON"
            "CAP_SYS_ADMIN"
            "CAP_SYS_RESOURCE"
            "CAP_DAC_READ_SEARCH"
          ]
          ++ lib.optionals (cfg.enforceMode == "enforce") ["CAP_KILL"];
        NoNewPrivileges = true;
        PrivateTmp = true;
      };
    };
  };
}
