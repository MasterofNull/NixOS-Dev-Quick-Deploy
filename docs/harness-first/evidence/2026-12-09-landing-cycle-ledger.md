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
