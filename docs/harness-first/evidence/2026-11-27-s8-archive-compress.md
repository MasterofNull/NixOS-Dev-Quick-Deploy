# S8-ARCHIVE-COMPRESS: verified zstd archiver, safe restore, worktree retirement, and archive-size tier0 gate

## Objective

Implement frozen slice `S8-ARCHIVE-COMPRESS` of `.agents/plans/agent-work-durability-20261119/DESIGN.md` (S8, Acceptance J7, Revision 1 F3/F4/F17, Revision 2 F3, Revision 3 Codex P1, Owner decisions 4 & 5):

1. `scripts/ai/aq-archive` (mode 0755, Python, `aq-usage-hook`, registered in `config/activation-manifest.json`):
   - Archive mode (`<path>`): umask `0o077`, quiescence checks (idle age, best-effort `/proc/*/fd` open-fd scan, pre/post mtime+size+file_count snapshot), reproducible `tar --zstd --sort=name --mtime=...` + `.sha256` sidecar, fail-closed verification (`tar --zstd -tf` + sha256 match) before removing original, and `flock`-serialized `archive-index.jsonl` row.
   - Restore mode (`--restore`): verifies `.sha256` before listing/extracting, refuses path traversal (`..` and absolute members), extracts cleanly to `--dest`.
   - Worktree retirement mode (`--retire-worktrees`): defaults to dry-run; with `--apply`, retires only worktrees that are idle (`--idle-age-hours`, env `AQ_WORKTREE_IDLE_HOURS`, default 24), clean, merged into `origin/main` (no unpushed commits), and not referenced by a `running` entry in `work_ledger`; logs summary row to `archive-index.jsonl` and runs `git worktree remove`.
2. `scripts/governance/tier0.d/check-archive-size.sh` (mode 0755, bash, shellcheck clean): flags staged files under `.agent/archive/` or `.agents/archive/` exceeding `AQ_ARCHIVE_MAX_FILE_BYTES` (default `5242880` = 5 MiB); registered in `COVERED_ELSEWHERE` in `scripts/testing/test-tier0d-gate-mutation.py`.
3. `scripts/testing/test-aq-archive.py` (mode 0755, registered in `config/ci-checks.json` under `tests-aq`): unit and acceptance tests covering J7, quiescence, mid-archive mutation, fail-closed verification, restore path-traversal/sha256 refusal, worktree retirement dry-run + apply, and `check-archive-size.sh` mutation coverage.

## Workflow/Session IDs

- Implementer: Gemini (headless delegate), branch `feat/s8-archive-compress`, worktree `.agents/delegation/worktrees/feat-s8-archive-compress`.

## Delegation Decision

Bounded slice assigned by the orchestrator; no further delegation. Changes are staged and left uncommitted for independent review and landing.

## Commands Executed

- `chmod 0755 scripts/ai/aq-archive scripts/governance/tier0.d/check-archive-size.sh scripts/testing/test-aq-archive.py`
- `python3 -m py_compile scripts/ai/aq-archive scripts/testing/test-aq-archive.py scripts/testing/test-tier0d-gate-mutation.py`
- `ruff check scripts/ai/aq-archive scripts/testing/test-aq-archive.py scripts/testing/test-tier0d-gate-mutation.py`
- `basedpyright scripts/ai/aq-archive scripts/testing/test-aq-archive.py`
- `bash -n scripts/governance/tier0.d/check-archive-size.sh && shellcheck scripts/governance/tier0.d/check-archive-size.sh`
- `python3 scripts/testing/test-aq-archive.py`
- `python3 scripts/testing/test-aq-usage-logging.py`
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`
- `bash scripts/governance/tier0.d/check-ci-manifest-coverage.sh`
- `python3 scripts/governance/check-activation-manifest.py --base origin/main --repo-root .`
- `python3 scripts/testing/test-tier0d-gate-mutation.py`
- `git diff --cached --check`

## Validation Evidence

```text
$ python3 -m py_compile scripts/ai/aq-archive scripts/testing/test-aq-archive.py scripts/testing/test-tier0d-gate-mutation.py
rc=0

$ ruff check scripts/ai/aq-archive scripts/testing/test-aq-archive.py scripts/testing/test-tier0d-gate-mutation.py
All checks passed!
rc=0

$ basedpyright scripts/ai/aq-archive scripts/testing/test-aq-archive.py
0 errors, 0 warnings, 0 notes
rc=0

