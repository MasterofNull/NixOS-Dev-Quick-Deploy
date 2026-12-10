# delegate-to-claude slot release: pre-fix failure evidence (2026-12-09)

Real output (last lines). Test file: scripts/testing/test-delegate-to-claude-lifecycle.py

## A. pre-fix worker (`git show 1d0d417e8:scripts/ai/lib/claude-background-worker.sh`) vs test_background_slot_free_once_terminal_row_visible

```
python3 scripts/testing/test-delegate-to-claude-lifecycle.py DelegateClaudeLifecycleTest.test_background_slot_free_once_terminal_row_visible
Traceback (most recent call last):
  File ".../scripts/testing/test-delegate-to-claude-lifecycle.py", line 200, in test_background_slot_free_once_terminal_row_visible
    self.assertEqual(again.returncode, 0, again.stderr)
AssertionError: 3 != 0 : WARN: delegation-dir.sh not sourceable; delegation dir falls back to script-relative path
[delegate-to-claude] no free claude slot for role=implement (DELEGATE_CLAUDE_MAX_PARALLEL=2; one slot reserved for review). Retry later, route to another lane, or set --force-budget.

Ran 1 test in 0.636s
FAILED (failures=1)
```

## B. worker at 531e9e317 (slot released, provider not stopped on TERM) vs test_worker_term_stops_provider_before_slot_is_free

```
python3 scripts/testing/test-delegate-to-claude-lifecycle.py DelegateClaudeLifecycleTest.test_worker_term_stops_provider_before_slot_is_free
FAIL: test_worker_term_stops_provider_before_slot_is_free (__main__.DelegateClaudeLifecycleTest.test_worker_term_stops_provider_before_slot_is_free)
Traceback (most recent call last):
  File ".../scripts/testing/test-delegate-to-claude-lifecycle.py", line 213, in test_worker_term_stops_provider_before_slot_is_free
    with self.assertRaises(ProcessLookupError):
AssertionError: ProcessLookupError not raised

Ran 1 test in 0.472s
FAILED (failures=1)
```

## C. bb6a436aa worker (PID snapshot) vs test_worker_term_stops_provider_group_before_slot_is_free

```
python3 scripts/testing/test-delegate-to-claude-lifecycle.py DelegateClaudeLifecycleTest.test_worker_term_stops_provider_group_before_slot_is_free
  File "/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-aba9dc686d7533e42/scripts/testing/test-delegate-to-claude-lifecycle.py", line 232, in test_worker_term_stops_provider_grou
    self.assert_group_gone(provider, childfile)
    ~~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^
  File "/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-aba9dc686d7533e42/scripts/testing/test-delegate-to-claude-lifecycle.py", line 218, in assert_group_gone
    with self.assertRaises(ProcessLookupError):
         ~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^
AssertionError: ProcessLookupError not raised

----------------------------------------------------------------------
Ran 1 test in 0.720s

FAILED (failures=1)
```

## D. bb6a436aa delegate-to-claude (kill + immediate unlock) vs test_interrupted_wait_run_stops_provider_group_before_slot_is_free

```
python3 scripts/testing/test-delegate-to-claude-lifecycle.py DelegateClaudeLifecycleTest.test_interrupted_wait_run_stops_provider_group_before_slot_is_free
  File "/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-aba9dc686d7533e42/scripts/testing/test-delegate-to-claude-lifecycle.py", line 247, in test_interrupted_wait_run_stops_prov
    self.assert_group_gone(provider, childfile)
    ~~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^
  File "/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-aba9dc686d7533e42/scripts/testing/test-delegate-to-claude-lifecycle.py", line 218, in assert_group_gone
    with self.assertRaises(ProcessLookupError):
         ~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^
AssertionError: ProcessLookupError not raised

----------------------------------------------------------------------
Ran 1 test in 0.374s

FAILED (failures=1)
```

## E. f35dc7334 vs the round-4 tests (worker, wrapper and pgroup.sh swapped to f35dc7334)

