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

## Objective

Throttle Dependabot to one grouped PR per entry per month so it stops flooding the shared CI budget.

## Workflow/Session IDs

Worktree `dependabot-throttle`, 2026-12-03. No harness run-start workflow ID was recorded for this slice.

## Delegation Decision

Bounded slice delegated by the orchestrator; independent review and landing go through `aq-land`.

## Commands Executed

A YAML parse of `.github/dependabot.yml` checking 9 entries, each limit 1, monthly, one group with `patterns: ["*"]`.

## Validation Evidence

'Validation' line above: YAML parses and the 9 entries match the target settings.

## Rollback Plan

Revert the commit to restore the #802 configuration.

## Residual Risk

The already-open #802 PRs still need closing by the owner or orchestrator. Security updates are unaffected by this config.

## Hint Feedback

None.
