# Group C evaluation: knowledge, RAG, MCP, dev-language skills (2026-12-09)

Scope: 14 skills under `.agent/skills/` plus `.agent/skills/auto-generated/`. Read-only probes only. Live services were up: coordinator :8003 `/health`, `/status`, `/query`; AIDB :8002 `/health`; Qdrant :6333; switchboard :8085 `/health`. `~/.claude/skills` resolves to `.agent/skills` (readlink), so top-level `<name>/SKILL.md` dirs are what Claude loads.

Limits of this run: late in the session the Bash hook began refusing commands because cwd resolved to the shared checkout rather than the isolated worktree, so two probes were not completed (systemd unit names via a second query, `mcp-builder/scripts/requirements.txt` contents). Earlier unit data (`systemctl list-units`) did complete. I did not read the secret key file, so authenticated `/trading/*` routes were not exercised. Script-in-SKILL.md files were tested by copying a trimmed version to /tmp (no repo writes). This report is written to the worktree path (the shared path was refused by the session guard); the caller should copy it to `.agents/delegation/outputs/tool-eval-20261209/` in the shared checkout.

## 1. Summary table

| Skill | Verdict | Headline finding |
|---|---|---|
| aidb-knowledge | FIX (restructure) | SKILL.md is a Python script; `python SKILL.md` fails with SyntaxError (frontmatter on line 1). Placeholder description. Scans `docs/` with substring match; does not touch AIDB despite the name. |
| rag-operations | FIX | Best content in group. Wrong endpoint `/memory/facts` (live is `/api/memory/facts`; plain path 404). Collection `logic-patterns` absent from live coordinator and Qdrant. Collection list incomplete. Description is just the title. |
| rag-techniques | MERGE content into rag-operations | Script-in-SKILL.md, same SyntaxError. Only 4 generic checklists, no live link to the harness. Fallback threshold 0.3 conflicts with rag-operations 0.45. |
| wiki-navigation | FIX | Works (`aq-wiki --status/--list/--section` all ran, verdict FRESH). Stale node count (says 6,257 nodes / 1,870 edges; live 30,938 / 81,541). Uses `cat` (hook-denied). Good description. |
| understand-anything | KEEP (minor FIX) | `aq-understand-anything status` OK, pin matches, graph FRESH. Overlaps wiki-navigation by design. Description lacks a "use when" trigger clause. |
| all-mcp-directory | MERGE into mcp-server | Script-in-SKILL.md (SyntaxError as-is). Trimmed copy works offline (`--query nix` returned nixpkgs-mcp). Only 4 hard-coded fallback entries; remote URLs unverified. No reference outside registries. |
| mcp-server | FIX (then absorb all-mcp-directory) | Targets non-existent unit `aidb-mcp-server` ("could not be found") and a deprecated, disabled deploy script (`scripts/deploy/deploy-aidb-mcp-server.sh` prints "deprecated and disabled"; skill path also wrong dir). Real units: `ai-aidb`, `ai-aider-wrapper`, `ai-nixos-docs`, `redis-mcp`. `deploy` action is an owner act. |
| mcp-builder | FIX | Description identical to built-in `anthropic-skills:mcp-builder`; local value is harness-specific. `docs/skill-dependency-lock.md` still has literal `<PINNED_COMMIT_SHA>`, so the skill's "stop and request a lock update" rule always triggers. `scripts/evaluation.py` fails: `No module named 'mcp'`. |
| llm-config | FIX | Core rules (nested `enable_thinking`, `role: "tool"`) are correct. Stale: hard ceiling is 150 (not 180) at `extensions/ai_coordinator.py:430` (not `ai_coordinator.py:412`); SSOT path is `ai-stack/mcp-servers/shared/llm_config.py`; profile table out of date (live switchboard has 15 profiles with different limits); `task_type=` undocumented. |
| python-async | FIX | Sound guidance. Section 7 prescribes `find ... -delete` and `systemctl restart`, against Rules 12/13 and the tool contract. Section 2 calls a module-level session "WRONG" then recommends a lifespan session; reword. Referenced paths and unit exist. |
| rust-ecosystem | KEEP (minor FIX) | Toolchain present (cargo 1.95.0, rustc, clippy, rustfmt); `cargo metadata --no-deps --offline` works at repo root (crate `harness-contracts`); `.agent/RUST-ENGINEERING-INSTRUCTIONS.md` exists. Missing: crate locations, Nix-packaged-binary rule; description is the title only. |
| project-import | FIX | Script-in-SKILL.md. Default `AIDB_BASE_URL=http://localhost:8091` is wrong and hard-coded (8091 gave HTTP 000; AIDB is :8002; port SSOT is options.nix). Default label `AI-Optimizer` stale. Wrapped script exists (shim to `scripts/data/sync-docs-to-ai.sh`). It writes to AIDB: needs guardrail note. |
| webapp-testing | KEEP (minor FIX) | Chromium, playwright CLI and python module present; `scripts/with_server.py --help` OK; `scripts/ai/aq-screenshot --help` OK. `examples/dashboard_smoke.py` not listed in Reference Files and hard-codes `localhost:8889`. |
| tradingagents | FIX | Does not document auth: every `/trading/*` and `/tools/auto-select` route returns 401 `{"error":"unauthorized","mode":"api-key"}` without a key (also via MCP `trading_tools`). `scripts/ai/aq-trading` sends no key, so `aq-trading --tools` crashes with a JSON decode traceback. Tells agents to curl :8002 directly, contradicting rag-operations. |
| auto-generated/ (2 stubs) | KEEP dir; not loaded; both already promoted | See section 3. |

