# Evidence: Moonshot Waves 1 + 2 + OPA Hardening — Speculative Racing, Replay, Bandit Router, HUD/BT, Golden Patterns, Property/Mutation Gate, LoRA/Sweep & Kernel Containment

- **Date:** 2026-12-25
- **Task ID:** HF-20261225-MOONSHOT-WAVES-1-2
- **Branch:** `feat/moonshot-waves-1-2-golden-patterns-containment`
- **Base:** `origin/main` (`b6589060c`)
- **Rule 23 Scope:** Real production CLIs, hybrid-coordinator online contextual-bandit router, HUD Recently Resolved drawer, declarative Realtek RTL8852AE Bluetooth/Wi-Fi NixOS hardening, Golden Pattern Engine, AST mutation & adversarial property gates, LoRA/inference-sweep tooling, Landlock ABI probe, opt-in Tetragon eBPF module, and fail-closed OPA Tier 3 path hardening (zero decorative code, zero stubs).

## Objective

Deliver and validate 10 Moonshot Waves 1 + 2 + OPA Hardening commits plus the live-discovered `contextual_bandit.py` state-path ownership fix:
1. **Moonshot 1.1 (`aq-race`):** Speculative Best-of-N worktree racing CLI (`scripts/ai/aq-race`, `scripts/ai/lib/speculative_race.py`) with isolated git worktree execution, parallel candidate scoring, and deterministic winner selection.
2. **Moonshot 1.2 (`aq-replay-run`):** Deterministic tape recorder, offline replay engine, and eval compiler (`scripts/ai/aq-replay-run`, `scripts/ai/lib/tape_recorder.py`).
3. **Moonshot 1.3 (`contextual_bandit.py`):** Online contextual-bandit model router (UCB1 & Beta-Thompson Sampling) wired into `hybrid-coordinator` (`POST /api/routing/bandit/outcome`, `GET /api/routing/bandit`) with atomic `fcntl.flock` + `os.replace` persistence under `HYBRID_DATA_DIR` (`/var/lib/ai-stack/hybrid/bandit-state.json`, owned by `User=ai-hybrid`, fixing the live-discovered `EACCES` on `/var/lib/ai-stack/routing/`).
4. **Moonshot 1.4 (HUD Recently Resolved + Realtek RTL8852AE BT Stability):** Dashboard Recently Resolved HUD drawer (`115/115` ActionBtns verified) and declarative BlueZ (`FastConnectable=true`, `JustWorksRepairing=always`, `ReconnectAttempts=7`), udev (`0bda:4852` `power/control="on"`), and modprobe (`btusb enable_autosuspend=0`, `rtw89_pci disable_aspm_l1=y disable_aspm_l1ss=y`) fixes.
5. **Moonshot 2.1 (Golden Pattern Engine & Positive-Trajectory Flywheel):** `.agent/GOLDEN-PATTERNS.md`, `scripts/ai/aq-win-harvest`, and `scripts/ai/aq-scaffold` harvesting high-signal exemplars and Momentum Score.
6. **Moonshot 2.2 (Adversarial Property Invariants & AST Mutation Gate):** `scripts/testing/aq-mutate-gate`, `scripts/testing/test-mutate-gate.py`, and `scripts/testing/test-property-invariants.py`.
7. **Moonshot 2.3 (LoRA Manager & Inference Sweep):** `scripts/ai/aq-lora-manager` and `scripts/ai/aq-inference-sweep` for live llama.cpp LoRA adapter management and parameter sweeps.
8. **Moonshot 2.4 (Kernel Containment & Cred-Radar Refresh Fix):** Opt-in `nix/modules/security/tetragon-ebpf.nix` + `nix/modules/security/default.nix`, `scripts/security/aq-landlock-probe`, and `aq-cred-radar` OAuth refresh-token auto-renewal awareness with unit coverage.
9. **OPA Hardening:** Reject absolute paths and `.git` paths as Tier 3 unsafe in `config/opa/autonomy-tiers.rego` with 7/7 `opa test` Rego assertions in `config/opa/autonomy-tiers_test.rego`.

