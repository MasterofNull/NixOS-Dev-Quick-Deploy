---
description: Load project context with progressive disclosure (hints, structure, core .agent artifacts, git state, harness tools) and summarize state and next slice. Use at session start.
argument-hint: [task-or-query]
---
<!--
Skill: prime
Role: orchestrator
Inputs: none
Outputs: summarized project state and suggested next steps
Example: /prime
-->

# Prime: Load Project Context

Task or query: `$ARGUMENTS` (if empty, use `current_objective` from `.agent/collaboration/RESUME.json`, else ask the user).

## Step 1: Fetch AI Stack Hints (if available)

```bash
aq-hints --query "<task-or-query>" --format json 2>/dev/null || true
```

## Step 2: Inspect Structure

- Run `git ls-files | head -50` for file overview
- Check top-level directories

## Step 3: Load Core Artifacts (progressive disclosure)

Read only essential files:
- `.agent/PROJECT-PRD.md`
- `.agent/GLOBAL-RULES.md`
- Latest `.agent/workflows/*`
- Latest `.agents/plans/*`

## Step 4: Check State

- `git status` for pending changes
- Recent commits for context

## Step 5: Tool Discovery

Use the MCP tools `tool_catalog` / `workflow_blueprints`, or:
```bash
aq-hints --query "tool discovery" --compact 2>/dev/null || echo "Harness offline"
```

## Step 6: Summarize

Output:
- Current project state
- Active/pending tasks
- Suggested next slice
- Available tools (if harness online)

Read-only variant: `/primer` (same context load, no repository writes).
