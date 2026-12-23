# PROMOTED-BUG-PATTERNS.md
# Shared across ALL agents (Claude, Gemini, Codex, Local/Qwen3)
# SSOT: this file. Derived from 175+ phases of development.
# Rule: bugs that hit 2+ sessions graduate here. All agents read this on session start.

**When to use:** Load at session start, before any coding task, before any service/Nix change.
**Where to find issues under active investigation:** `.agent/memory/issues-backlog.md`
**Where to seed RAG:** `python3 scripts/data/seed-rag-knowledge.py --collection error-solutions`

---

## NixOS / Systemd / Permissions

### ReadWritePaths/ProtectHome does NOT bypass POSIX DAC (CRITICAL)
`ReadWritePaths` + `ProtectHome=read-only` sets up a namespace bind-mount but the kernel still checks inode `uid/gid/mode`. A service UID blocked by a `0700` dir gets `EACCES` regardless of namespace grants. Fix pattern: `users.users.<n>.homeMode = "0711"` (idiomatic NixOS, applied via `install -d` in users activation script on every rebuild). Alternative: move config to `/var/lib/<service>/`. Always verify service access after adding `ReadWritePaths` for paths under `/home/`.

### NixOS non-hyperd service: 3-layer script access failure
Services running as non-hyperd users (ai-hybrid etc.) hitting scripts under /home/hyperd/ fail in three distinct layers: (1) bare `serviceConfig` → missing `ProtectHome` → CHDIR status=200; (2) `ProtectHome="read-only"` + shebang → noexec → EXEC status=203; (3) `${mcp.repoPath}` (live /home/hyperd path, mode 700) → DAC blocks non-hyperd → `[Errno 13]`. Fix for all three: `serviceConfig = commonServiceConfig // {...}` + explicit Nix store interpreter + `${toString repoSource}` script path (Nix store copy, world-readable, in ReadOnlyPaths). Pass `REPO_ROOT=mcp.repoPath` as env var for runtime repo access. Documented in nixos-system SKILL.md §3.

### Nix store EROFS: EVERY Python script running from repoSource needs REPO_ROOT env var (CRITICAL)
`repoSource = builtins.path {...}` produces a read-only Nix store copy. Any script using `Path(__file__).resolve()` to derive `_REPO_ROOT` then writing files (locks, telemetry, configs) gets EROFS. Fix: `REPO_ROOT = Path(os.environ["REPO_ROOT"]) if "REPO_ROOT" in os.environ else Path(__file__).resolve().parent.parent`. Add `REPO_ROOT=${mcp.repoPath}` to the service Environment. Child subprocesses inherit the env but MUST also check the env var themselves. Confirmed victims: aq-drop-daemon, training_ingest.py, aq-health-spider, apparmor-fix-agent.py, attention_queue.py.

### Shared JSONL write permission (CRITICAL)
Telemetry files created by ai-hybrid default to `0644` or `0640` (owner=ai-hybrid, group=ai-stack). When a second writer (e.g., hyperd running race-harness) needs to append, group write (`0664`) is required. Fix: NixOS tmpfiles `z` rule to relabel existing file + `f` rule to create new files with correct mode. Pattern: any JSONL written by 2+ service users needs `0664 owner group`. File: `mcp-servers.nix` tmpfiles block.

### commonServiceConfig ProtectHome=read-only silently blocks service subprocess writes to /home/ (CRITICAL)
Any systemd service using `commonServiceConfig` has `ProtectHome=read-only` — writes to `/home/hyperd/...` fail with EPERM at the namespace level, even when `ATTENTION_QUEUE_DIR` or `REPO_ROOT` env vars are correctly set. Subprocesses (aq-qa, scripts) inherit the mount namespace. Fix: add the specific path to `ReadWritePaths` override. Also add matching AppArmor `rwk` rules. Symptom for qa_check: empty stdout + exit 1.

### NoNewPrivileges=true blocks AppArmor Ux/Px (CRITICAL)
`NoNewPrivileges=true` in a systemd unit causes ALL AppArmor profile transitions (`Ux`, `Px`, `Cx`) to return EPERM before AppArmor fires. The only working mode is `ix` (inherit parent profile). Error surfaces as `EPERM` (errno 1), NOT `EACCES` (errno 13). Fix: change `Ux` → `ix` and add explicit `ix` rules for each subprocess binary. Applies to any service using `NoNewPrivileges=true`.

### Nix store path generalization
`path.split("/")` → parts = `["", "nix", "store", "hash-name", ...]`. `parts[3:]` gives everything after the hash-name. `parts[2:]` incorrectly keeps the hash-name in the wildcard rule. Correct: `"/nix/store/**/" + "/".join(parts[3:])`.

---

## AppArmor

### AppArmor `c` mode = parse failure (CRITICAL)
`c` is NOT a valid AppArmor profile file mode keyword — it's only an internal kernel audit mask. Using `rwkc` causes `apparmor_parser` to abort with `syntax error, unexpected TOK_ID`. The reload silently fails, leaving the old (wrong) profile active. File creation is covered by `w`. Correct SQLite rule: `rwk` (read+write+lock). Always verify profile loads: check `journalctl -u apparmor.service` after rebuild for `syntax error` lines.

