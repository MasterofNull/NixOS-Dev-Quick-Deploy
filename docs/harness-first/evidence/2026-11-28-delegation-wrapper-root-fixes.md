# Delegation wrapper root fixes (2026-11-28, revised 2026-12-02 after review)

## Objective

Fix three logged producer defects in the delegation wrappers, with no workaround: CODEX-LOCAL-CAP-STILL-BLOCKS (the self-imposed 24h Codex cap refused dispatches although the owner ruled on 2026-11-19 to ignore it; also AQ-LAND-CODEX-SELF-CAP-BLOCKS-REVIEW), GEMINI-WRAPPER-DEFAULTS-YOLO-IMPLEMENT (bare dispatches ran with write approval), and GEMINI-CLI-ORPHAN-SPIN (killing a wrapper by PID orphaned the CLI's forked child at 100% CPU for 6 h). The 2026-12-02 revision fixes the four aq-land Gemini review findings on head 1a161f637.

## Workflow/Session IDs

- Slice: `delegation-wrapper-root-fixes`
- Agent: Simurg@claude/sonnet-5.5, worktree sub-agent `agent-aeb06e68c86d5c6d5`, branch `worktree-agent-aeb06e68c86d5c6d5`
- Review: aq-land Gemini review `gemini-20261202-060552-y9bt5m`, REQUEST_CHANGES on `1a161f6371f08d84ba5d3da13be9a87e34723e79`.
- Revision staged on top of the committed head; no amend, no commit by this agent.

## Delegation Decision

Dispatched by the orchestrator as a bounded implementer slice to a Claude sub-agent with a model override (Rule 17). One slice because the three fixes share one new helper (`scripts/ai/lib/pgroup.sh`) and one test file. Review must come from a lane other than Claude/Sonnet (Rule 18); Gemini reviewed and requested changes, which this revision addresses.

## Commands Executed

- `python3 scripts/testing/test-delegation-wrapper-root-fixes.py` on the fixed tree, and on the pre-fix tree restored with `git diff -- scripts/ai > patch; git checkout HEAD -- scripts/ai; <run>; git apply patch` (no stash).
- `rg -l 'delegate-to-(codex|gemini)' scripts/testing` (24 files), each run once.
- `python3 scripts/testing/test-registry-model-id.py`.
- `scripts/governance/tier0-validation-gate.sh --pre-commit`.

## Validation Evidence

Changes in the original slice: warn-only Codex cap with `DELEGATE_CODEX_ENFORCE_BUDGET=1` opt-in; Gemini default mode `plan` and refusal of reviewer plus `yolo`; `pgroup.sh` process-group runner used by wait mode and both background workers of the gemini and codex wrappers and by `gemini-quota-fallback.sh`.

Review findings and fixes (each has a test that fails on head 1a161f637, output from the real run):

1. HIGH, nested sessions break SIGKILL escalation. `gemini-quota-fallback.sh` opened a second `setsid` group inside the wrapper's group, so a SIGKILL to the outer group missed the inner CLI. Fix: `pgroup.sh` exports `AQ_PGROUP_LEADER`; a launch made inside a group stays in that group (the outer kill reaches it) and its own kill walks the leader's process tree (TERM, 2 s grace, KILL). Tests use a CLI that ignores TERM and has a TERM-ignoring child:
   - `test_term_ignoring_cli_inside_fallback_is_killed_via_delegate_to_gemini`: `AssertionError: Lists differ: [831727, 831726] != []`
   - `test_term_ignoring_cli_inside_fallback_is_killed_via_background_worker`: `AssertionError: Lists differ: [830356, 830355] != []`
   - `test_fallback_alone_kills_a_term_ignoring_cli` passes before and after (single group, kept as the control).
2. MEDIUM, temp-file leak. `pgroup_init` made two `mktemp` files; the fallback replaced the EXIT trap and never released. Fix: the EXIT trap is now `_pgroup_on_exit` (kill, caller hook, remove both files); the fallback registers its own cleanup with `pgroup_on_exit` instead of overwriting the trap; `pgroup_release` removes the files too. Tests set a private `TMPDIR`:
   - `test_no_temp_files_after_success_failure_and_kill`: `AssertionError: Lists differ: ['tmp.bcV7Lgn0NB', 'tmp.pQeMMIWlyK'] != []`
   - `test_no_temp_files_after_delegate_to_gemini_wait_run`: `AssertionError: Lists differ: ['tmp.3xQiVFKRYo', 'tmp.GNuqUV14d9'] != []`
3. MEDIUM, aq-land misclassification. The warn-only line embedded "local headless cap reached", which aq-land's `LOCAL_CAP` matches before `STRONG_QUOTA` and `TRANSPORT`. Fix: the warning now reads "local headless budget advisory (warn-only) ... Proceeding", and no longer tells the operator to pass the no-op `--force-budget`. The enforced refusal text is unchanged and still matches. `rg -n 'local headless cap' scripts` shows the only consumers are aq-land (`LOCAL_CAP`), the budget test and the aq-land stub. Tests:
   - `test_successful_over_cap_run_is_not_a_local_cap_refusal`: `AssertionError: <re.Match object; span=(613, 639), match='local headless cap reached'> is not None : aq-land would classify this success as LOCAL_CAP` (the test reads the live `LOCAL_CAP` pattern from `scripts/ai/aq-land`, and also asserts the enforced refusal still matches)
   - `test_over_cap_dispatch_warns_and_proceeds_by_default` now asserts the new wording and the absence of `--force-budget`; it failed before with `'local headless budget advisory (warn-only)' not found in '[delegate-to-codex] WARN: local headless cap exceeded, ...'`.
4. Evidence doc: replaced the deferred results and miscounted claims with the measured results below. Backlog status is not part of this slice: the three IDs (CODEX-LOCAL-CAP-STILL-BLOCKS, GEMINI-WRAPPER-DEFAULTS-YOLO-IMPLEMENT, GEMINI-CLI-ORPHAN-SPIN) are tracked in the main checkout's append-only `.agent/memory/issues-backlog.md`, not in this branch.

Round 3 (review of head a704f9592), each with a test that fails on that head:
5. MEDIUM, advisory still matched aq-land's QUOTA regex. The warn-only line was derived from the refusal text and kept "not provider quota" and "reserving quota for interactive sessions". Fix: the advisory is its own string with no quota wording (total-cap and implement-limit variants). `test_successful_over_cap_run_matches_no_aq_land_classifier` evaluates `LOCAL_CAP`, `STRONG_QUOTA`, `TRANSPORT` and `QUOTA` from `scripts/ai/aq-land` and checks both the review (2,000,000 tokens) and implement (700,000 tokens) over-cap successes against all four. Failed on the head with: `AssertionError: <re.Match object; span=(583, 588), match='quota'> is not None : aq-land would classify this success as QUOTA`. `test_enforced_refusal_still_matches_local_cap` keeps the real refusal matching LOCAL_CAP (passes before and after).
6. MEDIUM, nested kill doubled the stop time. A nested `pgroup_kill` ran the tree walk and its own 2 s grace loop on top of the outer one. Fix: nested mode sends one TERM down the leader's tree and returns; the outermost leader owns the grace period and the SIGKILL of the whole group. `NestedKillReturnsPromptly` times a nested kill against a TERM-ignoring child. Failed on the head with: `AssertionError: 2208 not less than 1000 : nested pgroup_kill must not run its own grace loop on top of the outer one`. The outer-reaps-everything property is still covered by the nested delegate-to-gemini and background-worker tests (they pass).

Round 4 (Codex review of head 4b1487798), each with a test that fails on that head:
7. HIGH, reviewer plus `--mode auto_edit` passed. `delegate-to-gemini` now requires `plan` for both reviewer aliases (`reviewer`, `review`); any other explicit mode is refused before a CLI call. `test_reviewer_with_any_non_plan_mode_is_refused` covers `auto_edit` and `yolo` for both aliases. Failed on the head: `AssertionError: 0 == 0 : [delegate-to-gemini] Delegating task: gemini-20261202-161345-8bxdfw` (the dispatch went through) and `True is not false : CLI must not run for a refused reviewer dispatch`.
8. HIGH, cancellation before the leader published its pid missed the group. The leader now checks a cancel flag before and after publishing its pid; a cancel creates the flag before reading the pid, and the flag outlives the wrapper's cleanup only until the leader consumes it, so one side always sees the other and the provider never starts. The test window is deterministic: the seam `AQ_PGROUP_TEST_HOLD` makes the leader announce `$hold.reached` and wait for `$hold` before publishing, so the test sends TERM exactly in the window, then releases the leader after the wrapper has exited. Run with the cancel checks removed (the head logic; the head itself lacks the seam, so its run only shows `group leader never started`), both `test_term_before_the_leader_publishes_its_pid_never_starts_the_provider` and `..._background_worker` fail: `AssertionError: True is not false : provider started after the wrapper had been cancelled`.
9. MEDIUM, blocking mode waited for tee before the group release. Wrapper wait mode (codex and gemini) now waits for the provider with `pgroup_wait_provider` (until the leader recorded its exit code), then releases the group and then drains tee. `test_codex_wait_mode_returns_when_the_provider_exits_even_if_a_helper_holds_the_pipe` has the provider exit while a helper keeps the pipe open. Failed on the head: `AssertionError: wrapper never returned: tee was held open by the provider's helper`. Only the codex path is tested end to end: in the gemini chain the fallback wrapper redirects the provider's output to a file, so a helper cannot hold the wrapper's pipe there; the same fix is applied for consistency.
10. MEDIUM, a cancelled background codex task skipped finalization. The worker's TERM/INT/HUP handler now kills the group and falls through to the normal path (quota capture, worktree handback, registry status) with exit status 143. `test_cancelled_background_codex_task_is_finalized_with_status_143` fails on the head with `AssertionError: '--internal-worktree-handback codex-x' not found in '' : cancelled task skipped the worktree handback`.

Round 5 (Gemini review of head c0ddfca73) and the design change. Five rounds each found a new race in the pid-file, rc-file and cancel-flag handshake, so the handshake was removed instead of patched (Rule 20). `pgroup.sh` now takes the leader pid from `$!` at launch: `setsid` execs without forking when its parent is not a group leader, and this was verified on this system (bash 5.3.9: `setsid sleep 30 &` gave pid, pgid and sid all equal and comm `sleep`). The parent holds the pid in a variable from the instant of launch, so there is no pid file, rc file or cancel flag, and the `AQ_PGROUP_TEST_HOLD` seam and the items-8 handshake above are gone. `pgroup_kill` signals `-- -$pid` (TERM, 2 s grace, KILL); if the group does not exist yet (TERM landed before the child's `setsid()`) it signals the unreaped pid itself, so a cancel can never be lost. `pgroup_wait_provider` is `wait "$pid"` (exit code included; returns if the leader dies early). `pgroup_launch` sweeps the previous attempt's group first. Tee'd wait mode uses `exec {fd}> >(tee FILE)` (the tee pid comes from `$!`, verified) and the child closes the fd so only the provider's group keeps it open.
11. HIGH, quota fallback reused stale pid and cancel files across attempts. Each launch now sweeps the previous attempt's group and has its own pid. `test_fallback_retry_sweeps_attempt_one_and_cancel_kills_attempt_two` (attempt 1 leaves a TERM-ignoring helper): on head `AssertionError: Lists differ: [84098] != []` (attempt 1's group was never swept).
12. HIGH, TOCTOU between the leader's cancel check and its pid write. The window no longer exists: the parent knows the pid at launch, and the pre-`setsid()` case is handled in `pgroup_kill`. The timing test `test_cancel_at_any_moment_leaves_no_provider_behind_*` (TERM at 0 to 0.6 s after launch, for the fallback and the background worker) passes on head too: a microsecond window cannot be hit reliably from outside, so this test guards the behaviour and does not demonstrate the old failure. That is stated here rather than claimed otherwise.
13. MEDIUM, `pgroup_wait_provider` spun forever if the leader died before writing its pid. Now `wait "$pid"`. Demonstrated on head with a one-off script (not committed; it needs the removed seam): codex wait mode, the leader killed while held before its pid write: `SPINS: wrapper still waiting 15 s after its leader died before writing a pid`. The committed `test_wait_returns_when_the_leader_dies_before_doing_anything` (a provider that kills itself, fallback and tee'd codex wait mode) passes on head and after.
14. MEDIUM, detached `setsid nohup` workers inherited `AQ_PGROUP_LEADER=1` and ran nested, with no KILL escalation. Both workers now `unset AQ_PGROUP_LEADER` before `pgroup_init`. `test_detached_worker_that_inherited_the_group_marker_still_escalates_to_kill` (TERM-ignoring provider): on head `AssertionError: Lists differ: [84141, 84139] != []` (gemini worker) and `[84251, 84250] != []` (codex worker).

`scripts/ai/lib/pgroup.sh`: 117 lines at head c0ddfca73, 91 now (diff vs that head: 42 added, 68 removed).

Measured counts, `scripts/testing/test-delegation-wrapper-root-fixes.py`:
- First revision: 18 test methods; 14 failed on the pre-fix tree (3 codex cap, 6 gemini default or refusal, 5 orphan), 4 passed there (enforce opt-in gives exit 3, provider cooldown still refuses, model-report survives the group, exit code is preserved).
- This revision: 31 tests run (the nested class re-runs the 7 orphan tests it inherits, plus 5 new). On the head 1a161f637 production files 6 fail (the 5 new tests above plus the changed warning assertion, i.e. `Ran 31 tests in 54.221s ... FAILED (failures=6)`); on the fixed tree `Ran 31 tests in 28.031s ... OK`.

Other suites on the fixed tree:
- `test-registry-model-id.py`: 15 tests, OK.
- All 24 delegate test files: 22 exit 0. `test-delegate-sleep-inhibit.py` exits 1 inside the sweep but passes standalone (3 of 3, 0.016 s), so it is load-sensitive. `test-aq-land.py` exits non-zero on 14 to 19 tests (SelfHealing, MergeFreshness: CI-check and runner-loss paths) and the same file fails 14 tests on an unmodified detached `origin/main` worktree, so it is not caused by this slice. The LOCAL_CAP lane tests pass: `test_local_cap_is_labelled_and_not_retried`, `test_hard_timeout_and_quota_error_fall_through`, `test_transport_failure_is_retried_once_and_not_called_quota` are all `ok`.
- Round 3: `test-delegation-wrapper-root-fixes.py` runs 33 tests (31 before; the single aq-land test became two, plus one nested-kill timing test): `Ran 33 tests in 35.951s ... OK` on the fixed tree. On head a704f9592 the two new failing ones give `Ran 3 tests ... FAILED (failures=2)` (the aq-land and nested-kill classes run alone).
- Round 4: `test-delegation-wrapper-root-fixes.py` runs 38 tests (33 before: one new reviewer-mode test and four in `CancellationRacesAndFinalization`): `Ran 38 tests in 37.148s ... OK`. Against head's production files the new classes fail 8 records (`Ran 11 tests in 129.715s ... FAILED (failures=8)`; the reviewer test counts 4 subtests), plus the deterministic race run above.
- Round 5: `test-delegation-wrapper-root-fixes.py` runs 41 tests, `Ran 41 tests in 64.440s ... OK`. On head c0ddfca73's production files, 3 of the 5 new tests fail (`FAILED (failures=3)`: the retry sweep and the two detached workers); the other two (cancel timing, leader dies early) pass there, as explained in items 12 and 13.
- tier0: `scripts/governance/tier0-validation-gate.sh --pre-commit` over the staged tree; the result is in the handback report.

## Rollback Plan

Revert the slice commits. `pgroup.sh` is only sourced by the five scripts named above. To restore the old cap behaviour without a revert, export `DELEGATE_CODEX_ENFORCE_BUDGET=1`; for a one-off write approval pass `--mode yolo` with a non-reviewer role. Scripts run from the checkout, so no rebuild is needed.

## Residual Risk

- A process that calls `setsid` itself would escape both the group kill and the process-tree walk's group assumption; the tree walk still finds it by parent links unless it was reparented to init first. Not observed with gemini or agy.
- Nested launches rely on `AQ_PGROUP_LEADER` being inherited; a wrapper started with a scrubbed environment opens its own group (the old behaviour).
- With the Codex cap warn-only, runaway headless spend is not stopped here; the A2A dispatch-count budget, the cooldown and the advisory line remain.
- `aq-land` self-healing tests fail on current `origin/main` independently of this slice; not addressed here.
- Running background tasks started before the checkout sync keep the old worker script.

## Hint Feedback

No aq-hints were consulted; the review log and `rg` over the wrappers were enough. Hint gap: a trap-based group kill needs a backgrounded launch plus `wait` (bash defers traps during a foreground command), and a nested `setsid` hides children from an outer SIGKILL.
- Round 8 (gemini review of 5bc9c5786): (a) `pgroup_launch` now clears `_PGROUP_PID` right after the sweep kill; (b) `pgroup_kill` still waits and escalates KILL on `-$pid` and `$pid` when the group kill failed but `kill -TERM $pid` succeeded; (c) both background workers honor `cancelled` before and right after `pgroup_launch` (kill instead of wait; gemini worker still sets status failed and exits 143, codex worker still finalizes); (d) nested retry: `gemini-quota-fallback.sh` uses a fresh output file for attempt 2 (nested mode cannot reach reparented attempt-1 helpers, the outer leader's `pgroup_release` does). New tests: `test_cancel_at_any_moment_leaves_no_provider_behind_codex_worker`, `test_pgroup_launch_clears_pid_and_kill_escalates_when_only_the_leader_is_signalable` (fails on head files: `FAILED (failures=1)`), `test_nested_fallback_retry_uses_a_fresh_output_file` (fails on head files: same fd path). `python3 scripts/testing/test-delegation-wrapper-root-fixes.py`: `Ran 44 tests in 295.050s ... OK`.
