# Landing cycle ledger, 2026-12-09 (backfill)

The owner asked (2026-12-09) for every PR landing cycle to record what failed and what fixed it.

**Sources:**
- `aq-land` failure journals: `.agents/delegation/outputs/aq-land/failure-events.jsonl`, in the parent and in the ouroboros child.
- The `aq-land` run logs under `.agents/delegation/land-*.log`.
- GitHub check-run logs.

This is a hand backfill; future cycles are recorded by `aq-land` itself (see "Mechanization").

## Summary: 26 stops across 7 branches (+ dispatch)

| Class | Stops | Share | What it means |
|---|---|---|---|
| Real defect caught by review | 9 | 35% | The gate working as designed: each was a genuine High/Medium bug, fixed with a test |
| Our own process mistake | 12 | 46% | Waste: avoidable with a guard we did not have or did not follow |
| Reviewer lane unavailable | 2 | 8% | No independent reviewer free (quota, diff size, no verdict) |
| Flaky CI | 1 | 4% | Failed, then passed on the same commit |
| Concurrency | 1 | 4% | Two PRs edited the same file |
| Platform | 1 | 4% | Private repo: the GitHub branch-protection API is unavailable |

**Reading:**
- The review gate is earning its cost: nine real bugs would otherwise have reached `main`.
- The "falling flat" is the process class. 12 of 26 stops (46%) were self-inflicted, and 6 of those were one branch retried at an unchanged commit.

## Per PR

### Parent PR #969, test-env (merged after 6 cycles)
| # | Commit | Stop | Class | Cause | Fix |
|---|---|---|---|---|---|
| 1 | 531e9e317 | review | lane | Opus and local returned no verdict | rerouted to Codex |
| 2 | 531e9e317 | review RC | defect | SIGTERM left orphaned children | bb6a436aa: process-group kill |
| 3 | bb6a436aa | review RC | defect | Cleanup trusted a PID snapshot; a fixture lacked pgroup.sh; `\|\| true` hid failures | f35dc7334: `pgroup_stop_verified` |
| 4 | f35dc7334 | review RC | defect | Signal window before setsid recorded the pgid | 5bb4df1fc: cancel flag, fail closed |
| 5 | 5bb4df1fc | review | lane | Local: diff 54,990 B over the limit; Codex: quota | waited, then Opus |
| 6 | 5bb4df1fc | — | — | Opus PASS_WITH_FOLLOWUPS | **merged** |

### Parent PR #972, tool parity (cycle 6 in flight)
| # | Commit | Stop | Class | Cause | Fix |
|---|---|---|---|---|---|
| 1 | 56e987843 | review RC | defect | skill-creator: 3 High / 5 Medium | d265d277a |
| 2 | d265d277a | review RC | defect | 3 Medium: more than one decision point | d1a5474d3 |
| 3 | d1a5474d3 | review RC | defect | 3 Medium + 2 Low; exhaustive audit then found 38 | 47d770160 (51 new checks) |
| 4 | 377a6dd21 | CI | process | Our hardening made `quick_validate` require name == directory; the fixture broke it. CI's BATS suite is not part of local tier0, so it was first seen in CI. (Same run: flaky parity row 0.10.55) | f8f02572e |
| 5 | f8f02572e | guard | process | Orchestrator appended to the backlog after committing (dirty tree) | 1774c9f36 |

### Parent PR #970, polyglot
| # | Commit | Stop | Class | Cause | Fix |
|---|---|---|---|---|---|
| 1 | 53db96000 | CI | flaky | parity-scorecard-gate QA 0.10.51 failed; green on re-run and locally (187/187) | re-run; backlog FLAKY-QA-0.10.51 |

### Parent PR #973, security catalog slice 1
| # | Commit | Stop | Class | Cause | Fix |
|---|---|---|---|---|---|
| 1 | af3309c4d | review RC | defect | Quarantined merge audit rows counted as shared-publisher evidence, so failed merges could authorize a merge | ded08a6a1: typed `event` column + regression test |
| 2 | ded08a6a1 | merge | concurrency | #969 moved the python package list that this slice also edited (`base.nix`) | efe0ad7f2: dependency moved to the shared list |
| 3 | efe0ad7f2 | CI | process | Review PASS; CI shard 4 failed: the new `tests-advisory-catalog` manifest group lacked the required `needs` key. Local tier0 does not run test-ci-checks-manifest.py (2nd local-narrower-than-CI case today) | needs = python3, git, initdb, pg_ctl (commit pending tier0) |

