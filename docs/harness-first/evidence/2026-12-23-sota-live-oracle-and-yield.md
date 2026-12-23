# Evidence: SOTA Behavioral Live-Oracle Runner & Measured Agent Yield Telemetry

## Objective
Add a real, non-mocked behavioral live-oracle CLI (`scripts/testing/aq-live-oracle`) and a measured per-lane/model Wilson-95% yield telemetry CLI (`scripts/ai/aq-yield-report`), both wired into `scripts/ai/aq-workspace` (`aq-workspace oracle` and `aq-workspace yield`) with 23 offline + adversarial unit tests (`scripts/testing/test-aq-live-oracle-and-yield.py`).

## Workflow/Session IDs
- Orchestrator session: `a7345a84-2cb5-4834-86c0-27122d02df9d`
- Implementer delegation: `claude-20261223-104853-nlq9mv`
- Branch: `feat/sota-live-oracle-and-yield-telemetry`

## Delegation Decision
- Implemented by Claude (`claude-20261223-104853-nlq9mv`, `--force-budget`) in isolated worktree; folded into `live-test-all` and verified live on `hyperd`.
- Independent review routed to Codex.

## Commands Executed
- `python3 -m py_compile scripts/testing/aq-live-oracle scripts/ai/aq-yield-report scripts/testing/test-aq-live-oracle-and-yield.py`
- `ruff check` and `bash -n scripts/ai/aq-workspace`
- `python3 scripts/testing/test-aq-live-oracle-and-yield.py` (23/23 PASS)
- Live on `hyperd`: `python3 scripts/testing/aq-live-oracle` and `python3 scripts/ai/aq-yield-report`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- All 23 unit/adversarial tests pass (fail-open auth, leaked `/etc/passwd`, leaked stack trace, malformed URL refusal, null tokens).
- Live `aq-live-oracle` on `hyperd`: **9/9 PASS (<1s)** (`ssh-tarpit-metrics-delta 3 -> 4`, `aidb-health-pgvector`, `coordinator-health`, `switchboard-health`, `litellm-fail-closed 401`, `artex-fail-closed 401`, `dashboard-path-traversal 404`, `dashboard-missing-run-clean`, `hook-fail-closed-foreign-dir`).
- Live `aq-yield-report` on `hyperd`: computes Wilson-95% yield cleanly from existing `.agents/delegation/` records without adding any duplicate database.

## Rollback Plan
Revert this PR commit. No running systemd units or persistent schemas are altered.

## Residual Risk
Low: older delegation registry rows with null token counts display `--` and are not counted as zero.

## Hint Feedback
Running real non-mocked behavioral probes in <1s catches runtime regressions (tarpit metrics, pgvector ABI, auth fail-closed, traversal) immediately after any switch.

## Review Follow-Ups Addressed (Gemini `gemini-20261223-134218-llc8fu`)
- `scripts/ai/aq-yield-report`: tracked `metered_verified` separately so `tokens_per_verified` never divides metered tokens by unmetered verified rows.
- `config/ci-checks.json`: added `scripts/testing/aq-live-oracle` and `scripts/ai/aq-yield-report` to `tests-aq.paths`.
