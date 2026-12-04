# aq-land effective branch-rule evidence

## Live policy inputs

- `main` classic required-status-check protection returns `HTTP 404`.
- Effective branch rules include ruleset `28629929`: five required contexts,
  each pinned to integration `15368`.
- Strictness is active for the effective policy.

## Client contract

`aq-land` reads classic protection and effective branch rules, unions their
contexts, and ORs their strictness. It treats only the explicit `HTTP 404`
marker as absence of classic protection; all other transport, parse, or shape
errors stop before merge. Empty or missing contexts on a present policy also
stop before merge.

The local `statusCheckRollup` preflight compares check names only. It records
publisher identities for diagnostics but cannot obtain the check-suite app ID;
the existing `gh pr merge --match-head-commit` call deliberately omits
`--admin`, so GitHub's server-side branch rule enforcement remains authoritative
for the `(context, integration_id)` publisher requirement.

## Focused coverage

The aq-land tests exercise paginated effective rules, classic `app_id`, ruleset
`integration_id`, mixed-source context union, strictness OR, explicit-404-only
fallback, and malformed/empty policies stopping before merge.
