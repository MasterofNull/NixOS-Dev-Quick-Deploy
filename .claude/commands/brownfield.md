---
description: Plan changes to an existing system: discover current code first, write a brownfield PDR in .agent/workflows/ and slice plans in .agents/plans/. Use before modifying unfamiliar existing code.
argument-hint: [objective] [target-path]
---
<!--
Skill: brownfield
Role: architect
Inputs: objective, target path
Outputs: brownfield PDR, slice plans
Example: /brownfield "map existing auth system"
-->

# Brownfield

1. Run the executable workflow (MCP `brownfield_workflow`) to generate the PDR scaffold:
   `scripts/ai/aqd workflows brownfield --target "<target-path or .>" --objective "$ARGUMENTS"`
2. Discover current system/code/files first.
3. Generate/update brownfield PDR in `.agent/workflows/`.
4. Build slice plans in `.agents/plans/`.
5. Execute with commit/push/comment isolation.
