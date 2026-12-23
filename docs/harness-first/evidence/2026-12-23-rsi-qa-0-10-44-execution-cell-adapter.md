# RSI Evidence: Fix aq-qa:0.10.44 Dependencies & Assertion Diagnostics

## Objective
Fix the missing runtime PATH dependencies (`convergePython` with `cryptography`, `bubblewrap`, `git`) in `ai-auto-remediate.service` and improve `aq-qa` phase-0 check `0.10.44` (`execution-cell-adapter Service-Coverage`) failure reporting to surface actual failed assertions instead of routine receipt log tails. Resolving the `ai-auto-remediate.service` systemd sandbox (`RestrictNamespaces`/`ProtectKernelTunables`/`RestrictAddressFamilies`/`ProtectControlGroups`) blocking `bwrap` is explicitly deferred to an owner-decided follow-up slice so automated-remediation hardening is not silently weakened.

## Workflow/Session IDs
- Branch: `fix/rsi-qa-0-10-44-execution-cell-adapter` (PR #1006)
- Implementation run: `claude-20261223-020057-cjx0dl`
- Independent review run: `codex-20261223-084738-ftyyo9`

## Delegation Decision
- Implemented by Claude 5.6 (`claude-sonnet-5-6`, `--role rsi --context-profile lean`) in isolated worktree; independently reviewed by Codex (`gpt-6.2-sol`) per Rules 17/18.

## Commands Executed
- `python3 -m py_compile scripts/testing/harness_qa/phases/phase0.py scripts/testing/test-qa-execution-cell-adapter-detail.py`
- `ruff check scripts/testing/test-qa-execution-cell-adapter-detail.py`
- `python3 scripts/testing/test-qa-execution-cell-adapter-detail.py`
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`
- `nix-instantiate --parse nix/modules/services/mcp-servers.nix`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- `test-qa-execution-cell-adapter-detail.py`: 3/3 OK, `ruff` 0 warnings.
- `check-ci-test-coverage.sh`: PASS (906 tests: 818 declared, 88 exempt).
- `nix-instantiate --parse nix/modules/services/mcp-servers.nix`: PASS.
- `0.10.44` with new unit PATH (unsandboxed) and under emulated `ai-stack-health-monitor` sandbox: `Status.PASS 0.10.44`.
- `tier0-validation-gate.sh --pre-commit`: 83/83 PASS.

## Rollback Plan
- `git revert` of PR #1006 squash commit cleanly restores prior `ai-auto-remediate.service` PATH and `phase0.py` formatting.

## Residual Risk
- Deferred (owner decision tracked in `.agent/memory/issues-backlog.md`): `ai-auto-remediate.service` keeps its tighter systemd sandbox (which blocks `bwrap`) until the owner chooses between consuming `ai-stack-health-monitor` phase-0 results (recommended) or relaxing the 4 sandbox directives.

## Hint Feedback
- `config/harness-first-policy.json` required evidence sections applied.
