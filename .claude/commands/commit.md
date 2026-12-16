---
description: Commit the current single logical slice with an atomic type(scope) message after validation evidence exists. Use when a slice is validated and ready to commit.
argument-hint: [type(scope): message]
---
<!--
Skill: commit
Role: implementer
Inputs: validation evidence, logical slice
Outputs: git commit and push
Example: /commit "fix(auth): resolve token expiration bug"
-->

# Commit Slice

Canon: `canon/blocks/delivery-workflow.md`. One branch + worktree per slice; never commit on or push `main`.

1. Confirm one logical slice and that validation evidence exists.
2. Run the gate and commit in one chain, never `--no-verify`:
   `scripts/governance/tier0-validation-gate.sh --pre-commit && git commit`
3. Message format: `type(scope): description` (`feat|fix|docs|refactor|test|chore`); use `$ARGUMENTS` if supplied.
4. End the message with the attribution trailer for your agent, e.g.
   `Co-Authored-By: <agent> <noreply@domain>`.
5. Land through a PR with `aq-land` (body: Details first, then What/How/Why). Never push `main`.
6. After a successful commit append one line to `.agent/collaboration/PULSE.log` and update `.agent/collaboration/RESUME.json`.
