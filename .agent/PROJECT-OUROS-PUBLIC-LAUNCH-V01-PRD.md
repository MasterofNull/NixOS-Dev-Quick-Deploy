# PRD: Ouros v0.1.0-alpha Public Launch & Universal Onboarding

- **Status**: DRAFT (Frozen MVP Scope for v0.1.0-alpha)
- **Owner**: `hyperd`
- **Plan Directory**: `.agents/plans/ouros-public-launch-v01/`
- **Date**: 2026-12-26

## 1. Mission & North Star
Ship **Ouros (AQ-OS)** as an open, sovereign, local-first operating system and AI development workstation that anyone—from a first-time youth or tinkerer to a senior sysadmin or systems engineer—can install in **10 minutes**, trust without corporate lock-in or AI slop, learn from transparently, and contribute back to.

## 2. Core Principles
1. **Glass-Box, Never a Black Box**: Starter Mode simplifies the surface, never the engine. Every GUI action includes a `>_ Show Command / Show Nix` reveal so beginners organically level up into developers and sysadmins.
2. **10-Minute First Contact**: No Nix prerequisite to try Ouros. Download a signed, CI-built bootable COSMIC ISO, flash a USB (or boot in a VM), answer 4 plain-English questions, and land in a working desktop with hardware-matched local AI.
3. **Fearless Experimentation**: Every rebuild and project milestone has instant rollback (NixOS boot generations + git checkpoints). Beginners cannot permanently break their machine.
4. **Evidence Over Hype**: Every release ships with reproducible hardware/inference benchmarks, real screen recordings, and honest known limitations.

## 3. Frozen v0.1.0-alpha MVP Scope (4 Phases, 8 Bounded Slices)

### Phase 1 — Shippable First Contact (Zero-Nix Install)
- **L1 — CI-Built Signed COSMIC ISO Release Workflow**: GitHub Actions release workflow building `nixosConfigurations.ouros-iso`, publishing `.iso` + `SHA256SUMS`, and verifying VM boot smoke.
- **L2 — Hardware-Agnostic Host Generator (`ouros-init` + `aq-hw-profile`)**: Clean separation of `nix/hosts/hyperd/` from generic host generation; auto-detect CPU/RAM/GPU (AMD/Intel/NVIDIA) and recommend safe local model + GPU layer budget automatically.

### Phase 2 — Progressive Disclosure Onboarding (Starter ↔ Operator)
- **L3 — First-Boot Welcome & 1-Click Local Model Wizard**: Native/web welcome experience on first login with RAM-matched 1-click local model download (animated with the 16-frame pixel-art Ouroboros spinner), mode selection (`Starter` / `Creator` / `Operator`), and plain-English health summary.
- **L4 — Dashboard `:8889` Starter vs. Operator View + `>_ Show Command/Nix` Toggle**: Non-destructive UI mode toggle over the existing Command Center APIs. Starter view surfaces *My Projects*, *Local AI Helper*, *System Health*, and *1-Click Repair*; Operator view exposes all 11 ops tabs unchanged.

### Phase 3 — Community & Reciprocity Engine
- **L5 — Starter Project Templates (Beginner Domain Packs)**: 1-click sandboxed starters for Web, Game Dev, Python/Rust, Embedded/Firmware, and Local AI Lab with built-in rollback checkpoints and local AI pair-programming.
- **L6 — Community Hardware Profiles, `CONTRIBUTING.md`, `CREDITS.md` & Reciprocity Charter**: Standardized `nix/hosts/community/<machine>.nix` template, `aq-model-bench` contribution format, `CONTRIBUTING.md` skill-tiered ladder (`starter` / `tinkerer` / `systems`), AGPL-3.0 Community Charter (zero telemetry, local-first), **`CREDITS.md` (Upstream Gratitude & Sponsor Ledger)** linking upstream maintainers & sponsor pages, and an **Upstream Reciprocity PR Template** (`propose-not-push` + shim retirement).

### Phase 4 — Public `v0.1.0-alpha` Release & Discovery Loop
- **L7 — Front-Door `README.md`, 90-Second Real Demo Capture & Release Pack**: Unedited VHS/screen capture (live boot → COSMIC → offline local AI → instant rollback), updated 3-step install guide pointing to the signed GitHub Release ISO, and `v0.1.0-alpha` release notes.
- **L8 — Discovery-Driven Feedback & Self-Healing Telemetry Opt-In**: Local-only `ouros-doctor --report` sanitized issue bundle generator (zero automatic telemetry; user-initiated paste/PR only) so community bug reports feed directly into our closed-loop RSI backlog.

## 4. Non-Goals (Out of Scope for v0.1.0-alpha)
- Cloud SaaS hosting, user accounts, telemetry phone-home, or proprietary model lock-in.
- Forking a separate "lite" OS—Starter and Operator modes MUST run on the exact same NixOS declarative engine.

## 5. Acceptance Criteria
- A fresh VM/laptop boots the CI-built ISO, installs Ouros without editing any `.nix` file, downloads a RAM-matched local model in 1 click, and passes `ouros-vet` + `ouros-doctor`.
- Switching between Starter Mode and Operator Mode in Dashboard `:8889` is instant, reversible, and preserves all 11 Operator tabs with zero regressions.
- `CONTRIBUTING.md`, Community Charter, and hardware-profile PR template pass all Tier-0 and CI governance checks.
