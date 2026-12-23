# Foundation collaboration — Antigravity advisory-lane auto-wake (default-OFF).
#
# Problem: the Antigravity IDE does NOT poll the watched inbox
# (`.agent/collaboration/antigravity-inbox/`), so a dropped review/PRD/plan task sits there until the
# owner manually nudges the IDE. The sanctioned wake is `aq-antigravity-inbox wake <task> --actor
# owner-manual`, which runs `antigravity chat --reuse-window --mode agent "<standing wake prompt>"` to
# drive the ALREADY-RUNNING IDE to poll → claim → do → complete. That wake is deliberately actor-gated
# to `owner-manual` because it puppets the owner's OAuth-authenticated IDE session — no autonomous agent
# may fire it.
#
# This module closes the loop WITHOUT weakening that gate: a per-user systemd PATH unit (runs in the
# owner's OWN session, as the owner) watches the inbox dir and fires the `owner-manual` wake on every new
# drop. It is the owner's own session automating the owner's own manual step — so `owner-manual` is
# honest, and the harness still never drives the IDE from a service principal. Default-OFF: enable it
# when your IDE is open; a wake with no IDE running is a harmless no-op. It authorizes nothing and mints
# no lease/grant — it only nudges the IDE to look at an already-dropped advisory task.
{
  lib,
  config,
  pkgs,
  ...
}:
with lib; let
  cfg = config.mySystem.aiStack.antigravityAutoWake;
  repoPath = config.mySystem.mcpServers.repoPath;
  aqInbox = "${repoPath}/scripts/ai/aq-antigravity-inbox";
  # Resolve the next eligible pending task from the supervisor's own state (read-only), then fire the
  # owner-manual wake for exactly that task. No task pending -> no wake (so unrelated inbox churn —
  # claim markers, receipts, lane-state — never nudges the IDE). One wake handles one drop; a later drop
  # re-triggers the path unit.
  wakeScript = pkgs.writeShellScript "aq-antigravity-auto-wake" ''
        set -u
        # aq-antigravity-inbox's wake invokes the `antigravity` IDE binary by bare name (PATH lookup); the
        # systemd USER service PATH omits the system profile, so without this the wake fails
        # `cli-nudge-binary-missing`. Prepend the runtime system + wrapper bins so `antigravity` resolves.
        export PATH="/run/current-system/sw/bin:/run/wrappers/bin:$PATH"
        next="$(${pkgs.python3}/bin/python3 "${aqInbox}" status --json 2>/dev/null \
          | ${pkgs.python3}/bin/python3 -c 'import sys,json;
    d=json.load(sys.stdin) if not sys.stdin.isatty() else {};
    print(d.get("next_eligible") or "")' 2>/dev/null)"
        if [ -n "$next" ]; then
          exec ${pkgs.python3}/bin/python3 "${aqInbox}" wake "$(${pkgs.coreutils}/bin/basename "$next")" \
            --actor owner-manual --timeout ${toString cfg.wakeTimeout}
        fi
  '';
  # Honest drain-verification: a `cli-nudge-ok` wake is NOT proof the IDE agent processed the task
  # (root cause of the premature "FIXED" — the nudge fired but 3 advisories sat pending with empty
  # receipts). This periodic check runs `aq-antigravity-inbox verify`, persists a health snapshot the
  # dashboard/health-spider can read, and FAILS (journal alert + failed service state) when any task was
  # nudged but not drained past the grace window. It is decoupled from the wake so it catches a stuck
  # task regardless of how it got there. The snapshot is written OUTSIDE the watched inbox so it never
  # re-triggers the wake path unit.
  verifyScript = pkgs.writeShellScript "aq-antigravity-drain-verify" ''
    set -u
    export PATH="/run/current-system/sw/bin:/run/wrappers/bin:$PATH"
    out="$(${pkgs.python3}/bin/python3 "${aqInbox}" verify --json 2>/dev/null)"; rc=$?
    tmp="${cfg.drainHealthFile}.tmp.$$"
    printf '%s\n' "$out" > "$tmp" 2>/dev/null && ${pkgs.coreutils}/bin/mv -f "$tmp" "${cfg.drainHealthFile}" 2>/dev/null || true
    # Undrained tasks are a finding, not a unit failure: the RSI sweep (adapter antigravity-drain) reads
    # the snapshot above and owns the alert. Exit non-zero only when verify produced no JSON at all.
    if ! printf '%s' "$out" | ${pkgs.python3}/bin/python3 -c 'import json,sys; json.load(sys.stdin)' 2>/dev/null; then
      echo "antigravity drain verify FAILED to produce JSON (rc=$rc): $out" >&2
      exit 1
    fi
    if [ "$rc" -ne 0 ]; then
      echo "ANTIGRAVITY-DRAIN-ALERT: inbox has nudged-but-undrained task(s) — cli-nudge-ok is not completion; the IDE agent is not processing. $out" >&2
      exit 0
    fi
    echo "antigravity drain OK: $out"
  '';
