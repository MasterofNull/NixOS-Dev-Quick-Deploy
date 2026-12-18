# Auto-start aq-session-start for interactive sessions

## Objective

Instructions say every session runs `aq-session-start`, but nothing ran it (canary probe `sop-session-start` measured 0/27). Run it automatically for interactive sessions without adding latency; headless delegates keep skipping.

## Workflow/Session IDs

Worktree `auto-session-start-20261204`, branch `fix/auto-session-start`. Implementer: Simurg@claude/sonnet-5.5.

## Delegation Decision

Bounded single slice, implemented directly by the delegated implementer lane.

## Commands Executed

Runtime measurement (base): `time scripts/ai/aq-session-start --task test` -> 14.317 s total (2.10 s user, 1.38 s sys). Far over any foreground cap, so the design runs it detached.

Design: `scripts/ai/aq-hook-session-start` (Claude SessionStart hook, already registered) calls `spawn_session_start()`, which Popens `aq-session-start --task <RESUME.json current_objective | "interactive session start (auto)"> --format brief` with `start_new_session=True`, stdin null, output to `.agents/scratchpad/session-start-auto.log`. The hook still prints its resume line immediately. `launch_agent` in `scripts/ai/aq-agent-launcher` calls the same hook with `--spawn-only` for agents without the registered SessionStart hook. Claude's SessionStart hook owns its refresh for both new and resumed sessions. Skips: any `AQ_DELEGATE_*` env var (delegates), `AQ_SESSION_START_AUTO=0`. All failures are swallowed; exit is always 0. Test seam: `AQ_SESSION_START_BIN`.

Telemetry: no new sink. `aq-session-start` already appends an aq-usage ledger line (`.agents/telemetry/aq-usage.jsonl`) on every run. Event for the canary to match: `{"command":"session-start", "agent":<AQ_AGENT_NAME; "claude" under CLAUDECODE; launcher sets it to the agent>, "lane":<AQ_LANE>, "ts", "cwd"}`. The canary branch (feat/agent-canary-mvp) was not touched; `sop-session-start` should count ledger rows with `command == "session-start"` per session window.

Brief delivery (so the hydration reaches the agent): the detached run is wrapped in `sh -c` that writes `.agents/scratchpad/session-start-brief.txt.<pid>.tmp` and `mv`s it over the brief only when `aq-session-start` exits 0; a failed refresh removes its temp and leaves the last good brief. The hook prints the cached brief immediately (`[session-start brief, 12m old]`, max 40 lines / 3000 bytes, skipped if missing, older than 24 h, or in a delegate), then spawns the refresh. The launcher prints the same brief via `aq-hook-session-start --print-brief` before spawning. The first session after a cold start has no brief; later sessions get the previous refresh.

Canon: wording updated in `.claude/CLAUDE.md` (CLAUDE.md symlink target) line 18 and `.agent/WORKFLOW-CANON.md` line 77 (shorter; CODEX.md untouched, 24426/24600 bytes).

Tests: `python3 scripts/testing/test-auto-session-start.py` (registered in `config/ci-checks.json`).

## Validation Evidence

```text
test_cached_brief_printed_bounded_with_age (__main__.AutoSessionStart.test_cached_brief_printed_bounded_with_age) ... ok
test_delegate_and_kill_switch_skip (__main__.AutoSessionStart.test_delegate_and_kill_switch_skip) ... ok
test_detached_within_cap_with_objective_task (__main__.AutoSessionStart.test_detached_within_cap_with_objective_task) ... ok
test_event_recorded_in_usage_ledger (__main__.AutoSessionStart.test_event_recorded_in_usage_ledger) ... ok
test_failing_binary_never_fails_hook (__main__.AutoSessionStart.test_failing_binary_never_fails_hook) ... ok
test_launcher_login_and_shell_do_not_start_session (__main__.AutoSessionStart.test_launcher_login_and_shell_do_not_start_session) ... ok
test_launcher_prints_cached_brief (__main__.AutoSessionStart.test_launcher_prints_cached_brief) ... ok
test_launcher_spawns_via_hook (__main__.AutoSessionStart.test_launcher_spawns_via_hook) ... ok
test_launcher_uses_one_refresh_path_per_agent (__main__.AutoSessionStart.test_launcher_uses_one_refresh_path_per_agent) ... ok
test_missing_resume_uses_generic_task (__main__.AutoSessionStart.test_missing_resume_uses_generic_task) ... ok
test_real_claude_session_payload_hydrates_and_refreshes (__main__.AutoSessionStart.test_real_claude_session_payload_hydrates_and_refreshes) ... ok
test_refresh_writes_brief_and_failure_keeps_last_good (__main__.AutoSessionStart.test_refresh_writes_brief_and_failure_keeps_last_good) ... ok
test_stale_brief_not_printed (__main__.AutoSessionStart.test_stale_brief_not_printed) ... ok

----------------------------------------------------------------------
Ran 13 tests in 45.325s

OK
```

Original fail-before run (origin/main hook+launcher): `FAILED (failures=3)` (detached/objective task, missing-resume generic task, launcher spawn). Hook returned in < 2 s against a stub sleeping 3 s; failing/missing binary exits 0; delegate env and kill switch spawn nothing; real `aq-session-start` writes the ledger event with agent=claude.

## Rollback Plan

Revert the commit, or set `AQ_SESSION_START_AUTO=0` to disable at runtime.

## Residual Risk

The brief shown is from the previous refresh (age-labelled), not the current one; the very first session has none. `claude -p` delegates that do not set an `AQ_DELEGATE_*` variable would also trigger a run (extra load only). Parallel sessions each run one instance.

## Hint Feedback

No aq-hints query used; scope was fully specified.
