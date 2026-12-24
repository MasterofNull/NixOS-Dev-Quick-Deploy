# Evidence: SOTA Beads-Compatible Task Graph + OpenSpec Lifecycle + Fast Command Center Dev Tracker

- **Date:** 2026-12-24
- **Branch:** `feat/sota-beads-openspec-dev-tracker`
- **Slices:** Slice 1 (Core Library & CLI) + Slice 2 (Fast Cached Backend & Interactive Command Center UI)

## Summary of Changes

1. **Slice 1 — Core Library & CLI:**
   - `scripts/ai/lib/dev_tracker.py`: Syncs `.agents/plans/*/tracker.json` into Beads-compatible `.beads/issues.jsonl` + fast local SQLite read index (`${XDG_CACHE_HOME:-~/.cache}/ouros/dev-tracker.sqlite`, auto-rebuilt on `tracker.json` mtime changes). Implements `get_ready_queue`, `claim_task`, strictly owner-gated `record_owner_acceptance` (rejects non-owner actors with `PermissionError`, enforces canonical path containment with `os.path.commonpath`, appends `.beads/owner-acceptances.jsonl`), and OpenSpec `archive_plan` (moves via `shutil.move`, never deletes).
   - `scripts/ai/aq-dev-tracker`: Executable CLI exposing `sync`, `ready`, `claim`, `accept`, `archive`, and `status`.
   - `nix/modules/core/ouros-branding.nix`: Packages `aq-dev-tracker` and `lib/dev_tracker.py` into `$out/bin/`.
   - `scripts/ai/aq-workspace`: Wires `aq-workspace tracker` subcommand to `aq-dev-tracker`.
2. **Slice 2 — Fast Cached Backend & Interactive Command Center UI:**
   - `dashboard/backend/api/routes/pm.py`: Adds 15-second TTL in-memory cache on `GET /api/pm/progress` (bypassed via `?refresh=1`) with `dev_tracker` enrichment (`ready_count`, `claims`, `cache_hit`, `latency_ms`), plus `GET /api/pm/ready`, `POST /api/pm/accept` (owner-gated, 400/403 without leaking raw exceptions), and `POST /api/pm/claim`.
   - `assets/aqos-progress-tracker.html`: Adds View Switcher tabs (`Plans Overview` | `Kanban Board` | `Ready Queue (bd ready)`), 1-click `✓ Accept` button (`POST /api/pm/accept` as `hyperd`), `Refresh Now` (`?refresh=1`), lane-claim badges (`Claude`, `Gemini`, `Codex`, `Qwen`, `hyperd`), and cache-latency badge using safe DOM construction.
3. **Tests & CI Registration:**
   - `scripts/testing/test-sota-dev-tracker.py`: Full unit, CLI, FastAPI `TestClient`, and UI contract coverage, registered in `config/ci-checks.json` (`tests-misc-s-z`).

## Verification

- `python3 scripts/testing/test-sota-dev-tracker.py` — PASS
- `python3 scripts/testing/test-dashboard-program-progress.py` — PASS
- `python3 scripts/testing/test-pm-tracker-owner-acceptance.py` — PASS
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh` — PASS
- `bash scripts/governance/tier0.d/check-consumer-sync.sh` — PASS
- `bash scripts/governance/tier0.d/check-pm-tracker.sh` — PASS
- `python3 -m py_compile scripts/ai/lib/dev_tracker.py scripts/ai/aq-dev-tracker dashboard/backend/api/routes/pm.py scripts/testing/test-sota-dev-tracker.py` — PASS
