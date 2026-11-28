# Delegation wrapper root fixes (2026-11-28)

## Objective

Fix three logged producer defects in the delegation wrappers, with no workaround: CODEX-LOCAL-CAP-STILL-BLOCKS (the self-imposed 24h Codex cap refused dispatches although the owner ruled on 2026-11-19 to ignore it; also AQ-LAND-CODEX-SELF-CAP-BLOCKS-REVIEW), GEMINI-WRAPPER-DEFAULTS-YOLO-IMPLEMENT (bare dispatches ran with write approval), and GEMINI-CLI-ORPHAN-SPIN (killing a wrapper by PID orphaned the CLI's forked child at 100% CPU for 6 h).

## Workflow/Session IDs

- Slice: `delegation-wrapper-root-fixes`
- Agent: Simurg@claude/sonnet-5.5, worktree sub-agent `agent-aeb06e68c86d5c6d5`, branch `worktree-agent-aeb06e68c86d5c6d5`, base `c4c8538e9` (up to date with origin/main)
- Staged only, no commit (orchestrator commits through tier0 and aq-land).

## Delegation Decision

Dispatched by the orchestrator as a bounded implementer slice to a Claude sub-agent with a model override (Rule 17); the three fixes share one test file and one new helper (`scripts/ai/lib/pgroup.sh`), so they stay in one slice. No further delegation. Review must come from a lane other than Claude/Sonnet (Rule 18).

## Commands Executed

- `python3 scripts/testing/test-delegation-wrapper-root-fixes.py` against the fixed tree, then against the pre-fix `scripts/ai` tree restored with `git checkout -- scripts/ai` and the fix re-applied from a saved diff (no stash).
- Every test in `rg -l 'delegate-to-(codex|gemini)' scripts/testing` (23 files).
- `scripts/governance/tier0-validation-gate.sh --pre-commit` (result in the report).

## Validation Evidence

Changes:
- `scripts/ai/delegate-to-codex` `daily_budget_check`: an exceeded cap prints `WARN: local headless cap exceeded, proceeding (warn-only ...)` and proceeds. Usage (`Token budget: used/total`), `--budget-check-only` headroom and the existing logging are unchanged. `DELEGATE_CODEX_ENFORCE_BUDGET=1` restores the exit-3 refusal (and `--force-budget` its bypass). The provider cooldown (`.agents/delegation/.codex-quota-cooldown`) is untouched. `--help` and header text updated.
- `scripts/ai/delegate-to-gemini`: default mode is `plan`. `yolo` is chosen only by an explicit `--role implement|implementer` when the prompt is not a review. `--role reviewer|review --mode yolo` is refused before any CLI call. Help and `docs/agent-guides/47-AGENT-TOOL-CONTRACT.md` updated.
- New `scripts/ai/lib/pgroup.sh`: the CLI chain runs through `setsid` as the leader of its own group; a TERM/INT/HUP/EXIT trap in the caller does `kill -TERM -- -PGID`, then `kill -KILL` after 2 s. Applied to wait mode in `delegate-to-gemini` and `delegate-to-codex`, to `gemini-background-worker.sh`, `codex-background-worker.sh` and `gemini-quota-fallback.sh`. Launches are backgrounded and `wait`ed because bash defers a trap while a foreground command runs.

Caller audit (`rg -n 'delegate-to-gemini' scripts .github`): aq-land, aq-collab-round, rsi_convene, aq-cascade, aq-loop (x2) and prsi-orchestrator already pass `--role reviewer|architect --mode plan`. aq-agent-window, aq-subagent-interactive and aq-coordinator-repl pass `--role <role>` with no mode and reject gemini editing roles first (`reject_unsupported_gemini_editing_role`); an explicit implement role still resolves to yolo. race-harness passes neither flag, so its Gemini runs become read-only plan (measurement runs, intended). No caller needed a change.

New test `scripts/testing/test-delegation-wrapper-root-fixes.py` (17 tests): passes after the fix (17/17). Against the pre-fix `scripts/ai` tree, 16 of 17 fail:
- Codex cap: over-cap dispatch exits 3 and does not run codex; `--budget-check-only` exits 3; `--help` lacks `DELEGATE_CODEX_ENFORCE_BUDGET`.
- Gemini: bare dispatch runs `--mode auto` (yolo); reviewer roles run with yolo; reviewer + `--mode yolo` is not refused; help documents default yolo.
- Orphans: for gemini wait mode, codex wait mode, quota-fallback, gemini worker and codex worker, the stub CLI's forked `sleep 300` survives TERM to the wrapper.
- The one test that passes both before and after is the retained behaviour: an active provider cooldown still blocks (plus the enforce opt-in, which restores exit 3).

`test-delegate-headless-budget.py` now sets `DELEGATE_CODEX_ENFORCE_BUDGET=1` in the two tests that assert the refusal. Existing delegate tests: see the results in the final report.

## Rollback Plan

Revert the slice commit. `pgroup.sh` is only sourced by the five scripts above, so nothing else depends on it. To restore the old cap behaviour without a revert, export `DELEGATE_CODEX_ENFORCE_BUDGET=1`; to restore write approval for a one-off, pass `--mode yolo` with a non-reviewer role. Scripts run from the checkout, so no rebuild is needed.

## Residual Risk

- Process-group kill reaches only processes that stay in the CLI's group; a helper that calls `setsid` itself would escape (not observed with gemini or agy).
- With the cap warn-only, runaway headless Codex spend is no longer stopped here; the A2A dispatch-count budget (`config/agent-dispatch-budget.json`), the cooldown and the WARN line remain.
- The review-prompt heuristic for `--role implement` is a regex on the first 300 characters; a false positive only downgrades to read-only plan.
- `.agent/memory/issues-backlog.md`: the three OPEN entries exist only in the uncommitted main-checkout copy, not in this branch's base, so three `[FIXED-PENDING-LAND delegation-wrapper-root-fixes]` lines were appended here (the log is union-merged); the original OPEN lines in the main checkout still need closing at land time. AQ-LAND-CODEX-SELF-CAP-BLOCKS-REVIEW is named in the codex line.
- Live activation: a background (nohup) run started before the sync keeps the old worker script; new dispatches pick up the fix.

## Hint Feedback

No aq-hints were consulted for this slice; the logged backlog entries and `rg` over the wrappers sufficed. Hint gap: no hint covers "bash defers traps during a foreground command, so a trap-based group kill needs a backgrounded launch plus `wait`".
