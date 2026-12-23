# Rootless OCI Container Runtime & Safe-Mount Wrapper
# Adapted from MasterofNull/Hyper-NixOS (container-support + docker-enhanced security policy)
# Hardened for AQ-OS: rootless Podman + strict forbidden-mount enforcement + no-new-privileges.
{
  config,
  lib,
  pkgs,
  ...
}: let
  cfg = config.mySystem.aiStack.containerRuntime;

  aqContainerRun = pkgs.writeShellApplication {
    name = "aq-container-run";
    runtimeInputs = with pkgs; [podman coreutils python3];
    text = ''
      set -euo pipefail
      # Fail-closed container policy: narrow allowlist of safe mount roots + block all
      # host-escape flags (--privileged, --cap-add, --device, --security-opt, host namespaces).
      python3 - "$@" <<'PY'
      import os, sys

      CWD = os.path.realpath(os.getcwd())
      HOME = os.path.realpath(os.path.expanduser("~"))
      # Only allow mounts strictly inside /tmp, /var/tmp, /workspace, or CWD (never HOME root or system dirs)
      ALLOWED_ROOTS = ["/tmp", "/var/tmp", "/workspace"]
      if CWD != "/" and CWD != HOME and not CWD.startswith(("/etc", "/root", "/sys", "/proc", "/run/secrets")):
          ALLOWED_ROOTS.append(CWD)

      HOME_FORBIDDEN = (".ssh", ".aws", ".gnupg", ".config/sops")
      BLOCKED_FLAG_PREFIXES = (
          "--privileged",
          "--cap-add",
          "--device",
          "--security-opt",
          "--userns",
          "--pid=",
          "--uts=",
          "--ipc=",
          "--cgroupns=",
          "--net=",
          "--network=",
          "--volume-driver",
          "--volumes-from",
          "--mount-host",
      )
      BLOCKED_FLAGS_EXACT = {
          "--privileged", "--cap-add", "--device", "--security-opt",
          "--userns", "--pid", "--uts", "--ipc", "--cgroupns",
          "--net", "--network", "--volumes-from",
      }

      def check_host_path(raw: str) -> None:
          if not raw or ("/" not in raw and not raw.startswith(".")):
              return
          real = os.path.realpath(os.path.expanduser(raw))
          # Block secret subtrees under any /home/<user> or ancestor directories containing them
          parts = real.strip("/").split("/")
          if real == "/" or (len(parts) <= 2 and parts[0] == "home"):
              raise SystemExit(f"aq-container-run: BLOCKED mount of broad/home root path: {real}")
          if len(parts) >= 3 and parts[0] == "home":
              rel = "/".join(parts[2:])
              for hf in HOME_FORBIDDEN:
                  if rel == hf or rel.startswith(hf + "/"):
                      raise SystemExit(f"aq-container-run: BLOCKED mount of secret user path: {real}")
          if not any(real == r or real.startswith(r + "/") for r in ALLOWED_ROOTS):
              raise SystemExit(
                  f"aq-container-run: BLOCKED mount outside allowed roots ({', '.join(ALLOWED_ROOTS)}): {real}"
              )

      args = sys.argv[1:]
      i = 0
      while i < len(args):
          a = args[i]
          if a == "--":
              break
          if a in BLOCKED_FLAGS_EXACT or any(a.startswith(p) for p in BLOCKED_FLAG_PREFIXES):
              raise SystemExit(f"aq-container-run: BLOCKED unsafe container flag: {a}")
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
          i += 1
      PY

      exec podman run \
        --security-opt=no-new-privileges:true \
        --memory="${cfg.defaultMemoryLimit}" \
        --cpus="${cfg.defaultCpuLimit}" \
        "$@"
    '';
  };
in {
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
    users.users.${config.mySystem.primaryUser}.extraGroups = lib.mkIf cfg.enableIncus ["incus-admin"];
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
