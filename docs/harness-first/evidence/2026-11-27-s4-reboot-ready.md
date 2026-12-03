# S4 — Reboot readiness check and tmpfs drain flag (`aq-resume --reboot-check`)

## 1. Objective and acceptance

Implement frozen MVP slice `S4-REBOOT-READY` from `.agents/plans/agent-work-durability-20261119/DESIGN.md` (S4, Acceptance J4, Revision 1 F8/F15/F17):

- Extend `scripts/ai/aq-resume` (no new top-level command per Revision 1 F15) with `--reboot-check`, `--json`, `--drain`, `--clear-drain`, `--drain-wait-secs <N>` (`AQ_DRAIN_WAIT_SECS`, default `60`), `--delegation-dir <DIR>`, and `--drain-file <PATH>` (`AQ_DRAIN_FILE`, default `/run/user/<uid>/aq-drain`).
- Preserve 100% backwards-compatible default `aq-resume` session recovery output when reboot/drain flags are not passed.
- Acceptance J4: `aq-resume --reboot-check` returns `NO-GO` (exit `1`) when a work ledger entry is `running` (with a live PID on the current boot) or a delegation worktree has unpushed commits (or dirty changes), and `GO` (exit `0`) when neither is true.
- Tmpfs drain flag (Revision 1 F8, no `--checkpoint` flush protocol): `--drain` writes `/run/user/<uid>/aq-drain` atomically and optionally waits up to `--drain-wait-secs` for running ledger entries and the `aq-land` lock to clear; `--clear-drain` removes it idempotently.

## 2. Discovery and reuse

Inspected `.agents/plans/agent-work-durability-20261119/DESIGN.md`, `scripts/ai/aq-resume`, `scripts/ai/lib/work_ledger.py`, `scripts/ai/aq-ledger`, `scripts/ai/lib/delegation_dir.py`, `scripts/ai/aq-land`, `scripts/ai/aq-keep-awake`, and `config/ci-checks.json`. Reused `work_ledger.list_entries` and `work_ledger.read_pid_start_ticks` for boot-ID and PID-start-ticks reconciliation, `delegation_dir.resolve_delegation_dir` for main-checkout delegation resolution, and the existing `outputs/aq-land/lock` file for read-only `LOCK_SH | LOCK_NB` land-runner lock probing. No new dependencies or services were added.

## 3. Plan and scope

- Extend `scripts/ai/aq-resume` with typed reboot-readiness probes, tmpfs drain lifecycle, and structured JSON output while keeping default `run_session_resume()` unchanged.
- Add unit and acceptance tests in `scripts/testing/test-s4-reboot-ready.py` (mode `0755`) covering J4, prior-boot/dead-PID reconciliation, worktree dirty/unpushed detection, in-flight registry reviews, `aq-land` lock contention, JSON schema, `--drain`/`--clear-drain` wait/clear lifecycle, and default `aq-resume` backwards compatibility.
- Register `scripts/testing/test-s4-reboot-ready.py` and `scripts/ai/aq-resume` in `config/ci-checks.json` (`tests-aq`).
- Write this evidence record. Plan and progress were tracked in the delegation session; shared `.agent/collaboration/PULSE.log` and `RESUME.json` do not exist in this worktree and were not created.

## 4. Implementation

- `scripts/ai/aq-resume`:
  - Added `argparse` CLI handling while routing default no-flag invocations directly to `run_session_resume()`.
  - Added `_check_ledger()` using `work_ledger.list_entries()` (which marks prior-boot entries `interrupted`) and `work_ledger.read_pid_start_ticks()` to verify PID liveness and reject recycled/dead PIDs (reporting them as non-blocking warnings).
  - Added `_check_registry_reviews()` to detect live `running` review dispatches in `<delegation-dir>/registry.jsonl`, deduplicated against ledger entries.
  - Added `_check_worktrees()` inspecting git worktrees under `<delegation-dir>/worktrees/` with a stripped git environment (`GIT_DIR`, `GIT_WORK_TREE`, etc. removed) for uncommitted changes (`git status --porcelain`) and unpushed commits (`@{upstream}..HEAD`, falling back to `HEAD --not --remotes` when no upstream is set).
  - Added `_check_db_jobs()` scanning `/proc/<pid>/cmdline` for active heavy DB/maintenance binaries (`pg_dump`, `pg_restore`, `pg_basebackup`, `vacuumdb`, `reindexdb`, `aidb-reindex.sh`) and non-fatally probing `systemctl is-active ai-aidb-reindex.service`.
  - Added `_check_land_runner()` using read-only `fcntl.flock(fd, LOCK_SH | LOCK_NB)` on `<delegation-dir>/outputs/aq-land/lock` plus informational `systemctl --user is-active aq-land-runner.service`.
  - Added atomic tmpfs drain flag management (`write_drain_flag`, `clear_drain_flag`, `wait_for_drain`) defaulting to `/run/user/<uid>/aq-drain` (`AQ_DRAIN_FILE` / `--drain-file`) and `AQ_DRAIN_WAIT_SECS` (default `60`).
