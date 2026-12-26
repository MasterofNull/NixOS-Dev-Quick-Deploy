{
  lib,
  config,
  pkgs,
  ...
}: let
  linux74 = pkgs.linux_latest.override {
    argsOverride = {
      version = "7.4";
      modDirVersion = "7.4.0";
      src = pkgs.fetchgit {
        url = "https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git";
        rev = "87b69755cfd30f028f8f8822a7f1ea88036f7d88";
        hash = "sha256-rtoKXWwzS0pGB7WWTVugHdR+Jg78olI8S15EK4oiJdA=";
        fetchSubmodules = false;
        name = "source";
      };
      extraMeta.branch = "7.4";
    };
  };
in {
  imports =
    [
      ../../modules/hardware/bluetooth-hid-stability.nix
      ../../modules/hardware/device-firmware-workbench.nix
      ../../modules/hardware/system-maintenance-health.nix
    ]
    ++ lib.optionals (builtins.pathExists ./facts.nix) [./facts.nix]
    ++ lib.optionals (builtins.pathExists ./hardware-configuration.nix) [./hardware-configuration.nix];

  # ── Host-Specific Configuration ───────────────────────────────────────────────
  # Shared ai-dev and workstation-class behavior now lives in
  # nix/modules/profiles/ai-dev.nix and
  # nix/modules/host-classes/p14s-amd-ai-workstation.nix.
  # Keep only machine-specific overrides here.

  # Use the unified host SOPS bundle for CrowdSec rather than a separate secret
  # path. The secret is decrypted by mySystem.secrets into /run/secrets/*.
  mySystem.security.crowdsec = {
    enable = lib.mkForce true;
    enableFirewallBouncer = lib.mkForce true;
    apiKeyFile =
      lib.mkForce "/run/secrets/${config.mySystem.secrets.names.crowdsecBouncerApiKey}";
  };

  # Pin the workstation to the current kernel/hardening posture explicitly so
  # the install/rebuild/switch workflow keeps these choices visible at host
  # level instead of only inheriting them implicitly from the ai-dev profile.
  mySystem.kernel.track = lib.mkForce "latest-stable";
  boot.kernelPackages = lib.mkForce (pkgs.linuxPackagesFor linux74);
  mySystem.kernel.hardening = {
    enable = lib.mkForce true;
    level = lib.mkForce "maximum";
    mitigations = {
      spectre = lib.mkForce true;
      meltdown = lib.mkForce true;
      mds = lib.mkForce true;
      srso = lib.mkForce true;
    };
  };

  # Declarative zone: an imperative /etc/localtime left timedatectl's Timezone
  # empty, and cosmic-greeter logged "Failed to parse timezone" every tick.
  time.timeZone = "America/Los_Angeles";

  # ── Feature toggles tracked in git (owner 2026-11-19: everything ON at next rebuild) ──
  # These used to live only in the gitignored deploy-options.local.nix, which a pure flake
  # build (git tree) never sees, so they silently did not apply. Non-secret booleans belong
  # here; the local file stays for secrets wiring and per-machine overrides only.
  # mkDefault so deploy-options.local.nix (when built --impure) can still override.
  mySystem.roles.agenticToolchain.enable = lib.mkDefault true;
  # Dead-man auto-revert sweep timer. Arms nothing by itself; reverts only an activation
  # explicitly armed with `aq-activation-guard arm`. REVERT: false. Plain assignment (not
  # mkDefault): ai-dev.nix sets this to mkDefault false, and two mkDefaults conflict.
  mySystem.aiStack.activationAutoRevert.enable = true;
  # aq-oncalld: local-only incident intake (journal -> triage -> claim). No external sends.
  # REVERT: false.
  services.aiOncalld.enable = lib.mkDefault true;
  # auditd with a narrowed watch list: postgres/redis data dirs are left out because -p rwxa
  # on them logs every DB file read (churn). REVERT: false.
  mySystem.logging.audit.enable = lib.mkDefault true;
  mySystem.logging.audit.watchPaths = lib.mkDefault ["/var/lib/aidb" "/srv/patient-data"];
  mySystem.hardware.firmwareWorkbench.enable = true;
  mySystem.hardware.maintenanceHealth.enable = true;

  # Private factory CI runner for the owner ouroboros repository (docs/agent-guides/factory-ci-runner.md).
  # Left FALSE: the owner flips it on in the same cycle the sops key factory-runner-ouroboros is
  # added to the encrypted secrets file; enabled earlier it fails setupSecrets at activation.
  aq.factory.runner.enable = lib.mkDefault false;
  aq.factory.runner.instances.ouroboros = {
    url = "https://github.com/MasterofNull/ouroboros";
    tokenFile = "/run/secrets/factory-runner-ouroboros";
  };
}
