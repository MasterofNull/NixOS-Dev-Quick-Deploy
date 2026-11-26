# S5 — Durable delegation artifact guard

## 1. Objective and acceptance

Implement J5: all four delegation wrappers reject volatile or outside-root prompt files before checking existence, with a `.agents/delegation/` recovery pointer. Guard delegation/output roots and move local-review prompts to durable storage.

## 2. Discovery and reuse

Inspected the owned shared resolvers, wrapper prompt gates, local-review temporary-file call, existing sandbox environments, and CI manifest. Reused the git-common-dir main-root resolver and existing `AQ_ALLOW_VOLATILE_DIR=1` test escape hatch. No new dependencies or services.

## 3. Plan and scope

Add matching Bash/Python path validators, integrate the four wrappers, move the production prompt producer, adjust only existing volatile test environments, add J5 regressions, and register CI coverage. Only the twelve assigned surfaces are changed. Plan and progress were recorded in the delegation conversation; shared PULSE/RESUME files were excluded by the explicit scope lock.

## 4. Implementation

Resolve symlinks and parent traversal before validating. Reject `/tmp`, `/var/tmp`, and `/dev/shm` even when supplied as allowlisted roots. Permit only resolved nonvolatile delegation, main-repository plan, and Claude persistent temporary roots. Validate explicit delegation and Codex output overrides. Preserve local prompt absolute-path conversion and local-review `finally` cleanup. Allocate local-review prompts in `AQ_DELEGATION_DIR/outputs/local-review`.

## 5. Verification commands and output

The following commands were executed in this worktree. Full captured output and exit codes follow.

```text
$ bash -n scripts/ai/lib/delegation-dir.sh scripts/ai/delegate-to-codex scripts/ai/delegate-to-gemini scripts/ai/delegate-to-local scripts/ai/delegate-to-claude
(no output)
exit: 0
```

