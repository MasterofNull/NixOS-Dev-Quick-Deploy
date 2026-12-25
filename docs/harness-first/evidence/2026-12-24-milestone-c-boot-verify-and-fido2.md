# Milestone C — Atomic A/B Boot-Verified `ouros-update` & Cryptographic FIDO2/Ed25519 Owner Sign-Off

- **Date:** 2026-12-24
- **Branch:** `feat/milestone-c-boot-verify-and-fido2`
- **Author lane:** `gemini`

## Objective
Deliver post-boot generation health verification (`ouros-update --boot-verify` + `ouros-boot-verify` systemd unit with rollback alerting) and fail-closed OpenSSH FIDO2/Ed25519 cryptographic owner sign-off (`aq-owner-sign` + replay-protected `dev_tracker.record_owner_acceptance`).

## What Changed

1. **Atomic A/B Boot-Verified Update (`scripts/system/ouros-update` `--boot-verify`):**
   - Added opt-in `--boot-verify` mode that stages the next generation via `nixos-rebuild boot --flake ...` (no live switch, no unattended reboot), writes `/var/lib/ouros-boot-verify/pending.json` (`previous_system`, `target_system`, `flake_target`, `rollback_command`, `created_at`), displays `nvd diff`, and prints exact `bootctl list` / `bootctl set-oneshot` / `systemctl reboot` / rollback commands.
2. **Post-Boot Verification Daemon (`scripts/system/ouros-boot-verify` + `nix/modules/core/ouros-branding.nix`):**
   - Zero-overhead no-op exit `0` on normal boots when `pending.json` is absent.
   - When `pending.json` exists, probes core stack health (`dashboard /api/health`, `hybrid-coordinator /health`, `llama-cpp /health`, or optional `ouros-vet --skip-browser --json`).
   - Transitions atomically to `verified.json` (`status: "healthy"`) on PASS, or `failed.json` (`status: "failed"`) + `high` alert in `aq-alerts` (`attention_queue`) + NATS `ouros.events.alert.high` CloudEvent carrying the exact rollback command on FAIL.
   - Declared declaratively as `systemd.services.ouros-boot-verify` (`Type=oneshot`, `Restart=no`, `After=multi-user.target command-center-dashboard-api.service ai-hybrid-coordinator.service llama-cpp.service`) with `systemd.tmpfiles.rules` for `/var/lib/ouros-boot-verify`.
3. **Cryptographic FIDO2 / Ed25519 Owner Sign-Off (`scripts/security/aq-owner-sign` + `scripts/ai/lib/dev_tracker.py`):**
   - Built strictly on upstream OpenSSH `ssh-keygen -Y sign` / `ssh-keygen -Y find-principals` / `ssh-keygen -Y verify` supporting hardware FIDO2 (`sk-ssh-ed25519@openssh.com`, `sk-ecdsa-sha2-nistp256@openssh.com`) and standard `ssh-ed25519` keys (zero bespoke crypto).
   - Fail-closed verification on missing/empty/tampered payload, wrong namespace, or untrusted signer.
   - Wired `verify_owner_signature()` into `dev_tracker.record_owner_acceptance()` and `aq-dev-tracker accept --sig-file` to attach verified `sig_sha256` and `signer_key_type` metadata.
4. **Tests & Contracts:**
   - Added `scripts/testing/test-boot-verify-and-owner-sign.py` and registered in `config/ci-checks.json` (`tests-misc-a-c`).
   - Updated `config/activation-manifest.json` and `config/suspend-resume-workloads.json`.

## Verification

- Unit + real-crypto integration tests: `python3 scripts/testing/test-boot-verify-and-owner-sign.py`
- Live host verification against running dashboard (`:8889`), hybrid-coordinator (`:8003`), llama-cpp (`:8080`) using temp state dir, plus real `ssh-keygen -t ed25519` + `aq-owner-sign sign/verify/tamper-reject`.
- Static gates: `nix fmt -- --fail-on-change`, `check-ci-test-coverage.sh`, `check-consumer-sync.sh`, `check-activation-manifest.sh`, `check-suspend-resume-contract.sh`, `python3 -m py_compile`, `nix eval`.