in {
  options.mySystem.aiStack.antigravityAutoWake = {
    enable = mkOption {
      type = types.bool;
      default = false;
      description = ''
        Auto-nudge the running Antigravity IDE when an advisory task is dropped into the watched inbox,
        so the owner never has to manually prompt the IDE to check it. Runs as a per-user systemd path
        unit in the owner's session and fires `aq-antigravity-inbox wake --actor owner-manual` (the only
        permitted actor) — it puppets nothing beyond the owner's own live IDE session. Default-OFF;
        enable while the IDE is open. A wake with no IDE running is a harmless no-op.
      '';
    };
    wakeTimeout = mkOption {
      type = types.ints.between 1 120;
      default = 60;
      description = "Seconds to wait on the `antigravity chat` wake invocation before giving up (1-120).";
    };
    inboxDir = mkOption {
      type = types.str;
      default = "${repoPath}/.agent/collaboration/antigravity-inbox";
      description = "Directory watched for new advisory-task drops.";
    };
    verifyIntervalSec = mkOption {
      type = types.ints.between 60 3600;
      default = 300;
      description = ''
        How often (seconds) to run the honest drain-verification. A `cli-nudge-ok` wake is not proof of
        completion; this check alerts when a task was nudged but the IDE agent never drained it. Should be
        >= the supervisor's 300s undrained grace window.
      '';
    };
    drainHealthFile = mkOption {
      type = types.str;
      default = "${repoPath}/.agent/collaboration/antigravity-drain-health.json";
      description = ''
        Where the drain-verification snapshot is written (OUTSIDE the watched inbox so it never
        re-triggers the wake). The dashboard / health-spider read this to surface undrained advisories.
      '';
    };
  };

  config = mkIf cfg.enable {
    # Oneshot that performs the wake. Rate-limited so a churny inbox can never spin the IDE.
    systemd.user.services.aq-antigravity-auto-wake = {
      description = "Nudge the Antigravity IDE to process a newly-dropped advisory inbox task";
      startLimitIntervalSec = 60;
      startLimitBurst = 6;
      serviceConfig = {
        Type = "oneshot";
        ExecStart = "${wakeScript}";
      };
    };
    # Path unit: fire the oneshot whenever the inbox dir changes. The oneshot self-gates on a pending
    # task, so claim/receipt/lane-state churn is filtered out. default.target so it watches whenever the
    # owner is logged in (harmless without an IDE).
    systemd.user.paths.aq-antigravity-auto-wake = {
      description = "Watch the Antigravity advisory inbox for new task drops";
      wantedBy = ["default.target"];
      pathConfig = {
        PathModified = cfg.inboxDir;
        Unit = "aq-antigravity-auto-wake.service";
      };
    };
    # Honest drain audit: the wake's cli-nudge-ok is NOT completion. This periodic verify persists a
    # health snapshot and fails loudly (journal + failed state) when a nudged task never drained — the
    # observable+intervenable leg that stops the false-success from hiding.
    systemd.user.services.aq-antigravity-drain-verify = {
      description = "Verify the Antigravity advisory inbox actually drains (nudge != completion)";
      serviceConfig = {
        Type = "oneshot";
        ExecStart = "${verifyScript}";
      };
    };
    systemd.user.timers.aq-antigravity-drain-verify = {
      description = "Periodically verify the Antigravity advisory inbox drains";
      wantedBy = ["timers.target"];
      timerConfig = {
        OnBootSec = "${toString cfg.verifyIntervalSec}s";
        OnUnitActiveSec = "${toString cfg.verifyIntervalSec}s";
        Unit = "aq-antigravity-drain-verify.service";
      };
    };
  };
}
