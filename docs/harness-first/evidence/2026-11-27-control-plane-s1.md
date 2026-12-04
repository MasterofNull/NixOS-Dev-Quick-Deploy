# Control-plane consolidation S1 (contract guard, CI trust boundary, ADRs)

## Objective

Slice S1 of the control-plane consolidation plan (rev 5, amended to rev 5.1): a Rust contract guard driven by `config/system-state-authorities.yaml`, run always in tier0 and as a required CI check (unprivileged `pull_request`, base-built checker, candidate as data; rev 5.2 removed the privileged `pull_request_target` half); a derived `CONFIG_SCHEMA_REGISTRY`; ADRs 0001-0015; the architecture summary and Phase 0 evidence moved under `docs/`; the stale switchboard schema path recorded as a dated exception. S1 was built in two parts: S1A (the crate, registry fields, tier0 check) and S1B (this document's CI trust boundary, derived registry, ADRs, docs, amendment).

Not done here: GitHub branch protection must list `contracts-boundaries` and `contracts-candidate` as required status checks (repository setting, owner act); the real `model-coordinator` schema (S3); the other four dangling `$schema` references listed under Residual Risk.

## Workflow/Session IDs

- Plan: `.agents/plans/control-plane-consolidation-20261122/` (DESIGN.md rev 5.2, REVIEW-R5.md "Amendment rev5.1" and "Amendment rev5.2").
- Worktree: `.claude/worktrees/agent-a427f5668420a28de`, branch `worktree-agent-a427f5668420a28de`, PR #898; original base `1e0f03a59`; rev 5.2 and round 4 fixes staged on top of head `5e97b25c5` (see "Rev 5.2 validation and review round 4" below).
- Author: Simurg@claude/sonnet#s1-part-b (headless implementer, explicit `sonnet` override).
- Reviewer: to be chosen from the lane-eligibility registry at review time (see Delegation Decision).

## Delegation Decision

Rule 18 record (also in REVIEW-R5.md "S1 author substitution"). The S1 plan reserves Codex as author for the Rust crate and CI. Codex was usage-limited twice on 2026-11-27, so S1 is authored by Claude Sonnet with an explicit `sonnet` model override as a headless implementer. The reason is availability, not a capability gap. The reviewer must be a non-author lane chosen from the registry at review time: Codex when available, else Gemini (reviewer), else Opus (same vendor, different model, last resort, flagged). Sonnet holds a reviewer grant but may not review this slice (never self-review). Binding acceptance under D11 is a non-author Codex or Claude lane (Opus for Claude, since Sonnet holds no binding-acceptance grant). Local Qwen was not used for S1B: the work is multi-site and trust-critical, outside the local capability envelope.

## Commands Executed

All inside the worktree; no commit, no push, no rebuild.

- `cargo build --release -p harness-contracts`, `cargo fmt --all -- --check`, `cargo clippy --workspace --all-targets -- -D warnings`, `cargo test --workspace`.
- `scripts/governance/contracts-corpus.sh target/release/harness-contracts .` (known-bad corpus).
- `python3 scripts/testing/test-contracts-ci-trust.py` (N2, N4, N8), `python3 scripts/testing/test-config-schema-derived.py`, `python3 scripts/testing/test-config-loader.py`, `bash scripts/governance/tier0.d/check-config-contracts.sh`.
- `python3 scripts/governance/check-workflow-masks.py` (the N8 lint `check-workflow-trust.py` ran here before rev 5.2 and is removed).
- `harness-contracts --root . contracts --write-lock` after the schema edits (contracts/.lock).
- Seeded refusal: staged `scripts/ai/aq-role-route-canary.py` (import of a K1 module from K2) and `scripts/ai/corpus-canary.sh` (`eval "$CMD"`), ran `scripts/governance/tier0.d/check-contracts.sh --pre-commit`, then unstaged and moved both out of the tree.
- `python3 scripts/governance/tier0.d/check-plan-paths.py`, then the full `scripts/governance/tier0-validation-gate.sh --pre-commit` (result below).

## Validation Evidence

S1A mutation results (reproduced this session as the trusted corpus `tests/contracts-corpus/cases`, run through `scripts/governance/contracts-corpus.sh`; the S1A author's own mutation log was not available to this session). Each case mutates a throwaway git repo built from the trusted tree and requires the checker to fail with a specific message:

| Case | Mutation | Required result | Observed |
|---|---|---|---|
| ok-clean-tree | none (control) | `PASS: contracts` | PASS |
| n1-deleted-decision-row | delete the D06 row | `decision row D06 was deleted` | fails as required |
| n3-extended-exception-expiry | extend a baseline exception expiry | message contains `expiry` | fails as required |
| n7-edited-published-schema | edit a locked schema | `changed since it was locked` | fails as required |
| n5-dynamic-call-in-scope | unannotated `eval` in scanned scope | message contains `dynamic` | fails as required |

Unit tests: `cargo test --workspace` 36 passed at the round 2 head (26 at first writing) (includes n1, n3, n5, n6, n7 cases in `contracts.rs` and `boundaries.rs`); `cargo fmt` and `cargo clippy -D warnings` clean.

N2, N4, N8 (`scripts/testing/test-contracts-ci-trust.py`, PASS). Each runs the unfixed behaviour next to the fix:

- N2, a checker edited to return success. Without the corpus, a stub that prints PASS and exits 0 is accepted on a known-bad tree (asserted: rc 0). With `contracts-corpus.sh` run from the trusted checkout it fails (rc non-zero), and the packaged checker passes the same corpus, so the corpus is satisfiable.
- N4, a candidate weakens the corpus. When the corpus is read from the candidate (every case rewritten to expect a pass), the lying stub passes (asserted: rc 0). Read from the trusted root, the stub still fails. `.github/workflows/contracts-candidate.yml` (`contracts-candidate` job) checks the base commit out into `trusted/` and runs the runner and corpus from there.
- N8, privileged-context invariant: REMOVED from S1 by owner decision B (2026-12-02) together with the `pull_request_target` job and `check-workflow-trust.py`; it returns with slice S1e. The test now asserts the shape of the two unprivileged workflows instead (see "Scope change rev 5.2").

N6 (derived registry), `scripts/testing/test-config-schema-derived.py`: a registered model with no `config_files` row and a row with no model both fail; the real tree is 1:1 (`config/switchboard-profiles.yaml`). `reference_exceptions` keeps the stale `./schemas/model-coordinator-schema.json` as a dated exception to 2027-03-31 (slice S3); the test fails if the exception goes stale or expires.

Seeded refusals (`tier0.d/check-contracts.sh --pre-commit`, staged canaries, rc 1):

- `scripts/ai/aq-role-route-canary.py:2: import: import 'lib.task_registry' crosses K2 -> K1; owner: K1 (must name: contracts.events)`
- `scripts/ai/corpus-canary.sh:2: dynamic: dynamic construct eval; owner: UNASSIGNED (must name: annotate with `# contract: <id>` naming the enforcing contract)`

After removal the same command prints PASS for contracts and boundaries. A required-CI refusal on a seeded violation in a throwaway PR cannot be shown before the workflows exist on `main`: the `contracts-boundaries` workflow treats a base without the guard as a bootstrap (warning, exit 0) and the owner must set the required check first. Its same-repo residual is stated under Residual Risk.

Latency (2026-11-27, release build, whole repo): `contracts --base-ref` 33 ms, whole-tree `boundaries` 905 ms over 1415 scanned files, `boundaries --staged` 93 ms, `decisions --count` 12 ms; `check-contracts.sh --pre-commit` about 0.45 s wall.

Matrix counts (`harness-contracts decisions --count`): 28 rows; overlapping rows 7 verified, 4 carried, 5 unverified; excess-writer total unknown (17 rows lack a verified writer list), no upper bound; 6 verified orphans, 1 new, 5 single-owner.

tier0 (`scripts/governance/tier0-validation-gate.sh --pre-commit`, full run in the worktree): first run failed 3 gates caused by this slice or S1A and fixed here (basedpyright on `test-contracts-ci-trust.py`; `check-contracts.sh` had no gate-mutation case and `check-config-contracts.sh`'s mutation sandbox lacked the registry YAML, both fixed in `test-tier0d-gate-mutation.py`, now 40/40; `test-plans-index.py` needed `.plan-classification.json`; `check-ci-test-coverage` needed `--only` entries in `test.yml`). Final run at the round 2 head: Passed 76, Failed 0, exit 0 (superseded by the round 4 run below: Passed 78, Failed 0). Non-blocking WARNs seen: lane-hook parity (2 gaps) and review-receipt audit items on PRs 868-877, none from this change.

## Review round 2 (Gemini REQUEST_CHANGES on head 569ad3870)

Fails-without-the-fix method: a detached worktree of `569ad3870` (and one of `d44b01381~1` for the dispatch fix) holds the NEW tests and the OLD code. Outputs below are from those runs; every new case is green on the fixed tree (`cargo test --workspace` 36 passed, `test-contracts-guard-cli.py` PASS, `test-contracts-ci-trust.py` PASS).

| Finding | Fix | New test | Output on the old code |
|---|---|---|---|
| HIGH candidate and trusted corpus share a job | `contracts-candidate.yml` split: `build-candidate` (candidate checkout only, uploads the binary) and `contracts-candidate` (base checkout only, downloads the artifact, trusted tree read-only, tree-clean check after the run) | `candidate_workflow_isolation` in `test-contracts-ci-trust.py` | `isolation assert FAILS on HEAD workflow: candidate build and corpus run must be separate jobs` |
| HIGH base ratchet ignores new contexts, added paths and modules | `check_base` rejects a new context, an added path or module, and a changed `contract_package`; narrowing `allowed_imports` stays allowed | `context_map_is_frozen_against_the_base` (new context K99, longer shadowing path, `lib/` rooting prefix, module, package) and two CLI cases | `test contracts::tests::context_map_is_frozen_against_the_base ... FAILED`; CLI: `PASS: contracts (...; base ratchet applied)` for both bypasses |
| HIGH workflow-trust lint bypasses (substitution, variable or absolute-path scripts, env taint, `\|2` indicators, more) | post-materialisation steps are allowlist-only (read-only git, non-exec builtins, the prebuilt checker by exact path or an in-step `BIN`), no substitution, no `${{ }}`, no `shell:`, `uses:` limited to checkout and artifact actions, env-routed head refs taint the job, block scalar indicators parsed | 19 bypass workflows and 2 allowed shapes in `test-contracts-ci-trust.py` | 18 of the 19 bypasses are NOT detected by the old lint (the 19th, `. ./x`, was caught by the old `./` rule) |
| MEDIUM quoted top-level key differential with PyYAML | any column-0 form other than a plain key, comment or blank fails closed; quotes inside a key fail | `quoted_and_unusual_top_level_keys_fail_closed` and a CLI case (`"decisions": []` after a skipped section) | `yaml::tests::quoted_and_unusual_top_level_keys_fail_closed ... FAILED`; CLI: `PASS: contracts (1 decisions ...)` (the override is silently ignored) |
| MEDIUM `read_working` follows symlinks | the path is canonicalised and must stay inside the root, be a regular file and be under 16 MiB; the scan treats a dangling link as unreadable. In-repo tracked symlinks (three in `scripts/`) still read | CLI cases: symlink to `/dev/zero`, dangling symlink | `FAIL symlink in scope fails closed: timed out reading the /dev/zero symlink`; dangling: `PASS: boundaries (2 files scanned ...)` |
| MEDIUM scope-gate CLI test cannot fail | asserts the diagnostic `scope-gate requires at least one owned path` | `--root contracts is a path, not the subcommand` | pre-`d44b01381` binary: `FAIL: unknown option 'scope-gate'` (the old assertion `rc != 0` also passed there) |
| MEDIUM maintenance test never ran `maintenance: true` | test now calls `check` with `maintenance: true` and asserts the expiry failure | `expired_exception_warns_but_fails_in_maintenance` | Not a code bug: the maintenance behaviour was already correct, so the strengthened test passes on the old code too; the gap was the vacuous test, not the guard |
| MEDIUM stale evidence | this section | n/a | n/a |
| LOW temp directory leak | `mktemp()` registers each directory, removed at the end of `main` | n/a | n/a |

Whole-tree guard drift fixed in the same round (not a review finding): main moved after the S1 baseline. `#904` added one `spec_from_file_location` call to `aistack.py` and `#903` a computed `getattr` in `oncalld_engine.py`, so `check-contracts.sh --ci` failed on the head with `baseline allows 21, found 22` and an unannotated `getattr`. The ratchet forbids growing a baseline count, so the fix is at the producer: `# contract: D20` on the control-channel loader, and `logging.getLevelNamesMapping()` in place of the computed `getattr`. After this, `check-contracts.sh --ci` reports `PASS: boundaries (1418 files scanned, 716 calls within the dated baseline, 0 new violations)`.

Residual: the corpus job runs the candidate binary under the runner's own user with the base tree read-only plus a post-run clean-tree check; a binary that chmods and restores the tree is not prevented, only detected if it leaves a change. Both `contracts-boundaries` and `contracts-candidate` (and its `build-candidate` dependency) must be required status checks; that is an owner repository setting. Until `contracts-candidate` is required, a PR that neuters the checker passes `contracts-boundaries`.

## Scope change rev 5.2 (owner decision B, 2026-12-02)

Decision: "defaults", after Codex and Gemini both answered AGREE on option B. The privileged path leaves S1.

- Removed (`git rm`; history is the archive): `scripts/governance/check-workflow-trust.py` (the N8 lint), its `workflow-trust-boundary` entry in `config/ci-checks.json`, and the N8 half of `scripts/testing/test-contracts-ci-trust.py`. Both the workflow and the lint were first added in this PR and never reached `main`, and earlier removals of governance scripts (for example #637 and #760) used `git rm`, so no archive copy is made. The test check id `check-workflow-trust-test` is renamed `contracts-ci-trust-test` (`config/ci-checks.json`, `.github/workflows/test.yml`).
- Replaced: `.github/workflows/contracts-boundaries.yml` is now a `pull_request` workflow (job name `contracts-boundaries` unchanged). It checks out `github.event.pull_request.base.sha` into `base/`, builds `harness-contracts` there, fetches `github.event.pull_request.head.sha` as data into a detached worktree (`core.hooksPath=/dev/null`, LFS smudge and process filters off), and runs the base-built binary's `contracts --base-ref <base sha>` and `boundaries` over it. `permissions: contents: read`, `persist-credentials: false`, no secrets, no `${{ }}` inside any `run:` (shas arrive through `env:`). `contracts-candidate.yml` is kept; only a comment changed.
- Test: `workflow_shapes()` in `test-contracts-ci-trust.py` asserts, for both workflows, no `pull_request_target`, no `secrets.` or `GH_TOKEN`, `contents: read`, no `paths:` filter, `persist-credentials: false`; for `contracts-boundaries` additionally the base-sha checkout, the build before the candidate fetch, the head sha pinned to the event, hooks and filters off, the base-built binary path, and no expression interpolation in `run:`. This is a text-shape check; the new workflow has not run on GitHub yet.

### Secrets audit (`rg -n 'secrets\.' .github/workflows`, 2026-12-02)

Fifteen of the sixteen workflow files trigger on `pull_request`; `review-disposition.yml` is `pull_request_target` (it uses only the built-in `github.token`, `contents: read` and `pull-requests: read`). Secret references:

| Reference | Where | Reachable from a `pull_request` run? |
|---|---|---|
| `secrets.GITHUB_TOKEN` | `test.yml` job `harness-first-owner-approval` (`if: github.event_name == 'pull_request'`, `contents: read`, `pull-requests: read`) | Yes: the automatic per-run token, read-only here; read-only on a fork PR regardless. Not a stored repository secret. |
| `secrets.NPM_TOKEN` | `harness-sdk-release.yml` job `publish-npm` (job env), gated `if: startsWith(github.ref, 'refs/tags/harness-sdk-v') || (workflow_dispatch && inputs.publish == 'true')` | The workflow triggers on `pull_request`, but this job is skipped on a pull request, so the secret is not exposed to a PR run as written. A same-repo PR that edits the workflow could drop the `if` and read it (fork PRs receive no repository secrets). This is the standing same-repo-PR exposure of any repository secret, independent of S1. |
| `id-token: write` | `harness-sdk-release.yml` job `publish-pypi` (same gate) | Not a secret; same gating. |
| `github.token` | `review-disposition.yml` (`pull_request_target`) | Not from `pull_request`. |

The other `secrets` matches are text (`mySystem.secrets.enable` fixtures, a hardcoded-secret grep in `test.yml`, `secrets-scan` job names in `security.yml`). `contracts-boundaries.yml` and `contracts-candidate.yml` reference no secret, no `GH_TOKEN` and no write permission, and the test asserts it. Open item for the owner, not fixed here (outside S1): hold `NPM_TOKEN` in a protected GitHub `environment` with required reviewers so a PR-edited workflow cannot read it.

## Rollback Plan

Nothing is committed. Before commit, `git restore --staged` and revert of the worktree discards S1B. After merge: the `contracts-boundaries` workflow is a no-op until `contracts-boundaries` is made required, so removing the required check (owner act) disables it; `tier0.d/check-contracts.sh` is one file and can be reverted in one commit; the registry additions are additive YAML fields that the Python checker ignores; `CONFIG_SCHEMA_REGISTRY` falls back to an empty registry if the YAML cannot be read, and `check-config-contracts.sh` then fails loudly. Rev 5.1 text changes revert with the plan files.

## Residual Risk

- The `contracts-boundaries` check is not required until the owner adds it in repository settings; the bootstrap rule (base without the guard passes with a warning) is closed once the guard is on `main`.
- The candidate head sha is fetched by value (anonymously, public repo) and checked out as a detached worktree with hooks and LFS filters disabled; it is read as data. `read_working` (guard.rs) canonicalises each path and refuses anything that resolves outside the root, is not a regular file, or exceeds 16 MiB, so a candidate symlink is not followed out of the tree; a dangling link is treated as unreadable. The job holds no secrets and no write token.
- The `contracts-boundaries` job builds the base checker with `cargo` on the runner (no vendored crates today, so no network step); a future crate dependency adds a supply-chain input to that job.
- SAME-REPO WORKFLOW-EDIT RESIDUAL (stated plainly, not solved in S1): for a same-repo `pull_request`, GitHub runs the PR's own copy of `contracts-boundaries.yml`. A PR that edits that file (for example to skip the checker, or to build a binary that prints PASS) can still report success under the required name `contracts-boundaries`. The base-built checker cannot defend against a workflow that never calls it. `contracts-candidate` does not close this: it judges the candidate's checker, and it too runs from the PR's own workflow file. Mitigation until S1e: a human reviewer must read any diff under `.github/workflows`; branch protection requires review. Closure is slice S1e (fixed, hash-pinned privileged workflow, due 2026-12-16, prerequisite of S12). This is a known weaker posture than the earlier `pull_request_target` design, accepted by the owner because that design put a privileged token next to a build step.
- Four other configs carry a dangling `$schema` (`capability-lifecycle-registry`, `reasoning-profiles`, `route-aliases`, `tool-pins`). They are not in `reference_exceptions` yet and are not gated; log and register them with their owning slices.
- The writer total stays unknown until each row has a verified writer list; no zero claim is made.
- Rev 5.1 changes bound files (DESIGN.md, tracker.json) and needs re-review; F2 (S12 acceptance wording) is deferred to the S12 slice as listed.
- Dynamic calls: an annotated site is not proven safe (scanner limit declared in DESIGN.md).

## Rev 5.2 validation and review round 4 (Gemini findings on head 5e97b25c5)

Fixes staged on top of `5e97b25c5`. Current validation:

- `cargo test --workspace`: 38 passed, 0 failed (was 37 plus the new `event_ownership_is_ratcheted_and_unique`).
- Fail-before for the event-ownership fix: the same test appended to the head-`5e97b25c5` `contracts.rs` in a scratch copy panics (no `is claimed by both`, `context changed`, `gained event claim` or `already owned by` failure). The two new corpus cases against that unfixed binary: `contracts-corpus: FAIL n10-decision-context-moved ... got rc=0` and `FAIL n11-event-claim-gained ... got rc=0`; against the fixed binary `contracts-corpus: PASS (8 cases)`.
- Event ownership: `contracts::check` now fails duplicate event names across decisions; the base ratchet fails a changed `context`, a gained or dropped `events[]` claim on an existing row, and a new row claiming an event the base already assigns to another row.
- Rev 5.2 workflow shape. Pre-fix workflows (`git show 7bd145ebd:.github/workflows/contracts-boundaries.yml` and `contracts-candidate.yml`, three `pull_request_target` occurrences) run through `workflow_shapes()`: `AssertionError: .github/workflows/contracts-boundaries.yml: no privileged trigger in S1`. Current workflows: `workflow_shapes PASS`.
- `${{`-in-`run` check is now structural (`yaml.safe_load`, then a linear `in` scan of every step's `run`). Mutation: inserting `echo ${{ github.event.pull_request.head.sha }}` as the first line of the `run: |` block of `contracts-boundaries.yml` fails with `job contracts-boundaries interpolates an expression in run: 'echo ${{ github.event.pull_request.head.sha }}\n...'` (the earlier line-prefix check could not see inside a block scalar); the workflow was restored afterwards.
- Toolchain pin: both workflows use `dtolnay/rust-toolchain@` before any `cargo` (asserted by `workflow_shapes()`), and `tier0.d/check-rust-toolchain-pin.sh` passes inside tier0.
- `test-contracts-ci-trust.py`, `test-contracts-guard-cli.py`, `test-config-schema-derived.py`, `test-ci-checks-manifest.py`, `tier0.d/check-ci-test-coverage.sh` (PASS, 835 tests: 748 declared, 87 exempt): all exit 0. `config/ci-checks.json` now maps the three S1 tests to `test.yml#manifest-tests` (where they run), not `#syntax`.
- Whole-tree drift again (main moved: `#931` added `scripts/ai/aq-archive`): `check-contracts.sh --ci` failed on an unannotated `spec_from_file_location` and the `work_ledger` import (UNASSIGNED to K1). Fixed at the producer with `# contract: D20` on both lines; now `PASS: boundaries (1420 files scanned, 716 calls within the dated baseline, 0 new violations)`.
- `check-plan-paths.py`: PASS. Full `scripts/governance/tier0-validation-gate.sh --pre-commit`: Passed 78, Failed 0, `OK: All Tier 0 gates passed`.
- `docs/architecture/ARCHITECTURE-SUMMARY.md` now describes the unprivileged `pull_request` posture, the same-repo or approved-fork workflow-edit residual, and S1e (due 2026-12-16, prerequisite of S12).

### Round r10 (review `3bb9d42e0`)

- HIGH (merge brought `import work_ledger` into `scripts/ai/aq-resume:42`, UNASSIGNED -> K1): annotated `# contract: D20  noqa: E402` at the producer (same form as `aq-archive`). Fail-before: with the annotation removed `target/release/harness-contracts --root . boundaries` prints `FAIL: boundaries: scripts/ai/aq-resume:42: import: import 'work_ledger' crosses UNASSIGNED -> K1`; with it, `PASS: boundaries (1420 files scanned, 716 calls within the dated baseline, 0 new violations)` on the merged head.
- MEDIUM (`#` lines inside `run: |` hidden by `strip_comments`): `workflow_shapes()` now passes the raw workflow text to `no_expressions_in_run()` (structural `yaml.safe_load`, linear `in` scan). New `expression_scan_self_check()` feeds a synthetic workflow whose `run: |` block has `# ${{ github.event.pull_request.title }}`: the raw scan fails it, the stripped text would pass it, and a clean run passes.
- LOW (endpoints lacked the decision ratchet and version-family check): fixed in `crates/contract-validator/src/contracts.rs`. The decision contract ratchet is now `ratchet_contract()`, shared with endpoints in `check_base`; `check_versions` includes endpoint contract versions in the family check. Tests `endpoint_contract_is_ratcheted_against_the_base` and `endpoint_versions_join_the_family_check`.
- Commands: `cd crates/contract-validator && cargo test` -> `test result: ok. 40 passed; 0 failed`; `python3 scripts/testing/test-contracts-ci-trust.py` -> `test-contracts-ci-trust: PASS (N2, N4, workflow shapes, read-only trusted)`.

## Hint Feedback

Hints were not queried for this slice (headless sub-agent, slim payload, no aq-session-start). The plan files, REVIEW-R5.md followups and the S1A tool were the grounding. Friction found: `check-plan-paths.py` strips only a single `:line` suffix (not `:a,b` lists or ranges) and ignores paths that start with `.`; an `aq-hints` entry for plan authors would save the rewrite. No hint outcome to record.
