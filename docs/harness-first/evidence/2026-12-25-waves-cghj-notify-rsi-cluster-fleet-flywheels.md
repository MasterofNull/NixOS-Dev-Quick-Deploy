# Evidence: Waves C, G, H, J — PM/Availability Perf, Notify-RSI Monitor & SandboxProvider, Cluster Mesh & Batch Brief, Fleet Installer/GitOps & OPA-Gated Flywheels

- **Date:** 2026-12-25
- **Task ID:** HF-20261225-WAVES-CGHJ
- **Branch:** `feat/sota-waves-cghj-notify-rsi-cluster-fleet-flywheels`
- **Base:** `origin/main` (`b0e39b87c`)
- **Rule 23 Scope:** Real production modules, CLIs, systemd timer/oneshot wiring, dashboard cache optimization, per-model Rule 18 availability tracking, and unit/live regression suites (zero decorative code, zero stubs).

## Objective

Deliver and validate 4 production wave commits spanning Waves C1/C2, C3, G1/G2, and H2/H3/J2, already switched and verified live on `hyperd` (`/nix/store/qi96k0w6jyhz5fwl39sm8yh1impph0dz-nixos-system-hyperd-26.11.20261220.1fbe61b`):
1. **Wave C1/C2 (`0cc78e76d` — PM mtime+HEAD Cache & Per-Model Rule 18 Availability):** Upgrade `GET /api/pm/progress` cache in `dashboard/backend/api/routes/pm.py` from a fixed 15s TTL to a 300s ceiling validated by a `<2ms` `(git_head_sha, max_tracker_mtime_ns, tracker_count)` fingerprint across `.agents/plans/*/tracker.json` and `.git/HEAD` (supporting worktree gitdir pointers); strengthen `scripts/ai/lib/model_availability.py` to normalize and track cooldown/quota/availability state strictly per concrete `(provider, model_id)` canonical key.
2. **Wave C3 (`b9f51db49` — Notify-RSI Watch Monitor & Pluggable SandboxProvider):** Add continuous system notification-to-RSI feedback monitor `scripts/ai/aq-notify-rsi-watch` wired via idle systemd oneshot/timer (`ai-notify-rsi-watch.service`/`.timer`, 10-minute cadence, `Nice=19`, `CPUSchedulingPolicy=idle`) and packaged in `ouros-branding.nix`, plus pluggable `SandboxProvider` (`--provider bwrap|microvm`, fail-closed `rc=127` when microvm/firecracker is absent) in `scripts/security/aq-bwrap-sandbox`.
3. **Wave G1/G2 (`cbb42dfa0` — Opt-In Cluster Mesh Module & `--by-wave` Batch Owner Brief):** Add declarative opt-in `nix/modules/services/cluster-mesh.nix` (`mySystem.cluster.enable`, `tailscale.enable`, `remoteGpuNodes` emitting `/etc/ouros/cluster-gpu-nodes.json`, `nixBuildMachines` wiring `nix.buildMachines` + `nix.distributedBuilds`), and upgrade `scripts/ai/lib/owner_brief.py` + `scripts/ai/aq-owner-brief` with `--by-wave` wave-grouped release bundles and copy-pasteable `aq-owner-sign` batch commands.
4. **Wave H2/H3/J2 (`792521967` — Remote Fleet Installer, Fleet GitOps Module & OPA-Gated Flywheels):** Add `scripts/deploy/aq-install-remote` safe dry-run 2-step `nixos-facter` + `nixos-anywhere`/`disko` planner (refuses destructive execution unless both `--execute` and `--confirm-wipe` are passed), opt-in `nix/modules/services/fleet-gitops.nix` (`mySystem.fleet.atticCache` + `mySystem.fleet.cominGitOps` emitting `/etc/ouros/fleet-gitops.json` bound to `ouros-boot-verify` rollback), and `scripts/ai/aq-flywheels` pure-stdlib CLI for the 5 Pillar-13 idle-priority Temporal flywheels with live Temporal `:7233` reachability checks and fail-closed `aq-autonomy` OPA gate enforcement.

## Scope

- **In Scope:**
  - `dashboard/backend/api/routes/pm.py`
  - `scripts/ai/lib/model_availability.py`, `scripts/ai/lib/owner_brief.py`
  - `scripts/ai/aq-notify-rsi-watch`, `scripts/ai/aq-owner-brief`, `scripts/ai/aq-flywheels`
  - `scripts/deploy/aq-install-remote`, `scripts/security/aq-bwrap-sandbox`
  - `nix/modules/core/ouros-branding.nix`, `nix/modules/core/timer-stagger.nix`, `nix/modules/roles/ai-stack.nix`
  - `nix/modules/services/cluster-mesh.nix`, `nix/modules/services/fleet-gitops.nix`, `nix/modules/services/default.nix`
  - `config/activation-manifest.json`, `config/ci-checks.json`
  - Regression suites: `scripts/testing/test-pm-mtime-cache-and-per-model-avail.py`, `scripts/testing/test-notify-rsi-watch-and-sandbox.py`, `scripts/testing/test-cluster-mesh-and-batch-brief.py`, `scripts/testing/test-fleet-installer-and-flywheels.py`
  - This evidence artifact: `docs/harness-first/evidence/2026-12-25-waves-cghj-notify-rsi-cluster-fleet-flywheels.md`
