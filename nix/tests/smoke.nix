# Boots a minimal node with the timer-stagger module (self-contained: it only
# reads its own options) and asserts the stagger lands in the generated timer.
{pkgs}:
pkgs.testers.runNixOSTest {
  name = "vm-smoke";
  nodes.machine = {...}: {
    imports = [../modules/core/timer-stagger.nix];
    systemd.services.aq-smoke = {
      serviceConfig.ExecStart = "${pkgs.coreutils}/bin/true";
    };
    systemd.timers.aq-smoke = {
      wantedBy = ["timers.target"];
      timerConfig.OnCalendar = "daily";
    };
  };
  testScript = ''
    machine.wait_for_unit("multi-user.target")
    machine.succeed("systemctl cat aq-smoke.timer | grep -q '^RandomizedDelaySec=30min'")
    machine.succeed("systemctl cat aq-smoke.timer | grep -q '^FixedRandomDelay=true'")
  '';
}
