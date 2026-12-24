# Harness-First Evidence: Fix mcp_handlers.py sys.path Nix-Store Shadowing

## Objective
Prevent `ai-stack/mcp-servers/hybrid-coordinator/extensions/mcp_handlers.py` from inserting `os.environ["REPO_ROOT"]` paths onto `sys.path`, which caused the mutable live checkout to shadow the running `/nix/store/<hash>-source` closure in `ai-hybrid-coordinator.service` (triggering `TypeError: MemoryBroker.write() got an unexpected keyword argument 'fact_key'` when the checkout lagged behind a rebuilt Nix store).

## Workflow/Session IDs
- Branch: `fix/mcp-handlers-syspath-isolation`
- Author lane: `gemini`
- Independent reviewer lane: `claude`

## Delegation Decision
- Implemented in isolated worktree `/tmp/pr-mcp-handlers-syspath-fix` off `origin/main` (minimal-code fix per Rule 20); independently reviewed by Claude (`delegate-to-claude --role review`) per Rules 17/18.

## Commands Executed
- `python3 -m py_compile ai-stack/mcp-servers/hybrid-coordinator/extensions/mcp_handlers.py scripts/testing/test-mcp-handlers-syspath-isolation.py`
- `python3 scripts/testing/test-mcp-handlers-syspath-isolation.py`
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- `test-mcp-handlers-syspath-isolation.py`: 3/3 OK — verifies `REPO_ROOT` with canary `ai-stack/local-agents/tool_registry.py` and `ai-stack/security/mcp_schema_pin.py` is never added to `sys.path` or imported by either `extensions/mcp_handlers.py` or the `hybrid-coordinator/mcp_handlers.py` shim, while `_CODE_ROOT` supplies `_SHARED_PATH`, `_LOCAL_AGENTS_PATH`, and `_SECURITY_PATH` and `_REPO_ROOT` continues to supply `_AQ_QA_SCRIPT`.
- `check-ci-test-coverage.sh`: PASS with `scripts/testing/test-mcp-handlers-syspath-isolation.py` registered in `config/ci-checks.json` (`tests-misc-i-m`).
- `tier0-validation-gate.sh --pre-commit`: 86/87 PASS (all code/test/coverage/security/governance gates passed; 1 unrelated pre-existing GitHub branch-protection drift in `check-required-checks-parity`: `only in file ['Nix Closure Vulnerability Scan']`).

## Rollback Plan
- `git revert` of the squash commit cleanly restores prior `mcp_handlers.py` path derivation and removes the regression test.

## Residual Risk
- Low: `TOOL_PIN_FILE` in `hybrid-coordinator/mcp_handlers.py` continues to follow `_REPO` (or `MCP_TOOL_PINS_FILE`), and `_REPO_ROOT` behavior for `_AQ_QA_SCRIPT`, git commands, and repo data files is preserved unchanged.

## Hint Feedback
- `config/harness-first-policy.json` required evidence sections applied.