## 2. Per-skill evidence

### aidb-knowledge
- Read: 129 lines, frontmatter `description: Instructions and workflow for the aidb-knowledge skill.` then a full Python program, ending in a stray `## Maintenance`.
- `timeout 30 python3 .agent/skills/aidb-knowledge/SKILL.md --search "Phase 9" --limit 2` -> `SyntaxError: invalid syntax` at line 1 (`---`). The usage in its own docstring cannot work.
- Code: case-insensitive substring search over `docs/**/*.md`. It queries no service. The real RAG route is `POST :8003/query` (verified below).
- Referenced by `.agent/SKILL_INDEX.md` and `config/capability-index.json` (purpose is the placeholder text).

### rag-operations
- `GET :8003/health` -> healthy; collections: osint-intelligence, trading-patterns, mlops-patterns, qa-patterns, codebase-context, skills-patterns, error-solutions, interaction-history, best-practices, knowledge, wiki-sections, learning-feedback, agent-memory-episodic/semantic/procedural. `GET :6333/collections` -> 200, 17 collections. `logic-patterns` is in neither. `aq-index-logic-patterns` exists in CAPABILITY-INDEX and a nix service description mentions it, so the collection is likely just unpopulated on this host (not verified).
- `POST :8003/query {"query":"async blocking in aiohttp handlers","collection":"error-solutions","n_results":2}` -> 200, semantic hit score 0.764 (`async_blocking_io`). Actual response keys: `route`, `backend`, `response`, `results.semantic_results[{collection,id,score,payload}]`; the skill documents `results[].payload.text` and `query_time_ms`, which do not match.
- `GET :8003/memory/facts` -> 404; `GET :8003/api/memory/facts` -> 200; handler `http_server_impl.py:1798` is `POST /api/memory/facts`. The skill's curl uses the 404 path.
- `scripts/data/seed-rag-knowledge.py` and `scripts/ai/aq-commit-facts` exist. Not run (writes).
- "`:8002` BLOCKED for agent access" is policy only: `GET :8002/health` answered 200.

### rag-techniques
- Same SyntaxError as aidb-knowledge when run as a script. Logic is a static dict of 4 topics (chunking, routing, hygiene, evaluation); no harness data. Referenced by SKILL_INDEX.md only.

### wiki-navigation
- `aq-wiki --status`: graph 2026-12-07T14:00:12Z, 30,938 nodes / 81,541 edges, wiki in-sync, verdict FRESH, 11 sections OK. `aq-wiki --list` matches the skill's 11-section table. `aq-wiki --section switchboard` printed front matter (`graph_nodes: 208`). `aq-wiki --help` confirms `--init --force`, `--update`, `--seed-aidb`, `--check`. `GET :8003/hints?q=...` -> 200.
- Defects: stale counts; "Use `Read` or `cat` directly" contradicts the shell contract.

