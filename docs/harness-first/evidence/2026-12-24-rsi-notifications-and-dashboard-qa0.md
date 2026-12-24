# Harness-First Evidence: RSI HUD Notification Reload Noise Filter, Desktop Tap & Dashboard QA 0 Fixes

## Objective
Resolve live RSI incidents (`0722664d`, `a6fcb614`) and `command-center-dashboard-api` `aq-qa 0` failures (`0.10.28`, `0.10.40`, `0.10.51`–`0.10.54`) at their root causes:
1. Filter harmless `nixos-rebuild switch` reload warnings (`dbus-broker-launch: Ignoring duplicate name` and `gnome-keyring-daemon: already registered`) in `scripts/system/ouros-quickshell-telemetry` while preserving all real alerts (`health-spider`, `sudo`, `systemd`, security).
2. Raise notification history caps (`NOTIFICATIONS_MAX_ITEMS=250`, `NOTIFICATIONS_MAX_DISMISSED=500`) and add passive D-Bus eavesdropper `scripts/system/ouros-notification-tap` (`systemd.user.services.ouros-notification-tap`) so desktop `org.freedesktop.Notifications.Notify` popups persist to `~/.local/state/ouros/notifications-history.json` without claiming the bus name, serialized via `fcntl.flock` + `0600` atomic writes.
3. Add `cryptography` to `dashboardPython` and `"/dev/shm"` to `ReadWritePaths` in `nix/modules/services/command-center-dashboard.nix`, and update `command-center-dashboard-api` AppArmor rules in `nix/modules/services/mcp-servers.nix` to `/dev/shm/ r,`, `owner /dev/shm/** rwk,`, and `owner /dev/shm/sem.* rwlk,` (granting `link(2)` for glibc `sem_open` without weakening `ProtectSystem` or `NoNewPrivileges`).
4. Replace hardcoded `href="http://127.0.0.1:3000"` on `#obsEmbedOpenExternal` in `dashboard.html` with `href="#"` (dynamically set by `assets/dashboard.js`) so QA `0.10.40` (`test-dashboard-program-progress.py --static-only`) passes without weakening assertions.

## Workflow/Session IDs
- Branch: `fix/rsi-notifications-and-dashboard-qa0`
- PR: `#1028`
- Author lane: `gemini`
- Independent reviewer lane: `claude` (`claude-20261224-102139-pbl12f`, `claude-20261224-103203-earhes`, `claude-20261224-103329-0ghdf9`)

## Delegation Decision
- Implemented in isolated worktree `/tmp/wt-rsi-notifications-and-qa-fixes` branched from `origin/main` (Rules 17/18/20); independently reviewed by Claude (`delegate-to-claude --role review --model-tier balanced`) across initial and post-fix passes.

## Commands Executed
- `python3 -m py_compile scripts/system/ouros-quickshell-telemetry scripts/system/ouros-notification-tap scripts/testing/test-hud-notification-noise-filter.py`
- `python3 scripts/testing/test-hud-notification-noise-filter.py`
- `python3 scripts/testing/test-dashboard-program-progress.py --static-only`
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`
- `bash scripts/governance/tier0.d/check-activation-manifest.sh`
- `bash scripts/governance/tier0.d/check-suspend-resume-contract.sh`
- `scripts/testing/check-harness-first-static-gates.sh`
- `nix fmt -- --fail-on-change`
- `nix eval --raw "path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath"`

## Validation Evidence
- `test-hud-notification-noise-filter.py`: 12/12 OK — covers reload noise filtering, alert preservation (`health-spider`, `sudo`, `systemd`, `aq-active-defense`), 250/500 caps, idle-stream immediate persistence on top-level `int32`, multiline bodies containing `error:`/`signal`/`method call`, and trailing-backslash bodies.
- `test-dashboard-program-progress.py --static-only`: 33/33 OK (including `test_tracker_is_self_contained_except_same_origin_api` and `test_malformed_shallow_probe_fails_closed`).
- `check-ci-test-coverage.sh`: PASS (940 tests: 852 declared, 88 exempt).
- `check-activation-manifest.sh` & `check-suspend-resume-contract.sh`: PASS with `ouros-notification-tap` registered.
- `check-harness-first-static-gates.sh`: PASS.
- `nix fmt -- --fail-on-change` & `nix eval` (`hyperd-ai-dev` toplevel drvPath): PASS.

## Rollback Plan
- `git revert` of the squash commit cleanly reverts the telemetry filter, removes `ouros-notification-tap` and its user unit/manifest entries, restores `command-center-dashboard.nix`, `mcp-servers.nix`, and `dashboard.html`, and removes the new unit test.

## Residual Risk
- Low: `ouros-notification-tap` parses `dbus-monitor` text output; a multiline body line ending in a literal `"` can truncate the body (title and subsequent notifications remain intact). Live `notify-send` end-to-end verification and `command-center-dashboard-api` `aq-qa 0` live verification will run after the next `nixos-rebuild switch`.

## Hint Feedback
- `config/harness-first-policy.json` required evidence sections applied and verified via `scripts/testing/check-harness-first-static-gates.sh`.
