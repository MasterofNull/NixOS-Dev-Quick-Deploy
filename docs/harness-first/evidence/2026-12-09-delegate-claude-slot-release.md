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