### understand-anything
- `scripts/ai/aq-understand-anything status`: checkout present, pin 54754a6 (match), agents and antigravity skill links present, graph present, FRESH. `.understand-anything/` also holds a stray `knowledge-graph.llm-2026-07-01.json`.
- Referenced in WORKFLOW-CANON.md and two PRDs (best wired in the group).

### all-mcp-directory
- Trimmed copy (frontmatter and trailing `## Maintenance` removed): `--query nix --limit 2` printed nixpkgs-mcp from fallback data. Remote refresh not run (outbound network, not needed). Entries `open-webui-tools` and `timescale-toolkit` URLs unverified.
- No reference outside `config/capability-index.json`.

### mcp-server
- `systemctl --user status aidb-mcp-server` -> "Unit aidb-mcp-server.service could not be found." `systemctl list-units --all`: `ai-aidb.service` (AIDB MCP server, active), `ai-aider-wrapper.service`, `ai-nixos-docs.service`, `redis-mcp.service`; these are system units, not `--user`.
- `scripts/deploy/deploy-aidb-mcp-server.sh` line 6: "deprecated and disabled." The skill points at `scripts/deploy-aidb-mcp-server.sh` (wrong directory).
- `config/capability-index.json` also names a different "mcp-server" (`scripts/ai/mcp-server`): name collision.

### mcp-builder
- Files `reference/{evaluation,mcp_best_practices,node_mcp_server,python_mcp_server}.md` (2,538 lines), `scripts/{connections,evaluation}.py`, `example_evaluation.xml`, `requirements.txt` all exist; links resolve.
- `docs/skill-dependency-lock.md` lines 10-13: both URLs contain `<PINNED_COMMIT_SHA>`.
- `python3 evaluation.py --help` -> `ModuleNotFoundError: No module named 'mcp'`; the skill does not say how to supply deps on NixOS.
- Headings contain emoji (project style says none; cosmetic).

### llm-config
- Confirmed correct: nested `chat_template_kwargs.enable_thinking` (shared/llm_config.py header lines 9-11); `build_llama_payload` exists and accepts `stream=`, `model=`, `task_type=`.
- Stale: `_LOCAL_MAX_TOKENS_HARD_CEILING = 150` at `ai-stack/mcp-servers/hybrid-coordinator/extensions/ai_coordinator.py:430`; `hybrid-coordinator/ai_coordinator.py` is now a 2-line re-export shim; `ai_coordinator_handlers.py:1535` comment still says 180.
- Live profiles from `GET :8085/health`: default, continue-local, local-agent, remote-default, remote-gemini, antigravity-collective, remote-free, remote-coding, remote-reasoning, remote-tool-calling, local-tool-calling, embedding-local, embedded-assist, coordinator-internal, local-coding. Skill vs live (in/out): continue-local 1200/768 vs 4000/768; local-agent 3500/1024 vs 5500/1500; local-tool-calling 2400/768 vs 5200/1500; remote-default out 1024 vs 2048. Five profiles are missing from the skill. `injectHints` true on default, local-agent, local-coding.

### python-async
- `dashboard/backend/api/routes/aistack.py` exists; unit `command-center-dashboard-api` exists in `nix/modules/services/command-center-dashboard.nix`.
- Section 7 conflicts with Rule 12 (no delete), Rule 13 / owner-act (systemctl), and the tool contract (raw `find`).

### rust-ecosystem
- `command -v`: cargo, rustc, clippy-driver, rustfmt in `~/.nix-profile/bin`. `cargo --version` 1.95.0. `cargo metadata --no-deps --offline` OK (root workspace; `crates/contract-validator`). Full `cargo clippy` not run (build cost).
- The skill says to run inside a crate directory; repo has a root workspace.

### project-import
- Trimmed copy `--dry-run` run from /tmp failed only because REPO_ROOT derives from the copy's location (test artifact). The real `scripts/sync_docs_to_ai.sh` exists and exec-forwards to `scripts/data/sync-docs-to-ai.sh`, whose own header says the default URL comes from `config/service-endpoints.sh`; the skill's `8091` default overrides that SSOT. `curl localhost:8091/health` -> 000.

