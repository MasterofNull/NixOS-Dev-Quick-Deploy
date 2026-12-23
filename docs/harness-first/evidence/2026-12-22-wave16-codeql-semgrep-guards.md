# Wave 16 Evidence — CodeQL Critical/High Remediation, Semgrep Guards & Live Dashboard Posture

Date: 2026-12-22
PR: #996 (`fix/wave16-codeql-semgrep-guards`)

## Objective
Remediate Critical (`#3385`, `#3289`) and High (`#3384`, `#3267`) CodeQL security alerts on `main`, codify deterministic local pre-commit Semgrep guards (`AP-02`, `AP-04`), and wire live async ecosystem/security-posture/alert telemetry into the AI Command Center Dashboard (`/api/factory/scorecard`).

## Workflow/Session IDs
- Branch: `fix/wave16-codeql-semgrep-guards`
- PR: `#996`
- Independent Reviewer Runs (Codex): `codex-20261222-231636-nl5y63`, `codex-20261222-232428-ppvtb1`, `codex-20261222-232840-pa7wow`

## Delegation Decision
- **Author lane**: `gemini` (orchestration + targeted security remediation in isolated worktree `wave16-codeql-semgrep-guards`)
- **Independent reviewer lane**: `codex` (`gpt-6.2-sol`) via `delegate-to-codex --role review` (no self-review; all findings addressed and re-verified)

## Commands Executed
- `printf '{"action":"stats"}\n' | python3 lib/cross-cutting/security/audit-logger.py --stdin-json`
- `printf '{"urls":["http://127.0.0.1:8080/health"],"timeout":3}\n' | python3 scripts/ai/aq-local-surface-scan --json --stdin-json`
- `semgrep --config config/semgrep/aq-os-taint.yaml --quiet --error dashboard/backend/api/routes/security.py dashboard/backend/api/services/service_manager.py dashboard/backend/api/routes/factory_scorecard.py ai-stack/mcp-servers/hybrid-coordinator/extensions/mcp_handlers.py`
- `pytest ai-stack/mcp-servers/hybrid-coordinator/tests/test_mcp_handlers_dispatch.py`
- `node --check assets/dashboard.js`
- `bash scripts/testing/check-harness-first-pr-evidence-gate.sh`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- **Critical `#3385`** (`dashboard/backend/api/routes/security.py` + `lib/cross-cutting/security/audit-logger.py`): replaced user-tainted subprocess argv with static `["python3", str(AUDIT_LOGGER_SCRIPT), "--stdin-json"]` + validated JSON stdin; scrubbed raw `str(e)` / `stderr` from HTTP responses.
- **Critical `#3289`** (`ai-stack/mcp-servers/hybrid-coordinator/extensions/mcp_handlers.py` + `scripts/ai/aq-local-surface-scan`): replaced user-tainted URL argv with static `--json --stdin-json` + validated JSON stdin. `test_mcp_handlers_dispatch.py` PASS.
- **High `#3384`** (`dashboard/backend/api/services/service_manager.py`): eliminated polynomial ReDoS in systemd unit regex by checking `endswith(".service")` and `len <= 128` prior to linear character-class match.
- **High `#3267`** (`ai-stack/mcp-servers/shared/path_validation.py`): resolves `os.path.realpath(raw_joined)` before lexical normalization, enforces a single-predicate `if not cand_real.startswith(base_prefix)` containment barrier, and walks `Path(raw_joined).parts` directly when `allow_symlinks=False` so `symlink/..` components are never collapsed before inspection.
- **Local Pre-Commit Semgrep Guards** (`config/semgrep/aq-os-taint.yaml`): added `aq-os-python-poly-dot-suffix-regex` (`AP-02`) and `aq-os-python-raw-exc-in-response` (`AP-04`); 4/4 rules parsed cleanly, 0 findings.
- **Live Command Center Dashboard** (`dashboard/backend/api/routes/factory_scorecard.py`, `dashboard.html`, `assets/dashboard.js`): async non-blocking `asyncio.open_connection` probes with safe `_env_port()` + explicit availability booleans for `security_posture`; live invocation verified 10/10 ecosystems `active: True`.

## Rollback Plan
Revert the Wave 16 merge commit on `main` (`git revert -m 1 <merge-sha>`); all changes are self-contained in Python/JS/YAML/evidence files with no schema or NixOS store migrations.

## Residual Risk
Remaining High CodeQL path-injection alerts (`#3268`–`#3288`) in `vscode_telemetry.py`, `aider-wrapper/server.py`, `container-engine/server.py`, `workflow/runtime_manager.py`, `workflows/persistence.py`, and `workflows/parser.py` are tracked in `.agent/memory/issues-backlog.md` for Wave 16b.

## Hint Feedback
- `aq-hints` and RSI catalog (`AP-01`–`AP-17`) guided the `--stdin-json` static-argv pattern and local Semgrep guard synthesis.