$ bash -n scripts/governance/tier0.d/check-archive-size.sh && shellcheck scripts/governance/tier0.d/check-archive-size.sh
rc=0

$ python3 scripts/testing/test-aq-archive.py
test_executable_mode (__main__.ArchiveRoundTripTest.test_executable_mode) ... ok
test_j7_round_trip_archive_and_restore (__main__.ArchiveRoundTripTest.test_j7_round_trip_archive_and_restore) ... ok
test_gate_passes_small_and_fails_oversized (__main__.CheckArchiveSizeGateTest.test_gate_passes_small_and_fails_oversized) ... ok
test_aborts_if_mutated_during_archive (__main__.QuiescenceAndFailClosedTest.test_aborts_if_mutated_during_archive) ... ok
test_fails_closed_on_verification_failure (__main__.QuiescenceAndFailClosedTest.test_fails_closed_on_verification_failure) ... ok
test_rejects_non_idle_source_and_accepts_idle (__main__.QuiescenceAndFailClosedTest.test_rejects_non_idle_source_and_accepts_idle) ... ok
test_rejects_open_fd_holder (__main__.QuiescenceAndFailClosedTest.test_rejects_open_fd_holder) ... ok
test_refuses_corrupt_sha256_on_restore (__main__.RestoreSafetyTest.test_refuses_corrupt_sha256_on_restore) ... ok
test_refuses_dotdot_and_absolute_traversal (__main__.RestoreSafetyTest.test_refuses_dotdot_and_absolute_traversal) ... ok
test_retire_worktrees_dry_run_and_apply (__main__.WorktreeRetirementTest.test_retire_worktrees_dry_run_and_apply) ... ok

----------------------------------------------------------------------
Ran 10 tests in 1.543s

OK
rc=0

$ python3 scripts/testing/test-aq-usage-logging.py
PASS: aq-* usage logging (hooks, schema, no arg values, kill switch, non-fatal, coverage, audit preference)
rc=0

$ bash scripts/governance/tier0.d/check-ci-test-coverage.sh
[tier0.d/check-ci-test-coverage] PASS (824 tests: 736 declared, 88 exempt)
rc=0

$ bash scripts/governance/tier0.d/check-ci-manifest-coverage.sh
[tier0.d/check-ci-manifest-coverage] PASS
rc=0

$ python3 scripts/governance/check-activation-manifest.py --base origin/main --repo-root .
[activation-manifest] deferred: aq-oncalld autonomous on-call incident daemon (2026-10-28)
[activation-manifest] deferred: operator guidance spool (aq-human-intervention control queue) (2026-10-28)
[activation-manifest] deferred: durable runtime (idempotent effect ledger, aq-durable) (2026-10-28)
[activation-manifest] deferred: RSI convene expert rounds (Codex, Gemini, local design-only seats) (2026-11-06)
[activation-manifest] deferred: durable work ledger CLI (aq-ledger, S1 core) (2026-11-26)
[activation-manifest] deferred: aq-greenlight isolated merged-tree gates (2026-11-26)
[activation-manifest] deferred: verified zstd archiver and worktree retirement CLI (aq-archive, S8) (2026-11-27)
[activation-manifest] 12 entries, 0 fail, 0 warn
rc=0

$ python3 scripts/testing/test-tier0d-gate-mutation.py
gate-mutation: 37/37 passed, 0 skipped, 0 failed; 14 gates mutated here, 17 covered elsewhere
rc=0
```

## Rollback Plan

Revert the commit. `scripts/ai/aq-archive` is an additive CLI with no automatic timer caller yet; `scripts/governance/tier0.d/check-archive-size.sh` only gates oversized staged files under `.agent/archive/` and `.agents/archive/`. Any archives created by manual runs remain standard `.tar.zst` + `.sha256` files extractable with `tar --zstd -xf`.

## Residual Risk

- **Activation deferral (Rule 15, 2026-11-27):** `aq-archive` is registered in `config/activation-manifest.json` with a dated deferral; scheduled retention timer wiring (S0b / home-manager) ships in its own activation slice.
- **Best-effort `/proc/*/fd` scan:** processes running under another UID cannot have their `/proc/<pid>/fd` read by an unprivileged user; pre/post mtime+size+file_count snapshotting still catches concurrent writes.
- **Worktree retirement requires `origin/main`:** if a repo has no `origin/main` ref, retirement fails closed (`no-origin-main`) and preserves the worktree.

## Hint Feedback

None. Headless delegate; `aq-hints` was not queried.