### webapp-testing
- `command -v chromium playwright` OK; `python3 -c 'import playwright'` OK; `with_server.py --help` OK (lists `--server`, `--port`, `--timeout`); `aq-screenshot --help` OK; `scripts/testing/test-aq-screenshot-contract.sh` exists. Examples dir has 4 files; the skill lists 3.

### tradingagents
- Health/capability GETs only; no analysis run. `GET :8003/trading/tools|forecast|analyze|debate|history` and `/tools/auto-select` -> 401 `{"error":"unauthorized","mode":"api-key"}`; `/hints` and `/control/ai-coordinator/skills` -> 200. MCP `trading_tools` -> same 401. `aq-trading --tools` -> JSON decode traceback (curl `-sf` swallows the 401; lines 68, 114, 134, 159 send no `X-API-Key`; `aq-hints` shows the pattern using `HYBRID_API_KEY` / `HYBRID_API_KEY_FILE`).
- Files exist: `scripts/ai/aq-trading`, `scripts/ai/ingest-trading-knowledge.sh`, `ai-stack/trading-agents/`. `GET /memory/recall` and `/feedback` -> 405 (POST routes; consistent with the skill).

## 3. auto-generated/

- Producer: `scripts/ai/aq-skill-factory` (header: generates draft stubs in `.agent/skills/auto-generated/` for human review; input is `training_ingest.py` gap_patterns). `aq-skill-factory --list` shows 2 stubs (counts 124 and 110), both generated 2026-05-31T03:56:27Z from the same probe task ("aq-qa probe 71.4: respond with the word OK only").
- Loaded by Claude? No. Claude discovers `<skills>/<name>/SKILL.md` one level deep; these sit one level deeper, and neither appears in the session skill list. That is correct for DRAFT stubs.
- Valid as skills? No: no `name:` field, YAML comments precede `description:`, body is TODO placeholders, status DRAFT.
- Already promoted: `provider-request-error-recovery` (status active) and `strict-json-output-contract` (status active) cover the two patterns, so the stubs are superseded with parity. Stub directory names are 60-char truncations of the pattern text.
- Recommendation: keep the generator and directory (it is a wired producer, Rule 23). Improve `aq-skill-factory`: (1) skip patterns whose failure class already has an active skill, (2) emit a short slug, (3) emit `name:` plus a real description placeholder so promotion by `mv` yields a valid skill. Archive the two stubs (Rule 12 move, compressed) to `.agent/archive/20261209-auto-generated-stubs/` only once (1) lands, otherwise a rerun regenerates them.

## 4. Overlap analysis and consolidation proposals

### 4.1 aidb-knowledge / rag-operations / rag-techniques
- rag-operations is the live, harness-correct reference. aidb-knowledge is a docs grep helper with a misleading name; rag-techniques is a static checklist.
- Proposal: keep `rag-operations` as the single RAG skill. MERGE `rag-techniques` into it as a section "Retrieval quality checklist", carrying all four topics (chunking, routing, hygiene, evaluation) and reconciling the threshold (0.45 primary; ripgrep fallback below that). Keep `aidb-knowledge` but rename its scope to "local docs lookup": move the Python to `aidb-knowledge/scripts/docs_lookup.py`, make SKILL.md real markdown. Do not archive (zero usage is not a reason); once `rag-techniques` content is carried over with parity, its dir can be archived.
- rag-operations description patch:
```
description: "Query and seed the harness RAG knowledge base (AIDB + Qdrant) through the coordinator on :8003: collection names, score thresholds, /query payloads, /api/memory/facts seeding, dedup rules and a retrieval quality checklist. Use when searching error-solutions/best-practices/skills-patterns, seeding a new fact, or tuning retrieval."
```
- rag-operations section 5 patch: replace `http://127.0.0.1:8003/memory/facts` with `http://127.0.0.1:8003/api/memory/facts`.
- rag-operations section 2 patch: add `knowledge`, `wiki-sections`, `agent-memory-episodic|semantic|procedural`, `interaction-history`, `qa-patterns`, `mlops-patterns`, `trading-patterns`, `osint-intelligence`; annotate `logic-patterns` as "populated by aq-index-logic-patterns; absent where it has not run (verify with GET :6333/collections)". Replace the response-shape block with the observed shape.
- aidb-knowledge replacement frontmatter and usage:
```
description: "Search or print repository docs under docs/ with a deterministic local helper (no network, no AIDB). Use for a quick keyword lookup when the coordinator is down; prefer rag-operations for semantic search and wiki-navigation for code structure."
...
python3 .agent/skills/aidb-knowledge/scripts/docs_lookup.py --search "Phase 9" --limit 5
```

