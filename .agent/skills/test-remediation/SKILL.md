---
name: test-remediation
description: "Automated drop skill: given a .reports/test-failures/*.json|log file, find the failing test and source, hypothesise, hand a bounded fix to the Coder, re-run only the failing test, and have the Auditor verify the assertion is not weakened. Use when a test-failure report lands."
---

# Skill: Test Failure Auto-Remediation

- **Purpose**: Automatically diagnose and fix code bugs that cause test suites to fail in CI/CD or local runs.
- **Variables**:
  - `failure_report`: Path to the `.json` or `.log` file detailing the test failure.
- **Instructions**:
  1. Read the `failure_report` to identify the failing test cases and the associated stack traces.
  2. Inspect the failing test file and the corresponding source implementation file.
  3. Formulate a hypothesis for the failure and design a fix.
  4. Handoff to the Coder to apply the fix via `replace` or `write_file`.
  5. Run the specific failing test locally (e.g., `pytest <file>`). `bats` is not installed: run it live with `aq-tool bats <file>`.
  6. If the test passes, the Auditor will review the change to ensure it doesn't introduce technical debt or bypass the actual assertion.
  7. Stage the fix and follow the delivery workflow: `scripts/governance/tier0-validation-gate.sh --pre-commit && git commit` in the slice worktree, land via `aq-land` (PR only, never push main). Archive the `failure_report` by moving it under `.agent/archive/` (Rule 12), never `rm`. Stop and report after 3 failed fix attempts (Rule 6); see `debug-workflow` for isolation steps.
- **Workflow**:
  1. `read_file` (failure_report)
  2. `agrep` to find source files
  3. Handoff: Architect -> Coder -> Tester (runs test) -> Auditor
  4. Shell: tier0 pre-commit gate, then commit and `aq-land`
- **Report**: The root cause of the failure, the fix applied, and the successful test output.