### Parent PR #971, `aq-land` private-repo checks
Reviewed PASS_WITH_FOLLOWUPS on the first cycle; in CI.

### Child ouroboros PR #1, tier0 baseline
| # | Commit | Stop | Class | Cause | Fix |
|---|---|---|---|---|---|
| 1 | b4c637bb5 | preflight | process | High-impact paths changed with no evidence file | evidence doc added |
| 2 | c0db06de8 | guard | process | Blanket staging committed telemetry, cache and pyc (AP-01) | branch rebuilt with explicit paths; `.gitignore` rules |
| 3 | 20bc117b4 | review RC | defect | The template set an undeclared option; a `${VAR}` literal was never expanded (AP-11, AP-02) | b1f5ba0ae |
| 4 | b1f5ba0ae | review RC | defect | The sweep added a CWD-relative launch path and a `__file__` NameError (AP-03, AP-04, AP-12) | e67fa2e0b |
| 5 | e67fa2e0b | checks | platform | Branch-protection API unavailable on a private repo; the kit's CI has never run | parent #971 (fallback) + factory runner slice |

### Child ouroboros, calamares-wayland-launcher
| # | Commit | Stop | Class | Cause | Fix |
|---|---|---|---|---|---|
| 1–6 | 0619a1318 (unchanged) | tier0 | process | The kit's pre-existing tier0 failures (fixed by PR #1, not yet merged). **Retried 6 times at the same commit with the same result: a Rule 6 violation by the orchestrator** | none needed; it waits for PR #1 |

### Dispatch (no PR): factory runner slice
| # | Stop | Class | Cause | Fix |
|---|---|---|---|---|
| 1 | Codex could not `git fetch` or create a worktree | process | The Codex sandbox has read-only git metadata; the brief told it to create its own worktree | orchestrator pre-creates the worktree; brief updated; AP-14 |
| 2 | The Claude ledger implementer could not write to the orchestrator-created worktree | process | Sub-agents inherit the orchestrator's worktree isolation; a worktree made by the orchestrator is outside it | relaunched with `isolation: worktree` (the agent owns its tree); AP-14 covers both lanes: Codex needs a pre-created tree, an isolated Claude sub-agent needs its own |