```
python3 scripts/testing/test-delegate-to-claude-lifecycle.py DelegateClaudeLifecycleTest.test_term_before_setsid_completes_never_starts_a_provider_background DelegateClaudeLifecycleTest.test_term_before_setsid_completes_never_starts_a_provider_wait DelegateClaudeLifecycleTest.test_unresolved_group_cleanup_keeps_slot_and_fails_the_row
----------------------------------------------------------------------
Traceback (most recent call last):
    self.assertFalse(pidfile.exists(), "provider started after the cancelled worker reported terminal")
AssertionError: True is not false : provider started after the cancelled worker reported terminal

======================================================================
FAIL: test_term_before_setsid_completes_never_starts_a_provider_wait (__main__.DelegateClaudeLifecycleTest.test_term_before_setsid_completes_never_starts_a_provider_wait)
----------------------------------------------------------------------
Traceback (most recent call last):
    self.assertFalse(pidfile.exists(), "provider started after the cancelled wrapper exited")
AssertionError: True is not false : provider started after the cancelled wrapper exited

======================================================================
FAIL: test_unresolved_group_cleanup_keeps_slot_and_fails_the_row (__main__.DelegateClaudeLifecycleTest.test_unresolved_group_cleanup_keeps_slot_and_fails_the_row)
----------------------------------------------------------------------
Traceback (most recent call last):
    self.assertEqual((row["status"], row["terminal_reason"]), ("failed", "cleanup_unresolved"))
AssertionError: Tuples differ: ('failed', 'worker_terminated') != ('failed', 'cleanup_unresolved')

First differing element 1:
'worker_terminated'
'cleanup_unresolved'

- ('failed', 'worker_terminated')
+ ('failed', 'cleanup_unresolved')

----------------------------------------------------------------------
Ran 3 tests in 16.016s

FAILED (failures=3)
```

## Signal-delivery windows (current code)

| Window | State left |
|---|---|
| Worker, before the flag trap is installed (first ms) | Default TERM kills it; nothing launched; its slot fd copy closes so the slot is free; the row stays running with a dead pid (existing reaper) |
| Worker, before launch, flag set | Replayed immediately: no provider started, row failed worker_terminated, slot released |
| Worker, after spawn but before `child=$!` | Flag only; replayed after `child` is recorded, then stop path runs on the recorded pid |
| Worker, `child` recorded but setsid() not yet run | No group exists: pgroup_stop_verified signals the pid itself (ppid is this shell) and treats the live pid as not empty, so the provider never starts (test shim) |
| Worker, during stop path or final release | Signals ignored (`trap ''`) so cleanup cannot be cut short |
| Worker, group not empty after TERM+KILL | Fail closed: slot stays held by the surviving group, row failed/cleanup_unresolved, stderr message, exit 70 |
| Worker, provider already exited | Signals ignored; group verified empty, then slot release and terminal row; unresolved = cleanup_unresolved, never done |
| Worker SIGKILL | Not catchable; provider group keeps its slot fd copies, so the slot stays held; row stays running for the reaper |
| Wrapper (--wait), after acquire_slot but before traps | Default TERM; no provider yet; slot fd closes, slot free; a ledger-less running row may remain for the reaper |
| Wrapper, launch to last helper pid recorded | Flag only, replayed after the heartbeat and tail pids are recorded, then exit trap stops provider group, heartbeat and tail |
| Wrapper, run and exit trap | `exit` trap runs on_exit_reconcile with signals ignored; stop verified before unlock; unresolved keeps the slot and records cleanup_unresolved, exit 70 |
| Wrapper (background), TERM before disown/release | Parent exits: its slot fd copy closes, the worker holds the slot; the worker is the lifecycle owner and overwrites the terminal row |

## F. Python env: build and test commands and output (`nix/lib/cli-python-packages.nix`)

Build the home-manager python env (expression selects the `python3-*-env` package from `homeConfigurations.*.config.home.packages`):

```
nix build --impure --no-link --print-out-paths --file <expr.nix>
/nix/store/8jhq1x810ns8hpacgb89xalmfhhk7v5y-python3-3.13.18-env
```

Before (PATH `python3`, the home env without fido2):

```
python3 scripts/testing/test-approval-signer.py
  File "/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-aba9dc686d7533e42/scripts/testing/test-approval-signer.py", line 46, in <module>
    import fido2.webauthn as w  # noqa: E402
    ^^^^^^^^^^^^^^^^^^^^^^^^^^
ModuleNotFoundError: No module named 'fido2'
```

After (built env):

```
$ /nix/store/8jhq1x810ns8hpacgb89xalmfhhk7v5y-python3-3.13.18-env/bin/python3 scripts/testing/test-approval-recovery.py
PASS: 9 approval-recovery P1b checks
$ /nix/store/8jhq1x810ns8hpacgb89xalmfhhk7v5y-python3-3.13.18-env/bin/python3 scripts/testing/test-approval-signer.py
PASS: 20 approval-signer P1 checks
$ /nix/store/8jhq1x810ns8hpacgb89xalmfhhk7v5y-python3-3.13.18-env/bin/python3 scripts/testing/test-aq-approve-headless.py
PASS: 21 aq-approve-headless P4 checks
$ /nix/store/8jhq1x810ns8hpacgb89xalmfhhk7v5y-python3-3.13.18-env/bin/python3 scripts/testing/test-approval-runbook-engine.py
PASS: 16 approval-runbook-engine P3 checks
```
