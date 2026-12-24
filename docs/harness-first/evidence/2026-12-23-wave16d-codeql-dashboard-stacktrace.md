# Evidence: Wave 16d Dashboard CodeQL Stack-Trace Exposure & Path-Injection Remediation (25 Alerts)

## Objective
Remediate 25 first-party CodeQL alerts (23 Medium `py/stack-trace-exposure` + 2 High `py/path-injection`) in `dashboard/backend/api/routes/aistack.py` (20 alerts) and `dashboard/backend/api/routes/models.py` (5 alerts) while keeping live `command-center-dashboard-api.service` routes functional and verified end-to-end.

## Workflow/Session IDs
- Orchestrator session: `a7345a84-2cb5-4834-86c0-27122d02df9d`
- Implementer delegation: `claude-20261223-091646-emtvum`
- Branch: `fix/wave16d-codeql-dashboard-stacktrace`

## Delegation Decision
- Delegated to Claude (`claude-20261223-091646-emtvum`, `--force-budget`, isolated worktree); folded into `live-test-all` and live-tested on `hyperd` before PR creation.
- Independent review routed to Codex (`delegate-to-codex --role reviewer`).

## Commands Executed
- `python3 -m py_compile dashboard/backend/api/routes/aistack.py dashboard/backend/api/routes/models.py`
- `ruff check` delta comparison against `HEAD`
- Dashboard test suite (`dashboard-orchestration-events`, `dashboard-ai-metrics-switchboard-local-runtime`, `dashboard-no-false-values`, `dashboard-approval-inbox`, `dashboard-compat-routes`, `dashboard-agent-replay`, `training-pipeline-status-and-monitoring`)
- Live HTTP probes on `http://127.0.0.1:8889/api/aistack/agent-runs/..%2F..%2Fetc%2Fpasswd/guidance`, `/api/aistack/agent-runs/test-nonexistent/guidance`, `/api/models/active`, `/api/security/audit`, `/api/aistack/harness/scorecard`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- Both files compile cleanly with 0 new ruff findings (`aistack.py` 702 -> 697, `models.py` unchanged at 34).
- All 7 non-legacy dashboard tests pass; temporary spool test verified valid run ID returns data while missing file, `../secret`, and external symlink return `has_guidance: False`.
- Live `command-center-dashboard-api.service` active on `hyperd`: traversal probe returned `404`, nonexistent run returned `{"run_id":"test-nonexistent","has_guidance":false,"guidance":null}` (`200`), `/api/models/active` returned `qwen3.6-35b-mtp` (`200`), `aq-qa 0` 210/210 (0 failed).

## Rollback Plan
Revert this PR commit and restart `command-center-dashboard-api.service`.

## Residual Risk
Low: Additional non-alerted `detail=str(exc)` handlers in `aistack.py`/`models.py` and two pre-existing stale HTML-ID tests (`test-dashboard-orchestration-sessions.py`, `test-orchestration-visibility.py`) are logged in `.agent/memory/issues-backlog.md` for follow-up.

## Hint Feedback
Probing the live FastAPI routes on `:8889` directly verified both path-traversal rejection and clean JSON responses without relying only on mocked TestClient runs.
