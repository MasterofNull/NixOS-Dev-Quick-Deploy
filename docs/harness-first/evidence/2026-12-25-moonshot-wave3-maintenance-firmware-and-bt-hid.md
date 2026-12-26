# Evidence: Moonshot Wave 3, Maintenance/Firmware Workbench, Dashboard PG DSN & RAGAS Hotfixes, and Bluetooth HID/BLE Coexistence

- **Date:** 2026-12-25
- **Task ID:** HF-20261225-MOONSHOT-WAVE3-MAINT
- **Branch:** `feat/moonshot-wave3-and-maintenance`
- **Base:** `origin/main` (`e8f7d2750`)
- **Rule 23 Scope:** Real production callers, live-verified CLIs, dashboard route & UI strip, declarative NixOS hardware/service modules, and passing unit/guard suites (zero decorative code).

## Objective

Deliver Moonshot Wave 3 capabilities, unified hardware/firmware/maintenance health tooling, and live-discovered dashboard/Bluetooth reliability fixes onto `main`:
1. **Moonshot 3.1 (Positive Momentum & Golden Patterns):** Add `GET /api/momentum/golden` (`dashboard/backend/api/routes/momentum.py`, wired in `main.py`) and the Command Center Positive Momentum strip (`dashboard.html`, `assets/dashboard.js`) surfacing 7-day shipped wins, local inference/MTP metrics (with honest `null` fallback and `source` labeling), bandit local share, and kernel LSM containment tier.
2. **Moonshot 3.2 (Ambient Local Voice Cockpit):** Add opt-in `nix/modules/services/voice-cockpit.nix` (`mySystem.aiStack.voiceCockpit`, default off) and `scripts/ai/aq-voice` CLI for local whisper.cpp transcription and safe read-only voice intent routing.
3. **Moonshot 3.3 (Automated Red-Team Self-Play & Containment Drill):** Add `scripts/security/aq-redteam-drill` exercising OPA autonomy-tier policy gates, bubblewrap (`bwrap`) containment, hybrid-coordinator auth boundaries, and secret-leak hygiene scoring.
4. **Moonshot 3.4 (Empirical MTP Draft-Depth & KV-Cache Autotuner):** Add `scripts/ai/aq-mtp-autotune` reading `config/model-registry.json`, live `llama-server` metrics, and `/proc` RSS/swap to recommend deterministic `specDraftNMax` / `kvCacheType` settings.
5. **Moonshot 3.5 (Open Firmware & Device-Longevity Workbench):** Add `nix/modules/hardware/device-firmware-workbench.nix` (`mySystem.hardware.firmwareWorkbench`, enabled on `hyperd`) and `scripts/system/aq-firmware` CLI for LVFS/fwupd inventory, urgency auditing, and safe firmware workflow guidance.
6. **Unified System Maintenance Health:** Add `nix/modules/hardware/system-maintenance-health.nix` (`mySystem.hardware.maintenanceHealth`, enabled on `hyperd`) and `scripts/system/aq-maint-brief` CLI delivering an 8-layer scored maintenance digest.
7. **Live-Discovered Hotfixes:**
   - Fix `InvalidPasswordError` in `dashboard/backend/api/routes/aistack.py` by injecting the PostgreSQL password from `POSTGRES_PASSWORD_FILE` / secret file into the PRSI DSN.
   - Fix `ragas-faithfulness` semantic probe in `scripts/ai/aq-health-spider`.
   - Harden Realtek RTL8852AE Bluetooth HID & BLE coexistence in `nix/modules/hardware/bluetooth-hid-stability.nix` (`input.conf` `IdleTimeout=0`/`UserspaceHID=true`, BLE `[LE]` connection intervals, and `rtw89_core disable_ps_mode=y`).

## Scope

- **In Scope:**
  - `dashboard/backend/api/main.py`, `dashboard/backend/api/routes/{aistack,momentum}.py`, `dashboard.html`, `assets/dashboard.js`
  - `nix/hosts/hyperd/default.nix`, `nix/modules/core/ouros-branding.nix`, `nix/modules/services/{default,voice-cockpit}.nix`
  - `nix/modules/hardware/{bluetooth-hid-stability,device-firmware-workbench,system-maintenance-health}.nix`
  - `scripts/ai/{aq-health-spider,aq-mtp-autotune,aq-voice}`, `scripts/security/aq-redteam-drill`, `scripts/system/{aq-firmware,aq-maint-brief}`
  - `scripts/testing/test-{contextual-bandit-router,dashboard-pg-dsn-and-ragas,device-firmware-workbench,momentum-api,mtp-autotune,redteam-drill,system-maintenance-health,voice-cockpit}.py`
  - `config/{ci-checks,package-count-baseline}.json`
