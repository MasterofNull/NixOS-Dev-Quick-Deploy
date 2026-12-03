# Collaborative Round — experience-capture-prd-r1

Opened: 2026-11-20T04:16:27Z
Target artifact (if a review round): /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ad0cd5dfb45b8c758/.agents/plans/experience-capture-20261119/DESIGN.md

## Task
Independent expert review of the experience-capture PRD (branch feat/experience-capture-prd, head e3df9f64a). Review for: architecture fit (extends agent-run-events/registry/receipts, single join key), failure modes, privacy/secret redaction, learning-attribution boundary, weighting/exploration math (half-life 30d, version 0.6^rank, K=8 shrinkage, epsilon 5% never on gates), Goodhart risks, activation/dormancy, slice sizing and lane assignment (Rule 17 most cost-effective correct). End with Disposition: PLAN_READY | PLAN_READY_WITH_FOLLOWUPS | REVISE and numbered findings (P0-P3) with file/section refs.

## Protocol
Each agent writes its OWN file here — `codex.md`, `local.md`, `gemini.md`, `claude.md`.
NEVER append to a shared file. The orchestrator aggregates into `AGGREGATE.md`.
- local[Qwen] runs long — the round stays OPEN for it; never skipped.
- gemini (headless Gemini CLI via delegate-to-gemini, plan mode, its OWN OAuth) replies read-only;
  `collect` records the reply as `gemini.md`. No API keys.