```text
$ shellcheck scripts/ai/lib/delegation-dir.sh scripts/ai/delegate-to-codex scripts/ai/delegate-to-gemini scripts/ai/delegate-to-local scripts/ai/delegate-to-claude

In scripts/ai/delegate-to-codex line 62:
source "${SCRIPT_DIR}/lib/delegation-dir.sh" 2>/dev/null || resolve_delegation_dir() { echo "WARN: delegation-dir.sh not sourceable; delegation dir falls back to script-relative path" >&2; echo "$(cd "$1/../.." && pwd)/.agents/delegation"; }
       ^-- SC1091 (info): Not following: lib/delegation-dir.sh was not specified as input (see shellcheck -x).


In scripts/ai/delegate-to-codex line 82:
source "${SCRIPT_DIR}/lib/harness-grounding.sh" 2>/dev/null || true
       ^-- SC1091 (info): Not following: ./lib/harness-grounding.sh was not specified as input (see shellcheck -x).


In scripts/ai/delegate-to-codex line 84:
source "${SCRIPT_DIR}/lib/worktree-isolation.sh" 2>/dev/null || true
       ^-- SC1091 (info): Not following: ./lib/worktree-isolation.sh was not specified as input (see shellcheck -x).


In scripts/ai/delegate-to-codex line 673:
        if source "$SCRIPT_DIR/lib/sleep-inhibit.sh" 2>/dev/null; then aq_sleep_inhibit_prefix "$id"; else AQ_INHIBIT_PREFIX=(); echo "WARN: sleep-inhibit.sh not sourceable; task runs without an idle inhibitor" >&2; fi
                  ^-- SC1091 (info): Not following: ./lib/sleep-inhibit.sh was not specified as input (see shellcheck -x).


In scripts/ai/delegate-to-codex line 676:
            "$output_file" "$_audit_helper" "$_coord_url" "$REGISTRY" "$id" "$mode" "$prompt" \
            ^------------^ SC2094 (info): Make sure not to read and write the same file in the same pipeline.


In scripts/ai/delegate-to-codex line 678:
            </dev/null >> "$output_file" 2>&1 &
                          ^------------^ SC2094 (info): Make sure not to read and write the same file in the same pipeline.


In scripts/ai/delegate-to-gemini line 41:
source "${SCRIPT_DIR}/lib/delegation-dir.sh" 2>/dev/null || resolve_delegation_dir() { echo "WARN: delegation-dir.sh not sourceable; delegation dir falls back to script-relative path" >&2; echo "$(cd "$1/../.." && pwd)/.agents/delegation"; }
       ^-- SC1091 (info): Not following: lib/delegation-dir.sh was not specified as input (see shellcheck -x).


In scripts/ai/delegate-to-gemini line 62:
source "${SCRIPT_DIR}/lib/harness-grounding.sh" 2>/dev/null || true
       ^-- SC1091 (info): Not following: ./lib/harness-grounding.sh was not specified as input (see shellcheck -x).


In scripts/ai/delegate-to-gemini line 482:
        if source "$SCRIPT_DIR/lib/sleep-inhibit.sh" 2>/dev/null; then aq_sleep_inhibit_prefix "$id"; else AQ_INHIBIT_PREFIX=(); echo "WARN: sleep-inhibit.sh not sourceable; task runs without an idle inhibitor" >&2; fi
                  ^-- SC1091 (info): Not following: ./lib/sleep-inhibit.sh was not specified as input (see shellcheck -x).


In scripts/ai/delegate-to-gemini line 485:
            "$output_file" "$_audit_helper" "$_coord_url" "$REGISTRY" "$id" "$role" "$prompt" \
            ^------------^ SC2094 (info): Make sure not to read and write the same file in the same pipeline.


In scripts/ai/delegate-to-gemini line 487:
            </dev/null >> "$output_file" 2>&1 &
                          ^------------^ SC2094 (info): Make sure not to read and write the same file in the same pipeline.


In scripts/ai/delegate-to-local line 70:
source "${SCRIPT_DIR}/lib/delegation-dir.sh" 2>/dev/null || resolve_delegation_dir() { echo "WARN: delegation-dir.sh not sourceable; delegation dir falls back to script-relative path" >&2; echo "$(cd "$1/../.." && pwd)/.agents/delegation"; }
       ^-- SC1091 (info): Not following: lib/delegation-dir.sh was not specified as input (see shellcheck -x).


In scripts/ai/delegate-to-local line 81:
source "$LIB_DIR/trace-seed.sh" 2>/dev/null || true
       ^----------------------^ SC1091 (info): Not following: ./trace-seed.sh was not specified as input (see shellcheck -x).


In scripts/ai/delegate-to-local line 87:
source "${LIB_DIR}/worktree-isolation.sh" 2>/dev/null || true
       ^-- SC1091 (info): Not following: ./worktree-isolation.sh was not specified as input (see shellcheck -x).


In scripts/ai/delegate-to-local line 612:
            if source "$SCRIPT_DIR/lib/sleep-inhibit.sh" 2>/dev/null; then aq_sleep_inhibit_prefix "$ID"; else AQ_INHIBIT_PREFIX=(); echo "WARN: sleep-inhibit.sh not sourceable; task runs without an idle inhibitor" >&2; fi
                      ^-- SC1091 (info): Not following: ./lib/sleep-inhibit.sh was not specified as input (see shellcheck -x).


In scripts/ai/delegate-to-claude line 41:
source "${SCRIPT_DIR}/lib/delegation-dir.sh" 2>/dev/null || resolve_delegation_dir() { echo "WARN: delegation-dir.sh not sourceable; delegation dir falls back to script-relative path" >&2; echo "$(cd "$1/../.." && pwd)/.agents/delegation"; }
       ^-- SC1091 (info): Not following: lib/delegation-dir.sh was not specified as input (see shellcheck -x).


In scripts/ai/delegate-to-claude line 474:
        if source "$SCRIPT_DIR/lib/sleep-inhibit.sh" 2>/dev/null; then aq_sleep_inhibit_prefix "$id"; else AQ_INHIBIT_PREFIX=(); echo "WARN: sleep-inhibit.sh not sourceable; task runs without an idle inhibitor" >&2; fi
                  ^-- SC1091 (info): Not following: ./lib/sleep-inhibit.sh was not specified as input (see shellcheck -x).


In scripts/ai/delegate-to-claude line 510:
        if source "$SCRIPT_DIR/lib/sleep-inhibit.sh" 2>/dev/null; then aq_sleep_inhibit_prefix "$id"; else AQ_INHIBIT_PREFIX=(); echo "WARN: sleep-inhibit.sh not sourceable; task runs without an idle inhibitor" >&2; fi
                  ^-- SC1091 (info): Not following: ./lib/sleep-inhibit.sh was not specified as input (see shellcheck -x).


In scripts/ai/delegate-to-claude line 513:
            "$output_file" "$_audit_helper" "$_coord_url" "$REGISTRY" "$id" "$role" "$prompt" \
            ^------------^ SC2094 (info): Make sure not to read and write the same file in the same pipeline.


In scripts/ai/delegate-to-claude line 514:
            "${cmd[@]}" </dev/null >> "$output_file" 2>&1 &
                                      ^------------^ SC2094 (info): Make sure not to read and write the same file in the same pipeline.

For more information:
  https://www.shellcheck.net/wiki/SC1091 -- Not following: ./lib/harness-grou...
  https://www.shellcheck.net/wiki/SC2094 -- Make sure not to read and write t...
exit: 1
```

```text
$ python3 -m py_compile scripts/ai/lib/delegation_dir.py scripts/ai/aq-local-review scripts/testing/test-no-tmpfs-guard.py scripts/testing/test-brief-caps.py scripts/testing/test-delegate-wrapper-shell-safety.py
(no output)
exit: 0
```

```text
$ ruff check scripts/ai/lib/delegation_dir.py scripts/ai/aq-local-review scripts/testing/test-no-tmpfs-guard.py scripts/testing/test-brief-caps.py scripts/testing/test-delegate-wrapper-shell-safety.py
All checks passed!
exit: 0
```

```text
$ basedpyright scripts/ai/lib/delegation_dir.py scripts/testing/test-no-tmpfs-guard.py
0 errors, 0 warnings, 0 notes
exit: 0
```