### AppArmor SQLite needs `k` (file_lock)
Any SQLite DB path in an AppArmor profile needs `k` in addition to `rw`. Without `k`, `sqlite3.connect()` → `CREATE TABLE` → file lock fails with DENIED, making `_can_open_writable_db()` return False and cascading to wrong fallback paths.

### AppArmor glob dedup in fix-agent
Regex extracting existing rule paths from Nix source must use `/[a-zA-Z@_][^\s\"]*` not `/[^\s\"]*`. The looser pattern matches `/**` fragments from Nix interpolations like `${var}/**`, making every path falsely appear covered.

### AppArmor service /tmp directory access pattern
AppArmor rules for service paths must cover DIRECTORIES explicitly if the service uses `mkdir()`. `/tmp/*.db rwk` only covers files matching that pattern — NOT `mkdir("/tmp/workflow-templates")`. Directory creation blocked with EPERM even if read/write is allowed for files in that dir. Fix: redirect service paths to `/var/lib/<service>/` (already in ReadWritePaths + AppArmor rwk rules) rather than /tmp subdirs.

### apparmor-fix-agent must not crash on EPERM before attention queue push
When spawned from a service running as a non-owner user (e.g., ai-hybrid), NIX_FILE (mcp-servers.nix, owned hyperd:hyperd 644) write will fail with EPERM. REPO_ROOT env var fix makes NIX_FILE point to live repo (resolves EROFS) but does NOT grant write permission. Wrap `NIX_FILE.write_text()` in try/except OSError so execution always reaches the attention queue `push()` with `human_gate` + `rules_proposed` payload. File: `scripts/automation/apparmor-fix-agent.py` (f02281e8).

---

## Local Inference (Qwen3 / llama.cpp)

### role:"function" silent drop (CRITICAL)
Qwen3-35B chat template only knows `role:"tool"`. `role:"function"` is silently dropped — model never sees tool results, hallucinates on every subsequent turn. Always use `role:"tool"` for tool result messages in the agent loop.

### mixed prose+JSON parse break
`json.loads(full_response)` fails when model prepends prose before the JSON call. Use `rfind('{"function"')` to extract JSON. Pattern is in `tool_registry.parse_tool_call_from_llama`.

### frequency_penalty truncates dense JSON/code output (CRITICAL)
`frequency_penalty` in llama.cpp applies a cumulative penalty proportional to each token's total occurrence count in the entire context. In dense JSON schemas where `"` appears 300+ times, the logit penalty reaches `0.05 × 300 = 15.0`, making `"` effectively unprintable and causing early EOS at ~59-61 lines. Fix: set `frequency_penalty=0.0`. Loop protection is preserved by `repeat_penalty` + `repeat_last_n` (sliding window, not cumulative). Applies to ALL structured output tasks. File: `scripts/ai/lib/dispatch.py build_llama_payload`.

### local delegate 504 = token budget too large
Qwen3-35B at 1 tok/s floor. `delegated_response_budget()` cap=0 fallthrough → unbounded generation → 211s timeout. Fix: `_LOCAL_MAX_TOKENS_HARD_CEILING=180` (180s budget headroom). 256 also too large at 1 tok/s.

### Local agent synthesis truncated at 512 tokens (CRITICAL)
`agent_executor._call_llama()` used `AGENT_TOOL_CALL_MAX_TOKENS=512` for ALL model calls. Final synthesis after tool calls capped at 512 tokens → result=null, status=failed despite successful tool calls. Fix: two-phase budget — 512 for `tool_call_count==0`, `AGENT_TASK_MAX_TOKENS=1200` for `tool_call_count>0`. Files: `agent_executor.py` (b84528aa, cf9ff3fb).

### Local agent context overflow at 5+ tool calls
Tool results serialised without size cap → context exceeds n_ctx=8192. Fix: (1) `format_tool_result()` caps at 3000 chars with truncation notice; (2) per-iteration message pruning drops oldest assistant+tool pair when chars > 24768. File: `agent_executor.py`, `tool_registry.py` (b29e5983).

### local agent instruction file self-injection (token waste)
Local agent (Qwen3) may write OTHER agents' instruction files into its own LOCAL-AGENT.md via write_file tool. Separator: "--- Newly Discovered Project Context ---". Result: ~4300 extra tokens per session. Fix: truncate at the separator. Prevention guard added to WORKFLOW-CANON.md Step 7.

### llama.cpp flag syntax
`--flash-attn [on|off|auto]` — bare `--flash-attn` eats next arg as value. Always use `--flash-attn on` (explicit).

---

## Switchboard / Delegation

### Switchboard forces stream=True for local targets (CRITICAL)
`switchboard.py` lines 2598-2607 override `stream: false` → `stream: true` for all local chat/completions. But the override happens AFTER `is_stream = payload.get("stream") is True` (line 2609) so httpx uses the non-streaming path → truncated 2-chunk SSE (no usage, no [DONE]). Explicit `stream: true` from caller produces full 5-chunk SSE including usage. Fix chain (Ph107.2-107.3, Ph109.1): (1) `_parse_sse_response_body(text)` at all 3 parse sites; (2) `stream_options:{include_usage:True}` in delegate payload; (3) explicit `stream:True` in `_post_delegate()` for local profiles (Phase 109.1, 97ca8c94).

