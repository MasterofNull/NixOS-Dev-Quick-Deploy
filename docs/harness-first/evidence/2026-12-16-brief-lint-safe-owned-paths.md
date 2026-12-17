# Brief-lint safe owned-path hardening (#984)

## Objective

Keep safe-mode delegation briefs from claiming the protected `.agents/plans/` tree through an
empty, current-directory, ancestor-directory, or globbed owned-path entry. Also ensure repeated
Git options do not cause pathological regex backtracking while checking a brief.

## Change

- `scripts/ai/lib/brief_lint.py` defines the protected-plan prefix once and rejects owned paths
  that resolve to, contain, or can glob-match that prefix in safe mode.
- Its Git-option expression uses atomic option matching, preventing a consumed option from being
  retried as a shorter bare flag.
- `scripts/testing/test-brief-lint.py` covers the ancestor and empty-path cases, preserves a
  permitted delegation-output path, and bounds long repeated-option checks to the same result as
  the short form.

## Validation

The staged slice's `scripts/governance/tier0-validation-gate.sh --pre-commit` run passed Python
syntax, type/lint, focused CI-sensitive checks, roadmap verification, environment-contract, and
the brief-lint-related staged checks. It stopped only at the cross-surface contract because no
connected documentation was staged. This evidence file supplies that missing documentation
surface; no runtime service, configuration, or deployment state changes.

## Rollback

Revert the #984 implementation and its regression tests together with this evidence file. No
state migration or external side effect is involved.
