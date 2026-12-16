---
name: async-delegation
description: "Queue a task for background execution via the drop zone (aq-drop) or delegate-to-* wrappers and collect the result later. Use when work should run without blocking the session or be handed to another lane."
---

# Skill: Asynchronous Delegation

- **Purpose**: Hand a task to a lane without blocking the current session.
- **Variables**:
  - `lane`: target wrapper (`delegate-to-local`, `delegate-to-codex`, `delegate-to-claude`, `delegate-to-gemini`).
  - `brief`: the slice brief, written per the `slice-authoring` skill.
- **Instructions**:
  1. Write the brief per `slice-authoring` (objective, scope boundary, acceptance, checks).
  2. Queue it either through the drop zone: `scripts/ai/aq-drop --title ... --body ...` (writes `.agents/drops/*.drop.yaml`; see `aq-workflow` section 4), or directly with `delegate-to-<lane>`, which runs in the background by default (`--status`, `--check`, `--list` inspect it).
  3. Pass an explicit lane and `--model` (Rule 17); never inherit the orchestrator tier.
  4. Collect output from `.agents/delegation/outputs/`; review it through a different lane (see `reviewer-gate`).
  5. Escalate blockers per `escalation-protocol`.
- **Report**: the dispatch id, lane/model used, and where the result landed.

Note: the earlier `tasks_inbox/` Architect -> Coder -> Auditor chain had no consumer in the repo and
was removed from this skill. `tasks_inbox/` now only holds capability-intake documents. If a consumer
is ever added, archive the old text under `.agent/archive/` (Rule 12) rather than reintroducing it here.
