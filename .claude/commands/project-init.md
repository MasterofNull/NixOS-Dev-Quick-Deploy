---
description: Guided greenfield setup: collect objective/constraints, write .agent/PROJECT-PRD.md, ensure rules and phase plans, pause for confirmation. Use for a brand-new project.
argument-hint: [objective]
---
<!--
Skill: project-init
Role: architect
Inputs: project objective, constraints
Outputs: PROJECT-PRD.md, rules, phase plans
Example: /project-init "New NixOS microservices cluster"
-->

# Project Init

1. Collect objective, constraints, out-of-scope, acceptance checks.
2. Create/update `.agent/PROJECT-PRD.md`.
3. Ensure rules and phase plans exist.
4. Confirm validation and rollback expectations.
5. Run the executable workflow (MCP `project_init_workflow`) to scaffold the project:
   `scripts/ai/aqd workflows project-init --target . --name "<project-name>" --goal "$ARGUMENTS"`
6. Pause for user confirmation before implementation.