- **Out of Scope:** Destructive firmware flashing (`fwupdmgr update` remains owner-gated), running `sudo`/`nixos-rebuild switch` from agent lanes, or weakening any Tier-0/contracts gate.

## Workflow/Session IDs

- **Worktree:** `/tmp/wt-wave3-final-preboot`
- **Branch:** `feat/moonshot-wave3-and-maintenance`
- **Base Commit:** `e8f7d2750` (`origin/main`)
- **Date:** 2026-12-25

## Delegation Decision

Wave 3 modules, CLIs, and hotfixes were built in isolated worktrees and consolidated into `/tmp/wt-wave3-final-preboot`. Independent peer review is executed by the Claude reviewer lane (`scripts/ai/delegate-to-claude --role reviewer`) with receipt published to `review-receipts` (Rule 18 lane independence).

## Changes

| Commit | Summary |
|---|---|
| `0d4418aae` | Moonshot 3.1 Positive Momentum & Golden Patterns API (`/api/momentum/golden`) + Command Center strip + `test-momentum-api.py`. |
| `2f77ad2a4` | Moonshot 3.2 opt-in local voice cockpit NixOS module (`voice-cockpit.nix`) + `aq-voice` CLI + `test-voice-cockpit.py`. |
| `29dac5e48` | Moonshot 3.3 automated red-team self-play & containment drill (`aq-redteam-drill`) + `test-redteam-drill.py`. |
| `5f9810462` | Moonshot 3.4 empirical MTP draft-depth & KV-cache autotuner (`aq-mtp-autotune`) + `test-mtp-autotune.py`. |
| `8ab63b534` | Moonshot 3.5 open firmware & device-longevity workbench (`device-firmware-workbench.nix`, `aq-firmware`) + `test-device-firmware-workbench.py`. |
| `19668dd03` | Unified system maintenance health module (`system-maintenance-health.nix`) + `aq-maint-brief` + `test-system-maintenance-health.py`. |
| `f6dc1b588` | Fix Dashboard `aistack.py` PRSI PostgreSQL DSN password injection (`InvalidPasswordError`), `aq-health-spider` `ragas-faithfulness` probe, and BT HID stability (`test-dashboard-pg-dsn-and-ragas.py`). |
| `655b18fb6` | Wire Wave 3 NixOS modules in `hyperd/default.nix`, add BLE `[LE]` & `rtw89_core disable_ps_mode=y` coexistence tuning, package CLIs in `ouros-branding.nix`, update `package-count-baseline.json`, and fix `test-contextual-bandit-router.py`. |

## Commands Executed

```bash
python3 scripts/testing/test-momentum-api.py
python3 scripts/testing/test-voice-cockpit.py
python3 scripts/testing/test-redteam-drill.py
python3 scripts/testing/test-mtp-autotune.py
python3 scripts/testing/test-device-firmware-workbench.py
python3 scripts/testing/test-system-maintenance-health.py
python3 scripts/testing/test-dashboard-pg-dsn-and-ragas.py
python3 scripts/testing/test-dashboard-no-false-values.py
python3 scripts/testing/test-dashboard-onclick-exports.py
AI_STRICT_ENV=false python3 scripts/testing/test-module-catalog.py -v
AI_STRICT_ENV=false python3 scripts/testing/test-aqos-install-execution.py -v
harness-contracts --root /tmp/wt-wave3-final-preboot contracts --base-ref origin/main
harness-contracts --root /tmp/wt-wave3-final-preboot boundaries
bash scripts/governance/tier0.d/check-activation-manifest.sh
bash scripts/testing/check-package-count-drift.sh
AI_STRICT_ENV=false python3 scripts/governance/check-python-types.py --staged
bash scripts/testing/check-harness-first-pr-evidence-gate.sh
```

## Validation Evidence

