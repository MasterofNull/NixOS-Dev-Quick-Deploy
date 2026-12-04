# Per-file timeouts for CI manifest tests

PR #927 reported `FAIL scripts/testing/test-aq-land.py rc=124` in job 144049442419 (dispatch evidence). The group runner previously applied the same deadline to every subprocess.

## Measure the suite on this branch

Base commit `9e6e8a749b488bee5bc36cc1024f337727d1a545`. The 112.17 s standalone run is a lower bound only; the budget is set from the CI-style measurement in the next section.

```sh
/usr/bin/env time -p python3 scripts/testing/test-aq-land.py > /tmp/test-timeouts-20261203-aq-land.log 2>&1
tail -8 /tmp/test-timeouts-20261203-aq-land.log
```

```text
.................................................................................................................................................................
----------------------------------------------------------------------
Ran 161 tests in 111.503s

OK
real 112.17
user 517.83
sys 270.26
```

## Reproduce with the original runner

With only the regression extension applied, this exited 1. Both files timed out despite the manifest granting ten seconds to one of them.

```sh
python3 scripts/testing/test-run-test-group-state-isolation.py >/tmp/test-timeouts-20261203-red.log 2>&1
tail -6 /tmp/test-timeouts-20261203-red.log
```

```text
Traceback (most recent call last):
  File "/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261202-222110-tljseg/scripts/testing/test-run-test-group-state-isolation.py", line 61, in <module>
    assert timed.returncode == 1 and "1/2 passed" in timed.stdout, (timed.stdout, timed.stderr)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
AssertionError: ('run-test-group g: 0/2 passed\n', 'FAIL slow.py rc=124\ntimeout after 1s\n\n\nFAIL limited.py rc=124\ntimeout after 1s\n\n\n')
```

## Verify the change

The same regression now passes. It checks actual timeout selection, the 120-second default, and rejection of missing reasons and values above 600 seconds. The existing test file is registered in both the tests and changed paths of `tests-misc-n-r`.

```sh
python3 -m py_compile scripts/testing/run-test-group.py scripts/testing/test-run-test-group-state-isolation.py && python3 scripts/testing/test-run-test-group-state-isolation.py > /tmp/test-timeouts-20261203-green.log 2>&1
tail -6 /tmp/test-timeouts-20261203-green.log
```

```text
PASS test-run-test-group-state-isolation
```

Run just this registration through the group entry point with a temporary manifest.

```sh
python3 - <<'PYTHON'
import json
from pathlib import Path
manifest=json.loads(Path('config/ci-checks.json').read_text())
test="scripts/testing/test-run-test-group-state-isolation.py"
group=next(c for c in manifest["checks"] if test in c.get("tests", []))
assert test in group["paths"]
Path('/tmp/test-timeouts-20261203-focused.json').write_text(json.dumps({"checks":[{"id":group["id"],"tests":[test]}]}))
PYTHON
CI_CHECKS_MANIFEST=/tmp/test-timeouts-20261203-focused.json python3 scripts/testing/run-test-group.py tests-misc-n-r >/tmp/test-timeouts-20261203-focused.log 2>&1
tail -4 /tmp/test-timeouts-20261203-focused.log
```

```text
scripts/testing/test-run-test-group-state-isolation.py timeout=120s wall=17.1s
run-test-group tests-misc-n-r: 1/1 passed
```

## Round 3: measure the way CI runs it (review finding 1)

CI runs `python3 scripts/testing/run-test-group.py tests-aq` (4 workers). Two consecutive runs on this host (16 cores, load average 21.7 at the end, other agents active). Raw logs: `.agents/delegation/outputs/test-timeouts-20261203/meas/run{1,2}.txt`. Run 1 overlapped my edits to `run-ci-checks.sh`, so the mutation guard and missing `fido2` module added unrelated FAILs; only the per-file wall lines matter here.

```sh
python3 scripts/testing/run-test-group.py tests-aq   # twice
```

Run 1 (verbatim, filtered to the relevant lines):

```text
scripts/testing/test-no-tmpfs-guard.py timeout=120s wall=2.8s
scripts/testing/test-aq-decide-shadow-incumbent.py timeout=120s wall=2.3s
scripts/testing/test-aq-evidence-collector.py timeout=120s wall=2.7s
scripts/testing/test-aq-archive.py timeout=120s wall=2.2s
scripts/testing/test-aq-land.py timeout=225s wall=104.9s
scripts/testing/test-work-ledger.py timeout=120s wall=120.2s
timeout after 120s
run-test-group tests-aq: 89/94 passed
rc=1
```

Run 2 (verbatim, filtered):