- **Out of Scope:** Unrelated Wave A/B/E/F/G3/H1/J1 changes (already merged to `main`); destructive remote host provisioning; imperative runtime mutations outside NixOS declarations.

## Workflow/Session IDs

- **Staging & Land Worktree:** `/tmp/wt-waveCGHJ-live-staging`
- **Source Slice Worktrees:**
  - `/tmp/wt-waveC12-coord-perf-model-avail`
  - `/tmp/wt-waveC3-notify-rsi-sandbox`
  - `/tmp/wt-waveG12-cluster-and-batch-signoff`
  - `/tmp/wt-waveHJ2-fleet-installer-flywheels`
- **Live Switched Closure:** `/nix/store/qi96k0w6jyhz5fwl39sm8yh1impph0dz-nixos-system-hyperd-26.11.20261220.1fbe61b`
- **Branch:** `feat/sota-waves-cghj-notify-rsi-cluster-fleet-flywheels`
- **Base Commit:** `b0e39b87c` (`origin/main`)
- **Date:** 2026-12-25

## Delegation Decision

All 4 wave slices (C1/C2, C3, G1/G2, H2/H3/J2) were implemented in isolated per-wave worktrees, integrated into `/tmp/wt-waveCGHJ-live-staging`, switched live on `hyperd` under Owner Prototype-First SOP, and validated with `ouros-vet` 6/6 PASS. Independent code review is executed via `scripts/ai/delegate-to-claude --role reviewer` (Rule 18 lane independence) and bound to the final PR head SHA via `aq-review-receipt` before squash-merge.

## Changes

| Wave | Commit SHA | Summary |
|---|---|---|
| C1/C2 | `0cc78e76d` | Upgrade `/api/pm/progress` cache to 300s mtime+HEAD fingerprint invalidation (`<2ms`) and enforce strict per-`(provider, model_id)` Rule 18 availability tracking in `model_availability.py` + `test-pm-mtime-cache-and-per-model-avail.py`. |
| C3 | `b9f51db49` | Add `aq-notify-rsi-watch` notification/alert/journalctl monitor wired to 10-minute idle `ai-notify-rsi-watch.timer`/`.service`, plus pluggable `SandboxProvider` (`bwrap|microvm` fail-closed) in `aq-bwrap-sandbox` + `test-notify-rsi-watch-and-sandbox.py`. |
| G1/G2 | `cbb42dfa0` | Add opt-in `nix/modules/services/cluster-mesh.nix` (Tailscale, remote GPU nodes manifest, Nix distributed buildMachines) and `--by-wave` batch sign-off support in `owner_brief.py` / `aq-owner-brief` + `test-cluster-mesh-and-batch-brief.py`. |
| H2/H3/J2 | `792521967` | Add `aq-install-remote` dry-run fleet installer planner, opt-in `nix/modules/services/fleet-gitops.nix` (Attic cache + Comin GitOps), and OPA-gated `aq-flywheels` 5-flywheel Temporal CLI + `test-fleet-installer-and-flywheels.py`. |

## Commands Executed

```bash
# Governance & Manifest Gates (in /tmp/wt-waveCGHJ-live-staging)
bash scripts/testing/check-harness-first-pr-evidence-gate.sh
bash scripts/governance/tier0.d/check-activation-manifest.sh
bash scripts/testing/check-package-count-drift.sh

# Slice Unit & Policy Regression Suites
for t in \
  scripts/testing/test-pm-mtime-cache-and-per-model-avail.py \
  scripts/testing/test-notify-rsi-watch-and-sandbox.py \
  scripts/testing/test-cluster-mesh-and-batch-brief.py \
  scripts/testing/test-fleet-installer-and-flywheels.py; do
  AI_STRICT_ENV=false python3 "$t"
done
```

## Validation Evidence

