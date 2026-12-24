# Harness-First Evidence: SOTA Beads-Compatible Task Graph + OpenSpec Lifecycle + Cached Command Center UI

## Objective
Compose `steveyegge/beads` (`.beads/issues.jsonl` dependency graph + fast local SQLite read cache + `ready`/`claim` workflow) and `@fission-ai/openspec` (`active -> archive` via `shutil.move`) with `aq-pm-tracker`, add a 15-second TTL cache + `/api/pm/ready`, `/api/pm/claim`, and `/api/pm/accept` endpoints to `dashboard/backend/api/routes/pm.py`, and upgrade `assets/aqos-progress-tracker.html` with View Switcher tabs, Workflow Kanban, Ready Queue, lane-claim badges, cache-latency badge, and 1-click owner acceptance proposal.

## Workflow/Session IDs
- Branch: `feat/sota-beads-openspec-dev-tracker`
- PR: `#1027`
- Author lane: `gemini`
- Independent reviewer lane: `claude`

## Delegation Decision
- Implemented Slices 1 & 2 in isolated worktree `/tmp/wt-sota-dev-tracker` branched from `origin/main`; independently reviewed by Claude (`delegate-to-claude --role review --model-tier balanced`) per Rules 17/18.

## Commands Executed
- `python3 scripts/testing/test-sota-dev-tracker.py -v`
- `python3 scripts/testing/test-pm-tracker-owner-acceptance.py`
- `./scripts/governance/run-ci-checks.sh --all --only activation-chain-test`
- `bash scripts/testing/check-harness-first-static-gates.sh`
- `python3 scripts/governance/check-python-types.py --staged`
- `bash scripts/governance/tier0.d/check-consumer-sync.sh`
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`
- `bash scripts/governance/tier0.d/check-pm-tracker.sh`
- `nix eval --impure --expr 'let f = builtins.getFlake (toString ./.); in f.nixosConfigurations.hyperd-ai-dev.config.systemd.services.command-center-dashboard-api.serviceConfig.ReadWritePaths'`

## Validation Evidence
- `test-sota-dev-tracker.py`: 9/9 OK — verifies `.beads/issues.jsonl` + `<50ms` SQLite reads, dependency ordering & lane filtering, actor-checked owner acceptance proposals (rejecting agent actors with `PermissionError` and never forging `approval_ref`), Unicode (`→`) preservation, projected `SHIPPED` exclusion from ready queue, OpenSpec `archive` via `shutil.move`, CLI end-to-end, FastAPI `TestClient` routes + TTL cache invalidation, and UI contract markers.
- `test-pm-tracker-owner-acceptance.py`: 66/66 OK.
- `activation-chain-test`: 26/26 OK.
- `check-harness-first-static-gates.sh`: PASS.
- `check-python-types.py --staged`: PASS within baseline.
- `check-consumer-sync.sh`, `check-ci-test-coverage.sh`, `check-pm-tracker.sh`: PASS.
- `nix eval`: `command-center-dashboard-api` declares `tmpfiles.rules` for `.beads` and `ReadWritePaths` for `.agents/plans` and `.beads`.

## Rollback Plan
- `git revert` of the squash commit removes `scripts/ai/lib/dev_tracker.py`, `scripts/ai/aq-dev-tracker`, `scripts/testing/test-sota-dev-tracker.py`, and restores `pm.py`, `aqos-progress-tracker.html`, `ouros-branding.nix`, `command-center-dashboard.nix`, and `aq-workspace`.

## Residual Risk
- Low: `record_owner_acceptance` and `POST /api/pm/accept` reject non-owner actor strings (`PermissionError` / HTTP 403) and write a **proposed** acceptance block (`approval_status: "proposed_pending_aq_approve"`) without forging `approval_ref`. Real owner verification remains enforced by `aq-approve` + `aq-pm-tracker --record-acceptance` and `tier0.d/check-pm-tracker` before any commit can land.

## Hint Feedback
- `config/harness-first-policy.json` evidence template sections verified via `check-harness-first-static-gates.sh`.
