# Wave 16b Evidence — High CodeQL Path-Injection Cluster (#3268–#3288) Remediation

Date: 2026-12-23
Branch: `fix/wave16b-codeql-path-injection`

## Objective
Remediate the remaining 21 High CodeQL `py/path-injection` alerts (`#3268`–`#3288`) across `vscode_telemetry.py`, `aider-wrapper/server.py`, `container-engine/server.py`, `hybrid-coordinator/workflow/runtime_manager.py`, `workflows/persistence.py`, and `workflows/parser.py` using CodeQL-recognized `os.path.realpath` + single-predicate `startswith` containment barriers and strict format allowlists.

## Workflow/Session IDs
- Branch: `fix/wave16b-codeql-path-injection`
- Independent reviewer lane: `codex` (dispatched upon PR open)

## Delegation Decision
- **Author lane**: `gemini` in isolated worktree `wave16b-codeql-path-injection`
- **Independent reviewer lane**: `codex` (`delegate-to-codex --role review`)

## Commands Executed
- `python3 -m py_compile ai-stack/mcp-servers/aidb/vscode_telemetry.py ai-stack/workflows/persistence.py ai-stack/workflows/parser.py ai-stack/mcp-servers/hybrid-coordinator/workflow/runtime_manager.py ai-stack/mcp-servers/container-engine/server.py ai-stack/mcp-servers/aider-wrapper/server.py`
- Targeted unit & traversal-rejection verification script across all 6 modules
- `bash scripts/testing/check-harness-first-pr-evidence-gate.sh`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- `vscode_telemetry.py` (`#3286`–`#3288`): allowlists `format` against literal constants (`jsonl|json|csv`), rejects invalid formats with HTTP 400, and scrubs raw exception strings from HTTP 500.
- `workflows/persistence.py` (`#3270`–`#3272`): validates `execution_id` against `[A-Za-z0-9._-]{1,128}` without `..` and enforces `os.path.realpath` + `startswith(base_prefix)` via `_safe_json_path()`.
- `workflows/parser.py` (`#3268`–`#3269`): enforces `WORKFLOW_BASE_DIR` / tempdir containment via `os.path.realpath` + `startswith` prior to `exists()` / `open()`.
- `hybrid-coordinator/workflow/runtime_manager.py` (`#3273`–`#3275`): rejects empty/`..` `safe_id` and enforces single-predicate `startswith(root_prefix)` prior to `os.makedirs()`.
- `container-engine/server.py` (`#3276`): enforces intra-procedural `os.path.realpath` + `startswith(base_prefix)` barrier prior to `open()`.
- `aider-wrapper/server.py` (`#3277`–`#3285`): enforces `_safe_workspace_file()` containment in `_derive_effective_files()`, `_read_file_snippets()`, and `effective_files` CLI assembly, plus `AIDER_WORKSPACE_BASE_DIR` / tempdir containment on `task.workspace`.

## Rollback Plan
Revert the Wave 16b merge commit on `main` (`git revert -m 1 <merge-sha>`); all changes are pure Python validation guards with no schema or NixOS store changes.

## Residual Risk
Environments running workflows or aider tasks outside `WORKFLOW_BASE_DIR` / `AIDER_WORKSPACE_BASE_DIR` (defaults: cwd / `/home` + tempdir) must set those env vars explicitly.

## Hint Feedback
- Reused the single-predicate `startswith(base_prefix)` pattern verified against CodeQL in Wave 16 (PR #996).

## Follow-up Hardening (Codex Review)
- `aider-wrapper/server.py`: unified `ws_real` canonical workspace identity across `_apply_bwrap()` and both subprocess `cwd` calls.
- `workflows/persistence.py`, `workflows/parser.py`, `container-engine/server.py`: open contained files with `O_NOFOLLOW` to prevent leaf-symlink swap races; `_list_json()` skips invalid/unsafe state entries individually instead of aborting valid history.
- `workflows/parser.py`: split compound `and` guard into `if cand_real.startswith(base_prefix): ... elif cand_real.startswith(tmp_prefix): ...` so CodeQL `py/path-injection` recognizes every branch's single-predicate containment barrier.
