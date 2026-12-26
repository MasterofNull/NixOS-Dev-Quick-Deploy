# Fix C6a Authorize-Launch CI Shard 4 Clock Race

## Root Cause

`test-c6a-authorize-launch-service-coverage.py` exercised `build_launch_handler()` against wall-clock time (`datetime.now(timezone.utc)`), where launch tokens have a strict `<=250ms` deadline (`LAUNCH_TOKEN_DEADLINE_MS`). Under parallel load on GitHub Actions runners (`tests-misc-a-c`, Manifest test groups shard 4), a second UDS roundtrip + `fsync()` exceeded 250ms, causing `consume_launch` to return `DENY_LAUNCH_EXPIRED` instead of succeeding (failing PRs #1044, #1047, #1048, #1050).

## Fix

- `scripts/ai/lib/revocation_epoch_transport.py`: added optional `clock: Optional[Callable[[], Any]] = None` to `build_launch_handler()` (default `None` preserves real wall-clock `datetime.now(timezone.utc)` in production).
- `scripts/testing/test-c6a-authorize-launch-service-coverage.py`: injected a deterministic test clock into `_LaunchHarness` (frozen for issue/consume/duplicate-deny/epoch-superseded, stepped `+deadline_ms + 1ms` for expiry verification).

## Validation Evidence

```text
$ python3 scripts/testing/test-c6a-authorize-launch-service-coverage.py
PASS: C6a authorize_launch + single-use launch-token consume (issue->consume->duplicate-deny->non-TEG-deny->expired-deny->epoch-superseded-deny)
```