### retry_with_backoff infinite loop on 429/402 (CRITICAL)
`shared/retry_backoff.py` original implementation made RECURSIVE `return await retry_with_backoff(...)` calls on 402/429+Retry-After responses, resetting attempt counter to 0 → infinite loop. Any remote 402 (Payment Required) with Retry-After header caused the coordinator delegate handler to hang forever. Fix (Phase 108.2): replaced recursion with `continue` statements on the existing `for attempt` loop. 402 removed from retry-eligible codes. File: `ai-stack/mcp-servers/shared/retry_backoff.py`.

### mcp-bridge workflow tools contaminate harness repo on --target . (CRITICAL)
`retrofit_workflow`, `primer_workflow`, `brownfield_workflow`, `project_init_workflow` all called `_run_local(argv)` with no `cwd` arg, defaulting to `REPO_ROOT`. When external agents (Gemini CLI etc.) pass `--target .`, it resolves to the NixOS harness root — overwrites `.claude/CLAUDE.md`, `.agents/plans/README.md`, `.agent/` files. Fix: `_resolve_workflow_target()` normalises target to absolute path; all four dispatchers pass `cwd=abs_target`. External agents must always pass absolute path to their project, never `--target .`. File: `scripts/ai/mcp-bridge-hybrid.py` (f2530fe4).

### aq-agent-loop tool registration gap (CRITICAL)
`build_registry()` only registered file/shell/git tools by default — AI coordination tools (query_aidb, store_memory, get_hint, mesh_discovery, 10 more) were NEVER registered. Agents had 0 harness access. Fix (Phase 162A): add `from ai_coordination import register_ai_coordination_tools; register_ai_coordination_tools(registry)` to `build_registry()`. ALSO: `store_memory_handler` was a placeholder; `collective_memory_search_handler` called non-existent `/documents/search` → fix to `/vector/search`. Pattern: always verify tool count with `--list-tools` after adding a new tool module.

### Delegate success rate: classify failure modes before scoring (CRITICAL for scorecard accuracy)
Do NOT treat all `outcome=error` delegate failures uniformly. Separate: (1) `infra_startup_500` — coordinator crashed during nixos-rebuild restart; (2) `provider_error` — upstream 429/402/503; (3) `local_timeout` — hardware-bound local model. For `completion_reliability`, exclude (1) and (2) from denominator. Fix: `_compute_delegate_breakdown()` in `scripts/ai/aq-report` (1bfc427c). Before: 24h 80.0% → warn. After: 24h adj 92.3% → pass.

---

## Python / Backend

### Async blocking (CRITICAL)
NEVER synchronous file I/O inside `async def` aiohttp/FastAPI handlers. Pattern: extract to `_do_sync()`, call via `asyncio.to_thread(_do_sync, ...)`. Affects ANY large file read (audit logs, JSONL). Applies to ALL coordinator service handlers.

### psycopg3 `r._mapping` silent failure (CRITICAL)
psycopg2 used `RealDictRow._mapping`; psycopg3 returns plain tuples — `.mapping` raises `AttributeError`. Any `dict(r._mapping)` pattern with bare `except Exception: return []` silently returns empty results. Fix: `cols=[d.name for d in cur.description]; rows=[dict(zip(cols,r)) for r in cur.fetchall()]`. Hit `read_query_gaps()` in `aq-report` — query_gaps was silently [] for many sessions despite 657 rows in DB.

### store_agent_memory fire-and-forget returns "queued" not "stored" (CRITICAL)
`memory_manager.store_agent_memory()` is fire-and-forget (async background task via `asyncio.create_task`). Returns `{"status": "queued"}`, NOT `{"status": "stored"}`. Any code checking `status in {"stored", "skipped"}` will get stored=0. Fix: add `"queued"` to the accepted status set. Affects `memory_service.py`, fallback in `http_server_impl.py`.

### telemetry file rotation → stale checkpoint → 0 patterns (CRITICAL)
`continuous_learning.py _process_telemetry_file()` had no rotation detection. After log rotation, checkpoint pos > file size → `f.seek(past_EOF)` → `readline()` returns empty → 0 patterns per batch indefinitely. Fix (Phase 108.1): `os.path.getsize()` check before seek; reset to 0 if stale. File: `extensions/continuous_learning.py`.

### DUAL inline auth
`http_server.py` has `_is_loopback_agent_request()` at ~line 1412 with its own `agent_prefixes` tuple. Patch BOTH sites when adding loopback endpoints (not just core/auth_middleware.py).

### Coordinator endpoint 401 from loopback agents = missing LOOPBACK_AGENT_PREFIXES entry
When a local agent tool calls a coordinator endpoint and gets `{"error":"unauthorized","mode":"api-key"}`, the path is NOT in `LOOPBACK_AGENT_PREFIXES` in `middleware/auth.py`. Fix: add the prefix to the tuple, nixos-rebuild. Pattern: every new coordinator endpoint used by local tools needs an explicit entry. Affected path: `/search/` (Phase 162C fix 9b66c679).

