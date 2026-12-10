# Group F: .claude/commands evaluation (2026-12-09)

## Root cause and generator
- The leading `<!-- Skill/Role/Inputs/Outputs/Example -->` comment was added once, by hand/script, in commit c85f3a3db (Phase 33.1 "Skill I/O standardization", 11 files). No generator writes it and nothing in scripts/, canon/, nix/ consumes `Role:/Inputs:/Outputs:` (rg verified). So fix = the 11 files only.
- Related generator: scripts/ai/aqd (lines ~211-232, 1179) renders `templates/agentic-workflow/.claude/commands/*.md.tmpl` into OTHER projects. Those templates already start with `---` frontmatter and have no comment, so no generator change is needed. (Templates exist for brownfield, commit, create-prd, execute, explore-harness, plan-feature, prime, primer, project-init; none for impeccable/trading-analysis. aqd copies only 7 of the 9; brownfield/primer templates are not rendered by that block, minor gap.)
- Live files drifted from templates: live prime.md hardcodes `--query "TBD"` (template uses @GOAL@); live create-prd/plan-feature carry the aq-frontier step (template may not; parity check suggested).
- State today: 9 files have frontmatter, but AFTER the comment, so Claude Code ignores it and shows `<!--`. impeccable.md and trading-analysis.md have no frontmatter at all.

## Patch rule (all 11)
Put the frontmatter as lines 1-N, then keep the comment after it (it is harmless there and preserves the Role/Inputs metadata). For the 9 files that already have a frontmatter block, delete the old block after the comment (the new one replaces it).

## Patch list (file -> frontmatter to place at very top)
brownfield.md
---
description: Plan changes to an existing system: discover current code first, write a brownfield PDR in .agent/workflows/ and slice plans in .agents/plans/. Use before modifying unfamiliar existing code.
argument-hint: [objective] [target-path]
---
commit.md
---
description: Commit the current single logical slice with an atomic type(scope) message after validation evidence exists. Use when a slice is validated and ready to commit.
argument-hint: [type(scope): message]
---
create-prd.md
---
description: Create or refresh the project PRD (default .agent/PROJECT-PRD.md), starting with aq-frontier prior-art context. Use when starting or re-scoping a project or large feature.
argument-hint: [output-path]
---
execute.md
---
description: Execute an implementation plan file task by task, run validation, and report files changed, commands run and rollback note. Use after /plan-feature.
argument-hint: [plan-file]
---
explore-harness.md
---
description: Quick tour of the AI stack harness: lists aqd workflows, runs primer and brownfield, and recommends the next command. Use when new to the harness.
---
impeccable.md
---
description: Frontend design intelligence (audit, critique, polish, craft, animate, colorize, typeset, bolder, quieter, overdrive) using the impeccable design references. Use for UI/UX quality work on frontend code.
argument-hint: [audit|critique|polish|craft|animate|colorize|typeset|bolder|quieter|overdrive] [path-or-brief]
---
plan-feature.md
---
description: Build a plan file in .agents/plans/ for a feature or slice, with aq-frontier context, tasks, validation and rollback. Use before implementing a non-trivial change.
argument-hint: [feature-or-slice]
---
prime.md
---
description: Load project context with progressive disclosure (hints, structure, core .agent artifacts, git state, harness tools) and summarize state and next slice. Use at session start.
---
primer.md
---
description: Read-only session primer: minimal context, short summary, then ask for the next focus. Use for a no-write orientation.
---
project-init.md
---
description: Guided greenfield setup: collect objective/constraints, write .agent/PROJECT-PRD.md, ensure rules and phase plans, pause for confirmation. Use for a brand-new project.
argument-hint: [objective]
---
trading-analysis.md
---
description: Run the 5-team multi-agent TradingAgents pipeline on a ticker via the :8003 API or aq-trading and return a BUY/HOLD/SELL decision. Use for stock analysis (research only, not financial advice).
argument-hint: <TICKER> [DATE] [--quick] [--analysts a,b] [--rounds N]
---

