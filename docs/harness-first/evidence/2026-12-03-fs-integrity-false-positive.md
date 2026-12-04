# fs-integrity-check false positive (2026-12-03)

## Details
Post-rebuild, `fs-integrity-check` reported "CRITICAL: filesystem integrity signatures detected" and recommended offline e2fsck. Root fs had errors_count=0 and a clean mount. The trigger was an AIDB journal line `status=401 ... invalid_api_key`: the bare pattern `status=4` matched `401`. The bare `status=1/FAILURE` matched any failing unit.

## What
`scripts/health/fs-integrity-check.sh`: status= patterns are scoped to fsck-unit lines (`systemd-fsck`, `fsck@`, `fsck-root`, `File System Check`) with `status=4` requiring a non-digit after it; `EXT4-fs error` added; CRITICAL output now lists the first 5 matched lines (truncated to 200 chars).

## How / evidence
Test: `scripts/testing/test-fs-integrity-false-positive.py` (7 cases: 401 line and generic status=1/FAILURE not flagged; fsck failure, fsck status=1, EXT4-fs error, emergency mode flagged; match lines capped at 5 and truncated). Registered in `config/ci-checks.json` (both lists).

```
$ python3 scripts/testing/test-fs-integrity-false-positive.py
Ran 8 tests ... OK
$ git show 3a0f6d245:scripts/health/fs-integrity-check.sh > "$SCRATCH/pre.sh"   # pre-fix script (parent of the fix)
$ FS_INTEGRITY_SCRIPT="$SCRATCH/pre.sh" python3 scripts/testing/test-fs-integrity-false-positive.py
Ran 8 tests ... FAILED (failures=8)
$ git show 220ec223e:scripts/health/fs-integrity-check.sh > "$SCRATCH/r1.sh"   # round-1 head (per-query cap)
$ FS_INTEGRITY_SCRIPT="$SCRATCH/r1.sh" python3 scripts/testing/test-fs-integrity-false-positive.py
Ran 8 tests ... FAILED (failures=1)   # test_global_cap_and_dedupe_across_journal_streams
$ python3 scripts/testing/test-fs-integrity-monitor-bounded.py
Ran 3 tests in 2.220s  OK
```
Round 2 (codex review of 220ec223e): the 5-line cap is now global (per-stream raw capture, then one `awk '!seen[$0]++ && ++kept <= 5'` dedupe+cap), covered by a four-stream test with a fake `journalctl` where kernel lines repeat across `-b` and `-k -b`; `gawk` added to the `fs-integrity-check` `runtimeInputs` in `nix/modules/core/fs-integrity-monitor.nix`, and that test runs the script with a PATH holding only the declared tool set (bash, grep, awk, coreutils, util-linux, journalctl stub).

Live probe (host, 2026-12-03, no secrets):
```
$ findmnt -no SOURCE,FSTYPE,OPTIONS /
/dev/nvme0n1p2 ext4 rw,relatime
$ sed -n 1p /sys/fs/ext4/nvme0n1p2/errors_count
0
$ sed -n 1p /sys/fs/ext4/nvme0n1p2/first_error_time
0
$ journalctl -b --no-pager | rg -i 'status=401' | cut -c1-140 | head -2
Dec 03 14:29:37 hyperd python3[2934]: {"event": "aidb_hint_feedback_record_failed status=401 body={\"detail\":\"invalid_api_key\"}", ...
Dec 03 14:48:51 hyperd python3[2934]: {"event": "aidb_hint_feedback_record_failed status=401 body=...
$ journalctl -b --no-pager | wc -l
410525
$ bash scripts/health/fs-integrity-check.sh; echo rc=$?     # fixed script, live host, full 4-query journal scan (>120 s)
[fs-integrity-check] No filesystem integrity failure signatures detected in current/previous boot logs.
rc=0
```
The mount is clean (rw, errors_count 0) and the only `status=4`-prefixed lines in the boot journal are the AIDB `status=401 ... invalid_api_key` records, which is the alert trigger.

tests/unit/fs-integrity-helpers.bats could not run here (bats not installed); its two cases (`Failed to start File System Check` flagged, "system boot healthy" clean) are unchanged by the pattern edit.

## Why
A false CRITICAL pushing operators toward offline fsck is costly; scoping to filesystem-check context removes it without dropping real signatures. Root cause fixed in the producer pattern (Rule 19), no workaround.

## Objective

Stop `fs-integrity-check` reporting CRITICAL on unrelated `status=401` log lines by scoping its patterns to filesystem-check context.

## Workflow/Session IDs

Worktree `fs-integrity-fp-20261203`, 2026-12-03. No harness run-start workflow ID was recorded for this slice.

## Delegation Decision

Bounded slice delegated by the orchestrator; independent review and landing go through `aq-land`.

## Commands Executed

The command block under 'How / evidence' (`test-fs-integrity-false-positive.py`, the same test against an origin/main copy, `test-fs-integrity-monitor-bounded.py`).

## Validation Evidence

'How / evidence': 7 tests OK here, 7 failures against origin/main, 3 monitor tests OK.

## Rollback Plan

Revert the commit; the false CRITICAL on `status=401` returns.

## Residual Risk

`tests/unit/fs-integrity-helpers.bats` could not run (bats not installed); its two cases are unchanged by the pattern edit.

## Hint Feedback

None.