### training_ingest quality score too harsh for structured outputs
`_quality_score()` uses keyword coverage — structured/code responses don't repeat query terms verbatim. `is_structured` base was 0.40; raise to 0.50. `agent_step_complete` events (verified DirectRunner outputs) should use floor 0.40, not 0.65. Without this, `samples_added=0` on every ingest run.

### journalctl --since needs local time
`datetime.fromtimestamp(ts, tz=timezone.utc).strftime(...)` produces UTC timestamp string. journalctl `--since` expects LOCAL time. Use `datetime.fromtimestamp(ts).strftime(...)` (no tz arg). UTC format returns no results silently.

### Agent sessions can invent non-existent switchboard profile names (CRITICAL)
Remote delegation agents may output profile names like `antigravity-collective` that don't exist in the switchboard. The switchboard returns HTTP 400 "not a valid model ID" for unknown profiles. Valid remote profiles: `remote-free` (Llama 3.3 70B free), `remote-gemini` (Gemini 2.5 Flash Lite — paid Gemini/antigravity lane), `remote-coding` (Claude Sonnet 4.5), `remote-reasoning` (Claude Sonnet 4.5), `remote-tool-calling` (o4-mini), `remote-default`. Antigravity agent (`delegate-to-antigravity`, `aq-antigravity-agent`) MUST use `remote-gemini` — NOT `remote-free` (that's the Llama free tier). Always verify against switchboard GET /health → profiles keys. Affected files: `scripts/ai/delegate-to-antigravity` `_PROFILE_MAP`, `scripts/ai/aq-antigravity-agent` `_MODE_PROFILE`, `ai-stack/local-agents/agent_executor.py` `_select_remote_profile()`.

### datetime.isoformat() + "Z" produces invalid ISO 8601 (CRITICAL — breaks timestamp filter)
`datetime.now(timezone.utc).isoformat()` produces `2026-06-27T18:11:48+00:00` (already has `+00:00`). Appending `"Z"` makes `+00:00Z` — two conflicting UTC markers. `datetime.fromisoformat()` raises `ValueError` on this, causing parsers to return `None` → all entries filtered out → `sample_n=0` → null metric. Fix writer: `datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")`. Fix parser defensively: strip trailing `Z` when `+00:00Z` suffix present before calling `fromisoformat()`. Affected: `delegation_feedback.py` writer → `ai_insights.py` `_logic_discipline_summary()` → `logic_discipline_rate: null` → `vLogicDiscipline` tile shows `--`.

---

## AIDB / RAG / Vector Search

### AIDB ALLOWED_COLLECTIONS stale — every vector search failed (CRITICAL)
`aidb/query_validator.py` ALLOWED_COLLECTIONS had 6 stale names (`nixos_docs`, `solved_issues`, `skill_embeddings`, `telemetry_patterns`, `system_registry`, `tool_schemas`) — NONE exist in Qdrant. All 14 real Qdrant collections (`error-solutions`, `skills-patterns`, `best-practices`, `codebase-context`, etc.) returned HTTP 400 "Unknown collection". Fix (Phase 175, 6f4c6b40): (1) `query_aidb_handler` detects 400 "Unknown collection" → falls back to embed-via-llama-embed(8081) + Qdrant-direct(6333); (2) `query_validator.py` ALLOWED_COLLECTIONS expanded; (3) ralph-wiggum `collection="solved_issues"` → `"error-solutions"`. **Pattern: verify AIDB collection names against `curl http://127.0.0.1:6333/collections` before assuming searches work. Use `error-solutions` not `solved_issues`.**

### AIDBClient stale /aidb/* endpoints (CRITICAL)
`shared/hybrid_client.py` had three stale /aidb/ prefixes: `vector_search→/aidb/search` (correct: `/vector/search`), `store_interaction→/aidb/interactions` (correct: `/history/record`), `health_check→/aidb/health` (correct: `/health`). Pattern: when adding new AIDB endpoints, search for `/aidb/` refs in `shared/hybrid_client.py` and callers.

### RAG collection empty = silent zero results
`error-solutions`/`skills-patterns`/`best-practices` were 2-36 pts of wrong-type content. Fix: `python3 scripts/data/seed-rag-knowledge.py --clear-wrong-type`. Re-run after adding new bug patterns to this file.

### score_threshold hardcoded (CRITICAL)
`http_server_impl.py` (3 sites) + `server.py` (3 sites) had `score_threshold=0.7` overriding `Config.AI_SEARCH_SCORE_THRESHOLD`. Always use `Config.AI_SEARCH_SCORE_THRESHOLD`. BGE-M3 calibrated default = 0.45 (options.nix). Low scores in sparse collections = content problem, not threshold problem — seed the collections.

### tool_security /control/* over-broad block
Default policy `blocked_endpoint_patterns: ["/control/*"]` blocks `ai_coordinator_delegate` + `impeccable_audit` (legitimate coordination tools). Fix: `endpoint_exempt_tools` in default policy. `danger_tool` must stay blocked — security test fixture.

---

## Dashboard / Frontend

### Dashboard JS SyntaxError
Use `chromium --headless=new --enable-logging=stderr --log-level=0 URL 2>&1 | grep CONSOLE` to diagnose. `--screenshot` is useless (first paint before XHR).

### JS fetch timeout
Every fetch in Promise.allSettled needs AbortController. Unbounded fetches block dashboard.