### 4.2 wiki-navigation vs understand-anything
- Complementary: understand-anything produces/refreshes the graph (plugin install, `/understand`, dashboard, diff overlay); wiki-navigation consumes per-subsystem sections cheaply. Keep both, cross-link ("generate or refresh the graph: understand-anything; read sections: wiki-navigation").
- wiki-navigation patches: replace "(6,257 nodes, 1,870 edges)" with "(counts: run `aq-wiki --status`)"; replace `cat .understand-anything/wiki/hybrid-coordinator.md` with `acat .understand-anything/wiki/hybrid-coordinator.md`; replace "Use `Read` or `cat` directly" with "Use ctx_read or `aq-wiki --section <name>`".
- understand-anything description patch:
```
description: "Build and use the Understand-Anything codebase knowledge graph: refresh .understand-anything/knowledge-graph.json, launch the dashboard, run diff impact overlays and graph-backed explanations. Use for architecture questions, blast-radius review before commits, or onboarding maps; for quick per-subsystem lookups use wiki-navigation."
```
- Wiring: add `aq-wiki --status --check` to the session-start checklist.

### 4.3 mcp-server / mcp-builder / all-mcp-directory and built-ins
- Built-in `anthropic-skills:mcp-builder` has an identical description. Local `mcp-builder` adds the dependency-lock rule and read-only evaluation emphasis. Keep it (do not archive; differences exist) but open with: "Harness overlay of anthropic-skills:mcp-builder; use for ai-stack/mcp-servers/*, nix/modules/services/mcp-servers.nix and the capability-intake gate." Fill the two pinned SHAs in `docs/skill-dependency-lock.md` in a code PR, or change SKILL.md so a placeholder falls back to the latest tagged README and records it. Add a dependency install line for eval scripts via `aq-tool` / `nix shell` (verify the package name before adding).
- `claude_ai_Hugging_Face:*`: no overlap with Group C (Hub/training); no action.
- mcp-server + all-mcp-directory: MERGE into `mcp-server` (kept name; 330 reference hits in registries). Carry over from all-mcp-directory: the directory browser as `scripts/mcp_directory.py` (`--query/--limit/--refresh`), the fallback list, and a rule that any discovered server passes `capability-intake` before install. Carry over from mcp-server: status/logs, retargeted to live units. Proposed SKILL.md core:
```
---
name: mcp-server
description: "Inspect and operate the harness MCP services (ai-aidb, ai-aider-wrapper, ai-nixos-docs, redis-mcp, hybrid-coordinator) and discover community MCP servers. Use to check MCP service status/logs read-only or to browse candidates before capability-intake; building a server is mcp-builder, installing one is capability-intake."
---
## Status / logs (read-only)
systemctl status ai-aidb ai-aider-wrapper ai-nixos-docs redis-mcp --no-pager
journalctl -u ai-aidb -n 100 --no-pager
Restart or deploy is an owner act: give the owner exact commands. deploy-aidb-mcp-server.sh is deprecated and disabled.
## Discover community servers
python3 .agent/skills/mcp-server/scripts/mcp_directory.py --query nix --limit 5   # offline fallback; --refresh tries allmcpservers.com
Then run the capability-intake skill before enabling anything.
```
- Archive `all-mcp-directory` (move, compressed) only in the same PR that creates `scripts/mcp_directory.py`; update `config/capability-index.json` and `docs/operations/SKILL-DISTRIBUTION-MANIFEST.md`.

### 4.4 Other patches
- llm-config description:
```
description: "Rules for building llama.cpp requests in this harness: nested chat_template_kwargs.enable_thinking=false, build_llama_payload() SSOT (ai-stack/mcp-servers/shared/llm_config.py), token-budget chain, switchboard profiles and role:'tool'. Use when writing or debugging local-model payloads, empty or truncated replies, or choosing a switchboard profile."
```
  Body: fix the path; ceiling 150 at `extensions/ai_coordinator.py:430`; replace the profile table with "current limits: `curl -s :8085/health` (profiles object)" plus invariants (local-agent injects hints); document `task_type=` values structured, reasoning, research, deep_reasoning.