## Validation per command
- brownfield / primer / project-init / explore-harness: `timeout 30 scripts/ai/aqd workflows list` ran OK and lists project-init, primer, brownfield, retrofit, bootstrap. Referenced dirs .agent/workflows and .agents/plans exist in repo.
- create-prd / plan-feature: `timeout 30 scripts/ai/aq-frontier context "slash commands"` ran OK (returned "no matched concepts", exit fine). Template path .agent/PROJECT-PRD.md exists.
- prime: aq-hints exists (scripts/ai/aq-hints); .agent/GLOBAL-RULES.md and PROJECT-PRD.md exist. DEFECT: `--query "TBD"` placeholder in live file; should be `$ARGUMENTS` or the task. Also curl to :8003 discovery was not re-run (a hook rewrote my curl call and auto mode blocked it), so endpoint liveness is unverified.
- execute: no external refs; fine.
- commit: DEFECT vs canon: says "Push" and prefix list only; canon requires `scripts/governance/tier0-validation-gate.sh --pre-commit && git commit`, Co-Authored-By trailer, one branch/worktree per slice, land via aq-land PR, never push main. Add these lines (propose; not applied).
- impeccable: DEFECT: references `.claude/skills/impeccable/SKILL.md`, which does not exist; real skill is .agent/skills/impeccable/SKILL.md. `npx impeccable detect` and AIDB project `impeccable-design` not verified (network/AIDB not probed).
- trading-analysis: scripts/ai/aq-trading and scripts/ai/skills/tradingagents.skill.md exist; /trading/* routes are defined in coordinator code (auto_tool_select_handlers.py). Live :8003 call not run (blocked as above).

## Overlap and consolidation (recommendations)
- prime vs primer vs mcp primer_workflow vs `aqd workflows primer`: prime = fuller read-and-summarize; primer = minimal read-only. Canonical: keep `/prime` as the session entry point (it is also what CLAUDE.md's aq-prime/aq-session-start step does); make `/primer` a one-line alias: "run /prime in read-only mode, or call `aqd workflows primer --target . --objective ...`". Do not delete; MERGE primer INTO prime is acceptable only if the read-only guarantee (step 4) is moved into prime as a `--readonly` argument. Verdict: prime KEEP+FIX, primer MERGE into prime (carry the read-only rule + aqd workflows primer call).
- project-init vs mcp project_init_workflow / bootstrap_agent_project / `aqd workflows project-init`: command is a 5-step prompt; MCP tool is the executable one. Keep command canonical for the interactive flow and add a line "then run `aqd workflows project-init --target . --objective ...` (MCP project_init_workflow)". KEEP+FIX.
- brownfield vs mcp brownfield_workflow / `aqd workflows brownfield`: same pattern; add the aqd call as step 1 so the command actually generates the PDR instead of describing it. KEEP+FIX.
- explore-harness vs explore-harness skill: no skill with that name found under .agent/skills or scripts/ai/skills (only the command; the skill list showed a stub entry from this command). Command is canonical. KEEP+FIX.
- impeccable command vs .agent/skills/impeccable and mcp impeccable_design: skill holds the full knowledge (frontmatter, v3.0.6). Command duplicates sub-command lists. Canonical = skill; shrink command to frontmatter + trigger + pointer to the skill + the MCP `impeccable_design` call, fix the broken skill path. KEEP+FIX (trim later).
- trading-analysis vs .agent/skills/tradingagents and mcp trading_analyze/forecast/tools: same; skill canonical for pipeline detail, command stays as the user entry with argument-hint. Fix pointer to .agent/skills/tradingagents/SKILL.md (currently scripts/ai/skills/tradingagents.skill.md, a second copy: dedupe, canonical .agent/skills). KEEP+FIX.
- commit vs canon commit flow: command is the thinnest, weakest version. Make it reference canon/blocks/delivery-workflow.md rules (tier0 && commit, attribution, PR via aq-land). KEEP+FIX; do not MERGE (still the only slash entry).
- create-prd / plan-feature / execute: no overlap with skills; KEEP+FIX. (slice-authoring skill is adjacent to plan-feature; cross-reference only.)

## Verdicts
brownfield KEEP+FIX | commit KEEP+FIX (+canon lines) | create-prd KEEP+FIX | execute KEEP+FIX | explore-harness KEEP+FIX | impeccable KEEP+FIX (+path fix) | plan-feature KEEP+FIX | prime KEEP+FIX (+TBD placeholder fix) | primer MERGE into prime (alias, keep read-only rule) | project-init KEEP+FIX | trading-analysis KEEP+FIX (+skill path).
No archive proposed.

## Other
- Add a tier0.d lint "command files start with ---/description:" to prevent recurrence (Rule 19 guard); nothing generates the comment, so a lint is the only guard.
- Rule 11: log "commands frontmatter shadowed by Phase 33.1 comment" in .agent/memory/issues-backlog.md (not done; read-only slice).