### Race view winner_detail agent_id/variant null
`_run_summary()` reads `agent_id` and `spec_variant` from events only. Race-run records from `race-runs.jsonl` carry `agent_id` and `variant` keys but these weren't enriched onto the summary. Fix: `setdefault` enrichment from `race_record` in both `list_agent_runs` and `get_agent_runs_race`. File: `dashboard/backend/api/routes/aistack.py`.

---

## Switchboard / Delegation (continued)

### delegation_slot_busy_advance leaks local-explicit requests to remote (CRITICAL)
`_select_local_slot_busy_advance_target()` in `ai_coordinator_handlers.py` falls through to the remote fallback chain when the local Qwen3 slot is busy — even when the caller explicitly requested a local profile (`local-tool-calling`, `local-coding`, `local-agent`, etc.). This causes 402 errors from OpenRouter (no credits for the unintended request) → 500 to the caller. Root cause: function had no guard for local-profile names. Fix: import `_LOCAL_PROFILE_NAMES` frozenset from `ai_coordinator.py` (line 425); add `if requested_profile in _LOCAL_PROFILE_NAMES: return None` before the fallback chain. **Requires nixos-rebuild switch to activate** (coordinator reads PYTHONPATH from Nix store closure). Pattern: any new local profile name MUST be added to `_LOCAL_PROFILE_NAMES` — coordinator will silently advance it to remote otherwise.

### root coordinator shim files don't re-export private names via `import *` (CRITICAL)
Root shim files (`ai_coordinator.py`, `ai_coordinator_handlers.py`, etc. at the top of `hybrid-coordinator/`) all do `from extensions.<name> import *`. Python's `import *` silently skips names starting with `_`. Any consumer that does `from ai_coordinator import _PRIVATE_NAME` gets ImportError at runtime — **not at py_compile time** (py_compile only checks syntax). Fix: add the private name to the explicit re-import line in the root shim: `from extensions.ai_coordinator import ..., _PRIVATE_NAME`. Pattern: whenever adding a new private constant to `extensions/ai_coordinator.py` that needs to be importable by other root-level files, add it to the explicit list in the root shim in the same PR.

### agent_executor.py _select_remote_profile: stale profile names (WARN)
`_select_remote_profile()` used `remote-coding` and `remote-free` profile names that had no active backend. Consolidated to `antigravity-collective` (Gemini). **Pattern: when adding new profiles, update `_select_remote_profile()` in `agent_executor.py` in the same PR or the fallback will route to a dead endpoint.**

---

## Governance / Workflow

### Coverage gap → silent breakage
If a service has 0 aq-qa checks AND 0 dashboard panels it will break silently for days. **Governance contract: aq-qa + dashboard panel required before any feature/service is "done".** Check `ralph-wiggum/aider-wrapper/local_agent_runtime` pattern for future services.

### stray control chars in regexes
ASCII `\x08` (backspace) injected by editors corrupts regex patterns silently. Always verify regex with a test match after pasting.

### pre-archive-scan.sh required before mv
`scripts/governance/pre-archive-scan.sh <file>` exits 1 if any tracked file links to `<file>`. Run this BEFORE any `mv <file> .agent/archive/...` to prevent broken-link CI failures.

### VSCodium colorTheme stripped post-rebuild
`enforceVSCodiumTheme` activation hook patches `workbench.colorTheme` but if VSCodium is running it overwrites settings.json from in-memory state afterward. Fix: close VSCodium before `nrs`/`hms`. Manual recovery: `jq '.["workbench.colorTheme"]="Activate SCARLET protocol (beta)"' settings.json > tmp && mv tmp settings.json`.

---

### `_os` alias scoped to `_vectorize_doc_to_qdrant` only — use `os` elsewhere in server.py (WARN)
`_vectorize_doc_to_qdrant` in `aidb/server.py` does `import os as _os` at line 3033 (local import to avoid touching outer scope). Any new code in the same file that uses `_os.environ` outside that function gets `NameError: name '_os' is not defined` at runtime (not caught by py_compile). Always use `os` (the module-level import at line 12) in new handler code. Pattern: check import aliases before copy-pasting code from `_vectorize_doc_to_qdrant`.

### /vector/search only searches PostgreSQL document_embeddings — not Qdrant collections (CRITICAL)
AIDB's `/vector/search` → `search_vectors()` → PostgreSQL `document_embeddings` table (pgvector). Qdrant collections are write-only from AIDB's perspective — vectors are pushed to Qdrant via `schedule_qdrant_vectorization` but NEVER read back via `/vector/search`. This means any data stored only in Qdrant (e.g., `interaction-history` backfill) is invisible to the coordinator RAG augmentor. Fix: add a `/vector/search/qdrant` endpoint in AIDB server.py that embeds the query, posts to `http://${QDRANT_URL}/collections/{name}/points/search`, and returns hits in the standard result format. Update `rag_augmentor._QDRANT_COLLECTIONS` frozenset to route those project names to the new endpoint instead of `/vector/search`.

