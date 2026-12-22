# Rootless OCI Container Runtime & Safe-Mount Wrapper
# Adapted from MasterofNull/Hyper-NixOS (container-support + docker-enhanced security policy)
# Hardened for AQ-OS: rootless Podman + strict forbidden-mount enforcement + no-new-privileges.
{ config, lib, pkgs, ... }:

let
  cfg = config.mySystem.aiStack.containerRuntime;

  aqContainerRun = pkgs.writeShellApplication {
    name = "aq-container-run";
    runtimeInputs = with pkgs; [ podman coreutils python3 ];
    text = ''
      set -euo pipefail
      # Validate all bind mounts (-v/--volume/--mount) via Python so flag forms
      # like -v/etc:/x, --volume=/root:/x, and --mount=type=bind,source=/etc cannot bypass policy.
      python3 - "$@" <<'PY'
      import os, sys

      FORBIDDEN_EXACT = {"/"}
      FORBIDDEN_PREFIXES = (
          "/etc",
          "/root",
          "/sys",
          "/proc",
          "/run/secrets",
      )
      HOME_FORBIDDEN = (".ssh", ".aws", ".gnupg", ".config/sops")

      def check_host_path(raw: str) -> None:
          if not raw or "/" not in raw and not raw.startswith("."):
              # Named volume (no slash, not relative path)
              return
          real = os.path.realpath(os.path.expanduser(raw))
          if real in FORBIDDEN_EXACT:
              raise SystemExit(f"aq-container-run: BLOCKED mount of forbidden host path: {real}")
          for pref in FORBIDDEN_PREFIXES:
              if real == pref or real.startswith(pref + "/"):
                  raise SystemExit(f"aq-container-run: BLOCKED mount of forbidden host path: {real}")
          parts = real.strip("/").split("/")
          if len(parts) >= 3 and parts[0] == "home":
              rel = "/".join(parts[2:])
              for hf in HOME_FORBIDDEN:
                  if rel == hf or rel.startswith(hf + "/"):
                      raise SystemExit(f"aq-container-run: BLOCKED mount of secret user path: {real}")

      args = sys.argv[1:]
      i = 0
      while i < len(args):
          a = args[i]
          if a == "--":
              break
          if a in ("-v", "--volume") and i + 1 < len(args):
              spec = args[i + 1]
              if ":" in spec:
                  check_host_path(spec.split(":", 1)[0])
              i += 2
              continue
          if a.startswith("--volume="):
              spec = a.split("=", 1)[1]
              if ":" in spec:
                  check_host_path(spec.split(":", 1)[0])
          elif a.startswith("-v") and len(a) > 2:
              spec = a[2:]
              if ":" in spec:
                  check_host_path(spec.split(":", 1)[0])
          elif a == "--mount" and i + 1 < len(args):
              for kv in args[i + 1].split(","):
                  if kv.startswith(("src=", "source=")):
                      check_host_path(kv.split("=", 1)[1])
              i += 2
              continue
          elif a.startswith("--mount="):
              for kv in a.split("=", 1)[1].split(","):
                  if kv.startswith(("src=", "source=")):
                      check_host_path(kv.split("=", 1)[1])
          elif a in ("--privileged", "--pid=host", "--net=host", "--network=host"):
              raise SystemExit(f"aq-container-run: BLOCKED unsafe flag: {a}")
          i += 1
      PY

      exec podman run \
        --security-opt=no-new-privileges:true \
        --memory="${cfg.defaultMemoryLimit}" \
        --cpus="${cfg.defaultCpuLimit}" \
        "$@"
    '';
  };
in
{
  options.mySystem.aiStack.containerRuntime = {
    enable = lib.mkEnableOption "Rootless Podman OCI container runtime + aq-container-run safe wrapper (adapted from Hyper-NixOS)";

    defaultMemoryLimit = lib.mkOption {
      type = lib.types.str;
      default = "2g";
      description = "Default memory limit enforced by aq-container-run.";
    };

    defaultCpuLimit = lib.mkOption {
      type = lib.types.str;
      default = "2";
      description = "Default CPU limit enforced by aq-container-run.";
    };

    enableIncus = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Enable Incus native Linux system containers alongside rootless Podman.";
    };
  };

  config = lib.mkIf cfg.enable {
    virtualisation.containers.enable = true;
    virtualisation.incus.enable = lib.mkIf cfg.enableIncus (lib.mkDefault true);
    users.users.${config.mySystem.primaryUser}.extraGroups = lib.mkIf cfg.enableIncus [ "incus-admin" ];
    virtualisation.podman = {
      enable = true;
      dockerCompat = lib.mkDefault true;
      defaultNetwork.settings.dns_enabled = lib.mkDefault true;
      autoPrune = {
        enable = lib.mkDefault true;
        dates = lib.mkDefault "weekly";
      };
    };

    environment.systemPackages = with pkgs; [
      buildah
      skopeo
      podman-compose
      aqContainerRun
    ];
  };
}