- **Unit & Guard Test Suites (PASS):**
  - `test-momentum-api.py`: 4/4 OK
  - `test-voice-cockpit.py`: 5/5 OK
  - `test-redteam-drill.py`: 5/5 OK (includes installed store-layout & zero-file skip test)
  - `test-mtp-autotune.py`: 6/6 OK
  - `test-device-firmware-workbench.py`: 4/4 OK
  - `test-system-maintenance-health.py`: 9/9 OK (includes unavailable `flake.lock` action test)
  - `test-dashboard-pg-dsn-and-ragas.py`: 9/9 OK
  - `test-dashboard-no-false-values.py` & `test-dashboard-onclick-exports.py`: PASS
  - `test-module-catalog.py` (11/11) & `test-aqos-install-execution.py` (9/9): PASS
- **Live Host Verification Proofs:**
  - `aq-redteam-drill`: **100.0/100** live Defense Score across containment & policy checks.
  - `aq-mtp-autotune`: **77.0%** live MTP draft acceptance rate with **0.0 MiB** `VmSwap` on `llama-server`.
  - `aq-firmware`: enumerated **16 LVFS devices** and flagged **2 high-urgency ThinkPad firmware updates** read-only.
  - `aq-maint-brief`: **90/100** live unified system maintenance health digest.
  - Dashboard `aistack.py`: PRSI PostgreSQL DSN password injection eliminates `InvalidPasswordError`.
  - `aq-health-spider`: `ragas-faithfulness` probe fixed and verified.
  - Bluetooth HID / BLE coexistence: `input.conf` + BLE `[LE]` parameters + `rtw89_core disable_ps_mode=y` wired declaratively and pre-built into NixOS closure.
- **Static & Governance Gates:**
  - `harness-contracts contracts` & `boundaries`: PASS (`# contract: D20` and `# contract: D01` boundary annotations verified).
  - `check-activation-manifest.sh`: 55 entries, 0 fail.
  - `check-package-count-drift.sh`: PASS.
  - `check-python-types.py --staged`: PASS.
  - `check-harness-first-pr-evidence-gate.sh`: PASS.

## Rollback Plan

- **Before merge:** Reset or abandon `feat/moonshot-wave3-and-maintenance`; no host state was mutated.
- **After merge:** `git revert -m 1 <merge-commit-sha>` reverts all Wave 3, maintenance, firmware, dashboard, and Bluetooth changes cleanly; host rollback via `sudo nixos-rebuild switch --rollback`.
- **Blast Radius:** Scoped to opt-in `mySystem.aiStack.voiceCockpit`, `hyperd`-enabled `mySystem.hardware.firmwareWorkbench` & `mySystem.hardware.maintenanceHealth`, read-only diagnostic CLIs, `/api/momentum/golden`, PRSI PG DSN secret-file resolution, `ragas-faithfulness` probe, and declarative Realtek BT/Wi-Fi modprobe/BlueZ parameters.

## Security & Wiring Attestation

- **OWASP & Containment:** Zero hardcoded secrets or tokens (`POSTGRES_PASSWORD_FILE` resolved from runtime secret path); `aq-voice` routes read-only intents only; `aq-firmware` is strictly non-destructive/read-only without explicit owner execution; `aq-redteam-drill` validates containment invariants fail-closed.
- **Contracts & Boundaries:** `spec_from_file_location(` hooks carry `# contract: D20` and coordinator HTTP probes carry `# contract: D01`.
- **Rule 23 Active Wiring:** All 6 new CLIs are packaged in `ouros-branding.nix`, all 7 new test suites are registered in `config/ci-checks.json`, and `/api/momentum/golden` is wired in `dashboard/backend/api/main.py` + `assets/dashboard.js`.

## Residual Risk

Low: `mySystem.aiStack.voiceCockpit` is opt-in (disabled by default); `mySystem.hardware.firmwareWorkbench` and `mySystem.hardware.maintenanceHealth` run read-only observers (`aq-firmware`, `aq-maint-brief`); Bluetooth HID/BLE coexistence tuning only takes effect after owner-approved `sudo nixos-rebuild boot` and reboot.

## Follow-ups

- Owner executes `sudo nixos-rebuild boot --flake /home/hyperd/Documents/NixOS-Dev-Quick-Deploy#hyperd-ai-dev` using the pre-built `main` NixOS closure and reboots to activate Bluetooth HID/BLE + `rtw89_core disable_ps_mode=y`.
- Owner reviews the 2 high-urgency ThinkPad LVFS firmware updates reported by `aq-firmware` during a planned maintenance window.

## Hint Feedback

- Running `harness-contracts boundaries` and `test-dashboard-no-false-values.py` locally prior to PR creation caught D20/K1 boundary annotations and 3 dashboard placeholder literals before the first CI push.