## Process causes → guards
| Cause | Stops | Guard |
|---|---|---|
| Retrying an unchanged commit after the same failure | 6 | `aq-land` refuses to rerun when the attempt's last failure has the same head and a kind in {tier0_failed, preflight_stopped, review_negative, land_dirty_tree, merge_conflict}, unless `--retry-reason` is given; the check runs after the staged commit is made, so a staged correction counts as a new head (Rule 6, mechanized). AP-13 |
| Dirty tree from post-commit writes or blanket staging | 2 | AP-01; `aq-land` guard (already stops cheaply); write backlog entries before the commit |
| Local gate is narrower than CI (BATS suite on #972; CI manifest schema test on #973) | 2 | Follow-up: pre-land runs the same suites as the CI Unit Tests job |
| Missing evidence | 1 | Caught in seconds by the preflight; low cost |
| Codex dispatch into a missing worktree | 1 | AP-14: orchestrator creates the worktree before dispatching Codex |

## Mechanization (this slice)
`aq-land` already writes `failure-events.jsonl` (PR #865), and `aq-rsi sweep` counts it. What was missing:
- the link from each failure to the commits that fixed it
- the class of each failure
- a per-PR view

This slice adds a resolution record written once, when the attempt's PR merges (one `resolved` row per failure of the attempt, with the commits since the failed head); the Rule 6 retry guard; and a "Landing cycles" section in each PR body that lists each failure and the changes since it, with no verified or pending claim.


## Slice verification: new tests fail on the previous revision, pass with the change

Commands run from the slice worktree; the test file is `scripts/testing/test-aq-land.py`.

**Retry guard on the base revision (origin/main aq-land, no guard):**

```
$ git checkout origin/main -- scripts/ai/aq-land
$ python3 scripts/testing/test-aq-land.py LandingCycles.test_same_head_tier0_failure_stops_and_needs_a_retry_reason
FAIL: test_same_head_tier0_failure_stops_and_needs_a_retry_reason
AssertionError: 0 != 1 : [aq-land] claim land-feat_x: acquired
Ran 1 test in 2.056s
FAILED (failures=1)
```

**Review round 3 scenarios on the previous revision (4f1502ce8):**

```
$ git show 4f1502ce8:scripts/ai/aq-land > scripts/ai/aq-land
$ python3 scripts/testing/test-aq-land.py LandingCycles
FAIL/ERROR (10 of 14):
  test_a_failing_rerun_credits_nothing_and_leaves_no_interrupted_state    (candidate rows, stage ranking, premature credit)
  test_a_staged_correction_after_a_tier0_failure_is_a_new_head_and_passes_the_guard   (guard ran before stage_commit)
  test_a_reused_branch_name_inherits_nothing_from_an_old_pr_even_on_real_ancestors    (older PR's failure inherited on a real ancestor)
  test_pr_body_lists_every_failure_with_changes_since_and_makes_no_verified_claim     (stale "pending" in the merged PR body)
  test_an_unreadable_journal_fails_the_guard_closed_but_a_missing_one_is_empty        (I/O error treated as empty history)
  test_same_head_tier0_failure_stops_and_needs_a_retry_reason, test_same_head_ci_failure_is_allowed_and_the_reason_lands_in_the_resolution,
  test_two_failures_in_one_second_stay_distinct_and_both_resolve, test_resolution_row_links_the_failure_to_its_fix_commits_at_merge,
  test_a_pre_pr_failure_of_this_attempt_is_in_scope_once_the_pr_exists                (resolution timing and attempt scope)
Ran 14 tests; FAILED (failures=8, errors=2)
```

**With the change:** `Ran 14 tests ... OK` for `LandingCycles`.

### Design (after review round 3)

- `failure-resolutions.jsonl` has exactly one writer, `record_resolutions`, called when this attempt's PR has merged (or is found already merged). Each unresolved failure of the attempt gets one `resolved` row: `fix_commits` is the `failure_head..merged_head` log, `class` is derived from the kind, `retry_reason` is the `--retry-reason` given, if any. There are no candidate or superseded rows and no stage ordering, so an interrupted run leaves nothing half-credited.
- The PR body lists each failure with the changes since its head and makes no verified or pending claim; verification lives only in the journal at merge.
- The retry guard runs after `stage_commit`, so a staged correction is already a new head. A missing journal is an empty history; any other read error stops the landing unless `--retry-reason` is given, and the body says "history unavailable".
- Attempt scope: a failure row belongs to the attempt when its head is HEAD or an ancestor of it and its PR is the checkpoint's PR or null (it predates PR creation). A row naming any other PR, or any PR when the attempt has none, is excluded. A rewritten head is excluded, not credited.
- Failure rows carry an `event_id` (uuid4 hex); resolutions key on it. rsi_sweep reads named keys only, so schema 1 is unchanged (test-rsi-sweep.py passes; a test feeds real rows to its validator).
- Journals are read as bytes and decoded per line; an undecodable line is skipped and counted in one WARN.

### CI follow-up

- `test-aq-update.py` drives the real `Land.body()` with a stub `self`; the stub now provides `cycles_block`. Consumer tests run after the change: test-aq-update (41/41), test-aq-land-outcome (4/4), test-aq-land-claim (23/23), test-aq-land-pre-review-gate (4/4), test-aq-ledger-sync (pass), test-aq-land (204/204), test-rsi-sweep (61/61).
- A journal path under a regular file (`NotADirectoryError`) means no journal can exist there, so it reads as an empty history; other read errors still fail the guard closed. `test-aq-land-outcome` (unwritable delegation dir must not block a landing) is the regression.
