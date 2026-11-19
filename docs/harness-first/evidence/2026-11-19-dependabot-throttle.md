# Dependabot throttle (2026-11-19)

Problem: the #802 config (9 entries, limit 3, weekly, minor/patch groups) opened 17 PRs in an hour, each queueing about 25 checks, against a shared CI budget and the owner's open-PR limit.

Change to `.github/dependabot.yml`, all 9 entries:
- `open-pull-requests-limit: 1`
- `schedule.interval: monthly`
- one group per entry with `patterns: ["*"]` (all update types), so an entry yields at most one PR

Security updates: Dependabot security updates ignore `schedule` and have their own PR limit (10), unaffected by `open-pull-requests-limit`. No security-specific config was added or removed.

Validation: YAML parses, 9 entries, each limit 1 / monthly / `patterns: ["*"]`.
Max steady-state open Dependabot version-update PRs: 9 (was 27).
Follow-up: close the already-open #802 PRs (owner/orchestrator action).
