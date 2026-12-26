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

All commands exited 0. The test ran ShellCheck and ten isolated Git scenarios (including `TIER0_CI=1 --pre-commit`, `--pre-deploy`, and missing `origin/main` fail-closed, with `clean_git_env` stripping hook `GIT_*` variables). Before fixing the `TIER0_CI=1` branch check, `tier0_ci committed`, `pre-deploy committed`, and `missing origin/main` failed because committed branch additions were skipped when `$1=--pre-commit` with `TIER0_CI=1`.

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
tier0_ci committed: exit 1 [tier0.d/check-no-new-aq-cli] FAIL: scripts/system/aq-foo added. Name new CLIs ouros-* instead of aq-*.
pre-deploy committed: exit 1 [tier0.d/check-no-new-aq-cli] FAIL: scripts/system/aq-foo added. Name new CLIs ouros-* instead of aq-*.
missing origin/main: exit 1 [tier0.d/check-no-new-aq-cli] FAIL: origin/main ref missing in --pre-commit (TIER0_CI=1) mode; failing closed.
All checks passed!
gate-mutation: 58/58 passed, 0 skipped, 0 failed; 18 gates mutated here, 27 covered elsewhere
```

## Rollback Plan

Revert the integrated slice together with its CI registration.

## Residual Risk

Non-`--pre-commit` modes and `TIER0_CI=1` require `origin/main` to exist and fail closed when absent.

## Hint Feedback

The PM tracker extension supplied the mode and output conventions. Disabling rename detection ensures copied content cannot mask a new CLI path.
