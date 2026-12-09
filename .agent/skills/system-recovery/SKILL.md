---
name: system-recovery
description: "Automated drop skill: diagnose a failing service from a logs/alerts/*.json health alert (journalctl, aq-qa re-check) and write a post-mortem; rebuilds and restarts are handed to the owner as exact commands. Use when an alert file lands or aq-qa reports a failed check."
---

# Skill: System Recovery

- **Purpose**: Autonomously diagnose and remediate system health failures detected by `aq-qa` or internal telemetry.
- **Variables**:
  - `alert_file`: Path to the JSON/log file containing the health failure details.
- **Instructions**:
  1. Read the `alert_file` to identify the failing service, check, or metric. Query AIDB `error-solutions` and `aq-hints "<error text>"` for a known fix first. Then follow the `debug-workflow` skill Phases 1-4 (reproduce, isolate, hypothesise) rather than guessing.
  2. Gather runtime logs: `journalctl -u <service> -n 50 --no-pager`.
  3. Formulate a remediation plan (e.g., restart service, rollback config, clear corrupted cache).
  4. If the fix requires a code or Nix change, prepare it in a worktree slice and validate with `scripts/governance/tier0-validation-gate.sh --pre-commit`. Do NOT run `nixos-rebuild switch` yourself (owner act; Rule 13: declare the fix in Nix, not by runtime edits). Give the owner the exact command, for example `aq-deploy-current` (or `sudo nixos-rebuild switch --flake .#<host>`), and wait for the result.
  5. If the fix is operational, do NOT run `systemctl restart` yourself (owner act). Give the owner the exact command, for example `sudo systemctl restart <service>.service`.
  6. After the owner reports the action done, re-run `aq-qa 0` or the specific failing check to verify. Stop and report after 3 failed attempts (Rule 6).
- **Workflow**:
  1. Read the alert file (`ctx_read`/`acat`)
  2. Shell: journalctl
  3. Remediation plan: worktree fix + exact owner commands
  4. Shell: aq-qa to verify (after owner confirms)
- **Report**: A post-mortem detailing the root cause, the applied fix, and the final verified health status.
