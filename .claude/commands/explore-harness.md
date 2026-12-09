---
description: Quick tour of the AI stack harness: lists aqd workflows, runs primer and brownfield, and recommends the next command. Use when new to the harness.
---
<!--
Skill: explore-harness
Role: orchestrator
Inputs: none
Outputs: summary of workflows, artifacts, and next steps
Example: /explore-harness
-->

# Explore Harness

Run and summarize:
1. `scripts/ai/aqd workflows list`
2. `scripts/ai/aqd workflows primer --target . --objective "explore harness"`
3. `scripts/ai/aqd workflows brownfield --target . --objective "map harness capabilities"`

Equivalent MCP tools: `aqd_workflows_list`, `primer_workflow`, `brownfield_workflow`.

Output:
- available workflows
- generated artifacts
- recommended next command
