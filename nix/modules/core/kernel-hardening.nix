# Kernel hardening knobs selected per flake variant (mySystem.security.*).
# Defaults suit the agent-dev workstation; a computer-lab variant can choose
# `unprivilegedUserNamespaces = "restrict"` without changing this module.
{
  lib,
  config,
  ...
}: let
  sec = config.mySystem.security;
  cells = config.mySystem.aiStack.executionCellRunner.enable or false;
in {
  config = lib.mkMerge [
    (lib.mkIf sec.kernelHardening.enable {
      boot.kernel.sysctl = {
        "kernel.kptr_restrict" = lib.mkOverride 900 2;
        "kernel.dmesg_restrict" = lib.mkOverride 900 1;
        # Hardening sysctls ported from MasterofNull/Hyper-NixOS (compatible with
        # bubblewrap execution cells and rootless Podman user namespaces).
        "kernel.kexec_load_disabled" = lib.mkDefault 1;
        "kernel.randomize_va_space" = lib.mkDefault 2;
        "kernel.yama.ptrace_scope" = lib.mkDefault 1;
        "vm.unprivileged_userfaultfd" = lib.mkDefault 0;
        "fs.protected_hardlinks" = lib.mkDefault 1;
        "fs.protected_symlinks" = lib.mkDefault 1;
        "fs.protected_fifos" = lib.mkDefault 2;
        "fs.protected_regular" = lib.mkDefault 2;
      };
    })
    (lib.mkIf (sec.unprivilegedUserNamespaces == "restrict") {
      security.allowUserNamespaces = false;
      assertions = [
        {
          assertion = !cells;
          message = "mySystem.security.unprivilegedUserNamespaces = \"restrict\" disables user namespaces, which mySystem.aiStack.executionCellRunner (bubblewrap cells) requires.";
        }
      ];
    })
  ];
}
