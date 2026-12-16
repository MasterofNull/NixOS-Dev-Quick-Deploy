---
name: flake-review
description: "Audit a flake.lock change: list moved inputs, enforce the 48h age gate (check-flake-age.sh), dry-build, and require upstream release-note review. Use when flake.lock is modified or a flake update is proposed."
---

# Skill: Flake Supply-Chain Review

- **Purpose**: Autonomously audit and validate changes to `flake.lock` to prevent supply-chain attacks and ensure system stability.
- **Variables**:
  - `lock_file`: Path to the modified `flake.lock` file.
- **Instructions**:
  1. Analyze the `git diff flake.lock` to identify which inputs were updated, added, or removed.
  2. Run `scripts/governance/check-flake-age.sh` to ensure no updated input violates the 48h temporal gating rule.
  3. If the temporal gate fails, hold the update (do not land it) and log an alert; never edit the age signal to make it pass. Never revert `flake.lock` to an older pin as the answer (CLAUDE.md Dependency Hygiene: fix forward).
  4. If the temporal gate passes, trigger a dry-run of the system build using the `simulate_nix_change` MCP tool (hybrid-coordinator) or `nixos-rebuild dry-build`.
  5. If the build breaks due to the update, fix forward (adapt Nix/flags/config to the new input in the same PR) and document the breaking change; if it cannot be fixed in the slice, hold the update and report.
  6. For every moved input, read the upstream release notes/changelog for the full range (removed/renamed flags, default changes, migrations) and list them under "Upstream changes reviewed" in the PR body.
  7. If all checks pass, handoff to the Orchestrator to approve the update.
- **Workflow**:
  1. Shell: `git diff flake.lock`
  2. Shell: `scripts/governance/check-flake-age.sh`
  3. Handoff: Auditor -> Tester (dry-build)
- **Report**: A supply-chain audit report detailing the updated dependencies and their verification status.