## Scope

- **In Scope:**
  - `scripts/ai/aq-race`, `scripts/ai/lib/speculative_race.py`, `scripts/testing/test-aq-race.py`
  - `scripts/ai/aq-replay-run`, `scripts/ai/lib/tape_recorder.py`, `scripts/testing/test-aq-replay-run.py`
  - `ai-stack/mcp-servers/hybrid-coordinator/contextual_bandit.py`, `scripts/testing/test-contextual-bandit-router.py`
  - Dashboard HUD Recently Resolved drawer + NixOS Bluetooth/udev/modprobe modules + `scripts/testing/test-bluetooth-and-hud-resolved.py`
  - `.agent/GOLDEN-PATTERNS.md`, `scripts/ai/aq-win-harvest`, `scripts/ai/aq-scaffold`, `scripts/testing/test-golden-patterns.py`
  - `scripts/testing/aq-mutate-gate`, `scripts/testing/test-mutate-gate.py`, `scripts/testing/test-property-invariants.py`
  - `scripts/ai/aq-lora-manager`, `scripts/ai/aq-inference-sweep`, `scripts/testing/test-lora-and-sweep.py`
  - `nix/modules/security/default.nix`, `nix/modules/security/tetragon-ebpf.nix`, `scripts/security/aq-landlock-probe`, `scripts/testing/test-kernel-containment-and-cred-radar.py`
  - `config/opa/autonomy-tiers.rego`, `config/opa/autonomy-tiers_test.rego`
  - `config/activation-manifest.json`, `config/ci-checks.json`
  - This evidence artifact: `docs/harness-first/evidence/2026-12-25-moonshot-waves-1-2-golden-patterns-and-containment.md`
