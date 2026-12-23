## Delivery Workflow (Canonical — all agents)

- One branch and worktree per slice from `origin/main`. Keep sub-agents in their worktrees and tracked main-checkout files untouched except append-only PULSE/backlog.
- **Owner Prototype-First SOP (2026-12-21)** — Rapid multi-agent prototyping in isolated worktrees → owner rebuilds and switches locally → validate live while active → full Tier-0 and CI vetting and PR to main.
- Commit only via `tier0-validation-gate.sh --pre-commit && git commit`. Never use `--no-verify`. Generate graph/wiki outside Git.
- Land only via `aq-land` PRs to main. Body order: Details, What, How, Why. Ship docs with code and evidence in `docs/harness-first/evidence/<date>-<slug>.md`.
- Only `aq-land` or the reviewer wrapper mints receipts from recorded wrapper-hashed runs (Rule 19). Void via `aq-review-receipt revoke`. High/Medium defects or materially false evidence warrant `REQUEST_CHANGES`. Low/wording gets `PASS_WITH_FOLLOWUPS` (off via `AQ_REVIEW_SEVERITY_GATED=0`).
- Resume via RESUME.json, PULSE.log, HANDOFF.md. Down lanes catch up via AGENT-CATCHUP-QUEUE.md.
- Give exact commands for owner sudo/nrs/systemctl. No rebuild during DB jobs.
- Done requires enablement, rebuild (`aq-deploy-current`), live validation, peer review, owner grant. Archive only with parity. Activate dormant features in a Rule 15 slice, test end to end and fix activation failures. Ask for owner acts (rebuild/sudo/repo settings) and recommend a decision for risky or contested enables.
- Probe new agents/models/lanes on synthetic data, start restricted, widen on measured results (`probe-reviewer-lane`).
- Discover via CAPABILITY-INDEX.md, `aq-graph-query`, `aq-wiki --section`, `aq-hints`. Report friction via `aq-rsi report`.
- Full text: `canon/blocks/delivery-workflow.md`