```text
$ python3 scripts/testing/test-no-tmpfs-guard.py
.........
----------------------------------------------------------------------
Ran 9 tests in 1.722s

OK
exit: 0
```

```text
$ python3 scripts/testing/test-brief-caps.py
[aq-agent-loop] Task: aq-1795720590-cbacb5
[aq-agent-loop] Objective: [HARNESS CONTEXT]
# Harness Grounding Supplement (canonical SSOT — all agents)

This file is injected into every agent d...
[aq-agent-loop] Tool calls: progress-guarded (no fixed ceiling)
[aq-agent-loop] Fallback: disabled (local only)
[aq-agent-loop] Running...


[aq-agent-loop] Status:     completed
[aq-agent-loop] Elapsed:    0.5s
[aq-agent-loop] Tool calls: 0

--- Result ---
COMPLETED: capped answer

[aq-agent-loop] Summary written to: /tmp/tmp2blrn6xa/agent.log
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261126-111059-n3jgqs/scripts/testing/test-brief-caps.py:379: ResourceWarning: unclosed file <_io.BufferedReader name=4>
  ok = dispatch.AgentRunner(ROOT / "scripts/ai").run(config, "Reply with OK.", out_file, max_calls=1)
ResourceWarning: Enable tracemalloc to get the object allocation traceback
.........................
----------------------------------------------------------------------
Ran 25 tests in 6.642s

OK
exit: 0
```

```text
$ python3 scripts/testing/test-delegate-wrapper-shell-safety.py
/run/current-system/sw/bin/true: /run/current-system/sw/bin/true: cannot execute binary file
PASS registry: transactional writers, no truncation under concurrent reader
PASS wrappers: no inline registry rewrite / bash -c / discarded launch stderr
PASS codex worker: bad launch dir error preserved, status failed
PASS codex: nasty prompt byte-identical, nothing executed
PASS codex: failing launch error preserved in task log
PASS codex/full: prompt byte-identical (trailing newline kept), nothing executed
PASS codex/lean: prompt byte-identical (trailing newline kept), nothing executed
PASS codex/auto: prompt byte-identical (trailing newline kept), nothing executed
PASS gemini: nasty prompt byte-identical, nothing executed
PASS gemini: failing launch error preserved in task log
PASS gemini: yolo->auto, auto_edit->accept-edits, plan->plan, no --approval-mode
PASS gemini: noise-only output reported as 0 meaningful bytes, no arithmetic error
PASS gemini: oversize prompt rejected with clear error, provider never invoked
PASS gemini: --wait non-zero exit reaches failure handling, status failed, stderr in log
ALL PASS
exit: 0
```

```text
$ bash scripts/governance/tier0.d/check-ci-test-coverage.sh
[tier0.d/check-ci-test-coverage] PASS (814 tests: 722 declared, 92 exempt)
exit: 0
```

## 6. Security and failure modes

Arguments are quoted; filesystem paths are passed as arguments rather than interpolated shell code. Prefix boundaries, parent traversal, symlink escapes, missing volatile prompts, volatile allowlist roots, and explicit volatile output overrides are covered. No secrets, URLs, ports, or dependencies were added. The environment escape hatch remains explicit and is enabled only in the existing sandbox test environments.

## 7. Activation and limitations

The existing wrapper execution paths invoke the guard immediately; no service activation or rebuild is required. Regression tests execute the real wrappers up to rejection and inspect the real local-review prompt file through a mocked inference subprocess. No live inference claim is made. ShellCheck has existing SC1091/SC2094 findings: a HEAD-versus-working diagnostic comparison found identical counts (Codex 4/2, Gemini 3/2, Local 4/0, Claude 3/2; helper 0/0). Brief-caps emits an existing ResourceWarning; shell-safety can emit a fixture diagnostic about executing `true`; exit codes and output are preserved below. Full tier0 and independent review remain with the orchestrator, per headless instructions.

## 8. Handoff

All twelve assigned files are delivered as unstaged working-tree changes, including executable `test-no-tmpfs-guard.py`. No commit or staging is performed. The CI coverage check initially identified a missing `tests-aq.tests` declaration; both the path trigger and executable test list now include the new regression. No unrelated ShellCheck cleanup was attempted. Orchestrator: review this slice and run integration gates before committing.

Modified files:

- `scripts/ai/lib/delegation-dir.sh`
- `scripts/ai/lib/delegation_dir.py`
- `scripts/ai/delegate-to-codex`
- `scripts/ai/delegate-to-gemini`
- `scripts/ai/delegate-to-local`
- `scripts/ai/delegate-to-claude`
- `scripts/ai/aq-local-review`
- `scripts/testing/test-brief-caps.py`
- `scripts/testing/test-delegate-wrapper-shell-safety.py`
- `scripts/testing/test-no-tmpfs-guard.py` (new, mode 0755)
- `config/ci-checks.json`
- `docs/harness-first/evidence/2026-11-26-s5-no-tmpfs-guard.md` (new)
