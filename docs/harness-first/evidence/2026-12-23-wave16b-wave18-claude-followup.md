# Follow-Up Evidence: Wave 16b & Wave 18 Hardening (Claude 5.6 Catch-Up Audit)

## Objective
Fix the 3 security and functional regression findings surfaced by Claude 5.6's catch-up audit (`claude-20261223-013805-aqu3zs`) of merged Waves 16b (`PR #1000`) and 18 (`PR #997`) before activating them on `hyperd`.

## Scope
- `ai-stack/mcp-servers/aider-wrapper/server.py` — allow the configured `WORKSPACE` root (e.g. `/var/lib/ai-stack/aider-wrapper/workspace`) while rejecting bare `/home` and preserving single-predicate `realpath` + `startswith` confinement for CodeQL `py/path-injection`.
- `ai-stack/workflows/persistence.py` — route `delete()` through `_safe_json_path()` and `asyncio.to_thread` before unlinking.
- `scripts/ai/aq-viame` — add `--cap-drop=ALL`, reject `:` in input/output mount paths, and emit `max_diag_px` per track in `summarize`.

## Plan
1. Dispatch Claude 5.6 (`claude-sonnet-5-6`, `--role rsi --context-profile lean`) in isolated worktree `fix/wave16b-wave18-claude-followup`.
2. Verify `py_compile`, zero new `ruff` findings, behavior checks, and CodeQL single-predicate confinement.
3. Run `scripts/governance/tier0-validation-gate.sh --pre-commit`, push, and open PR for independent review.

## Changes
- `ai-stack/mcp-servers/aider-wrapper/server.py`: included `WORKSPACE` in allowed roots; rejected bare `/home`.
- `ai-stack/workflows/persistence.py`: validated `execution_id` in `delete()` via `_safe_json_path()` + `asyncio.to_thread`.
- `scripts/ai/aq-viame`: added `--cap-drop=ALL` to both `podman run` invocations, rejected `:` in host mount paths (exit 2), and added `max_diag_px` to `summarize` track output.

## Verification
- `python3 -m py_compile ai-stack/mcp-servers/aider-wrapper/server.py ai-stack/workflows/persistence.py scripts/ai/aq-viame` -> PASS.
- `ruff check` delta vs `HEAD`: 0 new errors across all 3 files.
- Behavioral checks: configured `WORKSPACE`, `/home/x`, `/tmp/x` allowed; `/home`, `/etc`, `/tmp`, `<workspace>-evil` rejected; `persistence.delete()` rejects `../x` and `a/b`; `aq-viame` rejects `:` paths, includes `--cap-drop=ALL`, outputs `max_diag_px: 5.0` for 3x4 box.
- `scripts/governance/tier0-validation-gate.sh --pre-commit` passed before commit.
- Addressed Codex reviews (`codex-20261223-014851-9st6mp`, `codex-20261223-015520-egv5sy`): single-worker `asyncio.to_thread` `delete()` validates `execution_id` and unlinks the directory entry directly (preserving symlink targets and catching `FileNotFoundError`), and inserted `--` before `args.image` in both `podman run` calls.

## Live State
- Prevents a post-rebuild regression on `ai-aider-wrapper.service` (which defaults to `AIDER_WORKSPACE=/var/lib/ai-stack/aider-wrapper/workspace` in `nix/modules/services/mcp-servers.nix`).

## Risks and Rollback
- **Risk:** A VIAME pipeline container that requires a Linux capability could fail under `--cap-drop=ALL`.
- **Mitigation:** Tested in `--dry-run`; VIAME KWIVER/Python inference needs no kernel capabilities. If a future pipeline requires one, add only the minimal `--cap-add`.
- **Rollback:** `git revert` cleanly restores prior behavior.

## Follow-ups
- Log `ctx_patch` worktree relative-path resolution friction in `.agent/memory/issues-backlog.md`.
- Close `[QUEUED 2026-12-23]` Claude catch-up entry in `.agent/collaboration/AGENT-CATCHUP-QUEUE.md`.
