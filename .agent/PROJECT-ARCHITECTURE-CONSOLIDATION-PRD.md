# Architecture consolidation PRD (pointer)

Status: rev 5, pending buy-in.

The design is `.agents/plans/control-plane-consolidation-20261122/DESIGN.md` (rev 5 amends rev 4 in place). Consolidation record: `.agents/plans/control-plane-consolidation-20261122/REVIEW-R5.md`. External-reviewer summary: `.agents/plans/control-plane-consolidation-20261122/ARCHITECTURE-SUMMARY.md`. Tracker: `.agents/plans/control-plane-consolidation-20261122/tracker.json`.

This file is a pointer only; edit the plan, not this file.

## 2026-12-24 Re-Evaluation & Current State

- Still a pointer; the design lives in `.agents/plans/control-plane-consolidation-20261122/DESIGN.md`. Do not treat "rev 5, pending buy-in" as current acceptance; confirm status from the plan's projected `tracker.json`.
- **Landed since rev 5 (Waves 0-4) that shape consolidation:** LiteLLM `:4000` as model gateway, Temporal `:7233` for durable workflow state, Tempo `:3200` tracing, MCP schema pinning, `lib.fileset` source filtering in Nix, `flake-cve-autofix.yml`.
- **Action:** re-read REVIEW-R5 against these deployed components and record which consolidation items they already satisfy; no new scope here.
