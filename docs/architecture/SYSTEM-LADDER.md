# System Ladder

Generated from `config/system-ladder.yaml`.

## validate-change

Pillar: cicd · Stage: GATE

Contacts: Staged changes are ready for validation

Interlocks: Serialized checkout is available

Action: Run pre-commit validation

Owner SSOT: `config/ci-checks.json`

Script: `scripts/governance/tier0-validation-gate.sh`

On fault: Hold the commit and inspect the failing check

## verify-token-accounting

Pillar: token-yield · Stage: GATE

Contacts: Token usage instrumentation has changed

Interlocks: Coverage fixtures are available

Action: Check token usage coverage

Owner SSOT: `scripts/testing/test-token-usage-coverage.py`

Script: `scripts/testing/test-token-usage-coverage.py`

On fault: Inspect missing token accounting before accepting the change

## prime-session

Pillar: entry-funnel · Stage: ENTRY

Contacts: An agent session begins

Interlocks: Repository context is available

Action: Load the session primer

Owner SSOT: `.agent/WORKFLOW-CANON.md`

Script: `scripts/ai/aq-prime`

On fault: Inspect primer failure before starting a slice

## record-friction

Pillar: rsi-prsi · Stage: HEAL

Contacts: A reproducible workflow failure has been observed

Interlocks: Root cause and scope have been recorded

Action: Report the finding for remediation

Owner SSOT: `docs/prsi/PRSI-OPERATIONS-RUNBOOK.md`

Script: `scripts/ai/aq-rsi`

On fault: Retain the finding for retry

## report-stack-state

Pillar: visibility · Stage: EXECUTE

Contacts: A stack status report is requested

Interlocks: Runtime evidence is available

Action: Generate the stack report

Owner SSOT: `scripts/ai/aq-report`

Script: `scripts/ai/aq-report`

On fault: Identify unavailable report inputs

## record-task-fact

Pillar: memory · Stage: MEMORY

Contacts: A task fact has been verified

Interlocks: The fact has attributable evidence

Action: Store the verified task fact

Owner SSOT: `config/agent-memory-surface-registry.json`

Script: `scripts/ai/aq-memory`

On fault: Preserve evidence and retry memory storage
