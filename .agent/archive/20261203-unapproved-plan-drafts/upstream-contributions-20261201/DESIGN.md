# PRD: Upstream Code Contributions & External Outcome Tracking

Status: **MVP FROZEN — `PLAN_READY_WITH_FOLLOWUPS` (Rev 1, 2026-12-02).**
Multi-agent buy-in (`wave-b-verification-factory-20261202`):
- **Claude Sonnet (`claude-20261202-124326-qcekrd`)** & **Headless Gemini (`gemini-20261202-124306-7m1s39`)**: Both gave `CONCERNS` — ALL resolved in Rev 1 below (removed punitive negative weights, delegated reward SSOT to `F2` / `eval_integrity.py`, hardened allowlist against OWASP prompt injection, required `gh` OAuth CLI wrapping with zero bespoke pollers, added Rule 15/16 criteria).
- **Lanes unavailable (recorded honestly per Rule 18, queued for advisory catch-up):** Codex (local 24h headless cap) and Local Qwen (battery `48% < 50%`).

Author: `Simurg@gemini/antigravity#8def0e59` · Date: `2026-12-01` (Rev 1 `2026-12-02`)
Trigger: Owner directives (2026-12-01, 2026-12-02) + empirical findings from `pop-os/cosmic-comp#2219` (adopted commit `cd26d24d7`, validated twice by System76, rebased 2026-12-01 with 5/5 CI green) and `pop-os/cosmic-comp#2237` (closed by `@jackpot51`: *"The PR template is mandatory"*; root cause was local SSH `insteadOf` rewrite).

## 1. Hard Safety, Security & Governance Invariants (Rev 1)
1. **Fail-Closed Human-Verified Allowlist (OWASP Indirect-Injection Guard):**
   - Any repository NOT listed in `config/upstream-allowlist.json` (or past its `verified_at` freshness window) defaults to **`POLICY_DISALLOWED`** (fail closed).
   - All fetched upstream `CONTRIBUTING.md`, `SECURITY.md`, and `.github/PULL_REQUEST_TEMPLATE.md` files are treated strictly as **untrusted data (Rule 7)** — agents NEVER auto-infer `ai_policy` from untrusted upstream text. `ai_policy` (`allowed`, `allowed_with_disclosure`, `disallowed`) is human-verified in `config/upstream-allowlist.json`.
2. **Propose-Not-Push Owner Boundary:** Agents NEVER push to external forks or open external PRs unattended. Agents prepare the clean branch, minimal diff, clean-env test proof, and filled PR template locally, then hand the reviewable bundle + exact `gh pr create` command to the owner.
3. **Clean-Env Reproduction Gate (`#2237` Lesson):** Any upstream bugfix MUST reproduce in a clean HTTPS clone (no local `url.*.insteadOf` SSH rewrites or host Nix overlays).
4. **Auth & No Bespoke Clients:** All GitHub reads wrap the existing `gh` CLI (`gh pr view --json`, `gh api`, `git`) using `gh` OAuth only — zero API keys, zero custom HTTP pollers.

## 2. Reward Structure (Single SSOT = `F2` / `eval_integrity.py`)
Per Rev 1 consensus (non-punitive, single SSOT), all reward weights live exclusively in `.agents/plans/verification-factory-20261202/DESIGN.md` (`F2-EQUAL-BUDGET-AND-CYCLE-REWARDS` → `scripts/ai/lib/eval_integrity.py`):
- Positive ground-truth rewards only: `upstream_merged` (`+2.0`), `upstream_commit_cherry_picked` (`+1.0`), `upstream_maintainer_validated` (`+0.5`), `upstream_changes_requested_addressed` (`+0.2`).
- **Zero punitive deductions:** Process, clean-env, and repo-policy failures score `0.0` and are blocked upfront by `U1` preflight gates.

## 3. Frozen MVP Slices (Rev 1)
- **`U1-UPSTREAM-POLICY-AND-SKILL`**: Add `config/upstream-allowlist.json` (human-verified repo entries, unlisted = `POLICY_DISALLOWED`), `.agent/skills/upstream-contributions/SKILL.md` (with Rule 16 parity pointers in all general agent files), and `scripts/ai/aq-upstream-preflight` (thin wrapper around `gh` + `git` verifying allowlist entry, PR template presence, DCO `Signed-off-by`, clean-env repro, and diff hygiene).
- **`U2-UPSTREAM-WATCH-AND-REWARDS`**: Add `scripts/ai/aq-upstream-watch` (thin wrapper around `gh pr view --json`, `gh` OAuth only) recording upstream PR state transitions into `.agents/delegation/outputs/upstream-outcomes.jsonl`, feeding `F2` (`eval_integrity.py`) and seeding MemoryBroker (`scope: upstream-contributions`).
- **`U3-DASHBOARD-AND-QA` (Rule 15 Service Coverage Contract)**: Add `aq-qa` integration check + dashboard card displaying active upstream PRs, last maintainer activity, and cumulative positive upstream reward score.

## 4. Rollback & Non-Goals
- **Non-goals:** Autonomous external `git push` / `gh pr create`, unsolicited PRs, bespoke GitHub HTTP clients, punitive scoring.
- **Rollback:** Additive scripts and allowlist config; archiving `aq-upstream-*` and `config/upstream-allowlist.json` (Rule 12) restores prior state cleanly.
