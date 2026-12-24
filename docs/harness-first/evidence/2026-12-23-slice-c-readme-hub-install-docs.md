# Evidence: Slice C + C2 Omarchy-Style README Central Hub, `docs/INSTALL.md` & Stale-Doc Archival

## Objective
Rewrite `README.md` into a concise 115-line Omarchy-style central navigation hub, author a frustration-free `docs/INSTALL.md`, refresh `docs/CLEAN-SETUP.md`, `docs/CONFIGURATION-REFERENCE.md`, and `docs/agent-guides/01-QUICK-START.md` to align with the unified `ai-dev` + seed-once themes + post-install Dashboard Models workflow, and archive 9 unreferenced obsolete docs to `docs/archive/2026-12-23-*`.

## Workflow/Session IDs
- Orchestrator session: `a7345a84-2cb5-4834-86c0-27122d02df9d`
- Implementer delegations: `claude-20261223-112612-hijwol` (Slice C) + `claude-20261223-113113-w6cssd` (Slice C2)
- Branch: `docs/frustration-free-install-guide`

## Delegation Decision
- Implemented by Claude (`--force-budget`) in isolated worktree; verified with `check-doc-links.sh --active` and `repo-structure-lint.sh --staged`.
- Independent review routed to Gemini (`delegate-to-gemini --role reviewer --mode plan`).

## Commands Executed
- `bash scripts/governance/check-doc-links.sh --active`
- `bash scripts/governance/repo-structure-lint.sh --staged`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- `check-doc-links.sh --active`: PASS (0 broken links).
- `repo-structure-lint.sh --staged`: PASS (`config/repo-structure-allowlist.txt` updated for `docs/INSTALL.md` and the 9 archived docs).
- Zero tracked functional references broken by archiving the 9 superseded March 2026 docs.

## Rollback Plan
Revert this PR commit (`git mv` paths restore cleanly).

## Residual Risk
None (documentation and allowlist changes only).

## Hint Feedback
Checking functional references before `git mv` archival prevents `check-deleted-links` failures cleanly.
