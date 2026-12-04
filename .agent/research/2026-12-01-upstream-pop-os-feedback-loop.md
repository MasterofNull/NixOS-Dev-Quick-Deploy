# Upstream Pop!_OS / COSMIC Contribution Outcome & Reward-Loop Feedback (2026-12-01)

**Audited by:** `Simurg@gemini/antigravity#8def0e59`
**Source:** Live GitHub API inspection of `pop-os/cosmic-comp#2219` and `pop-os/cosmic-comp#2237`.

## 1. Current Status Summary

### A. `pop-os/cosmic-comp#2219` — `refactor: nix flake for build and dev` (**OPEN — Active TODAY 2026-12-01**)
- **URL:** https://github.com/pop-os/cosmic-comp/pull/2219
- **Your commit still carried in the PR:** `cd26d24d7` (`29788208+MasterofNull@users.noreply.github.com`) — `refactor(nix): improve flake structure and add missing features` (rebased today at `2026-12-01 21:44 UTC` / `1:44 PM PST`).
- **Why you received emails today:** `@karlskewes` rebased the branch onto `master` (`752097294`, `cd26d24d7`), pushed a follow-up commit (`c3dc2d8e4`: `refactor(nix): justfile, data, packages` at `22:07 UTC` / `2:07 PM PST`), and commented on the old `Cargo.toml` thread noting the `cosmic-protocols` patch was moved out to `#2935` (and later determined unnecessary over HTTPS).
- **CI status right now:** **5/5 GREEN** (`format`, `job1`, `clippy-check`, `check-features`, `test`).
- **Review status:**
  - System76 reviewer `@jacobgkau` approved/validated the flake twice (`2026-08-26`, `2026-10-12` — confirmed `nix build`, `nix shell`, and `nix develop` all pass where `master` failed, and that the PR now touches only flake files with zero adverse Pop!_OS impact). Both approvals were **auto-dismissed by subsequent rebases**.
  - `@anglesideangle` had an earlier `CHANGES_REQUESTED` (`2026-06-06`) asking for `inherit (common) ...`, which `@karlskewes` already addressed (`a1952149f`).
  - **Current ask / blocker:** Needs a fresh maintainer re-review & merge from `@jacobgkau` now that CI is 5/5 green on the latest rebase. No action is requested from `@MasterofNull` unless you want to test `nix build`/`nix develop` on `c3dc2d8e4` and leave a short confirmation comment to help nudge maintainer review.

### B. `pop-os/cosmic-comp#2237` — `fix: remove double slashes from cosmic-protocols patch URLs` (**CLOSED — Not Merged**)
- **URL:** https://github.com/pop-os/cosmic-comp/pull/2237
- **Outcome:** Closed on `2026-03-31` by maintainer `@jackpot51` with one line: **`The PR template is mandatory`**.
- **Later technical resolution:** `@karlskewes` discovered (`2026-10-12`) that the `//` URL failure only triggered under SSH `insteadOf` gitconfig rewrites, not HTTPS — so the separate `Cargo.toml` patch PR (`#2935`) was ultimately dropped as unnecessary.

---

## 2. Feeding Upstream Outcomes into Our Agent Learning & Reward Loops

External upstream PR outcomes are **high-signal, non-gamified ground truth** (Rule 23 + `arXiv:2611.32606v1` Level 3 grading): maintainers cannot be charmed by self-reported confidence.

| Signal Type | Concrete Example from `pop-os/cosmic-comp` | Reward / Penalty Weight | Harness / Guard Action |
|---|---|---|---|
| **Positive — Technical Adoption** | `#2219` cherry-picked `MasterofNull`'s flake improvements (`cd26d24d7`) and retained them across 8 months of rebases + System76 validation. | `+1.0` adopted commit / `+0.5` maintainer validation | Store reusable Nix flake patterns (`inputs.nixpkgs.follows`, `separateDebugInfo`, `udev`, `meta`, `formatter`, `overlays.default`) in AIDB `best-practices`. |
| **Negative — Process Rejection** | `#2237` closed immediately by `@jackpot51` (`The PR template is mandatory`). | `-1.0` avoidable process rejection | Add pre-PR checklist rule for external repos: ALWAYS fetch `.github/PULL_REQUEST_TEMPLATE.md` before proposing an upstream PR (remember: upstream PRs are owner-authored per Dependency Hygiene rule). |
| **Negative — Environment-Specific Root Cause** | `//` URL error reproduced only under local SSH `insteadOf` rewrite, not clean HTTPS builds. | `-0.3` false-generalization penalty | Require clean-env (`env -i` / HTTPS) reproduction before proposing upstream bugfix PRs. |
| **Maintenance / Lifecycle Friction** | Two System76 approvals on `#2219` were dismissed by rebases; `make` → `just` migration forced flake adaptation; `cargo-watch` flagged unmaintained (`bacon` recommended). | `0.0` (operational signal) | Track upstream PR staleness & rebase churn in a lightweight periodic check (`aq-upstream-watch`) so owner gets notified only when a maintainer comments or CI flips. |
