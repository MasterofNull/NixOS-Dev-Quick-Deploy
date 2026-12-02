# test-aq-land.py CI timeout (tests-aq rc=124)

## Objective

Stop `scripts/testing/test-aq-land.py` from failing the `tests-aq` group with `rc=124` "timeout after 120s" (seen on PR #901 and a recent main run), without dropping a test or raising the 120 s limit, and make a recurrence visible before it fails.

Root cause: the file is CPU-bound, not wait-bound. 132 tests each build a bare origin plus a work repo, and many run `aq-land` end to end, about 100 real child processes per landing (git, and stub `gh`/`receipt`/`delegate-to-*` that are Python scripts). One test alone, `test_fast_lane_malformed_dependency_evidence_tries_next_lane`, lands 18 times. Serial cost was 730 s wall / 562 CPU-s on a loaded 16-core box (DepFastLane 271 s, MergeFreshness 81 s, Lanes 79 s, Checks 71 s). The injected poll and stall intervals are already short (0.05 s poll, `AQ_LAND_TRANSPORT_WAIT_S=0` where a retry is tested); strace/cProfile of one landing showed 2.6 of 3.9 s in `poll` on child processes and about 0.1 s in `time.sleep`, so there are no real waits to remove (option a does not apply). The file then relied on an in-file 8-way shard (`min(8, cpu_count)`). On a 4-vCPU runner that is 4 shards, and `run-test-group.py` runs 4 files at once, so about 16 processes share 4 CPUs and the work (more than 560 CPU-s / 4 CPUs is already more than 120 s) cannot fit. The 2026-11-19 merge-freshness evidence predicted this ("a 1-2 core runner would approach the limit again (set AQ_LAND_TEST_JOBS or split the file then)"); each added aq-land test made it worse.

## Workflow/Session IDs

Agent worktree `worktree-agent-a39bd076d70b7d020` from `origin/main` c4c8538e9. Delegated slice from the orchestrator session; no PR/receipt in this slice (changes are staged, not committed).

## Delegation Decision

Implemented directly in this slice as assigned by the orchestrator (bounded, single concern: test split plus runner guard). No further sub-agent dispatch; independent review is left to the landing reviewer lane.

## Commands Executed

- Read `scripts/testing/run-test-group.py` (per-file `TIMEOUT = 120`, `ThreadPoolExecutor(max_workers=4)`) and the `tests-aq` entry in `config/ci-checks.json`.
- Timed every test with a unittest result class (serial): `python3 /tmp/dur.py` (scratch, not committed) gave the per-class table below.
- Profiled one landing with `python3 -m cProfile` and `strace -f -e trace=execve` (scratch scripts in /tmp).
- Split with an AST script (scratch, not committed): classes moved verbatim, the shared `Base`, stubs and a new `DepFastLaneBase` stay in `test-aq-land.py`; new files load it the way `test-aq-land-pre-review-gate.py` already does.
- Removed the in-file sharding from `test-aq-land.py` (each file is now small enough to run serially, and the group pool already uses the CPUs).
- Registered the 9 new files in both the `tests` and `paths` lists of `tests-aq` in `config/ci-checks.json`.
- Added the slow-file guard to `scripts/testing/run-test-group.py` and a regression test in `scripts/testing/test-run-test-group-state-isolation.py`.
- `python3 scripts/testing/run-test-group.py tests-aq`, per-file timing run with `xargs -P4`, `scripts/governance/tier0.d/check-ci-test-coverage.sh`, `scripts/governance/tier0-validation-gate.sh --pre-commit`.

## Validation Evidence

Same tests before and after: 132 test methods, identical sorted id list (diff empty), all passing. The only behavioural edit inside a moved test is `test_missing_default_criteria_file_warns_and_falls_back`, which patches `TOOL` on the shared module (`_mod`) instead of on its own module, because `land()` reads `TOOL` from the module that defines it.

Before (serial, loaded host, load average 7 to 15): per class, seconds wall.

| class | s |
|---|---|
| DepFastLane | 271 |
| MergeFreshness | 81 |
| Lanes | 79 |
| Checks | 71 |
| Friction | 45 |
| OwnedPaths | 43 |
| RegistryLanes | 41 |
| Landing | 40 |
| Preflight | 26 |
| Manifests | 22 |
| StaleEvidence | 11 |
| total, one file | 730 (rc=124 in CI at 120 s; about 390 s sharded locally) |

After (10 files, each serial, 4 running at once like the group pool, same loaded host): seconds wall, tests.

| file | tests | s | % of 120 s |
|---|---|---|---|
| test-aq-land-lanes.py | 21 | 67 | 56% |
| test-aq-land-friction.py | 18 | 64 | 53% |
| test-aq-land-merge.py | 14 | 63 | 52% |
| test-aq-land-checks.py | 16 | 61 | 51% |
| test-aq-land-depfast-malformed.py | 1 | 60 | 50% |
| test-aq-land-depfast-evidence.py | 6 | 59 | 49% |
| test-aq-land-depfast-normal-path.py | 14 | 58 | 48% |
| test-aq-land.py | 16 | 55 | 46% |
| test-aq-land-registry-owned.py | 21 | 41 | 34% |
| test-aq-land-depfast-runtime.py | 5 | 32 | 27% |
| total | 132 | n/a | n/a |

A full `run-test-group.py tests-aq` run on the same host before rebalancing the last two depfast files finished 95/99 with the slowest file 85 s; the only 4 failures are `test-approval-*` and `test-aq-approve-headless.py`, which fail on `ModuleNotFoundError: No module named 'fido2'` in this local environment and are unrelated to this change. All 10 aq-land files pass.

Guard (revised after review of head 4235efd98): `run-test-group.py` times every file and prints, on stdout, a `::warning title=slow test file::<file> took <s>s ...` workflow command for any file that passed (rc 0) at or above 75% of `TIMEOUT` (90 s), plus one `::notice title=slowest test file::<group>: <file> <s>s of 120s` line per group. A timed-out file keeps its FAIL and gets no warning. CI-visibility claim, with source: CI runs `run-test-group.py` only through `scripts/governance/run-ci-checks.sh` (`.github/workflows/test.yml` and `scripts/governance/ci-merge-parity.sh` call it), and `run-ci-checks.sh` ran every check with `capture_output=True` and printed only `[PASS] <id>: <dt>` on rc 0, so the first version's stderr warning never reached the GitHub log. `run-ci-checks.sh` now re-prints only lines matching `::warning` / `::notice` from a passing check (all other output is still dropped). GitHub parses workflow commands from stdout.

Fails-without-the-fix (`python3 scripts/testing/test-run-test-group-state-isolation.py`; the test lives in `tests-misc-n-r`):

- Pre-fix `run-test-group.py` and `run-ci-checks.sh` (HEAD restored over both files): `AssertionError: run-test-group g: 1/1 passed; slowest t_slow.py 4s of 60s` on the assertion that the slow-file warning is on stdout (the old code wrote it to stderr).
- Pre-fix `run-ci-checks.sh` only, fixed `run-test-group.py`: `AssertionError: [PASS] c: 0.0s` / `run-ci-checks: 1 pass, 0 fail, 0 warn` on the assertion that a passing check's `::warning` line reaches `run-ci-checks.sh` stdout.
- With both fixes: `PASS test-run-test-group-state-isolation`.

Test determinism: the slow case no longer sleeps 3 s against a 4 s limit. It uses a 60 s limit and a 0.05 threshold (3 s) with a 4 s sleep, so load can only make the file slower and the timeout is 56 s away. The hung case (2 s limit, 30 s sleep) is unchanged. The runner's own condition is now `rc == 0`, matching the description (it previously read `rc != 124`).

`check-ci-test-coverage.sh`: PASS (834 tests: 747 declared, 87 exempt). `tier0-validation-gate.sh --pre-commit`: 75 passed, 0 failed (its Python type gate first flagged the 9 new loader stubs for an unchecked `spec`/`loader`; fixed with an `assert _spec is not None and _spec.loader is not None` line in each).

## Rollback Plan

Revert the change: `test-aq-land.py` returns to one file with in-file sharding, the 9 new files and their manifest lines go away, and `run-test-group.py` loses the timing/warning. No runtime, Nix or live-state change. The original behaviour (and the CI timeout) comes back with it.

## Residual Risk

The timings are from a shared, loaded host, not a 4-vCPU GitHub runner; the guard exists to surface a file that is slower in CI than here. The guard warns instead of failing so a transient slow runner cannot red a green change, so someone has to act on the annotation. Per-landing cost (about 100 child processes, Python stubs) is unchanged: a future class of 20 or more landings will need another split. Closing the gap for good would mean a faster stub harness (shell stubs or an in-process fake), which is a larger change left out of this slice. `AQ_LAND_TEST_JOBS`/`AQ_LAND_TEST_SHARD` no longer exist; the 2026-11-19 evidence file that mentions them is historical.

## Hint Feedback

No aq-hints were consulted for this slice (direct code and CI-config investigation). Friction: a worktree-isolated shell refuses compound commands and `/tmp` writes through the editor, so scratch scripts were written through shell redirection. Nothing to seed.
