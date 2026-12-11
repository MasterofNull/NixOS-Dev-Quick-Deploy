---
name: nixos-deployment
description: "Run or dry-run the flake-first nixos-quick-deploy.sh (fresh bootstrap or update): host/profile, preflight-only, build-only, boot vs switch, recovery mode; switch/sudo steps are owner acts. Use when asked to deploy, bootstrap or update this NixOS host. (Module authoring is nixos-system; post-deploy checks are ai-stack-qa.)"
---

# NixOS Deployment (nixos-quick-deploy.sh v5)

Rewritten 2026-12-09 from the real `./nixos-quick-deploy.sh --help` (v5.0.0). The older phase-resume flags (`--start-from-phase`, `--reset-state`, `--resume`), state.json handling, Ollama/MindsDB/Open WebUI content and the `ai-servicectl` helper no longer exist and are not documented here.

## When to use
- Fresh bootstrap of a minimal NixOS host, or an update/upgrade of an already deployed host.
- Validating that a flake change would deploy (dry-build/preflight) without activating it.
- For routine "bring this machine to exactly origin/main" use `scripts/maintenance/aq-deploy-current` (`--dry-run`, `--rev <sha>`) instead; it wraps pull, preflight, switch, home-manager and live QA.

## Owner acts (never run these yourself)
Switching, booting, sudo and systemctl are owner acts. Print the exact command and wait. Examples:
```bash
./nixos-quick-deploy.sh --host <host> --profile ai-dev            # full deploy (switch)
./nixos-quick-deploy.sh --host <host> --boot                      # stage next boot generation, no live switch
scripts/maintenance/aq-deploy-current                              # deploy exactly origin/main, then verify
```
Do not start a rebuild during DB jobs. Close the IDE before a rebuild.

## Agent-safe commands (no sudo, no activation)
```bash
./nixos-quick-deploy.sh --help
./nixos-quick-deploy.sh --version             # 5.0.0
./nixos-quick-deploy.sh --list-phases         # 11 phase scripts: phase-01..08 plus three phase-09 variants
./nixos-quick-deploy.sh --self-check          # validates function wiring/order, exits without sudo/build/switch
./nixos-quick-deploy.sh --analyze-only        # readiness analysis, then exit
./nixos-quick-deploy.sh --preflight-only      # mandatory dry-build validation loop, then exit
./nixos-quick-deploy.sh --build-only          # dry-build/home build instead of switch
```

## Options (from --help)
- Targets: `--host NAME`, `--user NAME`, `--profile ai-dev|gaming|minimal` (default ai-dev), `--nixos-target NAME`, `--home-target NAME`, `--flake-ref REF` (default `path:<repo-root>`).
- Mode: `--update-lock` (refresh flake.lock first; read release notes for every moved input, see Dependency Hygiene), `--boot`, `--build-only`, `--skip-system-switch`, `--skip-home-switch`, `--recovery-mode`, `--allow-prev-fsck-fail`.
- Preflight: `--preflight-only`, `--skip-pre-deploy-dry-run` and `--skip-pre-deploy-home-dry-run` (emergency only), `--preflight-loop-max-passes N`, `--preflight-loop-retry-seconds N`, `--enable-preflight-auto-remediation`, `--skip-readiness-check`, `--skip-roadmap-verification`.
- Session: `--allow-gui-switch`, `--no-gui-fallback`, `--skip-health-check`, `--skip-discovery`, `--skip-flatpak-sync`, `--skip-model-selection`, `--skip-ai-secrets-bootstrap` / `--ai-secrets-bootstrap` / `--force-ai-secrets-bootstrap`.
- Destructive/optional: `--phase0-disko` (partitions disks), `--enroll-secureboot-keys`.
- Generated files: `--restore-generated-files`, `--persist-generated-files`; `--post-flight-mode declarative|inline|both` (default declarative, triggers the ai-post-deploy-converge service).
- Environment overrides (defaults in `--help`): `ENFORCE_PRE_DEPLOY_DRY_RUN`, `PRE_DEPLOY_LOOP_MAX_PASSES`, `ACTIVATION_MEMORY_RELIEF_UNITS`, `POST_FLIGHT_MODE`, `MIN_ACTIVATION_MEM_AVAILABLE_MB`.

There is no phase-resume: a failed run is re-run from the start (preflight is idempotent). Check the script output and `journalctl` rather than a state file.

## After a deploy
1. Health: `scripts/health/system-health-check.sh --detailed` (exit 0 and "Declarative health check passed.").
2. Stack QA: `aq-qa 0` (see `ai-stack-qa`).
3. Verify the running revision equals HEAD and is not `-dirty` (`aq-deploy-current` does this).
4. Port/option changes live in `nix/modules/core/options.nix`; never hardcode ports in scripts.

## References
- Entry point: `nixos-quick-deploy.sh`; phases under `phases/`; wrapper `scripts/maintenance/aq-deploy-current`.
- Related skills: `nixos-system` (Nix module authoring), `ai-stack-qa` (verification), `system-recovery` (failing service after a deploy).