- `scripts/testing/test-s4-reboot-ready.py`: 11 unittest cases exercising all J4 acceptance criteria, drain wait/clear lifecycle, JSON schema, and backwards compatibility.
- `config/ci-checks.json`: added `scripts/ai/aq-resume` and `scripts/testing/test-s4-reboot-ready.py` to `tests-aq.paths`, and `scripts/testing/test-s4-reboot-ready.py` to `tests-aq.tests`.

## 5. Verification commands and output

All requested static, unit, coverage, and manifest checks passed in this worktree:

```text
$ python3 -m py_compile scripts/ai/aq-resume scripts/testing/test-s4-reboot-ready.py
(no output)
exit: 0
```

```text
$ ruff check scripts/ai/aq-resume scripts/testing/test-s4-reboot-ready.py
All checks passed!
exit: 0
```

```text
$ basedpyright scripts/ai/aq-resume scripts/testing/test-s4-reboot-ready.py
0 errors, 0 warnings, 0 notes
exit: 0
```

```text
$ python3 scripts/testing/test-s4-reboot-ready.py
...........
----------------------------------------------------------------------
Ran 11 tests in 3.193s

OK
exit: 0
```

```text
$ bash scripts/governance/tier0.d/check-ci-test-coverage.sh
[tier0.d/check-ci-test-coverage] PASS (824 tests: 736 declared, 88 exempt)
exit: 0
```

```text
$ bash scripts/governance/tier0.d/check-ci-manifest-coverage.sh
[tier0.d/check-ci-manifest-coverage] PASS
exit: 0
```

```text
$ python3 scripts/governance/check-activation-manifest.py --base origin/main --repo-root .
[activation-manifest] deferred: aq-oncalld autonomous on-call incident daemon (2026-10-28)
[activation-manifest] deferred: operator guidance spool (aq-human-intervention control queue) (2026-10-28)
[activation-manifest] deferred: durable runtime (idempotent effect ledger, aq-durable) (2026-10-28)
[activation-manifest] deferred: RSI convene expert rounds (Codex, Gemini, local design-only seats) (2026-11-06)
[activation-manifest] deferred: durable work ledger CLI (aq-ledger, S1 core) (2026-11-26)
[activation-manifest] deferred: aq-greenlight isolated merged-tree gates (2026-11-26)
[activation-manifest] 11 entries, 0 fail, 0 warn
exit: 0
```

```text
$ git diff --check
(no output)
exit: 0
```

Live read-only smoke test against the host delegation directory:

```text
$ python3 scripts/ai/aq-resume --reboot-check
REBOOT READINESS: NO-GO (111 blocker(s))
  delegation_dir: /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation
  drain_flag:     inactive (/run/user/1000/aq-drain)
  ledger:         0 running
  worktrees:      21 dirty, 90 unpushed (checked 182)
...
exit: 1
```

## 6. Security and failure modes

- All subprocess invocations pass argument lists (never `shell=True`), bounded timeouts (`3s`–`10s`), and stripped git environment variables when probing delegation worktrees.
- Read-only `--reboot-check` opens `aq-land/lock` with `O_RDONLY | O_NOFOLLOW` and probes via `LOCK_SH | LOCK_NB` without mutating repository or runtime state.
- `--drain` writes the drain flag atomically via `tempfile.mkstemp` + `fsync` + `chmod 0o600` + `os.replace` under tmpfs (`/run/user/<uid>/aq-drain` by default), so it clears automatically across reboots and cannot wedge post-reboot resume.
- `--clear-drain` uses `Path.unlink(missing_ok=True)` only on the runtime drain file (never on repository files).
- No hardcoded secrets, URLs, or ports. Missing systemd/DB services fail open as non-fatal probes.

## 7. Activation and limitations

- `scripts/ai/aq-resume` is already an active CLI entry point; `--reboot-check`, `--drain`, and `--clear-drain` take effect immediately with no service rebuild required.
- No shell scripts were modified (`scripts/ai/aq-resume` is Python), so `bash -n` and `shellcheck` were not applicable to modified sources.
- `aq-land-runner.service` (S3) is probed non-fatally for informational status; active landing detection relies on the live `aq-land/lock` file lock.
- Full `tier0` validation and independent review remain with the orchestrator per headless delegate mode.

## 8. Handoff

All four slice files are staged (`git add`) in this worktree without committing:

- `scripts/ai/aq-resume` (modified)
- `scripts/testing/test-s4-reboot-ready.py` (new, mode `0755`)
- `config/ci-checks.json` (modified)
- `docs/harness-first/evidence/2026-11-27-s4-reboot-ready.md` (new)
