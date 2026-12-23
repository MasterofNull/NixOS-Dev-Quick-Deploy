# Wave 16 Evidence — CodeQL Critical/High Remediation, Semgrep Guards & Live Dashboard Posture

Date: 2026-12-22
PR: #996 (`fix/wave16-codeql-semgrep-guards`)

## Summary
- **Critical `#3385`** (`dashboard/backend/api/routes/security.py` + `lib/cross-cutting/security/audit-logger.py`): replaced user-tainted subprocess argv with static `["python3", str(AUDIT_LOGGER_SCRIPT), "--stdin-json"]` + validated JSON stdin; scrubbed raw `str(e)` / `stderr` from HTTP responses.
- **Critical `#3289`** (`ai-stack/mcp-servers/hybrid-coordinator/extensions/mcp_handlers.py` + `scripts/ai/aq-local-surface-scan`): replaced user-tainted URL argv with static `--json --stdin-json` + validated JSON stdin.
- **High `#3384`** (`dashboard/backend/api/services/service_manager.py`): eliminated polynomial ReDoS in systemd unit regex by checking `endswith(".service")` and `len <= 128` prior to linear character-class match.
- **High `#3267`** (`ai-stack/mcp-servers/shared/path_validation.py`): canonicalized `os.path.realpath` + `os.path.commonpath` containment check prior to `exists()`.
- **Local Pre-Commit Semgrep Guards** (`config/semgrep/aq-os-taint.yaml`): added `aq-os-python-poly-dot-suffix-regex` (`AP-02`) and `aq-os-python-raw-exc-in-response` (`AP-04`).
- **Live Command Center Dashboard** (`dashboard/backend/api/routes/factory_scorecard.py`, `dashboard.html`, `assets/dashboard.js`): async non-blocking `asyncio.open_connection` probes with env-configurable ports + explicit availability booleans for `security_posture`.

## Verification
- `printf '{"action":"stats"}\n' | python3 lib/cross-cutting/security/audit-logger.py --stdin-json` → PASS
- `printf '{"urls":["http://127.0.0.1:8080/health"],"timeout":3}\n' | python3 scripts/ai/aq-local-surface-scan --json --stdin-json` → PASS (`http_status: 200`)
- `semgrep --config config/semgrep/aq-os-taint.yaml --quiet --error ...` → 0 findings
- `get_factory_scorecard()` live Python invocation → 10/10 ecosystems `active: True`, 4/4 Semgrep taint rules parsed
- `pytest ai-stack/mcp-servers/hybrid-coordinator/tests/test_mcp_handlers_dispatch.py` → PASS
- `node --check assets/dashboard.js` → PASS
