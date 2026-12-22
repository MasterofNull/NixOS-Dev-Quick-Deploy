## Dependency Hygiene (Canonical — all agents)

- **Security ladder** — **Trigger:** failing security gate only, scoped to implicated package. (1) Fixed release → bump floor. (2) Upstream fix merged/in-progress → do not redo; exception ≤90d until release. (3) Stale (>18m) → maintained replacement. (4) No upstream fix → author, test, patch locally, propose sterilized upstream PR.
- **Version changes** (pin/flake/package/model): review full-range upstream notes (flags/defaults/migrations) before landing/rebuild, adapt in same PR, validate live, list "Upstream changes reviewed". Pins need live update plans (`check-pin-manifest`). Full: `canon/blocks/dependency-hygiene.md`
