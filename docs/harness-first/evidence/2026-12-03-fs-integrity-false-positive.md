# fs-integrity-check false positive (2026-12-03)

## Details
Post-rebuild, `fs-integrity-check` reported "CRITICAL: filesystem integrity signatures detected" and recommended offline e2fsck. Root fs had errors_count=0 and a clean mount. The trigger was an AIDB journal line `status=401 ... invalid_api_key`: the bare pattern `status=4` matched `401`. The bare `status=1/FAILURE` matched any failing unit.

## What
`scripts/health/fs-integrity-check.sh`: status= patterns are scoped to fsck-unit lines (`systemd-fsck`, `fsck@`, `fsck-root`, `File System Check`) with `status=4` requiring a non-digit after it; `EXT4-fs error` added; CRITICAL output now lists the first 5 matched lines (truncated to 200 chars).

## How / evidence
Test: `scripts/testing/test-fs-integrity-false-positive.py` (7 cases: 401 line and generic status=1/FAILURE not flagged; fsck failure, fsck status=1, EXT4-fs error, emergency mode flagged; match lines capped at 5 and truncated). Registered in `config/ci-checks.json` (both lists).

```
$ python3 scripts/testing/test-fs-integrity-false-positive.py
Ran 7 tests ... OK
$ FS_INTEGRITY_SCRIPT=<origin/main copy> python3 scripts/testing/test-fs-integrity-false-positive.py
Ran 7 tests ... FAILED (failures=7)
$ python3 scripts/testing/test-fs-integrity-monitor-bounded.py
Ran 3 tests in 2.220s  OK
```
tests/unit/fs-integrity-helpers.bats could not run here (bats not installed); its two cases (`Failed to start File System Check` flagged, "system boot healthy" clean) are unchanged by the pattern edit.

## Why
A false CRITICAL pushing operators toward offline fsck is costly; scoping to filesystem-check context removes it without dropping real signatures. Root cause fixed in the producer pattern (Rule 19), no workaround.
