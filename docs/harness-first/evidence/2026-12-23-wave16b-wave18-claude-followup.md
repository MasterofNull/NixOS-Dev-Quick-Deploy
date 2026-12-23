# Follow-Up Evidence: Wave 16b & Wave 18 Hardening (Claude 5.6 Catch-Up Audit)

## Objective
Fix the 3 security and functional regression findings surfaced by Claude 5.6's catch-up audit (`claude-20261223-013805-aqu3zs`) of merged Waves 16b (`PR #1000`) and 18 (`PR #997`) before activating them on `hyperd`.

## Workflow/Session IDs
- Branch: `fix/wave16b-wave18-claude-followup` (PR #1004)
- Audit run: `claude-20261223-013805-aqu3zs`
- Implementation run: `claude-20261223-014114-n50t9o`
- Independent review runs: `codex-20261223-014851-9st6mp`, `codex-20261223-015403-dpx0vc`, `codex-20261223-015520-egv5sy`, `codex-20261223-020143-f2d3ew`

## Delegation Decision
- Implemented by Claude 5.6 (`claude-sonnet-5-6`, `--role rsi --context-profile lean`) in isolated worktree; independently reviewed by Codex (`gpt-6.2-sol`) per Rules 17/18.

## Commands Executed
- `python3 -m py_compile ai-stack/mcp-servers/aider-wrapper/server.py ai-stack/workflows/persistence.py scripts/ai/aq-viame`
- `ruff check` delta vs `HEAD` across all 3 modified files
- Inline behavioral verification for `_resolve_allowed_workspace`, symlink-safe `WorkflowStateStore.delete`, and `aq-viame --dry-run` / `summarize`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- `aider-wrapper/server.py`: configured `WORKSPACE` allowed, bare `/home` rejected, single-predicate `realpath` + `startswith` preserved for CodeQL.
- `workflows/persistence.py`: single-worker `asyncio.to_thread` `delete()` validates `execution_id`, unlinks directory entry without following leaf symlinks (`SYMLINK_DELETE_TEST_OK`), and returns `False` on `FileNotFoundError`.
- `scripts/ai/aq-viame`: `--cap-drop=ALL`, `--` before `args.image` on both `podman run` calls, `:` path rejection (exit 2), and `tracks: {tid: {species, max_diag_px}}` in `summarize`.
- `tier0-validation-gate.sh --pre-commit`: 82/82 PASS.

## Rollback Plan
- `git revert` of PR #1004 squash commit cleanly restores prior behavior.

## Residual Risk
- Live VIAME container execution with `--cap-drop=ALL` was verified via `--dry-run`; if a future pipeline requires a specific capability, add only the minimal `--cap-add`.

## Hint Feedback
- `config/harness-first-policy.json` required sections applied; `ctx_patch` worktree relative-path resolution friction noted for backlog.