```text
scripts/testing/test-aq-capabilities.py timeout=120s wall=2.7s
scripts/testing/test-aq-approve-inbox.py timeout=120s wall=23.5s
scripts/testing/test-aq-context-packet.py timeout=120s wall=28.6s
scripts/testing/test-aq-context-manage-checkpoint.py timeout=120s wall=2.4s
scripts/testing/test-aq-inference-bench.py timeout=120s wall=2.9s
scripts/testing/test-aq-gap-import.py timeout=120s wall=24.9s
scripts/testing/test-payload-audit-routine.py timeout=120s wall=2.8s
scripts/testing/test-aq-rag-prewarm-selection.sh timeout=120s wall=2.5s
scripts/testing/test-aq-rsi-pending.py timeout=120s wall=2.7s
scripts/testing/test-aq-tempest.py timeout=120s wall=23.6s
scripts/testing/test-aq-review-receipt.py timeout=120s wall=120.1s
scripts/testing/test-aq-update.py timeout=120s wall=120.2s
scripts/testing/test-aq-archive.py timeout=120s wall=24.7s
scripts/testing/test-work-ledger.py timeout=120s wall=120.2s
scripts/testing/test-aq-land.py timeout=225s wall=225.4s
scripts/testing/test-s2-findings.py timeout=120s wall=27.3s
scripts/testing/test-aq-greenlight.py timeout=120s wall=105.0s
FAIL scripts/testing/test-aq-land.py rc=124
timeout after 225s
timeout after 120s
timeout after 120s
timeout after 120s
run-test-group tests-aq: 83/94 passed
rc=1
```

Result: test-aq-land.py wall was 104.9 s (run 1) and hit the 225 s cap still running (run 2, `wall=225.4s`, killed, so the true time is higher). The worst observed is therefore at least 225.4 s, not above the 300 s trigger as measured, but the true value is censored. The override is now 450 s (2x 225.4 s, under the 600 s ceiling). If a loaded run ever exceeds 300 s, the file needs a split or virtual-clock follow-up; the 450 s budget only absorbs that load, it does not make the file cheaper.

Same loaded run 2 also timed out three other files at the 120 s default, which is out of scope for this slice and recorded as a follow-up: `test-aq-review-receipt.py` (wall=120.1s), `test-aq-update.py` (wall=120.2s), `test-work-ledger.py` (wall=120.2s, also 120.2 s in run 1).

CI-reported timings from the failed jobs (`GH_PAGER=cat gh run view --job <id> --log-failed | rg 'test-aq-land'`). They record only the cap, not the wall time, because the old runner printed no per-file wall:

```text
144049442419: 2026-12-03T06:16:30.7531407Z FAIL scripts/testing/test-aq-land.py rc=124   (timeout after 120s, 93/94 passed)
144059167878: 2026-12-03T06:41:54.9460924Z FAIL scripts/testing/test-aq-land.py rc=124   (timeout after 120s, 93/94 passed)
```

## Round 3: keep per-file timing lines on PASS (review finding 2)

`scripts/governance/run-ci-checks.sh` captured check stdout and printed only the group duration on PASS, so `timeout=..s wall=..s` lines were visible only on failure. It now keeps lines matching `timeout=\d+s wall=[\d.]+s` in the PASS note. Test: `test_pass_keeps_per_file_timing_lines` in `scripts/testing/test-run-ci-checks-maintenance.py`.

Fail-before (HEAD runner copied to a scratch dir with the new test):

```text
AssertionError: [PASS] timing-check: 0.0s
run-ci-checks: 1 pass, 0 fail, 0 warn
```

After:

```text
PASS: test_maintenance_flag_missing_tool_surfaces_warn
PASS: test_pass_keeps_per_file_timing_lines
```

## Objective

Stop `test-aq-land.py` tripping the 120 s group cap in CI by letting the manifest declare a per-file timeout with a reason.

## Workflow/Session IDs

Worktree `codex-20261202-222110-tljseg`, 2026-12-03. No harness run-start workflow ID was recorded for this slice.

## Delegation Decision

Bounded slice delegated by the orchestrator; independent review and landing go through `aq-land`.

## Commands Executed

The command blocks under 'Measure the suite', 'Reproduce with the original runner', 'Verify the change' and the two Round 3 sections.

## Validation Evidence

The verbatim output tails in the sections above: red before, green after, and two CI-style `tests-aq` measurements.

## Rollback Plan

Revert the commit; test-aq-land.py returns to the shared 120 s cap and the loaded-CI timeout returns.

## Residual Risk

The true worst-case wall of test-aq-land.py is censored at the 225 s cap; the 450 s override only absorbs load. Three other files also hit the 120 s default under load (test-aq-review-receipt.py, test-aq-update.py, test-work-ledger.py) and are recorded as follow-ups.

## Hint Feedback

None.
