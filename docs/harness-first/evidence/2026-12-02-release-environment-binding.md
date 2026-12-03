# Release environment binding for harness-sdk-release

## Objective

Bind the secret-reading and OIDC-minting publish jobs in `.github/workflows/harness-sdk-release.yml` to the GitHub
Environment `release` (settings probed 2026-12-02, see "GitHub Environment probe" below), so that a
same-repo PR cannot read `NPM_TOKEN` or mint an id-token from its own workflow edit. Add a static test that keeps the
binding enforced.

## Workflow/Session IDs

- Branch: `fix/release-environment-binding` (from `origin/main` at 9cd87b8f0)
- Worktree: `.claude/worktrees/agent-a54164eeeca380bb9`
- Background tier0 task: bt8yeqtfl

## Delegation Decision

No sub-agent was spawned. The owner's instruction was a bounded slice (one workflow, one test, one doc), so it was
executed inline in the assigned worktree.

## Commands Executed

- `git fetch origin main`; `git switch -c fix/release-environment-binding origin/main`
- `python3 scripts/testing/test-release-workflow-environment.py` (before the workflow edit: FAIL, see Validation Evidence)
- Edits: `environment: release` added to jobs `publish-pypi` and `publish-npm`; `if:` conditions unchanged
- `python3 scripts/testing/test-release-workflow-environment.py` (after: PASS)
- `python3 -c "import yaml, glob; ..."` (safe_load of every `.github/workflows/*.y*ml`)
- `python3 scripts/governance/check-workflow-masks.py`
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`
- `python3 scripts/testing/test-ci-checks-manifest.py`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence

Fail before (unmodified workflow):

```
test-release-workflow-environment: FAIL: job publish-pypi needs environment: release (secrets or id-token: write, or a publish job)
test-release-workflow-environment: FAIL: job publish-npm needs environment: release (secrets or id-token: write, or a publish job)
exit=1
```

Pass after:

```
test-release-workflow-environment: PASS
exit=0
```

Job environments after the change: `validate` none (it reads no secrets and has no id-token write), `publish-pypi`
`release`, `publish-npm` `release`.

- YAML parse of all workflows: OK
- `check-workflow-masks.py`: PASS
- `check-ci-test-coverage.sh`: PASS (830 tests: 743 declared, 87 exempt)
- `test-ci-checks-manifest.py`: exit 0
- `tier0-validation-gate.sh --pre-commit`: `Passed: 75, Failed: 0`, `OK: All Tier 0 gates passed`

The test asserts three things on the parsed workflow: publish jobs must declare `environment: release`; any job that
references `secrets.*` (or `secrets:`) or grants `id-token: write` (or `write-all`) must be bound to `release`; and the
top-level config must not read secrets or grant id-token. It also self-checks, on a synthetic workflow, that each mutation (including case, bracket and whole-context secrets forms) is
rejected with a specific finding.

## GitHub Environment probe

Run by the orchestrator on 2026-12-02 (not by the static test):

```
gh api repos/MasterofNull/NixOS-Dev-Quick-Deploy/environments/release
  -> protection_rules: required_reviewers (MasterofNull); branch_policy with custom_branch_policies: true
gh api repos/MasterofNull/NixOS-Dev-Quick-Deploy/environments/release/deployment-branch-policies
  -> branch main; tag harness-sdk-v*
```

## Rollback Plan

Revert the commit: removes the two `environment: release` lines, the test, its `config/ci-checks.json` entry and its
`test.yml` `--only` line. Reverting restores the prior behavior (no environment gate). Re-deploying would then depend on
the `if:` conditions alone, which is the state the secrets audit flagged.

## Residual Risk

- NPM_TOKEN does not exist anywhere yet (not in repo secrets, not in the `release` environment). The npm job skips
  publishing when it is empty. If a token is ever added, it must be created as an environment secret on `release`,
  not a repository secret, so the binding actually protects it.
- The `release` environment's settings are verified only by the dated probe above, not by the static test; the test
  proves only that the workflow requests the environment. Settings drift after 2026-12-02 would not be caught.
- Tier0 gates are static. No live release run was performed.

## Hint Feedback

No hints were consulted for this slice. No hint feedback to report.