### `install -d -m MODE` on existing directories changes mode — do not use on managed paths (CRITICAL NixOS)
`install -d -m 0700 /path` for an EXISTING directory silently changes its mode (GNU coreutils behavior). This bit us: `cpp-dev.nix` ran `install -d -m 700 "$(dirname "$CLAUDE_JSON")"` where `CLAUDE_JSON="/home/hyperd/.claude.json"` → `dirname` = `/home/hyperd` (the home directory). This ran AFTER the `aiStackHomeDirTraversal` activation script (`chmod o+x /home/hyperd`) and reset permissions back to 0700 on every rebuild. The three-layer home-dir fix (homeMode, activation script, tmpfiles z rule) was ALL being overridden by this one line in another script. Pattern: **never call `install -d -m` on a directory managed by another NixOS module**. For activation scripts, if the parent directory is a system-managed path (home dir, /var/lib, /etc), omit the `install -d` — it already exists with the correct ownership/mode. Only use `install -d` for subdirectories that genuinely need to be created. Root cause fixed in 1a76021e (nix/modules/roles/cpp-dev.nix line 167).

## Agent-Authored Anti-Patterns (from review findings, 2026-12-09)

These are defect classes that agent implementers wrote and independent review caught across 4 branches on 2026-12-09. Per RSI canon, review findings are authoring-process defects. **Implementer briefs must include the entries relevant to the slice, and implementers self-check against them before handing back.** `Guard:` records whether a deterministic check exists yet.

### AP-01 Blanket staging commits runtime artifacts (HIGH, public repos)
`git add -A`, `git add .` or `-f` staged ~85 `__pycache__/*.pyc` files, `.agents/telemetry/*.jsonl` (which may hold prompts and usage data) and a gate lock file into a public-kit commit. Fix: stage explicit paths only; runtime dirs (`__pycache__/`, `.agents/telemetry/`, `.agents/cache/`, `gate-checkouts/`, `a2a-audit.log`) are gitignored in every repo; `git diff --cached --stat` is checked before every commit. A "remove" follow-up commit still publishes the files in history; rebuild unpushed history instead. Guard: none yet (tracked: a tier0 check rejecting tracked runtime artifacts).

### AP-02 Shell placeholders in non-shell files never expand (HIGH)
A parent→kit sanitizer wrote the literal `${OUROBOROS_REPO_ROOT}` into Python defaults and JSON. Python and JSON never expand it, so the code silently looked in a directory literally named `${OUROBOROS_REPO_ROOT}`. Fix: resolve from env (`os.environ.get(...)`) or from a trusted root (`Path(__file__)` in real module files). Guard: kit regression test (test-switchboard-default-repo-path.py); generic check not yet.

### AP-03 Relative launch paths = CWD hijack (HIGH, security)
Replacing an absolute launcher path with `scripts/ai/...` in a tool config (Continue MCP entries) makes the tool run whatever same-named script exists in the current project. Fix: launch paths are absolute (Nix-generated) or bare names resolved from a Nix-managed PATH; never relative to the CWD. Guard: none yet.

### AP-04 `__file__` in `python3 -c` / stdin / exec contexts
`__file__` is undefined there, so a NameError turned every extraction into a silent "skipped". Fix: the shell passes the repo root as an env var or argument. Guard: test-aq-crystallize-extraction.py (kit).

### AP-05 Process cleanup by PID snapshot (took 4 review rounds)
Each fix closed one window and left the next:
- TERM killed the worker but orphaned the provider.
- A one-time descendant snapshot missed children spawned during shutdown.
- `pgroup_stop ... || true` ignored a failed stop.
- A signal before `child=$!`/setsid slipped through.

Correct pattern:
1. Start the child as a process-group leader (`setsid`, or a systemd scope/cgroup).
2. Traps only set a cancel flag until the pid/pgid are recorded.
3. Stop = TERM group, poll empty, KILL, poll empty, reap the leader.
4. Release shared resources (slot locks, terminal rows) only after the group is verified empty; on unverified cleanup, fail closed (keep the slot, report `cleanup_unresolved`).

Guard: test-delegate-to-claude-lifecycle.py; `pgroup_stop_verified` in scripts/ai/lib/pgroup.sh (gemini/codex wrappers not yet migrated, backlog PGROUP-KILL-NOT-VERIFIED-EMPTY).

### AP-06 Tests synchronized by sleep timing
A busy-slot assertion raced a fake provider's 4 s sleep, and a pidfile was read before it was written. Fix: hold fakes on a test-controlled gate (file or FIFO), write pidfiles by atomic rename, and wait for terminal state before teardown. Guard: lifecycle test fixtures.

### AP-07 Relaying a sub-agent's verdict unverified (orchestrator)
The orchestrator relayed "diff is sanitization only" to the owner, and it was false (the diff changed behavior). Fix: before relaying a claim that justifies a gate change (golden hash, baseline, deferral), verify it against the artifact (read the diff and run the code path). Guard: process only.

### AP-08 Vendored third-party tooling assumed safe because unused
skill-creator's eval tooling sat on main unreviewed: an exhaustive audit found 10 High and ~24 Medium issues (port kill, symlink exfiltration, path escape via names, XSS in 3 renderers, predictable /tmp files, unbounded parsing, failures scored as passes). Fix: vendored code gets the same review and capability contract as our own code before it lands. Guard: capability-contract requirement (contained-factory PRD).

