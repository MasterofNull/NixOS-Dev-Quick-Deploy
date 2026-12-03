# PRD: Verification Factory, Positive-Reward Learning Loops & First Rust Port (Wave B)

Status: **MVP FROZEN — `PLAN_READY_WITH_FOLLOWUPS` (Rev 1, 2026-12-02).**
Multi-agent buy-in (`wave-b-verification-factory-20261202`):
- **Claude Sonnet (`claude-20261202-124326-qcekrd`)** & **Headless Gemini (`gemini-20261202-124306-7m1s39`)**: Both gave `CONCERNS` with convergent findings — ALL resolved in Rev 1 below.
- **Lanes unavailable (recorded honestly per Rule 18, queued for advisory catch-up):** Codex (local 24h headless budget cap `1,043,269/1,000,000` reserving interactive headroom) and Local Qwen (power gate: on battery `48% < 50%`).

Author: `Simurg@gemini/antigravity#8def0e59` · Date: `2026-12-02`
Inputs:
- 5 frontier sources synthesized in `.agent/research/2026-12-01-frontier-ingestion-synthesis.md` (Boris Cherny, Cole Medin 3-Loop Factory, IndyDevDan 2027 Plan, Anthropic Rust API Migration, `arXiv:2611.32606v1` RCI).
- Owner directives (2026-12-02): bleeding-edge prototype velocity (bulk MVP first, refine in-situ), **zero punishment for mistakes** (readily expose/fix/learn), **positive rewards for shipping clean code in fewest review-and-fix cycles**, **track open-source upstream contributions**, and **avoid bespoke tools** (adopt/extend nearest well-supported upstream parity first).

## 1. Core Principles (MVP-First, Zero Bespoke Bloat)
1. **Nearest-Upstream-Parity First:** Reuse and configure `ruff`, `basedpyright`, `semgrep`, `cargo`, `gh`, and `git` before writing custom code. Build only thin stdlib/workspace glue where no upstream tool exists.
2. **Strictly Non-Punitive, Positive-Reward Learning Loop (Single SSOT in `eval_integrity.py`):**
   - **Zero negative scores:** Agents are never penalized for mistakes or surfacing bugs. Preventable failures (missing PR template, disallowed repo, weakened assertion) are enforced by **hard preflight/CI gates (`0.0` reward, blocked before merge)**, not punitive deductions.
   - **Non-gamable positive rewards (Rule 23):** Ground-truth rewards come strictly from independently verified outcomes (CI + independent reviewer `rc_rounds`, independently confirmed bug fixes, and external GitHub maintainer outcomes).
3. **Rule 15 & Rule 16 Parity:** Every slice ships with `aq-qa` / dashboard observability where applicable, and any canon/prompt guidance change lands across all general agent files (`CLAUDE.md`, `.agent/CODEX.md`, `.agent/LOCAL-AGENT.md`, `.agent/GEMINI.md`, `.agent/WORKFLOW-CANON.md`) in the same cycle.

## 2. Frozen MVP Slices (Rev 1 — All Review Concerns Resolved)

### `F1-ASSERTION-WEAKENING-GUARD` (Anthropic Rust Migration Lesson)
- **Avoid bespoke duplication:** Use `semgrep`/`ruff` for static skip/weak-assert patterns; keep custom Python stdlib `ast` logic strictly scoped to **staged assertion-count diffs** (`scripts/governance/tier0.d/check-assertion-weakening.py`) across Python test files (`scripts/testing/test-*.py`, `tests/**/test_*.py`) when production code is modified in the same commit.
- **No silent bypass:** Commits reducing assertion counts must carry `# assertion-change: <reason>`, AND the check emits those `# assertion-change:` lines into stdout/review summary so independent reviewers explicitly see them.
- **Acceptance & Activation (Rule 15):** Unit tests proving silent deletion fails closed, `# assertion-change:` surfaces cleanly, and `tier0.d` registration is active on every commit.

### `F2-EQUAL-BUDGET-AND-CYCLE-REWARDS` (Single Reward SSOT — `arXiv:2611.32606v1` + Owner Directive)
- **Single SSOT:** Extend existing `scripts/ai/lib/eval_integrity.py` (no new service; companion `upstream-contributions-20261201/DESIGN.md` delegates all reward weights here).
- **Equal-budget Level 1/2/3 grading:** Add `n_B`, `Vote@n_B`, `Pass@n_B`, cost-vs-accuracy decomposition, and never-reuse confirmation-slice enforcement.
- **Strictly positive, non-gamable reward table (SSOT):**
  - `pr_first_pass_clean` (`rc_rounds == 0`, merged): `+1.0`
  - `pr_second_pass_clean` (`rc_rounds == 1`, merged): `+0.5`
  - `bug_surfaced_and_confirmed` (independently confirmed in `issues-backlog.md` / fixed PR, Rule 23): `+0.3`
  - `upstream_merged`: `+2.0`
  - `upstream_commit_cherry_picked`: `+1.0`
  - `upstream_maintainer_validated`: `+0.5`
  - `upstream_changes_requested_addressed`: `+0.2`
  - All prevented/rejected process/policy failures: **`0.0` reward** + **hard preflight gate** (never punitive).
- **Acceptance & Activation (Rule 15):** Unit tests on real `aq-land` checkpoint JSON + upstream outcome JSONL; exposed via `aq-qa` check and existing eval/dashboard summary.

### `F3-RUST-INTEGRITY-SCAN-AND-SHADOW-PARITY` (First High-ROI Rust Port + Anthropic Shadow Parity)
- **Pre-port profiling gate (Claude review concern):** Step 0 runs a 1-command `cProfile` on `scripts/ai/aq-integrity-scan` on `origin/main` to confirm whether the timeout is structural (repo-wide AST/file walk) vs. a trivial hot-loop bug. If structural (expected), proceed to Rust crate.
- **Minimal Rust design:** Add `crates/integrity-scan` to `Cargo.toml` using standard upstream crates (`ignore`, `serde`, `serde_json`, `rayon`) + Nix derivation packaging in `nix/` (required by `Language-by-Role`: packaged binary, missing = FAIL).
- **Shadow parity harness:** Privacy-preserving `{step, piece, first_diff_byte, old_len, new_len}` comparison against a bounded/offline Python baseline (so Python timeouts don't block shadow verification). Cut over once parity is 100% and runtime is `<1s`.
- **Acceptance:** `cargo test` passes, Nix package builds, 0 parity diffs on bounded baseline, `<1s` runtime.

### `F4-REVIEW-COMMENT-MINER` (Anthropic 3-Loop Memory Loop)
- **Minimal Design:** Add `mine-reviews` subcommand to existing `scripts/ai/aq-rsi` (no new daemon) scanning `.agents/delegation/outputs/aq-land/*/review-*.out` to cluster recurring defects and emit candidate prompt/canon updates + MemoryBroker facts.
- **Rule 15 & Rule 16:** Any promoted canon/prompt rule lands across all general agent instruction files in the same cycle; observed via `aq-rsi mine-reviews --json` and `aq-qa` check.

## 3. Non-Goals & Rollback
- **Non-goals:** Rewriting Python ML/RAG services (`hybrid-coordinator`, `aidb`) in Rust; punitive agent scoring; bespoke tools duplicating `ruff`/`basedpyright`/`semgrep`/`cargo`/`gh`.
- **Rollback:** Each slice is additive (`tier0.d` script, Cargo workspace member, or `aq-rsi` subcommand); archiving any slice (Rule 12) leaves the harness intact.
