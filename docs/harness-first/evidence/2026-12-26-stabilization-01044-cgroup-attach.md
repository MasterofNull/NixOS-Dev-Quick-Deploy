# Evidence: QA 0.10.44 Cross-Subtree Cgroup Attachment Fix

## Objective
Resolve recurring live `HIGH` alert `attn-b98c480889e74bd8` (`0.10.44 execution-cell-adapter Service-Coverage` failing under `ai-stack-health-monitor.service` with `quarantined:cgroup-attach-failed`) while keeping cgroup v2 isolation fail-closed.

## Workflow/Session IDs
- Orchestrator session: `Simurg@gemini/neon-medium#d1c55c11`
- Implementer delegation: `codex-20261225-203243-f1lrt6` (`delegate/codex-20261225-203243-f1lrt6`)
- Branch: `feat/stabilization-self-healing-wave1`

## Delegation Decision
- Dispatched bounded implementation to Codex (`--mode edit --role implement --effort low`) in an isolated git worktree per Rule 17.
- Independent review routed to `gemini`/`sonnet`/`opus` via `aq-land` per Rule 18.

## Commands Executed
- `python3 scripts/testing/test-execution-cell-adapter.py`
- `python3 -m py_compile scripts/testing/test-execution-cell-adapter.py`
- `nix-instantiate --parse nix/modules/roles/ai-stack.nix >/dev/null`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- Root cause: `ai-stack-health-monitor.service` runs as `User=hyperd` inside `/sys/fs/cgroup/system.slice/ai-stack-health-monitor.service` (`Delegate=true`, `MemoryMax=2048M`), while `_detect_delegated_cgroup_parent()` only probed `user.slice/user-<uid>.slice/...`. Linux cgroup v2 forbids non-root cross-subtree PID migration without write access to the common ancestor (`/sys/fs/cgroup`), causing `add_pid_to_cgroup()` to fail with `EACCES`.
- Fix: `_detect_delegated_cgroup_parent()` now parses `/proc/self/cgroup` first and prepends the current delegated cgroup and its non-root parent ahead of `user.slice`, and `ai-stack-health-monitor.service` sets `DelegateSubgroup = "monitor"` so sibling `aq-cell-*` cgroups attach cleanly under `MemoryMax = "2048M"`.
- Unit test output (`python3 scripts/testing/test-execution-cell-adapter.py`):
```text
[PASS] monitor subtree precedes user.slice
[PASS] full_green_decision
50/50 passed
AQ_QA_ADAPTER_FIXTURE={"denial":"signing-key-unavailable","success":"green"}
```
- `scripts/governance/tier0-validation-gate.sh --pre-commit`: 87/87 PASS.
- Live systemd activation of `DelegateSubgroup = "monitor"` awaits next owner `nixos-rebuild switch`.

## Rollback Plan
Revert this single commit on `main` (`git revert`) and run `sudo nixos-rebuild switch --flake .#hyperd-ai-dev` to restore the prior `ai-stack-health-monitor.service` unit and `_detect_delegated_cgroup_parent()` candidate list.

## Residual Risk
Low: if a future host runs without cgroup v2 delegation on `ai-stack-health-monitor.service`, `_detect_delegated_cgroup_parent()` falls back cleanly to `user.slice` and `test-execution-cell-adapter.py` continues to fail closed.

## Hint Feedback
- `aq-hints` query `"next sota wave self-healing upgrade"` confirmed lean-first bounded slice discipline.

- `nix fmt -- --fail-on-change --no-cache`: PASS (formatted `nix/modules/hardware/device-firmware-workbench.nix` and `nix/modules/hardware/system-maintenance-health.nix` to clear `checks.x86_64-linux.treefmt` drift).