### AP-09 Local web viewers: the loopback bind is not the boundary
Recurring set:
- raw JSON inside `<script>` (escape `<`, `>`, `&`, U+2028/9)
- untrusted values in `innerHTML` or attributes
- no Host check on GET/POST (DNS rebinding)
- cross-origin writes
- killing whatever holds the port
- `--port 0` URL bugs

Fix: DOM APIs plus `textContent`; script-safe JSON; Host/Origin allowlist on every route; JSON-only POST; bind-then-fallback. Guard: test-agent-skill-creator-hardening.py.

### AP-10 Evaluation accounting that hides failures
Failed or timed-out runs were counted as negatives (passing), incompletes dropped out of the denominator (1 pass + 9 timeouts = "1/1"), and substring matching produced false triggers. Fix: a single decision point → triggered | not_triggered | incomplete; keep the planned N; exact identifiers. Guard: skill-creator hardening tests.

### AP-11 Nix template modules setting undeclared options
A "placeholder" host file set `remoteRouting.exampleAliases` (undeclared), breaking evaluation for any host importing it. Fix: templates are empty modules with examples in comments; prove it with `lib.evalModules` or a nix eval. Guard: kit tier0 (flake show).

### AP-12 Sweep edits without per-site audit
A repo-wide placeholder replacement fixed one bug class and introduced two others (AP-03, AP-04) at different sites. Fix: every site of a sweep is audited for its execution context (shell vs Python vs JSON config vs `-c`; who launches it and from which CWD) before commit. Guard: process; the reviewer is told to check sweep sites.

### AP-13 Retrying an unchanged head after the same failure (6 wasted cycles, 2026-12-09)
Six landing attempts re-ran aq-land at a head that had already failed tier0, preflight, review or the dirty-tree guard, with no change in between, and failed identically each time. A retry with no new hypothesis cannot pass and burns review and CI quota (Rule 6). Fix: change something (commit a fix) before re-landing, or state the changed hypothesis with `aq-land --retry-reason "<what changed>"`; the retry is then recorded as class `retry` in the landing-cycle ledger. Guard: aq-land refuses a same-head retry of tier0_failed, preflight_stopped, review_negative, land_dirty_tree and merge_conflict without `--retry-reason` (test-aq-land.py LandingCycles).

### AP-14 Dispatching a sandboxed implementer (Codex) into a worktree it must create itself
A Codex implementer sandboxed away from `.git/worktrees` cannot run `git worktree add` or create its branch, so it stalls or edits the wrong checkout. Fix: the orchestrator pre-creates the worktree and branch, and the brief names the existing path; the implementer only works inside it. Guard: process; the dispatch brief template states the worktree is pre-created.

### AP-15: default-enabling a feature whose sops secret is not yet provisioned (CRITICAL NixOS)
Default-enabling a feature whose sops secret is not yet provisioned: validateSopsFiles=false hides it at eval, and a manifest/SOPS mismatch fails setupSecrets at activation, leaving /run/secrets absent (documented: .agent/INFRASTRUCTURE-CONSTRAINTS.md:135). Rule: secret-dependent features ship default-off; enable in the same cycle the key is added.

### AP-16 Supply-chain pin never verified against the real artifact (HIGH, 2026-12-17)
The rea intake pin carried sha256 e3b0c442... (the SHA-256 of the empty string), a fabricated version 0.1.0 (real: 7.x), four tool names that do not exist and invalid launch args; it was admitted in PR #557 with a reviewer PASS and a test that only checked the hash was 64 hex chars. Fix: every pin is derived from fetching the real artifact (nix-prefetch / npm view / `<server> --version`), never typed. Guard: test-capability-intake PLACEHOLDER_DIGESTS rejects known-null digests (empty-string, all-zero, lib.fakeHash) in every hash field.

### AP-17 Policy field validated for shape but never enforced at runtime (HIGH, 2026-12-17)
`tool_allowlist` was format-checked at lease issuance only; the MCP servers exposed their full tool sets (rea 288, semgrep 7, github 31+) regardless, so the allowlist was decorative (Rule 23) and nonexistent names went unnoticed. Fix: a fail-closed runtime proxy (scripts/ai/lib/mcp_tool_filter.py) filters tools/list and denies tools/call outside the allowlist; every enabled allowlisted candidate launches through it. Guard: test_allowlists_match_live_snapshots_and_are_runtime_enforced (launcher must invoke the filter with --candidate <id>).

### AP-18 Claims about an external tool written from memory, not from the live tool
Allowlist names (semgrep `security_check`, github `list_workflow_runs`), versions (github 0.20.2 vs live 1.14.0), tool counts (rea 285 vs live 288), CLI args (`rea mcp` vs real usage) and JSON keys (`capabilities` vs `entries`) were all stated without running the tool. Fix: capture a dated snapshot from the live server (config/snapshots/<id>-tools.json) and derive every claim from it. Guard: allowlist must be a subset of the snapshot; snapshot version must equal pinned_version.

### AP-19 Tautological test that restates its fixture
The rea admission test asserted the registry contained what the registry contained (hash length, field presence), so a fabricated pin passed. Fix: tests assert against an independent source (live snapshot, real artifact hash, real server response). Guard: review checklist; snapshot-based intake test.

