# Candidate verdict: audited native-ruleset decision

## Outcome

Do **not** add a repository-defined aggregate verdict workflow. A workflow
started by `pull_request` is selected from the pull request's commit, so a
contributor can change its expected-check catalog or its success logic in the
same change it is meant to protect. Polling the Checks API does not repair
that authority problem and introduces a second one: an aggregate can be green
before a delayed or skipped producer exists.

The live effective `main` ruleset is **28629929**. It is active, has no bypass
actors, and requires five GitHub Actions contexts (app ID `15368`):
`review-disposition`, `Unit Tests`, `Security Configuration Audit`, `Gitleaks
Secret Scan`, and `Repo Structure Lint`. The owner has now changed
`strict_required_status_checks_policy` from `false` to **`true`**, with those
five source-bound checks unchanged; the before/after configuration comparison
and effective-ruleset endpoint were verified.

This slice adds no executable workflow. Strict mode creates a useful native
merge constraint, but it is not yet an authoritative candidate verdict: the
producer definitions remain candidate-controlled.

## Minimal-code decision

1. **YAGNI:** no aggregator, polling loop, reusable workflow, or new action.
2. **Reuse native enforcement:** the existing strict rule makes the required
   checks fresh for the current base, but does not make their PR-editable
   producer definitions trusted.
3. **No inferred applicability:** path-filtered workflows are outside the
   binding set until they publish a stable terminal producer for every PR, or
   a base-owned policy explicitly computes their applicability.

## Source-binding limit and current required contexts

Selecting GitHub Actions as a required check's source pins the check to the
Actions app (`15368` here); it does **not** identify a particular workflow or
job definition. Two Actions workflows cannot be distinguished this way. A
pull request that can edit its workflow can alter a same-named producer or
make it skip. Native required checks can also accept `success`, `skipped`, and
`neutral` conclusions. Source binding prevents another app from publishing the
context, but is not a trusted anchor for a candidate-controlled Actions
producer.

The following workflows trigger on every pull request to `main` today (no
`paths` filter):

| Workflow path | Candidate terminal producer(s) | Binding assessment |
| --- | --- | --- |
| `.github/workflows/gitleaks.yml` | `Gitleaks Secret Scan` | Currently required; producer definition remains candidate-controlled. |
| `.github/workflows/security.yml` | `Security Configuration Audit`, `Secret Detection` | `Security Configuration Audit` is currently required; producer definition remains candidate-controlled. `Security Summary` is excluded: it has no explicit failure assertion. `Nix Closure Vulnerability Scan` is conditional. |
| `.github/workflows/test.yml` | The named non-conditional jobs, including `Repo Structure Lint`, `Skill Governance Lint`, `Flake Validation`, `Syntax Validation`, and `Security Scanning` | `Repo Structure Lint` is currently required; producer definition remains candidate-controlled. Others need live context inventory before selection. `Build & Package` is tag-only and excluded. |
| `.github/workflows/tests.yml` | `repo-structure-lint`, `flake-first-roadmap-verifier`, `parity-scorecard-gate`, plus matrix-expanded `unit-tests` | Do not select yet: job names are not all explicit/stable, and the matrix expansion needs a live context inventory. |
| `.github/workflows/tests-legacy.yml` | `Unit Tests`, `Integration Tests` | `Unit Tests` is currently required; producer definition remains candidate-controlled. `Integration Tests` remains unselected pending live inventory. |

No path-filtered workflow is a required producer: `confine-tests`, SDK
release validation, memory benchmarks, Nix build, Rust, ShellCheck,
test-coverage, and validate-shell-scripts all legitimately omit checks for
some changes. `review-disposition.yml` uses `pull_request_target` and remains
a separate trusted-base policy check, not a candidate-SHA verdict.

## Strict mode: practical effect and cost

With `strict=false`, PR A can be green against `main` at M and still merge
after PR B advances `main` to M+1. With the now-active `strict=true`, PR A
must update/rebase and obtain fresh required checks before merging. This closes
the stale-base race, but every intervening merge can cause another full CI pass
and delay queued PRs. Several concurrent PRs can repeatedly rebase/retest, so
throughput falls in exchange for testing against the actual base-plus-head
candidate.

If merge queue is enabled, each required workflow must also handle
`merge_group`. The current workflow inventory does not establish that; enabling
the queue first would leave required checks absent and block merges.

## Remaining administrator verification

1. On a clean same-repository PR **and** a fork PR, record the exact check
   context and GitHub App identity for every intended producer. Reject a
   context if it is absent on either class of PR, duplicated, or can be
   produced by another workflow/app.
2. Verify with three live PRs: a producer failure blocks; an intentionally
   absent/renamed producer blocks; and a clean, rebased PR passes. Preserve
   the settings export and check-run URLs as release evidence.

GitHub documents that required checks can be source-bound, strict checks
require the branch to be current with its base, and duplicate job names across
workflows make required checks ambiguous. Relevant references: [ruleset
status-check rules](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets),
[creating repository rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/creating-rulesets-for-a-repository),
and [protected-branch status checks](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches).

## Graduation criteria for any code-owned diagnostic

A future read-only diagnostic may summarize these checks, but it remains
non-binding until all of the following are true:

- its definition is selected from a protected base-owned ref (not the PR
  head), with a reviewed immutable expected-check policy;
- every producer is unconditional or has a base-owned applicability verdict;
- every producer has unique identity beyond its shared Actions-app source;
- it evaluates the exact merge candidate and fails closed for absent,
  pending, neutral, skipped, cancelled, or failed required producers; and
- a strict native rule still requires the underlying producers. The diagnostic
  must never become the sole merge gate merely because it is green.
