## Objective

Require ouros-* names for new CLI paths under scripts while allowing existing aq-* files to change or retire.

## Workflow/Session IDs

codex-20261225-212007-494cc8

## Delegation Decision

One headless implementer handled the gate and tests. The orchestrator owns Tier-0 integration.

## Commands Executed

```sh
bash -n scripts/governance/tier0.d/check-no-new-aq-cli.sh
python3 scripts/testing/test-no-new-aq-cli-ratchet.py
python3 -m py_compile scripts/testing/test-no-new-aq-cli-ratchet.py
ruff check scripts/testing/test-no-new-aq-cli-ratchet.py
basedpyright scripts/testing/test-no-new-aq-cli-ratchet.py
```

## Validation Evidence

All commands exited 0. The test ran ShellCheck and seven isolated Git scenarios.

```text
bash -n: PASS
shellcheck: PASS
aq: exit 1 [tier0.d/check-no-new-aq-cli] FAIL: scripts/system/aq-foo added. Name new CLIs ouros-* instead of aq-*.
ouros: exit 0 [tier0.d/check-no-new-aq-cli] PASS: no new aq-* CLI paths
edit: exit 0 [tier0.d/check-no-new-aq-cli] PASS: no new aq-* CLI paths
delete: exit 0 [tier0.d/check-no-new-aq-cli] PASS: no new aq-* CLI paths
rename: exit 0 [tier0.d/check-no-new-aq-cli] PASS: no new aq-* CLI paths
ci committed: exit 1 [tier0.d/check-no-new-aq-cli] FAIL: scripts/system/aq-foo added. Name new CLIs ouros-* instead of aq-*.
ci staged: exit 1 [tier0.d/check-no-new-aq-cli] FAIL: scripts/system/aq-foo added. Name new CLIs ouros-* instead of aq-*.
All checks passed!
0 errors, 0 warnings, 0 notes
```

## Rollback Plan

Revert the integrated slice together with its CI registration.

## Residual Risk

CI checks staged additions only when origin/main is absent. Full Tier-0 execution is delegated.

## Hint Feedback

The PM tracker extension supplied the mode and output conventions. Disabling rename detection ensures copied content cannot mask a new CLI path.