### AP-20 One config, N client copies, partial update (config drift)
The semgrep launch entry lives in 6 client configs (.mcp.json, .gemini, .agents, agent-mcp-catalog, .claude/settings.json, continue); changes landed in 4, leaving two clients unfiltered. Fix: update every projection site in one cycle (Rule 16). Guard: test-enabled-external-mcp-candidates and test-agent-mcp-client-projection assert the filtered launcher across all sites.

### AP-21 Untracked files invisible to a git flake rebuild
A git flake copies only tracked files, so a tracked module importing a new untracked file (nix/pkgs/rea-agents.nix) fails evaluation with "path ... does not exist", and new untracked scripts are absent from the build. The owner's rebuild after the rea/filter changes did not activate (last switch predated them). Fix: `git add` (or `git add -N`) every new file before handing the owner a rebuild command. Guard: process; deploy brief checks `git status --short | rg '^\?\?'` is empty for nix/ and scripts/.

### AP-22 Native auto-compaction trigger below the post-compaction floor (compaction thrash)
Codex `model_auto_compact_token_limit = 50000` sat below the measured post-compaction floor (~64.5k: system prompt + AGENTS.md + MCP tool schemas + replacement history), so every turn re-compacted: 90 compactions/hour, one tool call per compaction, 83% of the 5h window burned with almost no output (2026-12-18). The 50k agent-side budget was copied into a native trigger. Fix: trigger 150000 (>=2x floor, <=80% of 258.4k window). Guard: assertion in scripts/testing/test-codex-config-reconcile.py; canon memory-cache-sop states the floor rule.

### AP-23 Test that cannot run on HEAD (unsubstituted template interpolation)
test-codex-config-reconcile.py rendered the Nix yq transform but never substituted `${builtins.toJSON mcpCodex}`, so it failed on HEAD with "unhandled Nix interpolation" and nobody noticed; the compaction setting it covers drifted unguarded. Fix: substitute via the projection test's catalog mirror. Guard: run each touched test on HEAD before trusting it as a regression signal.

### AP-24 Expensive health probe nested inside a frequently-called report (hidden subprocess cost)
aq-report's continue_editor_health() ran a full `aq-qa 0 --json` (~75-105s, ~1 GB RSS) on every call; converge refreshes the report 3x plus bounded-script calls, so steps timed out and the unit breached MemoryMax (2026-12-18). A cProfile of the parent pointed at timestamp parsing; only comparing wall vs user+sys exposed that the time was in a child process. A reuse switch (AQ_REPORT_CONTINUE_EDITOR_MAX_AGE_SECONDS) existed but defaulted off and no caller set it. Fix: converge exports the reuse window (1800s) so children inherit it; measured 83.5s/1.07 GB -> 7.8s/324 MB. Guard: test-sandbox-process-hygiene test_converge_reuses_continue_editor_snapshot. Lesson: when wall >> user+sys of the profiled process, look at children before optimizing the parent.

### AP-25 Sandboxed child outlives its parent (orphaned bwrap trees hold a oneshot unit open)
functional_eval.py and sweep-tests.py launched bwrap without --die-with-parent, and converge timeouts killed only the direct child, so bwrap trees survived in the unit cgroup; the oneshot could not finish/stop cleanly and leaked memory toward MemoryMax (2026-12-18). Fix: --die-with-parent on every bwrap launch, timeouts kill the process group (killpg) with kill-after, converge reaps leftover cgroup processes and logs them (leaked_proc), TimeoutStopSec=20s on the unit. Guard: test-sandbox-process-hygiene.py (die-with-parent, killpg, scoped reaper).

### AP-26 Pin without an update plan (stale version records, hidden pins in tests)
14 registry pinned_version entries and the nvfetcher sections had no recorded way to move forward. pin-update.yml existed only on a branch, Renovate had never opened a PR, and registry versions had drifted (trivy 0.66.0 recorded vs 0.76.2 live). test-enabled-external-mcp-candidates hardcoded those old versions, which made it a second, hidden pin (2026-12-18). Fix: every pin names update_plan (pin-update.yml | nixpkgs-flake-lock | in-repo | manual review-by date). Guard: tier0.d/check-pin-manifest.sh fails a pin with no plan, with mutation cases in test-tier0d-gate-mutation. Tests assert update_plan, not versions. Canon: dependency-hygiene "No Pin Without an Update Plan".

### AP-27 Hand-syncing derived configs, or validating against a derived file instead of the SSOT
`.agents/mcp_config.json` carried 3 of 7 MCP servers. The agent fixing it copied entries over from `.gemini/settings.json` and wrote a parity guard that compared against `.mcp.json`, which is itself a derived file. Two derived copies that agree can both be wrong, so the guard tested nothing real (2026-12-18, owner caught it: "why are we not following our SSOT sop rules?"). Fix: derive the expected state from the SSOT (`config/agent-mcp-catalog.json` lanes) and either project the files from it or validate each file against it. Never treat a sibling derived file as the reference. Guard: test-agent-mcp-client-projection.py checks server sets and command/args for each lane against the catalog, with negative cases (dropped server, changed arg).

*Last updated: 2026-12-18 | Maintained by all agents | Seed to RAG after adding patterns*
