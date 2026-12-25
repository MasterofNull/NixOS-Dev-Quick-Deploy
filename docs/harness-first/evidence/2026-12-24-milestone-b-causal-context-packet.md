# Evidence: Milestone B — Unified Causal Context Packet (`aq-context-packet` v2)

- **Date:** 2026-12-24
- **Branch:** `feat/milestone-b-causal-context-packet` (worktree `/tmp/wt-milestone-b-causal-context`, branched from `origin/main` `31607fc0c`)
- **Author-lane:** `gemini`

## Objective
Assemble a deterministic, strictly token-bounded (`<= 2000` tokens / `<= 8000` chars) Unified Causal Context Packet (`aq-context-packet` v2) combining Beads task context, bi-temporal MemoryBroker facts, live Tempo traces, and git/CI code ownership across CLI, dispatch, workspace, and dashboard callers.

## Prior Art
Ran `python3 scripts/ai/aq-research --mode prior-art --live "causal context packet graph memory coding agents Graphiti Zep lean-ctx"`:
- Found 10 local papers (incl. `2610.32752v1` ActionRAG, `2610.41291v1` In-Model Context Compression), 8 research notes, 8 registry sources (`zep-graphiti`, `openhands`, `inspect-ai`), 6 MemoryBroker facts (including the Zep/Graphiti + Mem0 chronological `GET /api/memory/facts` contract), and 5 live HuggingFace daily papers.

## What Was Built
1. **Library (`scripts/ai/lib/causal_context.py`)**:
   - Strictly token-bounded (`<= 2000` tokens / `<= 8000` chars default) Causal Context Packet builder combining:
     - **Beads Task & Plan Context:** Queries `scripts/ai/lib/dev_tracker.py` (`get_ready_queue`, `get_claims`) and ranks matching ready items by keyword overlap.
     - **Bi-Temporal Memory Facts:** Queries `GET http://127.0.0.1:8003/api/memory/facts?limit=8` (fail-open 1.5s timeout), filtering out expired (`valid_until <= now`) and superseded (`superseded_by` truthy) facts.
     - **Live Tempo Recent Traces / Errors:** Queries `GET http://127.0.0.1:3200/api/search?limit=5` (fail-open 1.5s timeout), prioritizing error spans and keyword matches.
     - **Code / Test Ownership:** Uses `git log -n 5 --oneline` + `config/ci-checks.json` glob/exact matching to attach exact owning test commands for touched paths.
   - Deterministic budget enforcement with explicit `budget_used`, `truncated_sections`, and honest `sources_status` availability reporting.
   - Strict path-traversal validation (`validate_repo_files`) rejecting `..`, absolute escapes, control characters, and flag-like paths.
   - Prompt helper `build_causal_packet_prompt()` for bounded subagent prefix enrichment.
2. **CLI Extension (`scripts/ai/aq-context-packet` + `nix/modules/core/ouros-branding.nix`)**:
   - Extended existing `scripts/ai/aq-context-packet` with `--task "<task>" [--files a.py,b.py] [--max-tokens 2000] [--json|--markdown]` while preserving 100% backward compatibility with legacy v1 file/symbol/diff/quota mode.
   - Packaged `aq-context-packet` and `lib/causal_context.py` in `nix/modules/core/ouros-branding.nix`.
3. **Active Callers (Rule 23 — No Decorative Code)**:
   - `scripts/ai/lib/dispatch.py`: Wired `build_causal_packet_prompt()` helper and opt-in `_apply_causal_context_packet()` prefix enrichment (`AQ_CAUSAL_CONTEXT_PACKET=1`) into `dispatch_task()`.
   - `scripts/ai/aq-workspace`: Wired `aq-workspace context --task "..."` subcommand and updated help text.
   - `dashboard/backend/api/routes/observability.py`: Exposed read-only `GET /api/observability/causal-packet?task=...&files=...&max_tokens=...` using `asyncio.to_thread`, strict path-traversal rejection (HTTP 400), and sanitized error handling (no raw exceptions leaked).
4. **Tests & CI Registration**:
   - Created `scripts/testing/test-causal-context-packet.py` and registered it in `config/ci-checks.json` under `tests-context`.

## Live Verification Output (Host Services)
- `python3 scripts/ai/aq-context-packet --task "audit hybrid-coordinator observability traces and dev-tracker" --files scripts/ai/aq-context-packet,scripts/ai/lib/causal_context.py,dashboard/backend/api/routes/observability.py --json`:
  - `schema_version`: `causal-context-packet/v2`
  - `budget_used`: `{"chars": 3607, "max_chars": 8000, "max_tokens": 2000, "tokens": 902, "utilization_pct": 45.1}`
  - `sources_status`: `beads=ok (ready_count=239, matched_count=29)`, `code_ownership=ok (owning_checks=7, recent_commits=3)`, `memory_facts=ok (fetched=8, active=8, filtered_out=0)`, `tempo_traces=ok (count=5, error_count=0)`
- `bash scripts/ai/aq-workspace context --task "live workspace causal context test" --files scripts/ai/aq-context-packet --markdown`:
  - Exit 0, `Sources: beads=ok, code_ownership=ok, memory_facts=ok, tempo_traces=ok`
- FastAPI `TestClient` against live host services (`GET /api/observability/causal-packet`):
  - Valid request: `HTTP 200`, `{'chars': 2756, 'tokens': 689, 'max_tokens': 2000, 'max_chars': 8000, 'utilization_pct': 34.45}`, all 4 sources `ok`.
  - Path traversal probe (`files=../etc/passwd`): `HTTP 400`, `{'detail': 'Invalid file path parameter'}` (no stack trace or path leak).

## Validation Gates
- `python3 -m py_compile` on all 5 Python files: PASS
- `bash -n scripts/ai/aq-workspace`: PASS
- `python3 scripts/testing/test-causal-context-packet.py -v`: PASS (8/8 tests)
- `python3 scripts/testing/test-aq-context-packet.py`: PASS (legacy v1 parity preserved)
- `python3 scripts/testing/test-aq-skip-check-and-context-quotas.py`: PASS
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`: PASS (946 tests: 858 declared, 88 exempt)
- `bash scripts/governance/tier0.d/check-consumer-sync.sh`: PASS
- `nix fmt -- --fail-on-change`: PASS (0 changed)
- `nix eval --raw .#nixosConfigurations.hyperd-ai-dev.config.mySystem.branding.enable --apply builtins.toJSON`: `true`