### Live Host Verification (`hyperd`, switched closure `/nix/store/qi96k0w6jyhz5fwl39sm8yh1impph0dz-nixos-system-hyperd-26.11.20261220.1fbe61b`)
- `ouros-vet`: **6/6 PASS** (`max VmSwap=0.00 GiB`, `11/11` dashboard tabs clean).
- Wave C1/C2: `_compute_progress_fingerprint()` measured at `<2ms` (`1.596ms` across 32 `tracker.json` files); `model_availability.py` isolates cooldowns per `(provider, model_id)`.
- Wave C3: `ai-notify-rsi-watch.timer` active on `hyperd`; `aq-notify-rsi-watch` packaged in `ouros-branding.nix`; `aq-bwrap-sandbox --provider microvm` fails closed (`rc=127`) when microvm/firecracker is absent.
- Wave G1/G2: `cluster-mesh.nix` opt-in (`enable = false` default) verified via `nix eval extendModules` on `hyperd-ai-dev` and `alejandra --check`; `aq-owner-brief --by-wave` preserves 100% backward compatibility with `test-owner-brief.py`.
- Wave H2/H3/J2: `aq-install-remote` and `aq-flywheels` packaged in `ouros-branding.nix`; `fleet-gitops.nix` opt-in (`enable = false` default); `aq-flywheels` enforces fail-closed `aq-autonomy` OPA gate and live Temporal `:7233` reachability checks.

### Pre-Push Local Gate & Unit Suite Verification
- `test-pm-mtime-cache-and-per-model-avail.py`: **PASS (4/4)**.
- `test-notify-rsi-watch-and-sandbox.py`: **PASS (3/3)**.
- `test-cluster-mesh-and-batch-brief.py`: **PASS (5/5)**.
- `test-fleet-installer-and-flywheels.py`: **PASS**.
- `check-harness-first-pr-evidence-gate.sh`: **PASS**.
- `check-activation-manifest.sh`: **PASS**.
- `check-package-count-drift.sh`: **PASS**.

## Rollback Plan

- **Before merge:** Close PR or drop branch `feat/sota-waves-cghj-notify-rsi-cluster-fleet-flywheels`; roll back host generation via `sudo nixos-rebuild switch --rollback`.
- **After merge:** `git revert -m 1 <merge-commit-sha>` cleanly reverts all 4 wave commits without destructive state or schema migration.
- **Blast Radius:** Bounded to `dashboard/backend/api/routes/pm.py` cache invalidation, `model_availability.py` key normalization, `aq-notify-rsi-watch` + idle systemd timer, `aq-bwrap-sandbox` provider dispatch, opt-in NixOS modules (`cluster-mesh.nix`, `fleet-gitops.nix`, both default `enable = false`), `aq-owner-brief --by-wave`, `aq-install-remote`, and `aq-flywheels`.

## Security & Wiring Attestation

- **OWASP / Fail-Closed Controls:** `aq-install-remote` refuses destructive execution unless both `--execute` and `--confirm-wipe` are explicitly provided and rejects leading-dash SSH targets; `aq-bwrap-sandbox --provider microvm` fails closed (`rc=127`) when hypervisor binaries are absent and hardens symlinked `/run/secrets` worktree validation; `aq-flywheels` enforces fail-closed `aq-autonomy` OPA policy checks (`check-gate --enforce`); `aq-notify-rsi-watch` deduplicates via persistent SHA-256 cursor and filters benign noise without dropping real `/tmp` runtime failures; zero hardcoded secrets (service endpoints read env overrides with SSOT defaults).
- **Rule 23 Active Wiring:** `aq-notify-rsi-watch` is actively wired to `ai-notify-rsi-watch.timer` (active on `hyperd`), `pm.py` serves live `/api/pm/progress` traffic, `model_availability.py` preserves backward compatibility with existing lane callers while providing the canonical per-`(provider, model_id)` API for wrapper callers, `aq-owner-brief --by-wave` extends the live operator brief CLI, and `aq-install-remote` / `aq-flywheels` are packaged in `ouros-branding.nix` and registered in `config/activation-manifest.json` and `config/ci-checks.json`. `cluster-mesh.nix` and `fleet-gitops.nix` are explicitly opt-in (`enable = false` default) pending multi-node fleet provisioning.

## Residual Risk

Low: all 4 wave commits have already been built, switched, and verified live on `hyperd` (`ouros-vet` 6/6 PASS, `max VmSwap=0.00 GiB`, `11/11` dashboard tabs clean, `ai-notify-rsi-watch.timer` active). Opt-in NixOS modules (`cluster-mesh.nix`, `fleet-gitops.nix`) default to disabled, and destructive/autonomous CLIs (`aq-install-remote`, `aq-flywheels`, `aq-bwrap-sandbox --provider microvm`) fail closed.

## Follow-ups

- Clean up and prune all 5 merged Wave CGHJ worktrees after squash-merge to `main`.
- Fast-forward primary checkout `/home/hyperd/Documents/NixOS-Dev-Quick-Deploy` to `origin/main` while preserving local backlog and untracked files.

## Hint Feedback

- All 4 Wave CGHJ commits integrated cleanly in `/tmp/wt-waveCGHJ-live-staging` and passed live `ouros-vet` 6/6 verification prior to PR submission.
