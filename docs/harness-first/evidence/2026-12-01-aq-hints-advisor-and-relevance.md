# Evidence: Fix aq-hints Advisor Import Warning and NixOS/Service Relevance Ranking

## Objective
Fix two root causes observed when running `scripts/ai/aq-hints "how do I configure NixOS services"`:
1. Eliminate the noisy `advisor_detector or config not available, advisor strategy disabled` warning (and strict-env `RuntimeError` breaking `model_coordinator` tool suggestions in CLI mode) originating from `ai-stack/mcp-servers/hybrid-coordinator/knowledge/llm_router.py`.
2. Restore accurate hint retrieval and relevance ranking in `ai-stack/mcp-servers/hybrid-coordinator/knowledge/hints_engine_impl.py` so domain queries such as `"how do I configure NixOS services"` return relevant NixOS/systemd service hints and prompt templates ranked ahead of unrelated background tool errors, single-character gap matches, and Continue/editor prompt coaching.

## Workflow/Session IDs
- Worktree: `.agents/delegation/worktrees/fix-aq-hints-advisor-and-relevance`
- Task: Bounded root-cause fix for `aq-hints` advisor import/warning and hint relevance ranking

## Delegation Decision
- Implementer: Headless delegate slice in isolated worktree (staged, not committed; orchestrator runs independent review and tier0 gate).

## Commands Executed
- `scripts/ai/aq-hints "how do I configure NixOS services"` (before and after)
- `scripts/ai/aq-hints "how do I configure NixOS services" --format=json`
- `python3 -m py_compile scripts/ai/aq-hints ai-stack/mcp-servers/hybrid-coordinator/knowledge/llm_router.py ai-stack/mcp-servers/hybrid-coordinator/knowledge/hints_engine_impl.py scripts/testing/test-aq-hints-relevance.py`
- `ruff check` and `basedpyright` on modified/added Python files
- `python3 scripts/testing/test-*hint*.py` and `python3 scripts/testing/test-aq-hints-relevance.py` and `python3 scripts/testing/test-local-agent-config.py`
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`
- `git diff --check`

## Validation Evidence
- Root causes fixed:
  1. `knowledge/llm_router.py`: added `_HYBRID_DIR` and `_MCP_ROOT` to `sys.path` when missing, caught `(ImportError, RuntimeError)` for server-only `Config` strict-env failures, and downgraded CLI-mode fallback logging to `logger.debug` (preserving `logger.warning` when `MCP_SERVER_MODE` is set). `scripts/ai/aq-hints` sets `AI_STRICT_ENV=false` by default and includes `ai-stack/mcp-servers` on `sys.path`, allowing `advisor_detector`, `Config`, and `model_coordinator` tool suggestions (`nixos-rebuild`, `nix-build`, `nix flake check`) to load cleanly without warnings.
  2. `knowledge/hints_engine_impl.py`:
     - Fixed broken default `_registry_path` from `parents[2]` (`ai-stack/mcp-servers/prompts/registry.yaml`, nonexistent after Phase R3 move into `knowledge/`) to `parents[3]` (`ai-stack/prompts/registry.yaml`).
     - Added plural/singular token stemming, tag matching, and relevance-weighted scoring + tie-break sorting to `_hints_from_static_rules` and `_hints_from_registry`.
     - Tightened `_hints_from_gaps` token matching to meaningful tokens (`len >= 4`, non-stopword) against tokenized gap words so `"i"` no longer matches `"KV cache compression"`.
     - Tightened `continue_focus` in `_hints_from_prompt_coaching` so `"configure"` no longer triggers `prompt_coaching_continue_rescue`.
     - Lowered fallback score for unrelated background tool errors on non-diagnostic domain queries in `_hints_from_tool_audit_errors`, and sorted final selected hints in `_select_with_diversity_policy` by score descending.
- Live smoke test `scripts/ai/aq-hints "how do I configure NixOS services"` emits zero `advisor_detector` warnings and ranks:
  1. `Always include systemd hardening in new services` (`100%`, `workflow_rule`)
  2. `Aider Systems Code Generation Task` (`100%`, `prompt_template`, NixOS module constraints)
- Regression test `scripts/testing/test-aq-hints-relevance.py` added and registered in `config/ci-checks.json` (`tests-misc-a-c`).
- All `scripts/testing/test-*hint*.py`, `test-aq-hints-relevance.py`, `test-local-agent-config.py`, and `check-ci-test-coverage.sh` pass.

## Rollback Plan
- Revert the changes to `scripts/ai/aq-hints`, `ai-stack/mcp-servers/hybrid-coordinator/knowledge/llm_router.py`, `ai-stack/mcp-servers/hybrid-coordinator/knowledge/hints_engine_impl.py`, `config/ci-checks.json`, and remove `scripts/testing/test-aq-hints-relevance.py` and this evidence file.

## Residual Risk
- Low: `HintsEngine` diversity quotas and all existing hint regression tests (`test-hints-*.py`, `test-local-agent-config.py`) pass unchanged. Server mode (`MCP_SERVER_MODE` set) retains `logger.warning` if `advisor_detector` or `Config` is unexpectedly missing.

## Hint Feedback
- Fixing `aq-hints` directly restores accurate NixOS/systemd guidance (`systemd_hardening`, `registry_aider_task_systems_code`, and `nixos-rebuild`/`nix-build`/`nix flake check` tool suggestions) for all CLI and agent consumers.
