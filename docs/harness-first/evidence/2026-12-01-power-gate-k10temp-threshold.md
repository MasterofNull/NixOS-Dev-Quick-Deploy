# Power gate: raise k10temp fallback to 88 C and add load1 fast recovery

Date: 2026-12-01
Task ID: HF-POWER-GATE-K10TEMP-THRESHOLD-20261201

## Objective
- Root cause observed live on AMD Renoir (`k10temp`):
  1. `k10temp` exposes no `crit`/`max` trip point, so `scripts/ai/lib/power_gate.py` fell back to `MAX_TEMP_C = 80.0`, causing `aq-transcribe` and `delegate-to-local` to defer during normal 82–86 C bursts (e.g., right after `tier0` or a short Whisper run) despite Renoir TjMax being 105 C.
  2. `BUSY_ENTER = 0.70 / BUSY_LEAVE = 0.55` only inspected the lagging 5-minute load average (`load5`), keeping local tools deferred for up to 5 minutes after a burst finished even when the host was already idle (`load1 <= BUSY_LEAVE * ncpu`).
- Delivered:
  - Raised fallback `MAX_TEMP_C` in `scripts/ai/lib/power_gate.py` from `80.0` to `88.0` while keeping hardware trip points (`trip - margin`) and `AQ_POWER_GATE_MAX_TEMP_C` authoritative.
  - Added `read_loads()` and fast `load1` recovery in `_load_busy()`: when `load1 <= BUSY_LEAVE * ncpu`, busy state clears (and does not flip-flop back into busy while `load5` decays), while genuinely busy hosts (`load1 > BUSY_LEAVE * ncpu` and `load5` above threshold) remain deferred. Added `load1` to `readings`, defer reason text, and CLI output.
  - Updated `scripts/testing/test-local-power-gate.py` for the 88.0 C fallback and added explicit tests for the 88.0 C fallback (86 C passes, 89 C defers), hardware trip point minus margin overriding the fallback, and `load1` fast recovery vs. genuinely busy deferral.

## Workflow/Session IDs
- Workflow ID: none (bounded headless implementer slice).
- Implementer: Gemini (headless delegate), worktree `.agents/delegation/worktrees/fix-power-gate-k10temp-threshold`. Orchestrator session ID not supplied.

## Delegation Decision
- Bounded three-file root-cause fix assigned by the orchestrator. No further delegation. Changes staged without committing for independent review and tier0 gating by the orchestrator.

## Commands Executed
```bash
python3 -m py_compile scripts/ai/lib/power_gate.py scripts/testing/test-local-power-gate.py
ruff check scripts/ai/lib/power_gate.py scripts/testing/test-local-power-gate.py
basedpyright scripts/ai/lib/power_gate.py scripts/testing/test-local-power-gate.py
python3 scripts/testing/test-local-power-gate.py -v
grep -rl power_gate scripts/testing/
git diff --check
```

## Validation Evidence
```text
py_compile                                  rc=0
ruff check                                  All checks passed!
basedpyright                                0 errors, 0 warnings, 0 notes
scripts/testing/test-local-power-gate.py    Ran 23 tests in 19.595s  OK
grep -rl power_gate scripts/testing/        scripts/testing/test-local-power-gate.py
git diff --check                            rc=0
```
- Verified all 23 tests pass, including new tests `test_fallback_88c_when_no_trip_point`, `test_trip_point_minus_margin_overrides_fallback`, and `test_load1_fast_recovery_clears_busy_state`.

## Rollback Plan
- Revert the commit, or set `AQ_POWER_GATE_MAX_TEMP_C=80` in the environment to pin the previous 80 C fallback without reverting code.

## Residual Risk
- Hosts with no readable CPU trip points and lower thermal limits than Renoir now default to 88 C instead of 80 C; operators on fanless or low-TjMax hardware without sysfs trip points can set `AQ_POWER_GATE_MAX_TEMP_C`.
- `load1` fast recovery relies on `/proc/loadavg` 1-minute EWMA; a very brief idle gap followed by an immediate spike could admit one task before `load1` rises above `0.55 * ncpu`.
- Tests exercise fake sysfs trees and synthetic `/proc/loadavg` files; live host behavior on `k10temp` should be confirmed on the next local burst.

## Hint Feedback
- None. Headless delegate; `aq-hints` was not consulted.
