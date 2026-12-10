# Release environment binding for harness-sdk-release

## Objective

Bind the secret-reading and OIDC-minting publish jobs in `.github/workflows/harness-sdk-release.yml` to the GitHub
Environment `release` (settings probed 2026-12-02, see "GitHub Environment probe" below), so that a
same-repo PR cannot mint a `release`-environment-scoped OIDC token or read `release` environment secrets without passing
the environment's reviewer and branch/tag gates. Add a static test that keeps the binding in the workflow. The binding
does not stop a same-repo PR from editing the workflow to drop it (see Residual Risk).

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

Secret-listing probes (names only), run read-only on 2026-12-02 (round r3):

```
$ GH_PAGER=cat gh api repos/MasterofNull/NixOS-Dev-Quick-Deploy/actions/secrets --jq '.secrets[].name'
(no output; exit=0; .total_count = 0)
$ GH_PAGER=cat gh api repos/MasterofNull/NixOS-Dev-Quick-Deploy/environments/release/secrets --jq '.secrets[].name'
(no output; exit=0; .total_count = 0)
```

Static-test scanner regression (r3): `_reads_secrets` previously ended an expression at the first `}}` even inside a
single-quoted literal, so `${{ '}}' && secrets.NPM_TOKEN }}` and `${{ format('}}{0}', secrets.NPM_TOKEN) }}` evaluated
as non-secret. It now scans for `}}` outside `'...'` literals (`''` escape handled). Those forms plus
`${{ 'it''s }}' && secrets.NPM_TOKEN }}` are in `_self_check()`.

```
$ python3 scripts/testing/test-release-workflow-environment.py
test-release-workflow-environment: PASS            (exit=0)
$ <same test with the old first-"}}" scan restored>
test-release-workflow-environment: SELF-CHECK FAIL: bypass form ${{ '}}' && secrets.NPM_TOKEN }}: ... got []
test-release-workflow-environment: SELF-CHECK FAIL: bypass form ${{ format('}}{0}', secrets.NPM_TOKEN) }}: ... got []
test-release-workflow-environment: SELF-CHECK FAIL: bypass form ${{ 'it''s }}' && secrets.NPM_TOKEN }}: ... got []
```

## Rollback Plan

Revert the commit: removes the two `environment: release` lines, the test, its `config/ci-checks.json` entry and its
`test.yml` `--only` line. Reverting restores the prior behavior (no environment gate). Re-deploying would then depend on
the `if:` conditions alone, which is the state the secrets audit flagged.

## Residual Risk

- NPM_TOKEN does not exist anywhere yet: the secret-listing probes above returned zero secrets for both the
  repository and the `release` environment. The npm job skips
  publishing when it is empty. If a token is ever added, it must be created as an environment secret on `release`,
  not a repository secret, so the binding actually protects it.
- The `release` environment's settings are verified only by the dated probe above, not by the static test; the test
  proves only that the workflow requests the environment. Settings drift after 2026-12-02 would not be caught.
- The binding is not a hard boundary against a same-repo PR: a PR branch can edit the workflow to remove
  `environment: release` and mint an OIDC token without the `release` environment claim. The binding only prevents
  minting a `release`-scoped token. PyPI Trusted Publisher must therefore pin environment `release` (not probed here;
  PyPI-side setting) so tokens lacking that claim are rejected. Until verified, treat PyPI publishing as unprotected
  against workflow edits.
- Tier0 gates are static. No live release run was performed.

## Hint Feedback

No hints were consulted for this slice. No hint feedback to report.

## Manifest merge defect (2026-12-10)
The original ci-checks.json hunk added id/cmd/paths for release-workflow-environment-test without an opening brace, so the keys landed inside the contracts-ci-trust-test object (JSON last-key-wins clobbered that check and the new id never registered; CI: check-ci-test-coverage FAIL, which was the parity-scorecard-gate failure). Fixed as a separate object; guard added: test-ci-checks-manifest.py test_no_duplicate_json_keys (rejects duplicate keys). After the fix: run-ci-checks --only release-workflow-environment-test and --only contracts-ci-trust-test both PASS; tier0.d/check-ci-test-coverage PASS.