- python-async description: `"Async rules for FastAPI/aiohttp handlers in this repo: offload blocking I/O with asyncio.to_thread, aiohttp session scoping, background-task tracking and shutdown, async-generator cleanup. Use when writing handlers or when 'event loop blocked' or silent task failures appear."` Replace section 7 with: "If a fix seems ignored after restart, suspect stale bytecode; ask the owner to restart the unit (`sudo systemctl restart command-center-dashboard-api`) and move stale `__pycache__` to `.agent/archive/` instead of deleting." Retitle section 2 as "Do not create a module-level ClientSession at import time; create it in app lifespan".
- rust-ecosystem description: `"Cargo/clippy/rustfmt workflow for Rust crates in this repo (root Cargo.toml workspace, crates/contract-validator): check, lint -D warnings, fmt, test, Nix packaging notes. Use for any .rs edit or Python-to-Rust port; read .agent/RUST-ENGINEERING-INSTRUCTIONS.md first."` Add crate locations and "Rust gates use the packaged binary (missing = FAIL)".
- project-import: convert to markdown, document `scripts/data/sync-docs-to-ai.sh --docs docs --project NixOS-Dev-Quick-Deploy` with AIDB URL from `config/service-endpoints.sh` (never hard-code 8091); "writes to AIDB: dry-run first". Description: `"Sync docs/ into the AIDB catalog via scripts/data/sync-docs-to-ai.sh. Use after documentation changes that should be searchable through rag-operations; dry-run first."` Consider folding into rag-operations section 5.
- webapp-testing: list `examples/dashboard_smoke.py` under Reference Files; replace hard-coded `localhost:8889` with the dashboard URL from env/options.nix. Description is already good.
- tradingagents: add an Auth section: all `/trading/*` routes need `X-API-Key` (from `HYBRID_API_KEY` or `HYBRID_API_KEY_FILE`, as `aq-hints` does); unauthenticated calls return 401. Producer fix (Rule 19): `scripts/ai/aq-trading` must send the header and print HTTP errors rather than piping a 401 body to a JSON parser. Replace the AIDB `curl :8002` example with `POST :8003/query`. Mark `ALPHA_VANTAGE_API_KEY` "off by default; no API keys in this harness".

## 5. Cross-cutting findings
1. Script-in-SKILL.md anti-pattern: aidb-knowledge, rag-techniques, all-mcp-directory, mcp-server, project-import embed Python in SKILL.md under placeholder descriptions ("Instructions and workflow for the X skill"). Not executable, weak for triggering. The same placeholder descriptions appear on health-monitoring, nixos-deployment and system_bootstrap (outside this group). Fix: code to `<skill>/scripts/*.py`, real markdown, concrete description.
2. Wiring: SKILL_INDEX.md lists most of the group; neither CLAUDE.md nor AGENTS.md names any. all-mcp-directory, mcp-builder, project-import have no reference in CLAUDE.md, `.agent/*.md` or canon (registries only). Proposed wiring: mcp-server (merged) and mcp-builder from the capability-intake skill; project-import from rag-operations section 5; llm-config from `.agent/LOCAL-AGENT.md` (it encodes the `enable_thinking: false` constraint).
3. Doc drift: hard-coded counts, line numbers and profile tables (wiki-navigation, llm-config) go stale; replace with the command that prints the live value.
4. Policy conflicts inside skills: raw `cat`/`find`, `-delete`, `systemctl restart`, direct :8002 calls (tradingagents).
5. Backlog candidates (Rule 11): LLM-CONFIG-SKILL-STALE, TRADING-CLI-NO-API-KEY, SKILL-DEP-LOCK-PLACEHOLDER-SHA, MCP-SERVER-SKILL-DEAD-UNIT, PROJECT-IMPORT-STALE-PORT, RAG-OPS-WRONG-FACTS-PATH, LOGIC-PATTERNS-COLLECTION-MISSING.
