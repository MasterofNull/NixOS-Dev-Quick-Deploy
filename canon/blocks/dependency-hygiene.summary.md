## Dependency Hygiene (Canonical — all agents)

- **Security ladder** applies only to the package failing a security gate. (1) Fixed release → raise floor. (2) Active upstream, unreleased fix → mitigate with exception ≤90d. (3) Abandoned/stale (>18m no commits) → maintained replacement/stdlib. (4) Propose upstream PRs for owner authorship.
- **Every version change** (pin, flake, package, model) requires full-range upstream notes (flags, defaults, migrations) before landing/rebuild, config changes in the same PR, live config validation and "Upstream changes reviewed" in the PR. Each pin needs a live update mechanism (`check-pin-manifest`). Test plans rather than versions. Full text: `canon/blocks/dependency-hygiene.md`
