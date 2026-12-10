# Candidate verdict branch-rule resolution

## Scope

Make `scripts/ai/aq-land` obtain the effective required-status-check policy for
`main` when the classic branch-protection endpoint is unavailable. Keep classic
repositories compatible; do not change GitHub settings or merge authority.

## Minimal design

The implementation stays at the existing `gh_poll` boundary (minimal-code rung
2: reuse the current retrying GitHub client; no dependency or new service).
The resolver reads classic protection and the paginated `rules/branches/main`
endpoint, accepting only gh's explicit `HTTP 404` marker as the absence of the
classic policy. Every other read/parse/schema failure stops the landing run.
It unions contexts, retains classic `app_id` and ruleset `integration_id`, and
ORs strictness conservatively. Local rollup polling is a name-level preflight;
`gh pr merge` remains the GitHub server-side authority for
publisher/integration identity and branch-rule enforcement. The live ruleset
has ID `28629929`, five integration-pinned contexts (ID `15368`), and is now
strict; classic protection remains 404.

## Acceptance and validation

- Test classic compatibility plus the 404 fallback, pagination, five
  integration-pinned contexts, strict and non-strict behavior.
- Test missing/empty/malformed rule data and endpoint errors stop before merge.
- Run the focused `test-aq-land.py` cases, then its full suite if time permits.