- **Out of Scope:** Wave CGHJ changes (already merged in PR #1037 `b6589060c`); imperative host mutations outside NixOS declarations.

## Workflow/Session IDs

- **Land Worktree:** `/tmp/wt-moonshot-pr1038`
- **Staging Worktree:** `/tmp/wt-moonshot-all-live-staging`
- **Branch:** `feat/moonshot-waves-1-2-golden-patterns-containment`
- **Base Commit:** `b6589060c` (`origin/main`)
- **Date:** 2026-12-25

## Delegation Decision

All Moonshot Waves 1 + 2 + OPA Hardening slices were implemented in isolated worktrees, integrated into `/tmp/wt-moonshot-all-live-staging`, built and switched live on `hyperd` under Owner Prototype-First SOP, and verified live. One live-discovered bug (`EACCES` on `POST /api/routing/bandit/outcome` writing to `/var/lib/ai-stack/routing/bandit-state.json` under `User=ai-hybrid`) was fixed before merge by moving `DEFAULT_STATE_PATH` under `HYBRID_DATA_DIR` (`/var/lib/ai-stack/hybrid/bandit-state.json`). Independent code review is executed via `scripts/ai/delegate-to-claude --role reviewer` (Rule 18 lane independence) and published via `aq-review-receipt` before squash-merge.

## Changes

| Slice | Summary |
|---|---|
| Moonshot 1.1 | Add `aq-race` speculative Best-of-N worktree racing CLI + `speculative_race.py` + `test-aq-race.py`. |
| Moonshot 1.2 | Add `aq-replay-run` deterministic tape recorder, offline replay engine, and eval compiler + `tape_recorder.py` + `test-aq-replay-run.py`. |
| Moonshot 1.3 | Add online contextual-bandit model router (`contextual_bandit.py`) wired into `hybrid-coordinator` + live-discovered `HYBRID_DATA_DIR` (`/var/lib/ai-stack/hybrid/bandit-state.json`) ownership fix + `test-contextual-bandit-router.py`. |
| Moonshot 1.4 | Add HUD Recently Resolved drawer and declarative Realtek RTL8852AE Bluetooth/Wi-Fi stability config + `test-bluetooth-and-hud-resolved.py`. |
| Moonshot 2.1 | Add Golden Pattern Engine (`.agent/GOLDEN-PATTERNS.md`, `aq-win-harvest`, `aq-scaffold`) + `test-golden-patterns.py`. |
| Moonshot 2.2 | Add adversarial property invariant suite (`test-property-invariants.py`) and AST mutation gate (`aq-mutate-gate`, `test-mutate-gate.py`). |
| Moonshot 2.3 | Add `aq-lora-manager` and `aq-inference-sweep` + `test-lora-and-sweep.py`. |
| Moonshot 2.4 | Add opt-in `nix/modules/security/tetragon-ebpf.nix`, `aq-landlock-probe`, and `aq-cred-radar` refresh-token auto-renewal fix + `test-kernel-containment-and-cred-radar.py`. |
| OPA Hardening | Reject absolute paths and `.git` paths as Tier 3 unsafe in `config/opa/autonomy-tiers.rego` + `config/opa/autonomy-tiers_test.rego`. |
| CI/D20 Compliance | Add `# contract: D20` annotations on dynamic `spec_from_file_location(` hooks and register all artifacts in `config/activation-manifest.json` / `config/ci-checks.json`. |

## Commands Executed

```bash
# Live Prototype-First Verification on hyperd
ouros-vet
aq-alerts
aq-win-harvest --dry-run --summary
aq-landlock-probe --json
aq-cred-radar --json
aq-lora-manager --status --json

# Pre-Push Local Gate & Unit Suite Verification (in /tmp/wt-moonshot-pr1038)
for t in \
  scripts/testing/test-aq-race.py \
  scripts/testing/test-aq-replay-run.py \
  scripts/testing/test-contextual-bandit-router.py \
  scripts/testing/test-bluetooth-and-hud-resolved.py \
  scripts/testing/test-golden-patterns.py \
  scripts/testing/test-mutate-gate.py \
  scripts/testing/test-property-invariants.py \
  scripts/testing/test-lora-and-sweep.py \
  scripts/testing/test-kernel-containment-and-cred-radar.py \
  scripts/testing/test-module-catalog.py \
  scripts/testing/test-aqos-install-execution.py; do
  AI_STRICT_ENV=false python3 "$t"
done
opa test config/opa/ -v
bash scripts/governance/tier0.d/check-activation-manifest.sh
bash scripts/testing/check-harness-first-pr-evidence-gate.sh
AI_STRICT_ENV=false python3 scripts/testing/check-python-types.py
```

## Validation Evidence

### Live Prototype-First Host Verification (`hyperd`)
- `ouros-vet`: **6/6 PASS** (`11/11` dashboard tabs clean, `max VmSwap=0.00 GiB`, `memory-facts-roundtrip` PASS).
- `aq-alerts`: **`No pending alerts.`**
- Live `aq-win-harvest --dry-run --summary`: **Momentum Score `93.33/100`**, `25` exemplars harvested.
- Live `aq-landlock-probe --json`: **Landlock ABI v12** (all 7 features active, `90/100 HIGH` readiness, LSM `lockdown,capability,landlock,yama,apparmor,bpf,ima`).
- Live `aq-cred-radar --json`: Claude OAuth **`OK` (`auto-refresh active`)**.
- Live `aq-lora-manager --status --json`: `server_reachable: true`.
- Live Bluetooth/Wi-Fi hardening verified: `/etc/bluetooth/main.conf` (`FastConnectable=true`, `JustWorksRepairing=always`, `ReconnectAttempts=7`), udev (`0bda:4852` `power/control="on"`), modprobe (`btusb enable_autosuspend=0`, `rtw89_pci disable_aspm_l1=y disable_aspm_l1ss=y`).
- Live `aq-race` and `aq-replay-run` installed at `/run/current-system/sw/bin/`.
- Live-discovered defect fixed before merge: `contextual_bandit.py` default state path moved from `/var/lib/ai-stack/routing/bandit-state.json` (root-owned parent -> `EACCES`) to `/var/lib/ai-stack/hybrid/bandit-state.json` (`HYBRID_DATA_DIR`, owned by `User=ai-hybrid`).

### Pre-Push Local Gate & Unit Suite Verification
- Unit tests: **53/53 PASS** across all Moonshot Waves 1 + 2 test suites.
- `opa test config/opa/ -v`: **7/7 PASS**.
- HUD ActionBtns verification: **115/115 PASS**.
- `test-module-catalog.py`: **11/11 PASS**; `test-aqos-install-execution.py`: **9/9 PASS**.
- `check-activation-manifest.sh`, `check-harness-first-pr-evidence-gate.sh`, and `check-python-types.py`: **PASS**.

## Rollback Plan

- **Before merge:** Close PR or drop branch `feat/moonshot-waves-1-2-golden-patterns-containment`; roll back host generation via `sudo nixos-rebuild switch --rollback`.
- **After merge:** `git revert <merge-commit-sha>` cleanly reverts the squash commit without destructive state or schema migration.
- **Blast Radius:** Bounded to new Moonshot CLIs (`aq-race`, `aq-replay-run`, `aq-win-harvest`, `aq-scaffold`, `aq-mutate-gate`, `aq-lora-manager`, `aq-inference-sweep`, `aq-landlock-probe`), `hybrid-coordinator` contextual-bandit endpoints, HUD Recently Resolved drawer, declarative BlueZ/udev/modprobe BT stability settings, opt-in `tetragon-ebpf.nix` (default `enable = false`), and fail-closed OPA Tier 3 path checks.

## Security & Wiring Attestation

- **OWASP / Fail-Closed Controls:** `config/opa/autonomy-tiers.rego` rejects absolute paths and `.git` paths as Tier 3 unsafe (7/7 Rego tests); `nix/modules/security/tetragon-ebpf.nix` is opt-in (`enable = false` default); `contextual_bandit.py` uses atomic `fcntl.flock` + `os.replace` under `User=ai-hybrid`-owned `HYBRID_DATA_DIR`; dynamic `spec_from_file_location(` hooks carry explicit `# contract: D20` boundary markers; zero hardcoded secrets or credentials.
- **Rule 23 Active Wiring:** `aq-race` and `aq-replay-run` are packaged in `ouros-branding.nix` (verified at `/run/current-system/sw/bin/`) and registered in `config/activation-manifest.json`; `aq-win-harvest`, `aq-scaffold`, `aq-mutate-gate`, `aq-lora-manager`, `aq-inference-sweep`, and `aq-landlock-probe` are executable repo CLIs covered by registered CI suites in `config/ci-checks.json`; `contextual_bandit.py` serves `GET /api/routing/bandit` and `POST /api/routing/bandit/outcome` on `hybrid-coordinator`; HUD Recently Resolved drawer renders live resolved state (`115/115` ActionBtns); and BlueZ/udev/modprobe configs are active on `hyperd`.

## Residual Risk

Low: all 10 commits were built, switched, and verified live on `hyperd` (`ouros-vet` 6/6 PASS, `No pending alerts.`, `11/11` dashboard tabs clean), and the single live-discovered `EACCES` on `contextual_bandit.py` state persistence was fixed prior to merge.

## Follow-ups

- Fast-forward primary checkout `/home/hyperd/Documents/NixOS-Dev-Quick-Deploy` to `origin/main` after squash-merge.
- Remove and prune the finished Moonshot worktrees after merge.

## Hint Feedback

- Prototype-First live verification caught the `/var/lib/ai-stack/routing` vs `/var/lib/ai-stack/hybrid` ownership mismatch before merge, validating the workflow.
