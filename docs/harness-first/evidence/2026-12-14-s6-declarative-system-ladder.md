# S6 declarative System Ladder validation

The direct gate tests run in temporary repository fixtures. The drift case changes only the generated Markdown and records the gate diagnostic and exit status below.

## Commands and combined output

`python3 scripts/governance/compile-system-ladder.py --write`

Exit 0

```text
System ladder outputs written
```

`bash scripts/governance/tier0.d/check-system-ladder.sh`

Exit 0

```text
System ladder check passed
```

`python3 scripts/testing/test-system-ladder.py`

Exit 0

```text
clean: scripts/governance/tier0.d/check-system-ladder.sh exit 0
System ladder check passed
drift: scripts/governance/tier0.d/check-system-ladder.sh exit 1
System ladder check failed: Generated output drift: docs/architecture/SYSTEM-LADDER.md
missing: scripts/governance/tier0.d/check-system-ladder.sh exit 1
System ladder check failed: Missing or invalid repository file: 'missing-script'
duplicate: scripts/governance/tier0.d/check-system-ladder.sh exit 1
System ladder check failed: Duplicate rung_id: validate-change
newline: scripts/governance/tier0.d/check-system-ladder.sh exit 1
System ladder check failed: Invalid rung_id: 'validate-change\n'
```

`python3 scripts/testing/test-tier0d-gate-mutation.py`

Exit 0

```text
PASS check-canon-drift.sh :: good: in-sync canon blocks pass (rc=0)
PASS check-canon-drift.sh :: bad: edited text inside a canon block (rc=1)
PASS check-agent-instruction-parity.sh :: good: all required blocks + lane region (rc=0)
PASS check-agent-instruction-parity.sh :: bad: required canon block marker removed (rc=1)
PASS check-agent-instruction-parity.sh :: bad: lane region over its byte budget (rc=1)
PASS check-instruction-budget.sh :: good: five files under 200 lines (rc=0)
PASS check-instruction-budget.sh :: bad: CLAUDE.md at 201 lines (rc=1)
PASS check-instruction-budget.sh :: bad: required instruction file missing (rc=1)
PASS check-rust-toolchain-pin.sh :: good: CI, rust-toolchain.toml and flake agree (rc=0)
PASS check-rust-toolchain-pin.sh :: good: inline YAML comment after the version (rc=0)
PASS check-rust-toolchain-pin.sh :: bad: rust-toolchain.toml missing (rc=1)
PASS check-rust-toolchain-pin.sh :: bad: commented-out toolchain input (rc=1)
PASS check-rust-toolchain-pin.sh :: bad: job runs cargo with no pinned toolchain (rc=1)
PASS check-rust-toolchain-pin.sh :: bad: nix present but flake eval fails (rc=1)
PASS check-rust-toolchain-pin.sh :: bad: CI toolchain floats (no toolchain input) (rc=1)
PASS check-rust-toolchain-pin.sh :: bad: rust-toolchain.toml differs from flake (rc=1)
PASS check-commit-evidence-warn.sh :: good: message with review trailers is silent (rc=0)
PASS check-commit-evidence-warn.sh :: warn-class: message without trailers warns (never blocks) (rc=0)
PASS check-config-contracts.sh :: good: registered switchboard config validates (rc=0)
PASS check-config-contracts.sh :: bad: registered config violates its schema (rc=1)
PASS check-deleted-links.sh :: good: deleting an unreferenced doc passes (rc=0)
PASS check-deleted-links.sh :: bad: deleting a doc that is still linked (rc=1)
PASS check-dependency-cve.sh :: good: audit reports no high/critical (rc=0)
PASS check-dependency-cve.sh :: bad: audit reports a high CVE in a modified manifest (rc=1)
PASS check-dependency-cve.sh :: bad: audit reports a critical CVE (rc=1)
PASS check-contracts.sh :: good: staged tree with no boundary violation (rc=0)
PASS check-contracts.sh :: bad: staged unannotated dynamic call in scanned scope (rc=1)
PASS check-contracts.sh :: bad: checker unavailable fails closed (rc=1)
PASS check-owned-scope.sh :: good: change inside the owned path (rc=0)
PASS check-owned-scope.sh :: bad: change outside the owned path (rc=1)
PASS check-owned-scope.sh :: bad: validator unavailable fails closed (rc=1)
PASS check-pm-tracker.sh :: bad: unparseable plan tracker.json (rc=1)
PASS check-pm-tracker.sh :: good: no plan trackers and a valid owner-acceptance baseline (rc=0)
PASS check-pm-tracker.sh :: bad: projector missing is a FAIL, never a skip (rc=1)
PASS check-shallow-repo.sh :: good: full clone passes (rc=0)
PASS check-shallow-repo.sh :: warn-class: shallow clone warns (never blocks) (rc=0)
PASS check-sops-sync.sh :: good: every declared secret is in the SOPS file (rc=0)
PASS check-sops-sync.sh :: bad: declared secret missing from the SOPS file (rc=1)
PASS check-sops-sync.sh :: bad: required API key stored as empty ciphertext (rc=1)
PASS check-suspend-resume-contract.sh :: good: contract valid, no new unit (rc=0)
PASS check-suspend-resume-contract.sh :: bad: new systemd service without a staged contract update (rc=1)
PASS check-suspend-resume-contract.sh :: good: new systemd service with the contract staged (rc=0)
PASS check-tool-pins-skew.sh :: good: pins present and python >= 3.11 (rc=0)
PASS check-tool-pins-skew.sh :: bad: config/tool-pins.json missing (rc=1)
PASS check-tool-pins-skew.sh :: bad: python below the 3.11 floor (rc=1)
PASS check-required-checks-parity.sh :: good: file equals the readable policy (rc=0)
PASS check-required-checks-parity.sh :: bad: file lists a check the policy lacks (rc=1)
PASS check-required-checks-parity.sh :: bad: empty required list (rc=1)
PASS check-agent-auth-policy.sh :: good: shipped policy passes the lint (rc=0)
PASS check-agent-auth-policy.sh :: bad: class grants an undeclared scope (rc=1)
PASS check-agent-auth-policy.sh :: bad: scope without guidance (rc=1)
gate-mutation: 51/51 passed, 0 skipped, 0 failed; 17 gates mutated here, 20 covered elsewhere
```

`bash scripts/governance/check-script-header-standards.sh`

Exit 0

```text
[script-header] PASS: header standards validated (1 files checked).
```

`ruff check scripts/governance/compile-system-ladder.py scripts/testing/test-system-ladder.py`

Exit 0

```text
All checks passed!
```

`bash scripts/governance/tier0.d/check-ci-test-coverage.sh`

Exit 0

```text
[tier0.d/check-ci-test-coverage] PASS (861 tests: 774 declared, 87 exempt)
```

`python3 -m py_compile scripts/governance/compile-system-ladder.py scripts/testing/test-system-ladder.py scripts/testing/test-tier0d-gate-mutation.py`

Exit 0

```text

```

`bash -n scripts/governance/tier0.d/check-system-ladder.sh`

Exit 0

```text

```
