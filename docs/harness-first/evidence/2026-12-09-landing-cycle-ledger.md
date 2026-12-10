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
| Real defect caught by review | 9 | 36% | The gate working as designed: each was a genuine High/Medium bug, fixed with a test |
| Our own process mistake | 12 | 46% | Waste: avoidable with a guard we did not have or did not follow |
| Reviewer lane unavailable | 2 | 8% | No independent reviewer free (quota, diff size, no verdict) |
| Flaky CI | 1 | 4% | Failed, then passed on the same commit |
| Concurrency | 1 | 4% | Two PRs edited the same file |
| Platform | 1 | 4% | Private repo: the GitHub branch-protection API is unavailable |

**Reading:**
- The review gate is earning its cost: nine real bugs would otherwise have reached `main`.
- The "falling flat" is the process class. 11 of 25 stops were self-inflicted, and 6 of those were one branch retried at an unchanged commit.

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
| Retrying an unchanged commit after the same failure | 6 | `aq-land` refuses to rerun when the branch's last failure event has the same head and stage, unless `--retry-reason` is given (Rule 6, mechanized). AP-13 |
| Dirty tree from post-commit writes or blanket staging | 2 | AP-01; `aq-land` guard (already stops cheaply); write backlog entries before the commit |
| Local gate is narrower than CI (BATS suite on #972; CI manifest schema test on #973) | 2 | Follow-up: pre-land runs the same suites as the CI Unit Tests job |
| Missing evidence | 1 | Caught in seconds by the preflight; low cost |
| Codex dispatch into a missing worktree | 1 | AP-14: orchestrator creates the worktree before dispatching Codex |

## Mechanization (this slice)
`aq-land` already writes `failure-events.jsonl` (PR #865), and `aq-rsi sweep` counts it. What was missing:
- the link from each failure to the commits that fixed it
- the class of each failure
- a per-PR view

This slice adds a resolution record written at the next land, the Rule 6 retry guard, and a "Landing cycles" section in each PR body.


## Slice verification: new tests fail on the base, pass with the change

Commands run from the slice worktree; each test file is `scripts/testing/test-aq-land.py`.

**Retry guard on the base revision (origin/main aq-land, no guard):**

```
$ git checkout origin/main -- scripts/ai/aq-land
$ python3 scripts/testing/test-aq-land.py LandingCycles.test_same_head_tier0_failure_stops_and_needs_a_retry_reason
FAIL: test_same_head_tier0_failure_stops_and_needs_a_retry_reason
AssertionError: 0 != 1 : [aq-land] claim land-feat_x: acquired
Ran 1 test in 2.056s
FAILED (failures=1)
```

The same-head re-land after a tier0 failure succeeds on the base (exit 0) where the guard must stop it (exit 1).

**Review round 1 regressions on the first ledger revision (c286ca3ce), the 14-test `LandingCycles` class:**

```
$ git checkout c286ca3ce -- scripts/ai/aq-land
$ python3 scripts/testing/test-aq-land.py LandingCycles
FAIL/ERROR (12 of 14), including:
  test_unrelated_commit_that_still_fails_is_not_credited_as_the_fix      (finding 1: credit before the stage re-runs)
  test_failing_at_a_later_stage_credits_the_earlier_stage_fix            (finding 1)
  test_two_failures_in_one_second_stay_distinct                          (finding 2: at+head key collision)
  test_real_failure_rows_carry_an_event_id_and_pass_the_sweep_validator  (finding 2)
  test_a_reused_branch_name_does_not_inherit_an_old_prs_failures         (finding 3: branch-name-only scope)
  test_pr_number_scopes_rows_when_the_head_was_rewritten                 (finding 3)
  test_an_invalid_utf8_journal_line_does_not_block_landing               (finding 4: read_text raised outside the handler)
Ran 14 tests; FAILED (failures=4, errors=8)
```

**With the fix:** `Ran 14 tests ... OK` for `LandingCycles`.

### Design notes from review round 1

- A new head records a `candidate` resolution row only. `finalize_cycle` writes `resolved` (class derived, fix commits credited) when the PR lands, or when the run fails at a strictly later stage than the one that failed (order: preflight, tier0, review, push, pr, receipt, checks). A repeat failure at the same, an earlier or an unordered stage writes `superseded` (class `none`, no fix credited). An unknown outcome stays `candidate`.
- Failure rows gain an `event_id` (uuid4 hex). rsi_sweep's validator reads named keys only and does not reject extra keys, so schema 1 is unchanged; test-rsi-sweep.py passes and a test feeds real rows to `rsi_sweep._landing_failure_row`. Resolution rows key on `failure_event_id`.
- Attempt scope: a failure row belongs to the current landing attempt when its PR number equals the checkpoint's PR number; when either side has no PR yet, when its head is an ancestor of (or equal to) HEAD. A PR-number mismatch always excludes it. Rows from a reused branch name, or a rewritten head with no PR link, are left out rather than credited.
- The journals are read as bytes and decoded per line; an undecodable line is skipped and counted in one WARN.
