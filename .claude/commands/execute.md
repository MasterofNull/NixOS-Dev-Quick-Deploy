---
description: Execute an implementation plan file task by task, run validation, and report files changed, commands run and rollback note. Use after /plan-feature.
argument-hint: [plan-file]
---
<!--
Skill: execute
Role: implementer
Inputs: plan file path
Outputs: execution report, changed files
Example: /execute .agents/plans/phase-1-setup.md
-->

# Execute Plan

1. Read plan file from `$ARGUMENTS`.
2. Implement tasks in order.
3. Run validation commands.
4. Report:
   - files changed
   - commands run
   - validation results
   - rollback note
