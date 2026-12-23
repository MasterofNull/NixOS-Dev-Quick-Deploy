# RSI Evidence: Fix aq-qa:0.10.44 (execution-cell-adapter Service-Coverage)

## Objective
Resolve the root cause of the recurring hourly `aq-qa` phase-0 check `0.10.44` failure (`execution-cell-adapter Service-Coverage`) and surface actionable assertion failures instead of truncated receipt logs.

## Scope
- `nix/modules/services/mcp-servers.nix` — add packaged CLI Python (with `cryptography`), `bubblewrap`, and `git` to `ai-auto-remediate.service` PATH.
- `scripts/testing/harness_qa/phases/phase0.py` — extract and display the failing assertion from `0.10.44` instead of routine receipt tail output.
- `scripts/testing/test-qa-execution-cell-adapter-detail.py` & `config/ci-checks.json` — regression test (`3/3` pass) registered in CI manifest.
- `.agent/memory/issues-backlog.md` — logged follow-up sandbox choice for `ai-auto-remediate.service`.

## Plan
1. Dispatch Claude 5.6 (`claude-sonnet-5-6`, `--role rsi --context-profile lean --force-budget`) in isolated worktree `fix/rsi-qa-0-10-44-execution-cell-adapter`.
2. Reproduce `0.10.44` failure under bare Python and emulated systemd sandboxes.
3. Fix unit PATH dependencies and assertion diagnostics without weakening systemd hardening.
4. Validate with `py_compile`, `unittest`, `nix-instantiate --parse`, `check-ci-test-coverage.sh`, and `tier0-validation-gate.sh --pre-commit`.

## Changes
- `nix/modules/services/mcp-servers.nix`: added packaged CLI Python, `bubblewrap`, and `git` to `ai-auto-remediate.service`.
- `scripts/testing/harness_qa/phases/phase0.py`: improved `0.10.44` failure detail extraction.
- `scripts/testing/test-qa-execution-cell-adapter-detail.py`: added 3 regression tests and registered in `config/ci-checks.json`.
- `.agent/memory/issues-backlog.md`: logged sandbox trade-off for owner decision.

## Verification
- `python3 -m py_compile scripts/testing/harness_qa/phases/phase0.py scripts/testing/test-qa-execution-cell-adapter-detail.py` -> PASS.
- `python3 scripts/testing/test-qa-execution-cell-adapter-detail.py` -> `Ran 3 tests ... OK`.
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh` -> `PASS (906 tests: 818 declared, 88 exempt)`.
- `nix-instantiate --parse nix/modules/services/mcp-servers.nix` -> PASS.
- `0.10.44` with new unit PATH (no sandbox) and under emulated health-monitor sandbox -> `Status.PASS 0.10.44`.
- `scripts/governance/tier0-validation-gate.sh --pre-commit` passed before commit.

## Live State
- Activates on next `sudo nixos-rebuild switch --flake path:${PWD}#hyperd-ai-dev`.

## Risks and Rollback
- **Risk:** `ai-auto-remediate.service` still enforces `RestrictNamespaces`/`ProtectKernelTunables`/`RestrictAddressFamilies`/`ProtectControlGroups`, which intentionally blocks `bwrap`; hardening was NOT relaxed without owner approval.
- **Rollback:** `git revert` cleanly restores prior unit PATH and `phase0.py` formatting.

## Follow-ups
- Owner decision: (1, recommended) have `ai-auto-remediate.service` consume the hourly health monitor's phase-0 results (keeps full hardening), or (2) relax the 4 sandbox restrictions on `ai-auto-remediate.service`.
