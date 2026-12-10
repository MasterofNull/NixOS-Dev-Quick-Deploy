# Python type/lint gate: main debt cleared (2026-12-10)

## Objective
`scripts/governance/check-python-types.py --all` failed on a clean origin/main (704f91bdd) with fingerprints over
`config/python-check-baseline.json`, so any merge commit (tier0 `--pre-commit` stages every merged file) was blocked on
files the merging PR never touched. Clear the debt at the producer without editing the baseline or adding ignores.

## Root cause
- New code since the baseline was written added `zip()` without `strict=`, unguarded `ModuleSpec | None` in importlib test loaders,
  an Optional `httpx.AsyncClient` dereferenced without a guard, closures capturing loop variables, and `object`-typed callbacks.
- CI never runs the gate: `config/ci-checks.json` declares `python-type-gate` for `.github/workflows/test.yml#manifest-tests`, but no workflow
  step runs `run-ci-checks.sh --all --only python-type-gate` (nothing under `.github/` references it, and the Actions log of the latest main run has no
  python-type-gate line); tier0 runs it only on staged files. The baseline therefore grew unchecked until a merge commit staged the whole tree.
  Wiring it into CI needs a runner that can build basedpyright/ruff (the gate builds them from the flake pin when not on PATH); tracked as a follow-up.

## Workflow/Session IDs

- Implementer: `Simurg@claude/sonnet#aa34667` (Claude Sonnet 5.5, bounded implementer subagent); dispatching orchestrator: the main conversation.
- Slice claim `main-pytype-debt` (`aq-slice-claim`), branch `fix/python-gate-main-debt` from origin/main 704f91bdd, worktree `.claude/worktrees/main-pytype-debt`.
- No workflow run id: the slice was opened from a coordinator message after a merge-commit tier0 failure on PR #933.

## Delegation Decision

Bounded mechanical slice (typing/lint fixes, one test) taken by a Sonnet-tier implementer under Rule 17; the orchestrator did not self-implement. Local Qwen was not used:
the fixes touch the switchboard runtime and several test loaders and needed the full gate loop (basedpyright, ruff, the switchboard test suites) on the real tree.
Review by a lane other than the author is requested at landing.

## Commands Executed

- `scripts/governance/run-ci-checks.sh --all --only python-type-gate` on a clean origin/main worktree (fails), and `scripts/governance/check-python-types.py --all` after the fixes (passes).
- `gh run list` / `gh run view --log` on the latest main "Test & Quality Assurance" run to confirm no workflow runs python-type-gate.
- The touched test files run directly (`python3 scripts/testing/<file>`, pytest for test_query_quality_cache), `scripts/testing/test-local-inference-l2b.py`,
  `scripts/governance/tier0-validation-gate.sh --pre-commit`, and `scripts/testing/check-harness-first-pr-evidence-gate.sh` for this evidence file.

## Changes (no baseline edit, no ignore comments)
- `ai-stack/switchboard/switchboard.py`: `zip(..., strict=True)` on the centroid build and score dot product (dimensions are checked equal just before);
  `_route_embeddings` raises `RuntimeError` and `_break_route_tie` returns `None` when the embed client is not initialised.
- `scripts/testing/eval-semantic-routing.py`: `zip(CASES, results, strict=True)`; `--router` callable typed `Router`.
- importlib loaders guard `spec is None or spec.loader is None`: test-switchboard-tracing, test-aq-land-pre-review-gate,
  test-delegate-truncation-status, hybrid-coordinator tests/test_query_quality_cache.py.
- `scripts/testing/test-factory-hook-composition.py`: loop variables bound via defaults (B023), `Any`-typed patch shims, `list[object]` snapshot record.
- `scripts/testing/test-switchboard-semantic-routing.py`: new `test_missing_embed_client_is_explicit`.

## Validation Evidence
- Before: `check-python-types.py --all` on clean origin/main: FAIL, fingerprints over baseline.
- After: `PASS: python type/lint gate, 1900 files, {'basedpyright': 4244, 'ruff': 2019} within baseline`.
- Tests: test-factory-hook-composition 16 OK, test-switchboard-tracing 5 OK, test-switchboard-semantic-routing 9 OK (was 8),
  test-delegate-truncation-status OK, test-aq-land-pre-review-gate OK, test_query_quality_cache 12 passed, eval-semantic-routing --self-test OK.

## Rollback Plan
Revert the commit; no data or config migration is involved.

## Residual Risk
`zip(strict=True)` raises `ValueError` on mismatched vector lengths instead of truncating; the scoring path already rejects dimension changes first.
The CI gap stays until the check is wired into a runner that can build the tools.

## Hint Feedback

No aq-hints query was made for this slice and no hint was consumed, so there is no hint feedback to record. Friction recorded instead: the staged python gate only
bites on merge commits and CI never runs the whole-tree gate (see Root cause), so the baseline drifted silently.
