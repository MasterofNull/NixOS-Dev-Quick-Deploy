# Evidence: RSI HUD Notification Reload Noise Filter & Dashboard `aq-qa 0` Fixes

- **Date:** 2026-12-24
- **Branch:** `fix/rsi-notifications-and-dashboard-qa0`
- **RSI Incidents:** `0722664d`, `a6fcb614`, dashboard-api `aq-qa 0` failures (`0.10.28`, `0.10.40`, `0.10.51`–`0.10.54`)

## Root Causes & Fixes

1. **HUD Notification Reload Spam, Retention Cap & Desktop Popup Tap (`scripts/system/ouros-quickshell-telemetry`, `scripts/system/ouros-notification-tap`, `nix/modules/core/ouros-branding.nix`, `nix/home/base.nix`):**
   - **Root cause:** (a) Every `nixos-rebuild switch` causes `dbus-broker-launch` to log 20+ harmless `"Ignoring duplicate name '...' in service file '/nix/store/..."` warnings and `gnome-keyring-daemon` to log `"asked to register item /org/freedesktop/secrets/..., but it's already registered"`, flooding the Quickshell HUD Notifications History; (b) `NOTIFICATIONS_MAX_ITEMS` was capped at `50` (`dismissed_ids` at `200`), allowing bursts to evict real alerts; (c) desktop popups sent over `org.freedesktop.Notifications.Notify` (e.g. `notify-send` and app toasts) were never persisted to `~/.local/state/ouros/notifications-history.json` because telemetry only scraped `aq-alerts` and `journalctl --user`.
   - **Fix:** Added `_is_benign_journal_notification(source, msg)` with source-scoped regex patterns for those two reload warnings (preserving all real `dbus-broker-launch`/`gnome-keyring-daemon` errors and never filtering `health-spider`, `sudo`, `systemd`, or security alerts) in both `_collect_journal_notifications()` and `_load_notifications_state()`. Raised `NOTIFICATIONS_MAX_ITEMS` to `250` and `NOTIFICATIONS_MAX_DISMISSED` to `500`. Added passive D-Bus eavesdropper `scripts/system/ouros-notification-tap` (`dbus-monitor --session "eavesdrop=true,type='method_call',interface='org.freedesktop.Notifications',member='Notify'"`, never claiming `org.freedesktop.Notifications`), packaged it in `nix/modules/core/ouros-branding.nix`, and enabled `systemd.user.services.ouros-notification-tap` in `nix/home/base.nix`.
   - **Test:** Added `scripts/testing/test-hud-notification-noise-filter.py` (covering noise filtering, 250/500 caps, and `dbus-monitor` `Notify` stream parsing into `notifications-history.json`) and registered it in `config/ci-checks.json`.

2. **Dashboard `aq-qa 0` `ModuleNotFoundError: No module named 'cryptography'` (`0.10.51`–`0.10.54`) & `_multiprocessing.SemLock: PermissionError` (`0.10.28`):**
   - **Root cause:** `dashboardPython` in `nix/modules/services/command-center-dashboard.nix` omitted `cryptography`, and `ProtectSystem = "strict"` without `"/dev/shm"` in `ReadWritePaths` combined with the narrow `/dev/shm/sem.* rwk,` AppArmor rule in `nix/modules/services/mcp-servers.nix` prevented glibc `sem_open` / Python `multiprocessing.SemLock` from creating temporary semaphore files in `/dev/shm/`.
   - **Fix:** Added `cryptography` to `dashboardPython`, added `"/dev/shm"` to `ReadWritePaths`, and widened the AppArmor rule in `command-center-dashboard-api` to `/dev/shm/ rw,` + `/dev/shm/** rwk,` without weakening `ProtectSystem` or `NoNewPrivileges`.

3. **QA `0.10.40` (`test-dashboard-program-progress.py --static-only`):**
   - **Root cause:** `test_malformed_shallow_probe_fails_closed` passes, while `StaticContractTests.test_tracker_is_self_contained_except_same_origin_api` failed because `dashboard.html:5248` contained a hardcoded `href="http://127.0.0.1:3000"` on `#obsEmbedOpenExternal` (which `assets/dashboard.js` overwrites dynamically via `switchObsEmbeddedTarget()`).
   - **Fix:** Changed `#obsEmbedOpenExternal` default attribute in `dashboard.html` to `href="#"` (matching `src="about:blank"` on `#obsEmbeddedFrame`), keeping all test assertions intact.

## Verification

- `python3 scripts/testing/test-hud-notification-noise-filter.py` — PASS
- `python3 scripts/testing/test-dashboard-program-progress.py --static-only` — PASS
- `python3 -m py_compile scripts/system/ouros-quickshell-telemetry scripts/testing/test-hud-notification-noise-filter.py` — PASS
- `scripts/governance/tier0.d/check-ci-test-coverage.sh` — PASS
- `nix fmt -- --fail-on-change` — PASS
- `nix eval --raw "path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath"` — PASS
