---
description: Read-only session primer: minimal context, short summary, then ask for the next focus. Use for a no-write orientation.
---
<!--
Skill: primer
Role: orchestrator
Inputs: none
Outputs: session primer summary
Example: /primer
-->

# Primer (read-only alias of /prime)

Run `/prime` in read-only mode with `$ARGUMENTS` as the task, or call the executable workflow
(MCP `primer_workflow`):

```bash
scripts/ai/aqd workflows primer --target . --objective "<task-or-session-objective>"
```

Rules:
1. Load minimal context only.
2. Generate the session primer summary.
3. Ask the user for the next focus.
4. Do not mutate repository files.
