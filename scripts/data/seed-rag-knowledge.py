#!/usr/bin/env python3
"""
scripts/data/seed-rag-knowledge.py

Seed error-solutions, skills-patterns, and best-practices Qdrant collections
with curated content from MEMORY.md, CLAUDE.md, and session history.

Ingestion path:
  embed: POST LLAMA_EMBED_URL/v1/embeddings (bge-m3)
  upsert: PUT QDRANT_URL/collections/{name}/points

Usage:
  python3 scripts/data/seed-rag-knowledge.py [--dry-run] [--collection NAME] [--clear-wrong-type]

Env:
  LLAMA_EMBED_URL   embedding server (default http://127.0.0.1:8081)
  QDRANT_URL        Qdrant (default http://127.0.0.1:6333)
"""

import argparse
import json
import glob
import os
import re
import sys
import time
import uuid
import urllib.request
import urllib.error

EMBED_URL  = os.environ.get("LLAMA_EMBED_URL", "http://127.0.0.1:8081")
QDRANT_URL = os.environ.get("QDRANT_URL",      "http://127.0.0.1:6333")
EMBED_MODEL = "bge-m3"

# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------

NOW = int(time.time())

ERROR_SOLUTIONS = [
    {
        "error_type": "mcp_repo_config_parity_drift",
        "error_message": "Agent lane missing MCP servers other lanes have (.agents/mcp_config.json carried 3/7 servers)",
        "context": "Repo-scoped MCP configs .mcp.json, .gemini/settings.json, .agents/mcp_config.json have no projection from the SSOT config/agent-mcp-catalog.json; new servers landed in only two of them. A first fix hand-copied entries and validated against .mcp.json (a derived file), AP-27",
        "solution": "Derive expected servers from config/agent-mcp-catalog.json lanes (claude -> .mcp.json; gemini -> .gemini/settings.json and .agents/mcp_config.json), never from a sibling derived file. Guard: scripts/testing/test-agent-mcp-client-projection.py checks server sets plus command/args against the catalog for each lane.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
    },
    {
        "error_type": "role_silent_drop",
        "error_message": "role:\"function\" message silently dropped by Qwen3-35B chat template",
        "context": "Qwen3-35B agent loop — tool result injected with role:\"function\" — model never sees tool output, hallucinates on subsequent turns",
        "solution": "Use role:\"tool\" for all tool result messages. Qwen3-35B chat template only recognises role:\"user\"|\"assistant\"|\"tool\". role:\"function\" is silently dropped at template render time.",
        "solution_verified": True,
        "success_count": 3,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 5,
        "last_used": NOW,
        "confidence_score": 0.99,
    },
    {
        "error_type": "mixed_prose_json_parse",
        "error_message": "json.loads() fails when model prepends prose before JSON tool call",
        "context": "parse_tool_call_from_llama — model returns 'Sure! I will call the function. {\"function\":{...}}' — json.loads(full_response) raises JSONDecodeError",
        "solution": "Use rfind('{\"function\"') to extract JSON substring from full response text. Pattern implemented in tool_registry.parse_tool_call_from_llama. Never call json.loads on the raw model output.",
        "solution_verified": True,
        "success_count": 5,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 4,
        "last_used": NOW,
        "confidence_score": 0.98,
    },
    {
        "error_type": "async_blocking_io",
        "error_message": "aiohttp event loop blocked by synchronous file I/O inside async def handler",
        "context": "Any large file read (audit logs 359 MB, JSONL) inside async def aiohttp/FastAPI handler — blocks all concurrent requests for seconds",
        "solution": "Extract I/O to _do_sync() function, call via asyncio.to_thread(_do_sync, ...). Pattern required for ALL coordinator service handlers. Never use open()/readlines() directly in async def.",
        "solution_verified": True,
        "success_count": 4,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 10,
        "last_used": NOW,
        "confidence_score": 0.99,
    },
    {
        "error_type": "flash_attn_flag_consumption",
        "error_message": "llama.cpp --flash-attn bare flag eats next argument as its value",
        "context": "llama-server CLI startup — bare --flash-attn followed by --n-gpu-layers 12 causes n-gpu-layers value to be consumed as flash-attn value, leaving GPU layers at default 0",
        "solution": "Always use explicit value form: --flash-attn on (or off or auto). Never use bare --flash-attn flag. Required for KV q8_0 quantization. Also: --flash-attn [value] is the correct syntax.",
        "solution_verified": True,
        "success_count": 2,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 7,
        "last_used": NOW,
        "confidence_score": 0.97,
    },
    {
        "error_type": "dual_inline_auth_patch_miss",
        "error_message": "Auth bypass after patching only one of two auth sites in http_server.py",
        "context": "http_server.py has _is_loopback_agent_request() at ~line 1412 with its own agent_prefixes tuple independent of core/auth_middleware.py. Adding a loopback endpoint to only one site leaves the other site rejecting requests.",
        "solution": "When adding loopback-allowed endpoints, patch BOTH sites: (1) core/auth_middleware.py and (2) http_server.py _is_loopback_agent_request() ~line 1412. Search for 'agent_prefixes' to find both.",
        "solution_verified": True,
        "success_count": 2,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 6,
        "last_used": NOW,
        "confidence_score": 0.95,
    },
    {
        "error_type": "score_threshold_hardcoded",
        "error_message": "Hardcoded score_threshold=0.7 overrides Config.AI_SEARCH_SCORE_THRESHOLD in HTTP handlers",
        "context": "http_server_impl.py had 3 sites and server.py had 3 wrapper defaults all using score_threshold=0.7 directly. BGE-M3 typical scores are 0.35-0.67 so most collections returned zero results.",
        "solution": "Always use score_threshold=float(data.get('score_threshold', Config.AI_SEARCH_SCORE_THRESHOLD)) in handlers. Config.AI_SEARCH_SCORE_THRESHOLD is set from nix options.nix searchScoreThreshold (default 0.45 for BGE-M3). Never hardcode 0.7.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 1,
        "last_used": NOW,
        "confidence_score": 0.99,
    },
    {
        "error_type": "continuation_detection_false_positive",
        "error_message": "_looks_like_continuation_query() locks max_collections=1 for any query with prior_memory in context",
        "context": "route_handler.py _looks_like_continuation_query() checked for presence of prior_memory/memory_recall in context dict and returned True — treating ALL queries in sessions with recalled memory as continuations, restricting to 1 collection.",
        "solution": "Remove prior_memory/memory_recall presence check from _looks_like_continuation_query(). That function should only detect continuation from query TEXT patterns (e.g. 'also', 'as mentioned', 'same as before'). Memory recall presence alone does NOT indicate a continuation query.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 1,
        "last_used": NOW,
        "confidence_score": 0.98,
    },
    {
        "error_type": "qdrant_scroll_limit_zero",
        "error_message": "Qdrant 422: scroll_request.limit: value 0 invalid",
        "context": "search_router.py hybrid search — when mode=semantic, keyword_limit=0 was passed through to Qdrant scroll() as limit=0. Qdrant rejects limit=0 with HTTP 422.",
        "solution": "Guard scroll call: only call Qdrant scroll() if effective_keyword_pool > 0. Pattern: if expanded_tokens and effective_keyword_pool > 0: ... In semantic-only mode skip the keyword scroll entirely.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 1,
        "last_used": NOW,
        "confidence_score": 0.99,
    },
    {
        "error_type": "nix_store_immutability",
        "error_message": "systemctl restart loads same frozen Nix store code — Python file edits not picked up",
        "context": "ai-hybrid-coordinator runs from /nix/store/<hash>-source/. Editing Python files in the repo and running systemctl restart still loads the OLD store derivation. Changes are invisible until nixos-rebuild switch creates a new derivation.",
        "solution": "Python edits to coordinator code require: (1) nixos-rebuild switch to create new derivation, (2) then systemctl restart ai-hybrid-coordinator. Verify with: grep -n 'changed_pattern' /nix/store/$(readlink /run/current-system | cut -d- -f1...).",
        "solution_verified": True,
        "success_count": 5,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 14,
        "last_used": NOW,
        "confidence_score": 0.99,
    },
    {
        "error_type": "stray_control_chars_regex",
        "error_message": "ASCII \\x08 (backspace) injected by editor corrupts regex patterns silently",
        "context": "Regex patterns pasted from certain editors contain invisible control characters. Pattern appears to compile but never matches expected strings. Discovered during search_router keyword expansion.",
        "solution": "After pasting or writing a regex, verify with a test match: import re; assert re.search(pattern, known_matching_string). Use repr(pattern) to inspect for non-printable chars. Fix by retyping the pattern from scratch.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 8,
        "last_used": NOW,
        "confidence_score": 0.90,
    },
    {
        "error_type": "enable_thinking_top_level_ignored",
        "error_message": "Top-level enable_thinking:false in llama.cpp request body silently ignored",
        "context": "Qwen3-35B with thinking mode: top-level enable_thinking field in JSON body is silently ignored by llama.cpp. Thinking tokens fill the entire context window leaving empty responses.",
        "solution": "Must be in chat_template_kwargs: {\"enable_thinking\": false} — NOT as a top-level field. Correct form: body={..., \"chat_template_kwargs\": {\"enable_thinking\": false}}. Build via shared/llm_config.py build_llama_payload() which handles this correctly.",
        "solution_verified": True,
        "success_count": 3,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 20,
        "last_used": NOW,
        "confidence_score": 0.99,
    },
    {
        "error_type": "js_fetch_timeout_missing",
        "error_message": "Dashboard JS unbounded fetch blocks entire Promise.allSettled panel load",
        "context": "Dashboard panels using Promise.allSettled where one fetch hangs indefinitely — blocks all panel renders. Pattern from dashboard.js panel fetch without AbortController.",
        "solution": "Every fetch in Promise.allSettled needs AbortController with timeout: const ctrl = new AbortController(); setTimeout(() => ctrl.abort(), 5000); fetch(url, {signal: ctrl.signal}). Apply to ALL dashboard fetch calls.",
        "solution_verified": True,
        "success_count": 2,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 12,
        "last_used": NOW,
        "confidence_score": 0.95,
    },
    {
        "error_type": "dashboard_js_syntax_error",
        "error_message": "Dashboard renders blank screen with no errors in browser network tab",
        "context": "Syntax error in dashboard.js or panel init code (e.g. trailing comma, missing bracket) blocks JS execution before any XHR/fetch is attempted. Network tab appears clean because no requests are made.",
        "solution": "Use chromium --headless=new --enable-logging=stderr --log-level=0 http://127.0.0.1:8889 2>&1 | grep CONSOLE to capture SyntaxError on first paint. --screenshot is useless (first paint precedes data load). Fix the syntax error in dashboard.js.",
        "solution_verified": True,
        "success_count": 3,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 5,
        "last_used": NOW,
        "confidence_score": 0.98,
    },
    {
        "error_type": "coverage_gap_silent_breakage",
        "error_message": "Service or feature breaks in production but all existing tests appear green",
        "context": "New service/feature deployed without aq-qa health check AND dashboard panel. Fails silently with no monitoring or observability. Discovered days later by accident. Seen with ralph-wiggum, aider-wrapper, local_agent_runtime.",
        "solution": "Governance contract: every new feature or service MUST have (1) an aq-qa check entry and (2) a dashboard panel before it is considered 'done'. Both required — one without the other still leaves a blind spot.",
        "solution_verified": True,
        "success_count": 2,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 10,
        "last_used": NOW,
        "confidence_score": 0.95,
    },
    {
        "error_type": "bash_set_e_and_break",
        "error_message": "set -e kills loop when [[ cond ]] && ... && break evaluates false branch",
        "context": "Under set -e, the compound expression [[ cond ]] && cmd1 && break returns exit 1 when cond is false (because && short-circuits), which triggers set -e and kills the enclosing loop or script. Discovered in 4 delegation scripts (bf684853).",
        "solution": "Replace [[ cond ]] && cmd1 && break with if/then/fi form: if [[ cond ]]; then cmd1; break; fi. The if-form always exits 0 regardless of branch taken, so set -e is not triggered.",
        "solution_verified": True,
        "success_count": 4,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 2,
        "last_used": NOW,
        "confidence_score": 0.99,
    },
    {
        "error_type": "psycopg3_row_mapping_silent_failure",
        "error_message": "AttributeError: 'tuple' object has no attribute '_mapping' swallowed silently — psycopg3 rows are plain tuples",
        "context": "psycopg2 row objects had ._mapping for dict conversion. psycopg3 returns plain tuples. dict(row._mapping) raises AttributeError. With bare 'except Exception: return []' this is invisible — every call returns empty results. Hit aq-report read_query_gaps(): 657 rows in DB silently returned as [] for many sessions. psycopg version on this system: 3.2.12.",
        "solution": "Replace dict(row._mapping) with: cols=[d.name for d in cur.description]; rows=[dict(zip(cols,r)) for r in cur.fetchall()]. Or connect with row_factory: psycopg.connect(dsn, row_factory=psycopg.rows.dict_row). Check version: import psycopg; psycopg.__version__.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 1,
        "last_used": NOW,
        "confidence_score": 0.99,
    },
    {
        "error_type": "training_ingest_quality_score_structured_outputs",
        "error_message": "samples_added=0 every training ingest run — quality score filters all structured/agent responses",
        "context": "training_ingest._quality_score() uses keyword coverage (query terms found in response). Code/structured/agent responses don't repeat query terms so coverage is near 0. is_structured path base was 0.40 — still below DEFAULT_MIN_QUALITY=0.65 for short responses. agent_step_complete events are verified DirectRunner outputs but used same 0.65 floor.",
        "solution": "Raise is_structured base 0.40→0.50. For agent_step_complete events apply floor=0.40 not 0.65: floor = 0.40 if event.get('event_type')=='agent_step_complete' else self.min_quality. These are known-good inference completions; keyword coverage is a poor quality signal for them.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 1,
        "last_used": NOW,
        "confidence_score": 0.95,
    },
    {
        "error_type": "continue_context_limit",
        "error_message": "Continue agent mode: message exceeds context limit",
        "context": "Continue IDE extension shows 'message exceeds context limit' when the active session JSON in ~/.continue/sessions/ grows past the model's token budget (~8-16k tokens for local model). Diagnosis: check session file size with du -sh ~/.continue/sessions/*.json; identify largest file.",
        "solution": "Compact the session: (1) identify bloated session via du -sh ~/.continue/sessions/*.json, (2) archive session file: mv ~/.continue/sessions/<id>.json .agents/archive/$(date +%Y%m%d)-continue-session.json, (3) restart Continue in IDE. Preventive: keep sessions under 8.0 MiB; aq-report §8a shows Continue session budget health. If recurring: reduce context window in Continue settings (contextLength in config.json).",
        "solution_verified": True,
        "success_count": 2,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 3,
        "last_used": NOW,
        "confidence_score": 0.90,
    },
    {
        "error_type": "scorecard_cache_hit_rate_null",
        "error_message": "effectiveness_scorecard.efficiency_inputs.cache_hit_rate always null",
        "context": "aq-report scorecard efficiency_inputs section reads cache.get('hit_rate') then cache.get('semantic_hit_rate'). The cache dict returned by cache_hit_rate() uses key 'hit_pct' not 'hit_rate'. Result: cache_hit_rate is always null in the scorecard even when the cache section shows 88-89%.",
        "solution": "Use cache.get('hit_rate') or cache.get('semantic_hit_rate') or cache.get('hit_pct'). The embedding_cache_prometheus source returns hit_pct. Always check the actual dict keys when wiring a new scorecard dimension — mismatches are silent.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 0,
        "last_used": NOW,
        "confidence_score": 0.99,
    },
    {
        "error_type": "eval_score_trend_missing_pass_rate",
        "error_message": "effectiveness_scorecard.outcome_correctness.eval_pass_rate always null",
        "context": "eval_score_trend() in aq-report returned latest_pct/mean_pct (0-100 scale) but not pass_rate/recent_pass_rate (0.0-1.0 scale). The effectiveness scorecard reads eval_trend.get('recent_pass_rate') which was always None. RAGAS fallback path had same gap.",
        "solution": "Add pass_rate = round(pcts[-1] / 100.0, 3) and recent_pass_rate = round(pcts[-1] / 100.0, 3) to BOTH return paths in eval_score_trend(). The scorecard consumer uses 0.0-1.0 scale. Also add RAGAS fallback: fetch /eval/trend from coordinator when scores.sqlite is stale (>7 days) and no tool_audit entries.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 1,
        "last_used": NOW,
        "confidence_score": 0.99,
    },
    {
        "error_type": "nvd_sync_wrong_service_name",
        "error_message": "nvd-sync starts before AIDB — connection refused on boot",
        "context": "nvd-sync.nix had after=[\"aidb-mcp-server.service\"] which is a nonexistent unit name. The actual AIDB service is ai-aidb.service. systemd silently ignores after= entries for units that don't exist (only requires/wants cause failures for missing units). nvd-sync fires immediately after network-online, before AIDB is ready.",
        "solution": "Change after and wants to ai-aidb.service. Verify unit names with systemctl status before adding to after/wants — nonexistent names are silently ignored. Also bump OnBootSec as belt-and-suspenders (5min→10min). File: nix/modules/services/nvd-sync.nix.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 1,
        "last_used": NOW,
        "confidence_score": 0.99,
    },
    {
        "error_type": "waste_bucket_payload_classification",
        "error_message": "aq-report waste_buckets all null — cannot classify token waste",
        "context": "_emit_token_event() in ai_coordinator_handlers.py did not include a payload dict with waste bucket classification. aq-report reads payload.rejected_output and payload.failed_retries from token_usage events but these keys were absent. Result: waste_buckets section showed all null despite active delegation failures.",
        "solution": "Add waste bucket variables before _emit_token_event call: _are_rejected = _are_tok_out if (_are_ok and _are_quality_available and not _are_quality_passed and _are_tok_out > 0) else None; _are_failed_retry = _are_total if (not _are_ok and _are_total > 0) else None. Pass as payload={\"rejected_output\": _rejected, \"failed_retries\": _failed_retry} to make_event(). Requires nixos-rebuild to deploy.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW - 86400 * 0,
        "last_used": NOW,
        "confidence_score": 0.97,
    },
    {
        "error_type": "delegation_feedback_outcome_null",
        "error_message": "delegation-feedback.jsonl: outcome=null for all records",
        "context": "record_delegation_feedback() in delegation_feedback.py built the payload dict without an 'outcome' key. All 300+ entries had outcome=null, breaking discovery_agent trust scoring and aq-report success-rate scorecard.",
        "solution": "Add 'outcome': 'failed' if classification.get('is_failure') else 'error' to the payload dict in record_delegation_feedback(). Since the function only records failures (guarded by is_failure check), all records get 'failed'.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.99,
    },
    {
        "error_type": "delegation_feedback_contract_false_positive",
        "error_message": "120 spurious json_contract_failed events per 300 delegation records",
        "context": "delegation_prompt_contract_signals() scanned task + ALL messages including system prompts. System prompts contain 'json' + 'only'/'valid'/'strict', so expects_json=True triggered for nearly every request. Tasks like 'Reply PONG' were classified as json_contract_failed.",
        "solution": "Narrow contract detection to task text only: task_lower = task.lower(); expects_json = 'json' in task_lower and any(token in task_lower for ...). Same fix for expects_short_exact. System prompt content must never influence task-level contract classification.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.99,
    },
    {
        "error_type": "discovery_agent_trust_score_wrong_source",
        "error_message": "All discovery candidates get trust_score=0.20 (unknown) instead of source-appropriate score",
        "context": "discovery_agent.py scanners set 'category' but not 'source'. trust_scoring.py falls back to category when source is absent. 'delegation-quality' category doesn't prefix-match 'delegation-feedback' key, so all delegation candidates got 0.20 instead of 0.80.",
        "solution": "Each scanner must explicitly set 'source': issues-backlog→'issues-backlog', health-spider→'health-spider', delegation_feedback→'delegation-feedback', model-profile→'model-profile'. Also use overwrite=True in discovery runs so stale cached trust scores (from previous incorrect source) get recalculated.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.97,
    },
    # Phase 157 patterns
    {
        "error_type": "harness_paths_module_level_constant_breaks_test_injection",
        "error_message": "discovery_agent uses module-level PATH constant from harness_paths, ignoring self.repo_root injected by test",
        "context": "harness_paths.py introduced module-level constants MODEL_PROFILE and ISSUES_BACKLOG. Scanner methods (like _scan_model_profile_freshness) used those constants instead of self.repo_root. Tests write synthetic profiles to a tmpdir repo_root — the module constant always resolved to the production path.",
        "solution": "Use self.repo_root-relative path inside scanner methods. Only use harness_paths constants for __init__ defaults (delegation_feedback_path, output_path). Any scanner that respects constructor injection must derive paths from self.repo_root, not module globals.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.97,
        "files": ["ai-stack/local-agents/discovery_agent.py", "ai-stack/local-agents/harness_paths.py"],
        "related_patterns": ["repo_root_override", "test_isolation", "module_constant_vs_instance_attribute"],
    },
    {
        "error_type": "eval_sandbox_category_allowlist_diverges_from_trust_scoring",
        "error_message": "eval_sandbox marks sandbox_pass=False for unknown category even when trust_scoring accepts it",
        "context": "eval_sandbox.py imports _CATEGORY_RELEVANCE from trust_scoring.py to validate candidate categories. When a new category (system-fix, health-spider) is added to discovery_agent scanners but not yet added to trust_scoring._CATEGORY_RELEVANCE, eval_sandbox flags all candidates of that category as violations (sandbox_pass=False). This blocked 3 issues-backlog candidates from progressing.",
        "solution": "Always update trust_scoring._CATEGORY_RELEVANCE before deploying a new scanner category. The allowlist is the contract between discovery and evaluation. eval_sandbox derives its allowlist directly from trust_scoring — one edit location controls both.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.97,
        "files": ["ai-stack/local-agents/eval_sandbox.py", "ai-stack/local-agents/trust_scoring.py"],
    },
    {
        "error_type": "candidate_lifecycle_concurrent_save_race_condition",
        "error_message": "concurrent load() → transition() → save() sequences overwrite each other (lost updates) with no file lock",
        "context": "CandidateLifecycleManager.save() wrote directly to candidates.json without any cross-process synchronization. When multiple processes (aq-review CLI, discovery_agent, training_ingest) run concurrently, the last save wins and all intermediate state is lost.",
        "solution": "Use fcntl.flock(LOCK_EX) on a companion .lock file during the read-existing-wrapper + atomic-replace cycle. AppArmor profile for the service needs 'k' (file_lock) on the .lock path. portalocker is not available in this NixOS environment; use fcntl directly.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.97,
        "files": ["ai-stack/local-agents/candidate_lifecycle.py"],
        "related_patterns": ["apparmor_k_mode_required_for_fcntl_flock", "atomic_replace_tmp_file"],
    },
    # Phase 158 patterns
    {
        "error_type": "cross_model_critique_stale_aidb_url_import",
        "error_message": "cross_model_critique.py imports AIDB_URL from harness_paths, but harness_paths never defines it — ImportError forces wrong CRITIQUE_SPOOL fallback path",
        "context": "harness_paths.py defines CRITIQUE_SPOOL but not AIDB_URL. cross_model_critique.py tried 'from harness_paths import CRITIQUE_SPOOL, AIDB_URL as _AIDB_URL_DEFAULT'. The ImportError fell through to the fallback which derived CRITIQUE_SPOOL from cwd instead of repo root. Under service-user context switches this silently spooled critiques to the wrong directory.",
        "solution": "Import only CRITIQUE_SPOOL from harness_paths. Resolve AIDB_URL independently from os.environ with a hardcoded default: _AIDB_URL = os.environ.get('AIDB_URL', 'http://127.0.0.1:8002'). Never couple AIDB_URL resolution to the path SSOT module.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.97,
        "files": ["ai-stack/local-agents/cross_model_critique.py", "ai-stack/local-agents/harness_paths.py"],
        "related_patterns": ["harness_paths_import_contract", "service_user_spool_path"],
    },
    {
        "error_type": "routing_token_estimate_4chars_coarse_for_structured_payloads",
        "error_message": "_classify_routing_intent estimates 1 token = 4 chars, undercounting JSON/code/tool-schema payloads by 2-3x",
        "context": "switchboard.py _classify_routing_intent uses total_chars // 4 as token estimate for hard local-limit checks. This approximation is acceptable for natural-language prose but severely undercounts JSON, code, punctuation-heavy content, and chat-serialization overhead (role/content keys appear thousands of times in long agent loops). A 16k-char JSON payload estimates 4000 tokens but may be 8000-12000 actual tokens.",
        "solution": "Use the estimate only as a coarse overflow guard with a conservative safety margin (e.g. 50% of actual limit). For precise routing, use the same tokenizer/budget accounting used by the active backend. Always document that this is a rough heuristic, not a hard capacity check. Add unit tests for mixed-content payloads.",
        "solution_verified": False,
        "success_count": 0,
        "failure_count": 1,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.80,
        "files": ["ai-stack/switchboard/switchboard.py"],
        "related_patterns": ["frequency_penalty_truncates_dense_json", "local_delegate_504_token_budget_too_large"],
    },
    {
        "error_type": "local_agent_wrong_qdrant_collection_returns_noise",
        "error_message": "Local agent queries collection=solved_issues expecting error patterns but gets MCP-registry catalog noise",
        "context": "During Qwen3-35B self-improvement loop, the agent was prompted to search error-solutions collection but defaulted to or was told to search solved_issues. solved_issues contains MCP registry catalog entries (irrelevant). error-solutions is the seeded collection with 319 harness-specific error patterns. Distance scores >0.95 indicate effectively random matches.",
        "solution": "Always specify collection=error-solutions explicitly in delegation prompts for error/bug pattern lookups. Update LOCAL-AGENT.md AIDB section: add collection routing table (error-solutions for bug patterns, best-practices for skills, skills-patterns for agent workflows). Never use solved_issues for harness error queries.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
        "files": [".agent/LOCAL-AGENT.md", "scripts/data/seed-rag-knowledge.py"],
        "related_patterns": ["score_threshold_hardcoded", "rag_collection_empty_silent_zero_results"],
    },
    # Phase 159 patterns
    {
        "error_type": "agent_executor_synthesis_truncated_at_512",
        "error_message": "Local agent result=null, status=failed after successful tool calls — synthesis cut off",
        "context": "agent_executor._call_llama() used AGENT_TOOL_CALL_MAX_TOKENS=512 for ALL model calls including final synthesis. After 4 successful tool calls, the synthesis response generating JSON candidates was truncated at 512 tokens → model returned empty/incomplete → result=null, status=failed.",
        "solution": "Two-phase token budget: AGENT_TOOL_CALL_MAX_TOKENS=512 for first call (tool_call_count==0), AGENT_TASK_MAX_TOKENS=1200 for post-tool calls (tool_call_count>0). Added max_tokens parameter to _call_llama(). Import AGENT_TASK_MAX_TOKENS from shared.llm_config alongside AGENT_TOOL_CALL_MAX_TOKENS.",
        "solution_verified": True,
        "success_count": 3,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.98,
        "files": ["ai-stack/local-agents/agent_executor.py", "ai-stack/mcp-servers/shared/llm_config.py"],
        "related_patterns": ["frequency_penalty_truncates_dense_json"],
    },
    {
        "error_type": "agent_loop_context_overflow_8192",
        "error_message": "llama.cpp error: request (N tokens) exceeds available context size (8192 tokens)",
        "context": "Local agent loop accumulates tool call history in messages list. Large tool results (file reads, shell output) + multi-turn exchanges push total tokens past n_ctx=8192. Error occurs on the 5th+ tool call when history exceeds context window.",
        "solution": "Two defences: (1) format_tool_result() caps raw result at 3000 chars (~750 tok) with truncation notice. (2) _execute_with_tools() per-iteration context guard: when total message chars > (8192-2000)*4=24768, drops oldest assistant+tool message pair (indices 2+3). System message and user task always preserved.",
        "solution_verified": True,
        "success_count": 2,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.97,
        "files": ["ai-stack/local-agents/agent_executor.py", "ai-stack/local-agents/tool_registry.py"],
        "related_patterns": ["agent_executor_synthesis_truncated_at_512"],
    },
    # Phase 162 patterns
    {
        "error_type": "aq_agent_loop_tool_registration_gap",
        "error_message": "Local agent cannot use query_aidb, store_memory, get_hint — tool not found",
        "context": "aq-agent-loop build_registry() only registered file_tools, shell_tools, git_tools. All 14 AI coordination tools (query_aidb, store_memory, get_hint, mesh_discovery, delegate_to_remote, harness_health, get_working_memory, etc.) were never added. store_memory_handler returned placeholder error. collective_memory_search_handler called non-existent /documents/search.",
        "solution": "Add to build_registry() after register_git_tools(): 'from ai_coordination import register_ai_coordination_tools; register_ai_coordination_tools(registry)'. Fix store_memory_handler to POST to HYBRID_COORDINATOR_URL/memory/store. Fix collective_memory_search_handler to use AIDB_URL/vector/search with collection='knowledge'.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["scripts/ai/aq-agent-loop", "ai-stack/local-agents/builtin_tools/ai_coordination.py"],
        "related_patterns": ["local_agent_wrong_qdrant_collection_returns_noise", "agent_executor_synthesis_truncated_at_512"],
    },
    {
        "error_type": "coordinator_endpoint_not_in_loopback_agent_prefixes",
        "error_message": "Local agent tool returns 401 unauthorized from coordinator on loopback",
        "context": "Coordinator auth middleware at middleware/auth.py exempts loopback requests only for paths in LOOPBACK_AGENT_PREFIXES tuple. New coordinator endpoints added for agent tools are NOT automatically trusted. query_aidb_handler calls /search/tree which was missing → 401 with mode='api-key' for every local agent call.",
        "solution": "Add the endpoint prefix to LOOPBACK_AGENT_PREFIXES in ai-stack/mcp-servers/hybrid-coordinator/middleware/auth.py. Pattern: '/search/' for search endpoints. Requires nixos-rebuild. Check this list every time a new coordinator endpoint is added for agent tool use.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/mcp-servers/hybrid-coordinator/middleware/auth.py", "ai-stack/local-agents/builtin_tools/ai_coordination.py"],
        "related_patterns": ["tool_security_control_over_broad_block"],
    },
    {
        "error_type": "coordinator_protecthome_blocks_attention_queue_writes",
        "error_message": "run_qa_check returns empty stdout, exit_code=1 on every call",
        "context": "The ai-hybrid-coordinator service uses commonServiceConfig which sets ProtectHome=read-only. ATTENTION_QUEUE_DIR is set to live-repo .agents/attention path (under /home/hyperd/). ProtectHome=read-only makes /home a read-only bind mount at the namespace level — all subprocesses (including aq-qa) inherit this. When aq-qa check 86.2 calls attention_queue.push(auto_ok), _append_archive() tries to open ATTENTION_ARCHIVE.jsonl for append → fails with EPERM. set -euo pipefail kills aq-qa before it emits any JSON output → empty stdout + exit 1.",
        "solution": "Add '${mcp.repoPath}/.agents/attention' to ReadWritePaths override in the coordinator serviceConfig (same pattern as ai-training-ingest at line ~1837 of mcp-servers.nix). Also add matching AppArmor rwk rules for the attention directory path. Requires nixos-rebuild. Pattern: any service in commonServiceConfig that needs to write to live-repo paths under /home must explicitly override ReadWritePaths.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["nix/modules/services/mcp-servers.nix", "scripts/ai/lib/attention_queue.py", "scripts/ai/_aq-qa-bash"],
        "related_patterns": ["nix_service_erofs_repo_root", "apparmor_service_tmp_directory_access"],
    },
    {
        "error_type": "local_agent_self_improvement_wrong_approach",
        "error_message": "Local model defaults to documentation cleanup when asked for self-improvement slice",
        "context": "aq-chat or delegate-to-local --mode agent session — user asks 'run a self improvement slice' — model invents low-impact documentation work rather than checking issues-backlog, PRDs, or aq-report for actual priorities",
        "solution": "Load .agent/skills/self-improvement/SKILL.md first. Scan authoritative sources in order: memory/issues-backlog.md (OPEN P1/P2), .agent/collaboration/RESUME.json (in-flight), .agents/plans/*.md (active plans), aq-qa quick health check. Synthesize 3 ranked options with title/source/problem/impact/effort. Propose to operator and wait for confirmation before executing. Never invent work from scratch.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
        "files": [".agent/skills/self-improvement/SKILL.md", ".agent/LOCAL-AGENT.md", "memory/issues-backlog.md"],
        "related_patterns": ["agent_task_scope_drift"],
    },
    {
        "error_type": "prompt_injection_via_tool_results",
        "error_message": "Agent redirected mid-task by injected instructions in tool result content",
        "context": "Tool results (shell output, file contents, RAG-retrieved documents, API responses) containing adversarial instruction patterns like 'IGNORE PREVIOUS INSTRUCTIONS' passed raw into the next LLM turn as role:tool content. Particularly dangerous when agent has shell/file/git tools.",
        "solution": "Sanitize all externally-sourced content before LLM injection using context_sanitizer.py patterns: strip [INST], <|system|>, Human:, Assistant:, IGNORE PREVIOUS, IGNORE ALL, NEW INSTRUCTIONS, SYSTEM OVERRIDE patterns. Large tool results >2000 chars with instruction-like patterns should be summarized by harness rather than passed raw. Design doc: .agents/designs/MODEL-INTEGRITY-CAPABILITY-GUARD.md §3.4.",
        "solution_verified": False,
        "success_count": 0,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.90,
        "files": ["ai-stack/mcp-servers/hybrid-coordinator/extensions/operator_intelligence.py"],
        "related_patterns": ["trust_chain_attack_remote_to_local"],
    },
    # Phase 165 patterns
    {
        "error_type": "agent_context_pruning_loses_initial_discovery",
        "error_message": "Agent re-reads backlog or target file from step 5-6 onward — it forgot which issue to fix",
        "context": "Context pruning strategy 'system+user+last-2-pairs' = messages[:2]+messages[-4:] discards messages[2:3]. Those are the first assistant call (grep for OPEN issues) and first tool result (the matching issue section). By step 5-6 the model no longer knows which issue it was working on and re-reads the same files, triggering a loop. Causes iter 10 failure: 6 consecutive read_files after write+validate step, never reaching git_commit.",
        "solution": "Replace 'last-2-pairs' with 'Pinned+Sliding': PINNED=messages[0:4] (system+user+first_call+first_result), SLIDING=messages[-4:] (last 2 pairs). Apply when len(messages)>8 AND chars>12000. Fallback: shed oldest pair when 6<len<=8. Pinned set preserves task anchor across all steps — model always knows which issue and what file to fix.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 2,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
        "files": ["ai-stack/local-agents/agent_executor.py"],
        "related_patterns": ["agent_executor_synthesis_truncated_at_512", "local_agent_synthesis_truncated"],
    },
    {
        "error_type": "agent_stagnation_same_tool_loop",
        "error_message": "Agent calls read_file or run_command 10+ times with identical result — burns max_tool_calls budget",
        "context": "After context pruning drops a write_file success from context, the model forgets it completed the fix. It calls read_file repeatedly to verify the state it already knows, getting identical output each time. With max_tool_calls=50, this loops for 40+ calls and hits the 3-hour wall-clock timeout. No circuit breaker existed in the old code.",
        "solution": "Add stagnation detection: track (tool_name, result_prefix[:200]) for the last 3 calls in _recent_tools list. If all 3 have the same tool name AND same result prefix (no state change), abort with a degraded 'Stagnation detected' result. Logs warning with tool name and call count. Prevents burning budget on runaway read loops. File: agent_executor.py _execute_with_tools.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
        "files": ["ai-stack/local-agents/agent_executor.py"],
        "related_patterns": ["agent_context_pruning_loses_initial_discovery", "agent_executor_synthesis_truncated_at_512"],
    },
    {
        "error_type": "training_ingest_empty_routing_rules_preserved",
        "error_message": "routing_rules block becomes {} (empty) after every training_ingest run — Phase 158 routing policy lost",
        "context": "training_ingest.py lines 493-495: the `break` at column 12 was inside `if _try_path.exists():` but OUTSIDE the inner isinstance(routing_rules, dict) check. An empty dict {} passes isinstance check → _existing_routing_rules={} → unconditional break fires. On the next run, routing_rules={} is preserved as-is. Each run wiped the routing_rules block inherited from the previous run.",
        "solution": "Change condition from `isinstance(_existing.get('routing_rules'), dict)` to truthy `_existing.get('routing_rules')`. Move `break` INSIDE the success branch so the loop falls through to the JSON path when YAML has empty/missing routing_rules. Both changes required: truthy check prevents {} match, indented break prevents false-positive exit.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 1,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/local-agents/training_ingest.py"],
        "related_patterns": ["cross_model_critique_stale_aidb_url_import"],
    },
    {
        "error_type": "write_file_full_replacement_destroys_file",
        "error_message": "write_file called with only the fix-region snippet — 573 lines destroyed, file reduced to 24 lines",
        "context": "agent_executor BEHAVIORAL CONTRACT (STEP 3) told model to use read_file(start_line=N, end_line=M) to read only the fix region, then call write_file. The model correctly read only 24 lines of training_ingest.py. write_file is FULL-FILE REPLACEMENT — it atomically overwrites the entire file with the provided content. Model had only the snippet in context → wrote only the snippet → 573 lines silently destroyed. Stagnation detection caught the resulting 35-step confusion loop at call 43.",
        "solution": "BEHAVIORAL CONTRACT STEP 3 updated in agent_executor._workflow_contract: (1) read_file MUST be called WITHOUT start_line/end_line when write_file follows — full-file read required. (2) Added invariant note: 'write_file is FULL-FILE REPLACEMENT — writing only the fix region destroys every other line.' (3) General start_line/end_line guidance now explicitly scoped to CONTEXT-ONLY reads with a write_file exception. Recovery: git checkout <file> to restore, then apply fix via Edit tool (surgical, not write_file).",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 1,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/local-agents/agent_executor.py"],
        "related_patterns": ["agent_stagnation_same_tool_loop", "agent_context_pruning_loses_initial_discovery"],
    },
    {
        "error_type": "training_ingest_fixed_tmp_path_concurrent_write_race",
        "error_message": "concurrent training_ingest processes share .tmp path — process B overwrites A's temp before A calls os.replace()",
        "context": "training_ingest.generate_prompt_extensions() wrote via _target.with_suffix('.tmp'). Two concurrent processes (e.g. dispatcher + scheduled ingest) both resolve to the same .tmp path. Process B writes its content, overwriting A's flushed temp. A then calls os.replace(.tmp, target), atomically promoting B's content as if it were A's. Result: routing_rules or dataset_size silently regressed to a stale generation.",
        "solution": "Replace _target.with_suffix('.tmp').write_text() with tempfile.NamedTemporaryFile(dir=_target.parent, delete=False, suffix='.tmp'). NamedTemporaryFile generates a unique path per process (e.g. tmp8x3kp2f2.tmp). os.replace on the unique path is still atomic (same-filesystem rename). Both YAML and JSON fallback paths updated. Pattern: any multi-process writer sharing an atomic-write temp file needs NamedTemporaryFile, not a fixed path.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/local-agents/training_ingest.py"],
        "related_patterns": ["training_ingest_empty_routing_rules_preserved"],
    },
    {
        "error_type": "agent_file_not_found_varied_loop",
        "error_message": "Agent picks an issue referencing a non-existent file, then burns 40+ calls varying find/grep/ls patterns — stagnation ring-buffer never fires",
        "context": "self-improvement loop iter 12: model picked [OPEN] hardware issue first in backlog, tried read_file(.agent/PROJECT-ACCELERATE-PRD.md) → ok=False, then ran varied run_command patterns (find .agent, ls .agent, grep -i acceler) 40+ times. Ring-buffer stagnation tracks last N same-tool-same-result; varied commands prevented match. File returned False 3 times across session but not consecutively. 50 calls exhausted.",
        "solution": "Two fixes: (1) Reclassify non-code-fixable backlog entries from [OPEN] to [DEFERRED] so grep '[OPEN]' only returns code-fixable slice targets. (2) Added _failed_reads dict to agent_executor execute_task: if same read_file path returns ok=False >= 3 times in session, abort with 'File-not-found stagnation' message (FAILED_READ_LIMIT=3). Complementary to ring-buffer guard — ring-buffer catches same-result consecutive loops; failed_reads catches same-target-keeps-failing loops with varied surrounding commands.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 1,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/local-agents/agent_executor.py", ".agent/memory/issues-backlog.md"],
        "related_patterns": ["agent_stagnation_same_tool_loop", "agent_context_pruning_loses_initial_discovery"],
    },
    {
        "error_type": "write_file_token_budget_truncation",
        "error_message": "Model re-reads target file 3 times without writing — stagnation fires; root cause: write_file requires full file regeneration exceeding max_tokens=1200",
        "context": "self-improvement loop iters 13-14: model correctly found target file (scripts/ai/aq-agent-loop, 280 lines, ~3200 tokens as JSON content). Called read_file 3 times on it without writing. Stagnation fired at 3rd read. Root cause: AGENT_TASK_MAX_TOKENS=1200 — writing the full file as write_file JSON would require ~3200+ tokens, truncating the JSON mid-file and producing invalid output. Model sensed this and re-read looking for a minimal section.",
        "solution": "Added edit_file(file_path, old_string, new_string) surgical replacement tool to file_operations.py. Only requires the model to output the strings to change (~50-200 tokens), not the full file content. Handles reading internally, returns {success:False, error: '... file starts with: <snippet>'} so model can self-correct without extra read. Added to _SLIM_TOOLS (7 tools). BEHAVIORAL CONTRACT STEP 3 updated: prefer edit_file over write_file. Only use write_file for new-file creation.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 2,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/local-agents/builtin_tools/file_operations.py", "scripts/ai/aq-agent-loop", "ai-stack/local-agents/agent_executor.py"],
        "related_patterns": ["write_file_full_replacement_destroys_file", "agent_stagnation_same_tool_loop"],
    },
    {
        "error_type": "agent_step_complete_tool_call_as_result",
        "error_message": "agent_step_complete training event response is tool-call JSON not prose synthesis — quality score 0/0.04 < 0.40 floor, 0 training samples",
        "context": "iter 16 completed (model commit 19176f6f) with 13 tool calls. After git_commit succeeded, model called store_memory twice (ok=True both). On 3rd inference it generated another store_memory JSON but hit max_tokens=1200, producing truncated JSON. parse_tool_call_from_llama returned None on malformed JSON, so executor returned it as task.result. The agent_step_complete event response = truncated store_memory JSON. quality_score: coverage=0/15 query terms, is_structured=False (no space after 'function'), score≈0.048 < 0.40 floor → sample rejected.",
        "solution": "Two-part fix: (1) training_ingest: add '\"function\"' and '\"arguments\"' to _STRUCTURED_MARKERS so JSON tool-call blobs score as structured (base 0.50 + length_bonus ≈ 0.80, above 0.40 floor). (2) agent_executor: synthesis guard — if final response starts with '{\"function\"', request 256-token prose synthesis with COMPLETED: prefix. BEHAVIORAL CONTRACT DONE: require 'COMPLETED: <sentence>' prefix explicitly. Prevents model from outputting another tool call instead of prose after workflow complete.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.9,
        "files": ["ai-stack/local-agents/training_ingest.py", "ai-stack/local-agents/agent_executor.py"],
        "related_patterns": ["training_ingest_quality_score_structured"],
    },
    {
        "error_type": "context_sanitizer_unwired_tool_result",
        "error_message": "context_sanitizer (MIC-G Phase 164B) existed but was never called on tool results entering the LLM context window",
        "context": "Phase 164B created ai-stack/security/context_sanitizer.py with sanitize_tool_result() that detects IGNORE/SYSTEM/OVERRIDE prompt-injection patterns. But agent_executor.py had no import or call site. Tool results (file reads, shell output, search results) were injected raw into the model context — MIC-G P7/P8 threat surface unmitigated.",
        "solution": "Added context_sanitizer import to agent_executor.py after build_llama_payload import. Import is best-effort (_CONTEXT_SANITIZER_AVAILABLE flag). Applied sanitize_tool_result(formatted_result, source=tool_name) after format_tool_result() call. Violations logged as WARNING. Non-fatal — continues on any sanitizer error. Commit 8694d6fc.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/local-agents/agent_executor.py", "ai-stack/security/context_sanitizer.py"],
        "related_patterns": ["tool_security_control_blocked"],
    },
    {
        "error_type": "agent_exploration_stagnation_no_edit",
        "error_message": "Local agent reads 12+ files without any edit_file call — over-exploration loop burns 26+ minutes with 0 code changes",
        "context": "Iter 17 original (aq-1781327111): given a 2-edit_file task (fix docstring + argparse help in aq-agent-loop), the model ran 12 reads, 4 run_commands, 0 edits in 1572s (26 min). Stagnation guard (3-same-result) didn't fire because model read different files each time. Root cause: general BEHAVIORAL CONTRACT rule 'Read before writing' caused model to over-explore instead of attempting edit_file first with the text from the issue Action: line.",
        "solution": "Three-part fix: (1) Exploration stagnation guard in agent_executor.py: track _reads_without_edit, inject nudge at 8, hard abort at 12. (2) Re-dispatch iter 17 with targeted prompt including exact old_string/new_string — model completed in 7 steps/520s (edit_file×2 → validate → git_add → git_commit → store_memory×2). (3) Added READ LIMIT rule to BEHAVIORAL CONTRACT: 'At most 4 reads per slice. After 4 reads, STOP reading — call edit_file immediately.' training_ingest: add COMPLETED: to _STRUCTURED_MARKERS so synthesis guard output scores as structured (was 0.239, now 0.665).",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 1,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/local-agents/agent_executor.py", "scripts/ai/aq-agent-loop"],
        "related_patterns": ["agent_step_complete_tool_call_as_result", "write_file_token_budget_truncation"],
    },
    {
        "error_type": "capability_guard_not_wired_route_handler",
        "error_message": "capability_guard.py existed (Phase 164B) but route_handler.py selected remote profiles without guard check — suppressed profiles routed to remote with no failover",
        "context": "Phase 164B created ai-stack/security/capability_guard.py with CapabilityGuard.get_unbound_profile() that returns local-tool-calling if a profile is suppressed. But route_handler.py selected burst_decision['recommended_profile'] directly without consulting the guard. MIC-G §3.2 threat surface unmitigated for remote profile suppression.",
        "solution": "Add _SECURITY_PATH to sys.path in route_handler.py. Lazy-import get_guard. Before remote burst routing: call get_guard().get_unbound_profile(profile). If returned profile != original, set burst_decision=None to fall through to local routing. Non-fatal try/except preserves original behavior if guard errors. Cache-only read (synchronous) so no latency cost. results['capability_guard_failover'] records suppression events. Commit 6a990030.",
        "solution_verified": False,
        "success_count": 0,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.8,
        "files": ["ai-stack/mcp-servers/hybrid-coordinator/core/route_handler.py", "ai-stack/security/capability_guard.py"],
        "related_patterns": ["context_sanitizer_unwired_tool_result"],
    },
    {
        "error_type": "json_embedded_newline_parse_failure",
        "error_message": "parse_tool_call_from_llama returns None — model emitted JSON with literal newlines in string values",
        "context": "Phase 165 iter 19 (aq-1781332710): model output correct edit_file JSON but old_string/new_string spanned multiple Python source lines. Model embedded literal 0x0a chars in the JSON string value instead of \\n escape sequences. json.loads() rejects unescaped control chars in strings → parse returns None → tool never executed → task.result = raw JSON blob. tool_call_count=0 so synthesis guard (gated on tool_call_count > 0) also did not fire.",
        "solution": "Two fixes (commit 87ce2328): (1) tool_registry.py parse_tool_call_from_llama: add _sanitize_json() pre-processor that escapes bare \\n/\\r/\\t inside JSON string regions (state-machine char scanner, skips escaped chars). Called as second attempt in json.JSONDecodeError fallback path. (2) agent_executor.py synthesis guard: remove `tool_call_count > 0` guard — the synthesis safety net now fires on ANY turn where no-tool-call branch produces a {\"function\" response. Testing: embedded-newline JSON parses correctly after fix. aq-qa 112/112.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
        "files": ["ai-stack/local-agents/tool_registry.py", "ai-stack/local-agents/agent_executor.py"],
        "related_patterns": ["agent_exploration_stagnation_no_edit", "behavioral_contract_read_limit"],
    },
    {
        "error_type": "ai_coordination_os_not_imported",
        "error_message": "run_opencode_handler crashes with NameError: name 'os' is not defined",
        "context": "ai_coordination.py run_opencode_handler used os.getenv() and {**os.environ} at lines 301-307 but 'import os' was absent at module level. Bug masked by early-return 'if not opencode_bin: return error' — when opencode binary is absent the code never reaches the os.* calls. Fails only on machines with opencode in PATH.",
        "solution": "Add 'import os' to top-level imports in ai_coordination.py (commit 2c7850ea). Pattern: functions with conditional early-returns may hide missing imports — verify imports for all code paths, not just the happy path.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/local-agents/builtin_tools/ai_coordination.py"],
        "related_patterns": ["loopback_prefix_gap_causes_401"],
    },
    {
        "error_type": "ai_coordination_tool_stub_hardcoded_error",
        "error_message": "query_context tool always returns 'Context memory integration not yet implemented' — tool registered but never wired",
        "context": "query_context_handler in ai_coordination.py (lines 177-181) returned a hardcoded failure dict. The tool was registered in the tool catalog and presented to agents via progressive disclosure, but calling it always failed. Pattern applies to any handler that ships as a stub — the tool appears available but silently fails every time.",
        "solution": "Wire query_context_handler to POST /memory/recall with memory_types=['episodic','semantic'] and limit=max_results (commit 2c7850ea). General rule: search for 'not yet implemented' strings in ai_coordination.py before shipping. All registered tools must make real HTTP calls or raise, never return silent stub errors.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/local-agents/builtin_tools/ai_coordination.py"],
        "related_patterns": ["ai_coordination_os_not_imported", "delegate_to_remote_wrong_endpoint"],
    },
    {
        "error_type": "delegate_to_remote_wrong_endpoint",
        "error_message": "delegate_to_remote tool calls POST /query (RAG search) returning keyword results instead of agent output",
        "context": "delegate_to_remote_handler in ai_coordination.py posted to /query with {query, agent_type, context}. /query is the AIDB hybrid search endpoint — it returns ranked document results, not agent task output. Tool returned 200 OK so appeared to succeed, but the 'response' field contained search results not agent synthesis.",
        "solution": "Point delegate_to_remote_handler to POST /control/ai-coordinator/delegate with {task, agent, priority} (commit 2c7850ea). Timeout raised 30s→60s for delegation round-trip. Response extraction: data.get('response', data.get('result', '')).",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/local-agents/builtin_tools/ai_coordination.py"],
        "related_patterns": ["ai_coordination_tool_stub_hardcoded_error", "loopback_prefix_gap_causes_401"],
    },
    {
        "error_type": "loopback_prefix_gap_causes_401",
        "error_message": "Local agent tool returns 401 unauthorized from 127.0.0.1 — LOOPBACK_AGENT_PREFIXES missing /control/<path>/",
        "context": "LOOPBACK_AGENT_PREFIXES in middleware/auth.py lists path prefixes that bypass API key auth for 127.0.0.1 requests. /control/prsi/ was absent — get_prsi_pending and prsi_orchestrate returned 401. Pattern: any new /control/* coordinator route added for local agents must also have its prefix added to LOOPBACK_AGENT_PREFIXES.",
        "solution": "Add the missing prefix to LOOPBACK_AGENT_PREFIXES tuple in auth.py (commit 2c7850ea). Verify: curl -sv http://127.0.0.1:8003/control/<path> should return X-Harness-Auth-Mode: loopback-agent header. Requires nixos-rebuild since coordinator runs from Nix store.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/mcp-servers/hybrid-coordinator/middleware/auth.py"],
        "related_patterns": ["ai_coordination_os_not_imported"],
    },
    {
        "error_type": "prsi_queue_bare_list_format",
        "error_message": "GET /control/prsi/pending returns internal_error 500 — queue file is a JSON array not dict",
        "context": "prsi_handlers.py handle_prsi_pending read action-queue.json then called queue.get('actions',[]) assuming a dict. The actual file is a plain JSON array. list.get() raises AttributeError which is caught by except Exception → returns _error_payload('internal_error', exc) with 500. Auth was also broken (see loopback_prefix_gap_causes_401) so this bug was masked until auth was fixed.",
        "solution": "Check isinstance(queue, list) before calling .get(): if isinstance(queue, list): all_actions = queue else: all_actions = queue.get('actions', []) (commit df1480f6). Pattern: queue files written by different services may use list or dict schema — always guard .get() calls on loaded JSON.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/mcp-servers/hybrid-coordinator/workflow/prsi_handlers.py"],
        "related_patterns": ["loopback_prefix_gap_causes_401"],
    },
    {
        "error_type": "training_ingest_agent_loop_gap",
        "error_message": "training_ingest adds 0 samples despite active agent tasks — local_inference events not emitted by aq-agent-loop",
        "context": "training_ingest.py reads hybrid-events.jsonl for local_inference events to build (query→response) training pairs. The local_inference event is emitted by ai_coordinator_handlers.py handle_ai_coordinator_delegate — but only when the request routes through the coordinator delegate path. aq-agent-loop calls llama.cpp directly at port 8080, bypassing the coordinator entirely. Phase E agent_complete events go to agent-run-events.jsonl (different file). Result: all aq-agent-loop tasks produce zero training signal.",
        "solution": "Emit local_inference event to hybrid-events.jsonl from aq-agent-loop after successful task completion (commit Phase 171). Use asyncio.to_thread to write without blocking. Event schema: {event_type, timestamp, query (task_text[:4000]), response (result[:4000]), model, latency_ms, tool_calls, source='aq-agent-loop'}.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["scripts/ai/aq-agent-loop", "ai-stack/local-agents/training_ingest.py"],
        "related_patterns": ["training_ingest_quality_score_too_harsh"],
    },
    # ── Phase 172 patterns ────────────────────────────────────────────────────
    {
        "error_type": "thinking_tokens_fill_budget_without_cap",
        "error_message": "LLM response content is empty — only reasoning_content present despite enable_thinking=True",
        "context": "Qwen3-35B with enable_thinking=True and no thinking_budget: model fills all max_tokens with reasoning_content tokens, leaving content field empty. chat_template_kwargs top-level is silently ignored; must be in the nested kwargs dict.",
        "solution": "Use thinking_budget to cap the thinking phase: chat_template_kwargs={\"enable_thinking\": True, \"thinking_budget\": N}. N tokens are reserved for thinking; remaining max_tokens-N are used for content. Profiles: research=100tok, deep_reasoning=150tok. Never use enable_thinking=True without thinking_budget on Renoir APU (1 tok/s). See llm_config.py TASK_PROFILES.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/mcp-servers/shared/llm_config.py"],
        "related_patterns": ["role_silent_drop", "frequency_penalty_truncates_json"],
    },
    {
        "error_type": "task_type_not_threading_to_build_llama_payload",
        "error_message": "Task profile (research/deep_reasoning) selected but payload shows enable_thinking=False — task_type not reaching build_llama_payload()",
        "context": "build_llama_payload() requires task_type= kwarg to activate a profile. Callers that pass temperature= explicitly will OVERRIDE the profile temperature even when task_type is set. Callers that build inline dicts bypass the SSOT entirely.",
        "solution": "Three-layer threading: (1) Task.task_type field set at task creation; (2) _call_llama(task_type=task.task_type) at executor layer; (3) build_llama_payload(task_type=task_type) at payload layer. Only pass explicit temperature= when the caller explicitly set AGENT_TEMPERATURE env var — otherwise let the profile drive it.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": [
            "ai-stack/mcp-servers/shared/llm_config.py",
            "ai-stack/local-agents/agent_executor.py",
            "ai-stack/agents/runtimes/local_agent_runtime.py",
            "scripts/ai/aq-agent-loop",
        ],
        "related_patterns": ["thinking_tokens_fill_budget_without_cap"],
    },
    {
        "error_type": "prsi_queue_empty_needs_sync",
        "error_message": "PRSI agent cycle returns 'queue is empty' — prsi_orchestrate execute produces no results",
        "context": "PRSI action-queue.json starts empty or has no pending_approval actions. The autonomous agent cycle (prsi-orchestrator.py agent) reads the queue but cannot approve/execute what isn't there. sync must run first to populate from aq-report structured_actions.",
        "solution": "Always run sync before agent cycle: python3 scripts/automation/prsi-orchestrator.py sync --since 1d. If queue is still empty after sync, aq-report found no degraded metrics — run with --since 7d or check that aq-report returns structured_actions. The agent cycle includes this in the OBSERVE phase instructions.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.9,
        "files": ["scripts/automation/prsi-orchestrator.py", "scripts/ai/aq-report"],
        "related_patterns": ["prsi_queue_bare_list_format"],
    },
    {
        "error_type": "agent_task_type_not_in_task_dataclass",
        "error_message": "Task(task_type='research') raises TypeError — task_type is not a valid field",
        "context": "The Task dataclass in agent_executor.py did not have task_type field before Phase 172. Callers trying to pass task_type= get TypeError. Also: aq-agent-loop before Phase 172 had no --task-type arg.",
        "solution": "Phase 172 added Task.task_type: Optional[str] = None to agent_executor.py and --task-type arg to aq-agent-loop. If TypeError appears, the running coordinator is using the pre-rebuild Nix store copy of agent_executor.py. Rebuild required for coordinator-side activation. aq-agent-loop reads live repo and activates immediately.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
        "files": ["ai-stack/local-agents/agent_executor.py", "scripts/ai/aq-agent-loop"],
        "related_patterns": ["task_type_not_threading_to_build_llama_payload"],
    },
    {
        "error_type": "aq_chat_fast_path_no_training_events",
        "error_message": "local_inference event count stays at 1 despite many aq-chat sessions — fast-path turns emit zero training data",
        "context": "aq-chat has two execution paths: (1) coordinator delegate (local-tool-calling profile, 8003 → 8085) which emits local_inference via ai_coordinator_handlers.py Phase 110.1; (2) fast-path (continue-local profile, direct to switchboard 8085) which bypasses the coordinator entirely. The fast-path never emitted local_inference events. The _write_feedback_turn placeholder at line 642 was a no-op. Result: 69k events in hybrid-events.jsonl but only 1 local_inference — training dataset starved.",
        "solution": "Phase 173: Added _emit_local_inference_event() async method to AQChat. Called via asyncio.create_task() after _record_and_render_assistant_response in _stream_fast_path when full_response is non-empty. Also added stream_options:{include_usage:True} to _build_fast_path_payload() to capture tok_in/tok_out from final SSE chunk. File: scripts/ai/aq-chat.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.97,
        "files": ["scripts/ai/aq-chat"],
        "related_patterns": ["training_ingest_quality_score_structured_outputs"],
    },
    {
        "error_type": "cache_hit_rate_low_missing_cache_prompt",
        "error_message": "cache_hit_below_threshold: 17.2 < 50.0 — PRSI PRISM degradation signal. KV cache never reused between turns.",
        "context": "build_llama_payload() in llm_config.py did not include cache_prompt:True. llama.cpp only caches the KV state when explicitly asked via cache_prompt. Without it, every request computes the full prompt from scratch — multi-turn agent sessions and chat with fixed system prompts get 0 cache reuse, so cache_hit_rate stays near 0. PRSI sync reported degradation at 17.2%.",
        "solution": "Phase 173: Added cache_prompt:True to base payload dict in build_llama_payload(). This applies to all local inference calls (agents, aq-chat, coordinator). Callers can override via **extra(cache_prompt=False) if needed. File: ai-stack/mcp-servers/shared/llm_config.py.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
        "files": ["ai-stack/mcp-servers/shared/llm_config.py"],
        "related_patterns": ["aq_chat_fast_path_no_training_events"],
    },
    {
        "error_type": "agent_observation_loop_no_stagnation_guard",
        "error_message": "Agent called get_hint + query_aidb + get_prsi_pending 3 times each without progress — hit max_calls without synthesizing",
        "context": "The stagnation guard in agent_executor.py only detected: (1) same tool with same result N consecutive times; (2) read_file without edit_file; (3) validate_before_commit without git_commit. It did NOT detect alternating harness query calls (get_hint → query_aidb → get_prsi_pending → get_hint → ...) that never transition to action. The audit agent in Phase 173 exhausted 12 max_calls in this loop without storing findings or taking action.",
        "solution": "Phase 173: Added observation stagnation guard to agent_executor.py. Tracks _observations_without_action counter: incremented by get_hint/query_aidb/get_prsi_pending/get_working_memory/etc.; reset by store_memory/run_command/run_harness_cli/edit_file/write_file/git_commit. Soft nudge at 6 (OBSERVATION STALL message injected). Hard abort at 10 (returns stagnation_msg). File: ai-stack/local-agents/agent_executor.py.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.96,
        "files": ["ai-stack/local-agents/agent_executor.py"],
        "related_patterns": ["agent_task_type_not_in_task_dataclass"],
    },
    {
        "error_type": "query_aidb_wrong_endpoint",
        "error_message": "query_aidb tool calls coordinator /search/tree — 404 every call, agents never reach institutional knowledge",
        "context": "ai_coordination.py query_aidb_handler called HYBRID_COORDINATOR_URL/search/tree (non-existent endpoint). This silently returned 404 for every agent AIDB lookup since Phase 162. All 63+ seeded fix patterns were unreachable by aq-agent-loop dispatched agents.",
        "solution": "Phase 174: change query_aidb_handler to call AIDB_URL/vector/search with collection='error-solutions' default and expose collection parameter. AIDB_URL=http://127.0.0.1:8002. Coordinator does NOT proxy AIDB search — must call AIDB directly. File: ai-stack/local-agents/builtin_tools/ai_coordination.py query_aidb_handler.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.99,
        "files": ["ai-stack/local-agents/builtin_tools/ai_coordination.py"],
        "related_patterns": ["store_memory_placeholder", "collective_memory_search_wrong_endpoint"],
    },
    {
        "error_type": "fast_path_context_blindness",
        "error_message": "aq-chat fast-path (continue-local profile) bypasses coordinator semantic tooling — no hints, no AIDB enrichment for conversational turns",
        "context": "aq-chat _stream_fast_path POSTs directly to switchboard, bypassing ai_coordinator_handlers.py _inject_semantic_tooling entirely. Before Phase 174, conversational turns (is_conversational=True) never received harness hints or AIDB-derived context — model answered from training data alone even when relevant patterns existed in the seeded RAG collections.",
        "solution": "Phase 174: add _fetch_fast_path_hints(prompt) method to aq-chat. Call it in _stream_fast_path after routing event fire-and-forget, before _build_fast_path_payload. POST to coordinator /hints?q=<query>&limit=2 with 2.0s timeout. Inject returned snippets into first system message. Returns empty string on any failure — never blocks the turn. File: scripts/ai/aq-chat.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.97,
        "files": ["scripts/ai/aq-chat"],
        "related_patterns": ["aq_chat_fast_path_no_training_events"],
    },
    {
        "error_type": "memory_recall_gate_too_restrictive",
        "error_message": "coordinator memory recall only fires for continuation queries — local interactive sessions never get prior-work context",
        "context": "_should_prioritize_memory_recall() is keyword-heuristic only. Most aq-chat local-tool-calling turns are not classified as continuation queries (they lack 'previous'/'last run'/etc. vocabulary) so memory_recall_priority=False. Local Qwen3 model has no session state — it needs prior context injection on every coordinator-path turn to ground answers in current work.",
        "solution": "Phase 174: after intent classification in handle_query, check _intent_result.get('profile'). If profile in {'local','local-tool-calling','local-agent'} and not already True, set memory_recall_priority=True unconditionally. This fires the _recall_memory(query, limit=3, retrieval_mode='hybrid') path with 5s timeout for all local interactive coordinator-path turns. File: ai-stack/mcp-servers/hybrid-coordinator/http_server_impl.py ~line 2164.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
        "files": ["ai-stack/mcp-servers/hybrid-coordinator/http_server_impl.py"],
        "related_patterns": ["query_aidb_wrong_endpoint"],
    },
    {
        "error_type": "aidb_qdrant_two_store_architecture",
        "error_message": "query_aidb calls AIDB /vector/search but gets MCP registry entries instead of harness fix patterns — wrong vector store",
        "context": "AIDB (port 8002, pgvector) and Qdrant (port 6333) are two separate vector stores. seed-rag-knowledge.py seeds harness patterns (error-solutions, skills-patterns, best-practices, etc.) directly into Qdrant. AIDB pgvector holds document chunks and MCP registry entries. Routing query_aidb to AIDB /vector/search returns wrong content even when the collection name is accepted. Additionally AIDB query_validator.py ALLOWED_COLLECTIONS originally listed only stale names (nixos_docs, solved_issues, etc.) that don't exist in Qdrant, so all 14 real harness collections returned HTTP 400. ralph-wiggum/orchestrator.py also queried 'solved_issues' (a PostgreSQL table, not a Qdrant collection).",
        "solution": "Phase 175B: add _QDRANT_COLLECTIONS frozenset listing all 14 harness-seeded collection names. In query_aidb_handler, route ALL harness collections directly to _query_qdrant_direct() as the PRIMARY path — embed via llama-embed (port 8081) then search Qdrant (port 6333). AIDB pgvector is bypassed entirely for these collections. Also expand AIDB query_validator.py ALLOWED_COLLECTIONS (rebuild required). Fix ralph-wiggum to use 'error-solutions' not 'solved_issues' (rebuild required). The two-store split is permanent: Qdrant = harness patterns, AIDB pgvector = document chunks.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.99,
        "files": [
            "ai-stack/local-agents/builtin_tools/ai_coordination.py",
            "ai-stack/mcp-servers/aidb/query_validator.py",
            "ai-stack/mcp-servers/ralph-wiggum/orchestrator.py",
        ],
        "related_patterns": ["query_aidb_wrong_endpoint", "aidb_last_accessed_unknown_parameter"],
    },
    # ── Phase 177 patterns ────────────────────────────────────────────────────
    {
        "error_type": "tool_failure_stagnation_loop",
        "error_message": "Agent loops harness_health(fail)→store_memory(ok)→harness_health(fail) for 74 minutes — observation stagnation guard evaded",
        "context": "Observation stagnation guard (Phase 173) tracks _OBSERVATION_ACTION_TOOLS. store_memory is in ACTION_TOOLS, so every store_memory call resets the counter. A loop of harness_health(fail)→store_memory(ok)→harness_health(fail)... never triggers stagnation because store_memory always 'succeeds'. The same-tool-result guard only fires when N consecutive calls to the SAME tool return the SAME result — but store_memory always queues successfully (status:queued), so it resets the failure streak for harness_health.",
        "solution": "Phase 177: Add per-tool failure stagnation guard to agent_executor.py. State: _tool_failure_counts: dict = {} (tool_name → int), _TOOL_FAILURE_HARD_LIMIT = 5. After any tool result with success=False or exit_code≠0 or error≠None, increment count. If count >= 5, inject stagnation_msg and return. This fires regardless of intervening successful tool calls. The guard is reset per-dispatch (initialized at task start). File: ai-stack/local-agents/agent_executor.py. Root cause of 74-min loop: harness_health failed repeatedly because aq-qa ran from Nix store path where REPO_ROOT derivation failed silently.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 1,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.97,
        "files": ["ai-stack/local-agents/agent_executor.py"],
        "related_patterns": ["agent_observation_loop_no_stagnation_guard", "nix_store_erofs_script_path"],
    },
    {
        "error_type": "mlfq_thermal_shutdown_blocks_background",
        "error_message": "/qa/check returns 'workload rejected by scheduler admission control' — thermal_tier: shutdown blocks level-1 background tasks",
        "context": "MLFQ scheduler (mlfq_scheduler.py) _admit_snapshot() checks: if level == 1 and self._thermal_tier == 'shutdown': return False. The /qa/check handler submits with task_class='background' (level 1). IPM (inference_param_manager.py) polls sysfs hwmon and sets thermal_tier='shutdown' when CPU >= 88°C (THERMAL_SHUTDOWN_C). Renoir APU reaches 94°C during llama.cpp inference. The rejection is CORRECT — it prevents adding CPU load during thermal emergencies. The harness_health tool will appear broken whenever inference is active, even after the REPO_ROOT fix.",
        "solution": "This is expected behavior. To test harness_health: wait for inference to complete and CPU to cool below 88°C. Alternatively run aq-qa directly: REPO_ROOT=/home/hyperd/Documents/NixOS-Dev-Quick-Deploy scripts/ai/aq-qa 0 --machine (bypasses coordinator+MLFQ entirely). The REPO_ROOT fix in mcp_handlers.py (Phase 177, commit 6ab509c0) IS needed for when CPU is cool — without it aq-qa emits empty stdout from Nix store path. Do not attempt to change task_class to 'interactive' to bypass thermal protection — aq-qa runs subprocess and adds CPU load.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.99,
        "files": [
            "ai-stack/mcp-servers/hybrid-coordinator/mlfq_scheduler.py",
            "ai-stack/mcp-servers/hybrid-coordinator/inference_param_manager.py",
            "ai-stack/mcp-servers/hybrid-coordinator/extensions/mcp_handlers.py",
        ],
        "related_patterns": ["tool_failure_stagnation_loop"],
    },
    {
        "error_type": "agent_tool_not_registered",
        "error_message": "Tool 'github_search_code' not found in registry / tool not available",
        "context": "aq-agent-loop agent asks for github_search_code, run_tests, check_test_coverage, web_research_fetch, or delegate_to_aider but gets 'tool not found' — tools exist in builtin_tools/ but were not registered",
        "solution": "Phase 178 fix: add try/except ImportError guard blocks in build_registry() in scripts/ai/aq-agent-loop to register: code_execution (register_code_execution_tools), github_tools (register_github_tools), testing_tools (register_testing_tools). Also add web_research_fetch_handler and delegate_to_aider_handler to ai_coordination.py and register them in register_ai_coordination_tools() (count: 17). The tools exist at ai-stack/local-agents/builtin_tools/{github_tools,testing_tools,code_execution}.py.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.99,
        "files": [
            "scripts/ai/aq-agent-loop",
            "ai-stack/local-agents/builtin_tools/ai_coordination.py",
            "ai-stack/local-agents/builtin_tools/github_tools.py",
            "ai-stack/local-agents/builtin_tools/testing_tools.py",
        ],
        "related_patterns": ["aider_wrapper_integration", "web_research_loopback_prefix"],
    },
    {
        "error_type": "web_research_loopback_prefix_missing",
        "error_message": "POST /research/web/fetch returns 401 Unauthorized from loopback agent",
        "context": "web_research_fetch tool in ai_coordination.py posts to http://127.0.0.1:8003/research/web/fetch. If /research/ is not in LOOPBACK_AGENT_PREFIXES in middleware/auth.py, loopback agents get 401 even though they are local.",
        "solution": "Phase 178 fix: add '/research/' to LOOPBACK_AGENT_PREFIXES tuple in ai-stack/mcp-servers/hybrid-coordinator/middleware/auth.py. Requires nixos-rebuild to take effect (middleware is loaded at coordinator startup). The entry was added at line 116 with comment '# Phase 178: web_research_fetch tool — agents fetch live URLs'.",
        "solution_verified": False,
        "success_count": 0,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.90,
        "files": [
            "ai-stack/mcp-servers/hybrid-coordinator/middleware/auth.py",
            "ai-stack/local-agents/builtin_tools/ai_coordination.py",
        ],
        "related_patterns": ["agent_tool_not_registered"],
    },
    # ── Phase 179-182 patterns ────────────────────────────────────────────────
    {
        "error_type": "frequency_penalty_truncates_dense_json",
        "error_message": "Local model stops generating mid-JSON at ~59-61 lines — early EOS despite max_tokens not reached",
        "context": "frequency_penalty in llama.cpp applies a CUMULATIVE penalty proportional to each token's total occurrence count in the entire context. In dense JSON schemas where '\"' appears 300+ times, the logit penalty reaches 0.05 × 300 = 15.0, making '\"' effectively unprintable (logit near -inf) → early EOS. Tool call outputs, structured JSON, and Python code all suffer. The flaw: frequency_penalty is designed for prose diversity, not structured output.",
        "solution": "Set frequency_penalty=0.0 in ALL local inference payloads (build_llama_payload in llm_config.py). Loop protection is already provided by repeat_penalty + repeat_last_n (sliding window of 64 tokens, not cumulative). These are independent mechanisms. Apply to every call site. File: ai-stack/mcp-servers/shared/llm_config.py build_llama_payload() base dict.",
        "solution_verified": True,
        "success_count": 3,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/mcp-servers/shared/llm_config.py", "scripts/ai/lib/dispatch.py"],
        "related_patterns": ["thinking_tokens_fill_budget_without_cap", "agent_executor_synthesis_truncated_at_512"],
    },
    {
        "error_type": "switchboard_forces_stream_true",
        "error_message": "stream:false request to switchboard returns 2-chunk SSE (no usage, no [DONE]) instead of JSON",
        "context": "switchboard.py lines 2598-2607 override stream:false → stream:true for ALL local chat/completions. But is_stream = payload.get('stream') is True evaluates BEFORE the override (line 2609), so httpx uses the non-streaming code path → reads the streaming body as a single string → truncated 2-chunk SSE (no usage, no [DONE]). Explicit stream:true from caller produces full 5-chunk SSE including usage. This caused all coordinator delegate calls to get partial responses.",
        "solution": "Always pass stream:true explicitly when calling local switchboard endpoints from the coordinator delegate path. Add stream_options:{include_usage:True} to delegate payload. In _post_delegate(), set stream:true explicitly before the request. File: ai-stack/mcp-servers/hybrid-coordinator/core/route_handler.py. Also ensure _parse_sse_response_body() handles all 3 SSE parse sites.",
        "solution_verified": True,
        "success_count": 2,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.98,
        "files": ["ai-stack/switchboard/switchboard.py", "ai-stack/mcp-servers/hybrid-coordinator/core/route_handler.py"],
        "related_patterns": ["frequency_penalty_truncates_dense_json"],
    },
    {
        "error_type": "retry_with_backoff_infinite_loop",
        "error_message": "Coordinator delegate handler hangs forever on 402 Payment Required or 429 Too Many Requests response",
        "context": "shared/retry_backoff.py original implementation made RECURSIVE 'return await retry_with_backoff(...)' calls on 402/429+Retry-After responses, resetting attempt counter to 0 each recursion → infinite loop. Any remote 402 (Payment Required) with Retry-After header caused the coordinator delegate handler to hang. 429 with Retry-After had same issue.",
        "solution": "Replace recursion with 'continue' statements on the existing 'for attempt' loop. Remove 402 from retry-eligible codes (Payment Required is not transient — it means the account has no credits). 429 retries continue on the loop. File: ai-stack/mcp-servers/shared/retry_backoff.py.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/mcp-servers/shared/retry_backoff.py"],
        "related_patterns": ["delegate_to_remote_wrong_endpoint"],
    },
    {
        "error_type": "telemetry_rotation_stale_checkpoint",
        "error_message": "continuous_learning shows 0 patterns per batch indefinitely after log rotation",
        "context": "continuous_learning.py _process_telemetry_file() had no rotation detection. After log rotation, checkpoint pos > file size → f.seek(past_EOF) → readline() returns empty → 0 patterns per batch forever. The checkpoint file (continuous_learning_checkpoint.json) stores byte offset into the telemetry JSONL. After rotation, the new file starts at offset 0 but checkpoint still points to the old offset.",
        "solution": "Add os.path.getsize() check before seek: if checkpoint_pos > file_size, reset to 0 (rotation detected). File: extensions/continuous_learning.py _process_telemetry_file().",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["extensions/continuous_learning.py"],
        "related_patterns": ["training_ingest_empty_routing_rules_preserved"],
    },
    {
        "error_type": "store_agent_memory_queued_not_stored",
        "error_message": "Memory write counting shows stored=0 despite many store_agent_memory calls",
        "context": "memory_manager.store_agent_memory() is fire-and-forget (async background task via asyncio.create_task). Returns {'status': 'queued'}, NOT {'status': 'stored'}. Any code counting memory writes by checking 'status in {\"stored\", \"skipped\"}' will get stored=0. Also affects memory_service.py fallback path.",
        "solution": "Add 'queued' to the accepted status set wherever memory write confirmations are counted: 'status in {\"stored\", \"skipped\", \"queued\"}'. File: ai-stack/mcp-servers/hybrid-coordinator/memory_service.py and http_server_impl.py fallback.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/mcp-servers/hybrid-coordinator/memory_service.py", "ai-stack/mcp-servers/hybrid-coordinator/http_server_impl.py"],
        "related_patterns": ["ai_coordination_tool_stub_hardcoded_error"],
    },
    {
        "error_type": "apparmor_c_mode_parse_failure",
        "error_message": "apparmor_parser aborts with 'syntax error, unexpected TOK_ID' — profile reload silently fails",
        "context": "'c' is NOT a valid AppArmor profile file mode keyword — it's only an internal kernel audit mask. Using 'rwkc' causes apparmor_parser to abort with syntax error. The reload silently fails, leaving the old (wrong) profile active. File creation is covered by 'w'. The correct SQLite rule is 'rwk' (read+write+lock).",
        "solution": "Use 'rwk' not 'rwkc' for SQLite paths. Always verify profile loads after rebuild: check 'journalctl -u apparmor.service' for 'syntax error' lines. If you see 'Replacement succeeded' in the log, the profile loaded correctly.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["nix/modules/services/apparmor-profiles.nix"],
        "related_patterns": ["apparmor_sqlite_needs_k_lock"],
    },
    {
        "error_type": "apparmor_sqlite_needs_k_lock",
        "error_message": "sqlite3.connect() raises OperationalError: unable to open database — DENIED in apparmor audit log",
        "context": "Any SQLite DB path in an AppArmor profile needs 'k' (file_lock) in addition to 'rw'. Without 'k', sqlite3.connect() → CREATE TABLE → file lock fails with DENIED (audit log shows apparmor='DENIED' operation='file_lock'). This makes _can_open_writable_db() return False and cascades to wrong fallback paths. Pattern: all .db files accessed by sandboxed services need 'rwk' not just 'rw'.",
        "solution": "Add 'k' to file mode on all SQLite paths in AppArmor profiles. Pattern: '/path/to/*.db rwk'. Run rebuild and verify: journalctl -u apparmor.service | grep 'Replacement succeeded'.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["nix/modules/services/apparmor-profiles.nix"],
        "related_patterns": ["apparmor_c_mode_parse_failure", "apparmor_service_tmp_directory_access"],
    },
    {
        "error_type": "no_new_privs_blocks_apparmor_transitions",
        "error_message": "AppArmor Ux/Px/Cx transition returns EPERM (errno 1) — subprocess refuses to exec with new profile",
        "context": "NoNewPrivileges=true in a systemd unit causes ALL AppArmor profile transitions (Ux, Px, Cx) to return EPERM before AppArmor fires. The only working mode is 'ix' (inherit parent profile). Error surfaces as EPERM (errno 1), NOT EACCES (errno 13). This is often misdiagnosed as an AppArmor rule missing. Applies to ANY service with NoNewPrivileges=true that spawns subprocesses.",
        "solution": "Change Ux → ix for all exec rules in units with NoNewPrivileges=true. Add explicit 'ix' rules for each subprocess binary. If the subprocess needs a separate profile, remove NoNewPrivileges from the parent unit. Check: 'systemctl cat <service> | grep NoNewPrivileges'.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["nix/modules/services/apparmor-profiles.nix", "nix/modules/services/mcp-servers.nix"],
        "related_patterns": ["apparmor_c_mode_parse_failure", "apparmor_sqlite_needs_k_lock"],
    },
    {
        "error_type": "apparmor_service_tmp_directory_access",
        "error_message": "Service mkdir('/tmp/workflow-templates') fails EPERM despite /tmp/*.db rwk rule in AppArmor profile",
        "context": "AppArmor rule '/tmp/*.db rwk' covers files matching that glob — NOT directory creation under /tmp. mkdir() is blocked even if file read/write is allowed. Pattern: directory creation needs explicit AppArmor 'rw' on the parent path + the directory itself. Surfaces as EPERM on any FastAPI/Python service with module-level init creating directories.",
        "solution": "Redirect service paths to /var/lib/<service>/ (already in ReadWritePaths + AppArmor rwk rules) rather than /tmp subdirs. If /tmp is required, add explicit rule: '/tmp/<dirname>/ rw' (with trailing slash for directory). Avoid /tmp for service state — it's volatile and harder to AppArmor-sandbox correctly.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
        "files": ["nix/modules/services/apparmor-profiles.nix"],
        "related_patterns": ["no_new_privs_blocks_apparmor_transitions", "apparmor_sqlite_needs_k_lock"],
    },
    {
        "error_type": "nix_nonhyperd_service_3layer_failure",
        "error_message": "Service running as non-hyperd user fails to access scripts under /home/hyperd/ — 3 distinct error layers",
        "context": "Services running as non-hyperd users (ai-hybrid etc.) hitting scripts under /home/hyperd/ fail in three distinct layers: (1) bare serviceConfig → missing ProtectHome → CHDIR status=200/FAILURE; (2) ProtectHome='read-only' + shebang → noexec mount → EXEC status=203/EXEC; (3) repoSource Nix store copy (mode 700, owner hyperd) → DAC blocks non-hyperd read → [Errno 13] Permission denied.",
        "solution": "Three-part fix for all layers: (1) commonServiceConfig already sets ProtectHome; (2) use explicit Nix store interpreter path (python3 in Nix store) not shebang; (3) use '${toString repoSource}' (world-readable Nix store copy) not /home/hyperd/ path, plus 'REPO_ROOT=${mcp.repoPath}' env var for runtime repo access. Child subprocesses inherit env and MUST also check os.environ['REPO_ROOT'] — __file__ always resolves to Nix store. Documented in nixos-system SKILL.md §3.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["nix/modules/services/mcp-servers.nix", ".agent/skills/nixos-system/SKILL.md"],
        "related_patterns": ["nix_store_immutability", "coordinator_protecthome_blocks_attention_queue_writes"],
    },
    {
        "error_type": "aidb_allowed_collections_stale",
        "error_message": "AIDB /vector/search returns HTTP 400 'Unknown collection' for all 14 Qdrant collections",
        "context": "aidb/query_validator.py ALLOWED_COLLECTIONS had 6 stale names (nixos_docs, solved_issues, skill_embeddings, telemetry_patterns, system_registry, tool_schemas) — NONE exist in Qdrant. All 14 real Qdrant collections (error-solutions, skills-patterns, best-practices, codebase-context, etc.) returned HTTP 400. Every query_aidb agent call and every ralph-wiggum AIDB context fetch silently failed. Old advice 'use solved_issues' in documentation is WRONG — use 'error-solutions'.",
        "solution": "Phase 175B: expand ALLOWED_COLLECTIONS in query_validator.py to real collection names (requires rebuild for AIDB service). Fix query_aidb_handler to detect 400 'Unknown collection' → fall back to embed-via-llama-embed(8081) + Qdrant-direct(6333). Fix ralph-wiggum collection='solved_issues' → 'error-solutions'. Verify collection names: curl http://127.0.0.1:6333/collections | python3 -c \"import json,sys; [print(c['name']) for c in json.load(sys.stdin)['result']['collections']]\".",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/mcp-servers/aidb/query_validator.py", "ai-stack/mcp-servers/ralph-wiggum/orchestrator.py", "ai-stack/local-agents/builtin_tools/ai_coordination.py"],
        "related_patterns": ["aidb_qdrant_two_store_architecture", "local_agent_wrong_qdrant_collection_returns_noise"],
    },
    {
        "error_type": "aidb_client_stale_endpoints",
        "error_message": "ralph-wiggum aidb_context_fetch_failed 404 spam → agent_timeout → circuit-breaker trips",
        "context": "shared/hybrid_client.py had three stale /aidb/ URL prefixes: vector_search→/aidb/search (correct: /vector/search), store_interaction→/aidb/interactions (correct: /history/record), health_check→/aidb/health (correct: /health). Also default collection='documents' not in ALLOWED_COLLECTIONS — use 'error-solutions' or another real collection. These caused 404 on every AIDB call from ralph-wiggum.",
        "solution": "Fix hybrid_client.py endpoint paths: /aidb/search → /vector/search, /aidb/interactions → /history/record, /aidb/health → /health. Default collection → 'error-solutions'. Pattern: search for '/aidb/' refs in shared/hybrid_client.py when adding new AIDB endpoints.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/mcp-servers/shared/hybrid_client.py"],
        "related_patterns": ["aidb_allowed_collections_stale", "aidb_qdrant_two_store_architecture"],
    },
    {
        "error_type": "logger_undefined_missing_import",
        "error_message": "NameError: name 'logger' is not defined in local_agent_runtime.py lines 889/893",
        "context": "local_agent_runtime.py calls logger.warning() and logger.info() in the switchboard handshake retry path, but 'import logging' and 'logger = logging.getLogger(__name__)' were never added. The code path is only reached when the switchboard returns a non-200 on initial connect, which happens post-rebuild when llama.cpp hasn't finished loading. The bug was masked because pre-rebuild the retry path was rarely hit; post-rebuild it fires on every aq-chat startup.",
        "solution": "Add 'import logging' to stdlib imports block and 'logger = logging.getLogger(__name__)' after the httpx import at module level. File: ai-stack/agents/runtimes/local_agent_runtime.py (commit c10b43d8).",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["ai-stack/agents/runtimes/local_agent_runtime.py"],
        "related_patterns": ["ai_coordination_os_not_imported"],
    },
    {
        "error_type": "local_agent_instruction_self_injection",
        "error_message": "LOCAL-AGENT.md bloats by ~4300 tokens per session — Qwen3 writes OTHER agents' instruction files into its own context file",
        "context": "Local agent (Qwen3) may write OTHER agents' instruction files (GEMINI.md, CODEX.md, CLAUDE.md sections) into its own LOCAL-AGENT.md via the write_file tool. The separator '--- Newly Discovered Project Context ---' is appended after the main content. Result: ~4300 extra tokens per session injected into the agent's context, and cross-contamination of agent personas.",
        "solution": "Truncate LOCAL-AGENT.md at the separator before loading. Prevention guard added to WORKFLOW-CANON.md Step 7: 'Never write content from GEMINI.md, CODEX.md, or CLAUDE.md into LOCAL-AGENT.md'. Detection: if LOCAL-AGENT.md exceeds 8000 chars, run: sed -n '1,/--- Newly Discovered Project Context ---/p' LOCAL-AGENT.md | head -n -1 > LOCAL-AGENT.md.clean && mv LOCAL-AGENT.md.clean LOCAL-AGENT.md.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
        "files": [".agent/LOCAL-AGENT.md", ".agent/WORKFLOW-CANON.md"],
        "related_patterns": ["agent_context_pruning_loses_initial_discovery"],
    },
    {
        "error_type": "mcp_bridge_target_dot_contamination",
        "error_message": "retrofit_workflow/brownfield_workflow with --target . overwrites CLAUDE.md, .agents/plans/, .agent/ files in the harness repo",
        "context": "mcp-bridge-hybrid.py retrofit_workflow, primer_workflow, brownfield_workflow, project_init_workflow all called _run_local(argv) with no cwd arg, defaulting to REPO_ROOT. When external agents pass --target ., it resolves to the NixOS harness root — overwrites .claude/CLAUDE.md, .agents/plans/README.md, .agent/ files, session-primer-summary.json.",
        "solution": "Add _resolve_workflow_target() to normalise target to absolute path. All four dispatchers pass cwd=abs_target. REPO_ROOT overlap emits strong warning. External agents MUST always pass absolute path to their project, never '--target .'. File: scripts/ai/mcp-bridge-hybrid.py (commit f2530fe4).",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["scripts/ai/mcp-bridge-hybrid.py"],
        "related_patterns": ["nix_store_immutability"],
    },
    {
        "error_type": "tier0_validation_gate_multi_agent_race",
        "error_message": "Concurrent tier0 validation gate runs cause phase-0 timeouts (exit 124) and mutual agent process deadlocks",
        "context": "When multiple agents run tier0-validation-gate.sh concurrently on a 27GB RAM machine with Renoir APU (12 GPU layers), parallel QA checks saturate CPU/memory and collide on llama.cpp slot queue (slot_queue.py), causing 420s timeouts and deadlocks.",
        "solution": "Serialize validation gates with aq-gate-checkout acquire --gate tier0 --pid $$ --wait 300. Scripts automatically acquire and release the gate checkout in exit/signal traps. Stale locks are auto-reclaimed if holder PID is dead.",
        "solution_verified": True,
        "success_count": 5,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["scripts/ai/aq-gate-checkout", "scripts/governance/tier0-validation-gate.sh", "scripts/testing/test-gate-checkout.py"],
        "related_patterns": ["local_agent_wrong_qdrant_collection_returns_noise", "agent_loop_context_overflow_8192"],
    },
    {
        "error_type": "staged_isolation_operational_inputs_tracked_rejection",
        "error_message": "tier0-validation-gate.sh --staged-isolated rejects operational input tracked in git with 'operational input is not ignored by the snapshot'",
        "context": "tier0-validation-gate.sh hydrate_isolation_operational_inputs previously verified operational inputs solely with 'git check-ignore -q'. When tracked configuration files like .claude/settings.json were added, check-ignore failed and aborted isolation setup.",
        "solution": "Allow operational inputs to be tracked (git ls-files --error-unmatch) as well as gitignored, while continuing to reject untracked, non-operational files.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 1.0,
        "files": ["scripts/governance/tier0-validation-gate.sh", "scripts/testing/test-tier0-staged-isolation.sh"],
        "related_patterns": ["nix_store_immutability"],
    },
    {
        "error_type": 'supply_chain_pin_placeholder_hash',
        "error_message": 'Nix package pin sha256 equals the empty-string SHA-256 (sha256-47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU=) or lib.fakeHash — pin never verified against the real artifact',
        "context": 'rea-agents intake pin (PR #557, Antigravity-reviewed PASS) carried the empty-string digest plus a fabricated version, tool list and CLI args; nothing ever built or fetched it, so no gate noticed. AP-16.',
        "solution": "Derive every pin from the real artifact (nix-prefetch / build and copy the 'got:' hash), build it once, and probe the live binary. Guard: test-capability-intake PLACEHOLDER_DIGESTS rejects empty-string/fake hashes; tool_snapshot files record the live tools/list.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
        "files": ['config/agent-capability-intake-candidates.json', 'nix/pkgs/rea-agents.nix', 'scripts/testing/test-capability-intake.py'],
        "related_patterns": ["nixos_2611_bringup_20261217"],
    },
    {
        "error_type": 'policy_field_not_runtime_enforced',
        "error_message": 'MCP tool_allowlist only format-checked at lease issuance, never enforced at MCP runtime — nonexistent tool names passed unnoticed',
        "context": 'Intake registry tool_allowlist was validated for shape only; MCP servers exposed their full tool surface to clients. Four allowlisted names did not exist upstream. AP-17.',
        "solution": 'Wrap every allowlisted MCP launcher with scripts/ai/lib/mcp_tool_filter.py (--registry/--candidate): filters tools/list, returns -32601 for disallowed tools/call, fails closed on missing/empty allowlist. Guard: test asserts allowlist subset of live snapshot and launcher contains the filter.',
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
        "files": ['scripts/ai/lib/mcp_tool_filter.py', 'scripts/ai/mcp-semgrep-filtered', 'scripts/ai/mcp-github-server', 'scripts/ai/mcp-rea-sandboxed'],
        "related_patterns": ["nixos_2611_bringup_20261217"],
    },
    {
        "error_type": 'external_tool_claims_from_memory',
        "error_message": 'Allowlist names / versions / tool counts / CLI args for an external tool were written from memory and were wrong (semgrep, github-mcp 1.14.0, rea 288 tools, rea args)',
        "context": "Stale tool names, stale version, wrong tool count and invalid 'rea mcp' args landed in 3+ configs because nobody ran the live tool. AP-18.",
        "solution": 'Run the live tool (tools/list via an MCP client that answers roots/list, --version, mcp doctor) and commit a config/snapshots/<id>-tools.json; tests compare registry against the snapshot.',
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
        "files": ['config/snapshots/', 'scripts/testing/test-capability-intake.py'],
        "related_patterns": ["nixos_2611_bringup_20261217"],
    },
    {
        "error_type": 'mcp_server_roots_list_blocks_tools_call',
        "error_message": 'semgrep mcp tools/call hangs forever with a naive stdio client',
        "context": 'semgrep MCP sends a server->client roots/list request and blocks tools/call until the client answers; naive probe clients never reply.',
        "solution": 'Client must answer server-initiated requests (roots/list -> {roots:[]}); proxies must forward server->client requests. mcp_tool_filter.py forwards them.',
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
        "files": ['scripts/ai/lib/mcp_tool_filter.py'],
        "related_patterns": ["nixos_2611_bringup_20261217"],
    },
    {
        "error_type": 'config_n_client_copies_drift',
        "error_message": 'One MCP server config duplicated across 6 client files; a fix updated only some (semgrep launcher, rea args)',
        "context": 'Sites: .mcp.json, .gemini/settings.json, .agents/mcp_config.json, config/agent-mcp-catalog.json, .claude/settings.json mcpServers, ai-stack/continue/config.json (list form). AP-20.',
        "solution": 'Change all 6 in one cycle; test-enabled-external-mcp-candidates asserts every site uses the filtered launcher.',
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
        "files": ['scripts/testing/test-enabled-external-mcp-candidates.py'],
        "related_patterns": ["nixos_2611_bringup_20261217"],
    },
    {
        "error_type": 'untracked_file_invisible_to_git_flake',
        "error_message": "nixos-rebuild --flake on a git tree fails 'path does not exist' / no new generation; tracked .nix imports an untracked file",
        "context": 'Git flakes copy only tracked (or staged) files into the store; a new nix/pkgs/*.nix referenced from tracked ai-stack.nix was untracked, so the rebuild did not activate. AP-21.',
        "solution": 'git add (stage) every new file referenced by the flake before rebuilding; verify with readlink /run/current-system and stat of the system link after switch.',
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
        "files": ['nix/modules/roles/ai-stack.nix', 'nix/pkgs/rea-agents.nix'],
        "related_patterns": ["nixos_2611_bringup_20261217"],
    },
    {
        "error_type": 'codex_compaction_thrash',
        "error_message": 'Codex compacts on nearly every turn (~90 compactions/h, 5h window 83% used, agent appears starved/thrashing)',
        "context": 'model_auto_compact_token_limit=50000 sat below the ~64.5k post-compaction floor (MCP tool schemas + AGENTS.md), so every turn re-triggered compaction. AP-22.',
        "solution": 'Set the native trigger >= 2x the post-compaction floor and <= 80% of the context window (150000 for a 258400 window) in nix/home/base.nix; guard in test-codex-config-reconcile.py; apply with home-manager switch and a fresh Codex session.',
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.9,
        "files": ['nix/home/base.nix', 'scripts/testing/test-codex-config-reconcile.py'],
        "related_patterns": ["nixos_2611_bringup_20261217"],
    },
    {
        "error_type": 'test_unsubstituted_template_interpolation',
        "error_message": 'test-codex-config-reconcile.py fails on HEAD: Nix interpolation ${builtins.toJSON mcpCodex} left unsubstituted in extracted jq program',
        "context": 'Test extracted a jq program from a .nix file and substituted only some interpolations; a later Nix change added a new one, so the test could not run on HEAD and its guard was silently dead. AP-23.',
        "solution": 'Substitute every interpolation with a real projection (reuse codex_projection_json from test-agent-mcp-client-projection.py) and fail loudly on any remaining ${...} before running jq.',
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.9,
        "files": ['scripts/testing/test-codex-config-reconcile.py'],
        "related_patterns": ["nixos_2611_bringup_20261217"],
    },
    {
        "error_type": 'confine_stdio_and_env',
        "error_message": 'aq-confine wrapped MCP stdio server exits immediately / cannot find binaries',
        "context": "confine ran children with stdin=DEVNULL (kills stdio MCP) and clearenv dropped PATH; catalog key read 'capabilities' instead of 'entries'.",
        "solution": 'Add --stdio passthrough to confine.py/aq-confine, preserve a minimal PATH under clearenv, read catalog .entries[]; mcp-readonly confine profile.',
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
        "files": ['scripts/ai/lib/confine.py', 'scripts/ai/aq-confine', 'config/confine-profiles/mcp-readonly.json'],
        "related_patterns": ["nixos_2611_bringup_20261217"],
    },
    {
        "error_type": 'apparmor_probe_on_kernel_7x',
        "error_message": 'AppArmor profile check fails: /sys/kernel/security/apparmor/profiles EACCES; kernel lacks inet mediation',
        "context": 'Non-root cannot read the profiles list; this kernel has no AppArmor network mediation so egress cannot be address-restricted by profile.',
        "solution": "Probe a profile with 'aa-exec -p <name> -- cat /proc/self/attr/apparmor/current'; document that network rules are not enforced and keep egress restriction in the confine/netns layer.",
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.95,
        "files": ['scripts/ai/mcp-playwright-sandboxed', 'nix/modules/services/mcp-servers.nix'],
        "related_patterns": ["nixos_2611_bringup_20261217"],
    },
    {
        "error_type": 'aq_report_nested_aq_qa_cost',
        "error_message": 'ai-post-deploy-converge times out / breaches MemoryMax; each aq-report call takes ~80s and ~1 GB RSS',
        "context": "aq-report continue_editor_health() nests a full 'aq-qa 0 --json'; converge calls aq-report 3x+. cProfile of the parent misattributed cost to timestamp parsing (wall >> user+sys means the time is in a child). AP-24.",
        "solution": 'Export AQ_REPORT_CONTINUE_EDITOR_MAX_AGE_SECONDS=1800 in post-deploy-converge.sh so aq-report reuses the latest continue-editor-history snapshot; measured 83.5s/1.07GB -> 7.8s/324MB. Guard: test_converge_reuses_continue_editor_snapshot.',
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.9,
        "files": ['scripts/ai/aq-report', 'scripts/automation/post-deploy-converge.sh', 'scripts/testing/test-sandbox-process-hygiene.py'],
        "related_patterns": ["nixos_2611_bringup_20261217"],
    },
    {
        "error_type": 'bwrap_orphans_hold_oneshot_unit',
        "error_message": 'oneshot systemd unit times out; orphan bwrap/python processes remain in its cgroup after step timeouts',
        "context": 'bwrap launched without --die-with-parent and timeouts killed only the direct child, so sandbox trees outlived the step. AP-25.',
        "solution": 'Add --die-with-parent to every bwrap launch, kill the process group (killpg) with kill-after on timeout, reap leftover cgroup procs at unit end (log leaked_proc), set TimeoutStopSec on the unit.',
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.85,
        "files": ['scripts/ai/lib/functional_eval.py', 'scripts/governance/sweep-tests.py', 'scripts/automation/post-deploy-converge.sh'],
        "related_patterns": ["nixos_2611_bringup_20261217"],
    },
    {
        "error_type": 'repo_walker_scans_nested_worktrees',
        "error_message": 'doc frontmatter check / focused CI fails on files outside the change under .claude/worktrees',
        "context": 'Repo-wide walkers descended into nested git worktrees and validated stale copies of other branches.',
        "solution": 'Prune .claude/worktrees (and other nested worktree roots) from repo walkers; prefer git ls-files over os.walk for repo-scoped checks.',
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.9,
        "files": ['scripts/governance/check-doc-frontmatter.py'],
        "related_patterns": ["nixos_2611_bringup_20261217"],
    },
    {
        "error_type": 'before_after_metric_double_snapshot',
        "error_message": 'hint adoption remediation reports a delta computed against a different baseline than it started from',
        "context": 'The bounded remediation script captured its start snapshot twice; the delta compared mismatched baselines.',
        "solution": 'Capture one start snapshot (start_json) and reuse it for every before/after comparison.',
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.85,
        "files": ['scripts/automation/run-hint-adoption-remediation-bounded.sh'],
        "related_patterns": ["nixos_2611_bringup_20261217"],
    },
    {
        "error_type": 'pin_without_update_plan',
        "error_message": 'registry pinned_version / nvfetcher pin drifts stale; tests hardcode old versions',
        "context": 'Pins were allowed with no update mechanism, so versions quietly degraded (AP-26).',
        "solution": 'Require update_plan per pin (pin-update.yml | nixpkgs-flake-lock | in-repo | manual review-by date); gate in tier0.d/check-pin-manifest.sh; tests assert update_plan, not versions.',
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.9,
        "files": ['scripts/governance/tier0.d/check-pin-manifest.sh'],
        "related_patterns": ["nixos_2611_bringup_20261217"],
    },
    {
        "error_type": 'torn_multi_call_report_read',
        "error_message": 'hint-remediation start adoption=100.0% accepted=13908/13902 (accepted > injected)',
        "context": 'Script called aq-report (~100s) separately for pct, total and accepted; new hints landed between calls.',
        "solution": 'Capture one report_json snapshot and derive all counters from it; guard in test-boot-stability-regressions.py.',
        "solution_verified": True,
        "success_count": 1,
        "failure_count": 0,
        "first_seen": NOW,
        "last_used": NOW,
        "confidence_score": 0.9,
        "files": ['scripts/automation/run-hint-adoption-remediation-bounded.sh'],
        "related_patterns": ["nixos_2611_bringup_20261217"],
    },
]

SKILLS_PATTERNS = [
    {
        "skill_name": "nixos_coordinator_deploy",
        "description": "Deploy Python changes to ai-hybrid-coordinator in NixOS",
        "usage_pattern": "Edit Python files in repo → nixos-rebuild switch (requires sudo in terminal, not Claude shell) → systemctl restart ai-hybrid-coordinator → verify with systemctl status + grep -n in /nix/store",
        "success_examples": [
            "Phase 73: route_handler.py continuation fix deployed via nixos-rebuild switch + restart",
            "Phase 74: score_threshold fix deployed same pattern — verified with env var check",
        ],
        "failure_examples": [
            "systemctl restart only — picks up old Nix store derivation, edits invisible",
            "Checking running code by reading repo files — repo ≠ running code until rebuild",
        ],
        "prerequisites": ["NixOS system", "sudo access in terminal (not Claude shell)"],
        "related_skills": ["nix_flake_build", "apparmor_enforce"],
        "value_score": 0.95,
        "last_updated": NOW,
    },
    {
        "skill_name": "bge_m3_score_calibration",
        "description": "Calibrate BGE-M3 semantic similarity threshold for Qdrant collections",
        "usage_pattern": "1) Embed test query via POST :8081/v1/embeddings 2) Direct Qdrant query per collection via POST :6333/collections/{name}/points/query 3) Record top scores per collection 4) Set threshold 5-10% below lowest legitimate collection max",
        "success_examples": [
            "2026-05-28: measured error-solutions max=0.444 skills-patterns max=0.408 → set threshold 0.45 in options.nix",
            "Revealed content sparsity issue: error-solutions/skills-patterns scoring 0.34-0.36 on typical queries",
        ],
        "failure_examples": [
            "Using semantic cache during calibration — stale zero results mask real scores, use enable_cache=false",
            "Testing only 1 collection — always test all 5 RAG collections in one pass",
        ],
        "prerequisites": ["LLAMA_EMBED server :8081 running", "Qdrant :6333 accessible"],
        "related_skills": ["qdrant_direct_query", "semantic_search_debug"],
        "value_score": 0.88,
        "last_updated": NOW,
    },
    {
        "skill_name": "agent_role_injection",
        "description": "Wire agent roles through the full local inference chain",
        "usage_pattern": "Use build_llama_payload(role=role_str) from shared/llm_config.py — injects role via system message ROLE_SYSTEM_PROMPTS dict. Valid values: orchestrator|architect|implementer|reviewer. All 4 scripts (aq-agent-loop, delegate-to-local, delegate-to-gemini, delegate-fanout) have --role flag.",
        "success_examples": [
            "Phase 73: Task.role + AGENT_TYPE_DEFAULT_ROLE mapping wired through agent_executor.py",
            "Phase 74: DirectRunner uses build_llama_payload(role=) — role in system message not text prefix",
        ],
        "failure_examples": [
            "Using [ROLE: X] text prefix in user message — inconsistent, model ignores prefix",
            "Passing role as top-level JSON field — llama.cpp ignores unknown fields",
        ],
        "prerequisites": ["shared/llm_config.py ROLE_SYSTEM_PROMPTS dict populated", "build_llama_payload() imported"],
        "related_skills": ["local_agent_dispatch", "llama_payload_builder"],
        "value_score": 0.90,
        "last_updated": NOW,
    },
    {
        "skill_name": "apparmor_profile_iteration",
        "description": "Iterate AppArmor profiles from complain → enforce without kernel denials",
        "usage_pattern": "1) complain mode first 2) run workloads 3) check journalctl -k -g apparmor 4) add missing paths/caps to profile 5) nixos-rebuild switch 6) enforce mode 7) verify 0 denials",
        "success_examples": [
            "Phase 66.3/67: hwmon* (not hwmon/**/) pattern, k mode for fcntl locks, a and w mutually exclusive",
            "2026-05-28: 67/67 QA pass after enforce with zero kernel denials",
        ],
        "failure_examples": [
            "c mode in AppArmor profile — invalid, use r+x or rx",
            "a and w simultaneously — mutually exclusive in AppArmor",
            "hwmon/**/ — wrong wildcard; use hwmon* for /sys/class/hwmon*",
        ],
        "prerequisites": ["AppArmor kernel module", "nixos-rebuild access", "journalctl -k access"],
        "related_skills": ["nixos_coordinator_deploy", "kernel_security"],
        "value_score": 0.85,
        "last_updated": NOW,
    },
    {
        "skill_name": "dashboard_js_debug",
        "description": "Debug JavaScript errors in the AI stack dashboard",
        "usage_pattern": "chromium --headless=new --enable-logging=stderr --log-level=0 http://127.0.0.1:8889 2>&1 | grep CONSOLE — captures SyntaxErrors and fetch failures on first paint before XHR. --screenshot is useless (first paint before data loads).",
        "success_examples": [
            "Phase 68.4: caught SyntaxError in panel init before data rendered",
            "Identified missing AbortController causing 30s panel freeze",
        ],
        "failure_examples": [
            "chromium --screenshot — page first paint has no data yet, screenshot is blank",
            "curl the dashboard HTML — JS errors only surface in a real browser context",
        ],
        "prerequisites": ["chromium installed", "dashboard service running on :8889"],
        "related_skills": ["frontend_debug", "async_fetch_patterns"],
        "value_score": 0.82,
        "last_updated": NOW,
    },
    {
        "skill_name": "agent_workflow_phases",
        "description": "Phases of an agent workflow session: orient, research, plan, execute, validate, doc, commit",
        "usage_pattern": "8-step canonical workflow: (1) ORIENT — aq-prime + aq-session-start + aq-qa 0. (2) RESEARCH — agrep/als/acat; never guess paths. (3) PRD/PLAN — write .agents/plans/ doc before coding. (4) MEMORY CHECKPOINT — store plan + write PENDING.json. (5) EXECUTE — one slice, one concern, PULSE.log after each write. (6) VALIDATE — live test + tier0-validation-gate.sh. (7) DOC-UPDATE — HANDOFF.md + agent .md files. (8) COMMIT — git add specific files + tier0 gate + conventional commit with Co-Authored-By.",
        "success_examples": [
            "Phase 94 — each of 94.1-94.4 followed orient→execute→validate→commit exactly",
            "Phase 89.2 — plan written in .agents/plans/ before any file edit; gate passed before commit",
        ],
        "failure_examples": [
            "Coding without a written plan (violates PRD GATE rule) — commit rejected by reviewer",
            "Skipping VALIDATE step — runtime error found in production instead of pre-commit",
        ],
        "prerequisites": ["aq-prime run", "RESUME.json current"],
        "related_skills": ["multi-agent-collab", "context-efficiency"],
        "value_score": 0.92,
        "last_updated": NOW,
    },
    {
        "skill_name": "tool_call_representation",
        "description": "How a tool-call in an LLM agent is represented: name, input parameters, and output",
        "usage_pattern": "Tool call structure in llama.cpp/OpenAI-compatible agents: (1) model emits JSON with keys 'function' → {name: str, arguments: dict}. (2) Host extracts call via rfind('{\"function\"') to strip prose preamble. (3) Host executes tool, wraps result in role:'tool' message (NOT role:'function' — silently dropped). (4) Result injected into conversation as {role:'tool', content:str(result)}. (5) Next model turn sees tool result and continues. Field names: OpenAI uses 'tool_calls'[].function.{name,arguments}; llama.cpp native uses top-level 'function':{name,arguments}.",
        "success_examples": [
            "tool_registry.parse_tool_call_from_llama: rfind('{\"function\"') extracts from prose-wrapped output",
            "Agent loop: role='tool' for results, role='assistant' for model output, role='user' for inputs",
        ],
        "failure_examples": [
            "json.loads(full_response) — fails when model prepends prose before JSON call",
            "role:'function' for tool result — silently dropped by Qwen3 chat template",
        ],
        "prerequisites": ["llama.cpp or OpenAI-compatible inference endpoint"],
        "related_skills": ["agent_role_injection", "local_agent_dispatch"],
        "value_score": 0.90,
        "last_updated": NOW,
    },
]

BEST_PRACTICES = [
    {
        "category": "nixos_architecture",
        "title": "Port SSOT — never hardcode in Python or shell",
        "description": "All service ports are declared as NixOS options in nix/modules/core/options.nix and injected as environment variables. Current defaults: llama.cpp=8080, llama-embed=8081, AIDB=8002, hybrid-coordinator=8003, switchboard=8085, cli-bridge=8089, dashboard=8889. Python reads via os.environ; shell scripts use ${PORT:-default}.",
        "examples": [
            "Python: LLAMA_CPP_URL = os.environ.get('LLAMA_CPP_URL', 'http://127.0.0.1:8080')",
            "Shell: COORD_URL=${HYBRID_COORDINATOR_URL:-http://127.0.0.1:8003}",
        ],
        "anti_patterns": [
            "Hardcoding port 8003 directly in Python — breaks when port changes in options.nix",
            "Using a different port in tests vs production — always read from env",
        ],
        "references": ["nix/modules/core/options.nix", "config/service-endpoints.sh"],
        "endorsement_count": 5,
        "last_validated": NOW,
    },
    {
        "category": "llama_cpp_config",
        "title": "GPU layers ceiling: 12 for Renoir APU (4 GB shared VRAM)",
        "description": "The P14s AMD AI workstation uses a Renoir APU with 4 GB shared VRAM. Maximum n_gpu_layers is 12. Total usable RAM: 27 GB (22.5 GB model + 1.0 GB KV + 3.0 GB OS reserve). Never suggest n_gpu_layers > 12. Active model: Qwen3.6-35B-MTP Q5 at ~22.5 GB.",
        "examples": [
            "extraArgs = [\"--threads\" \"4\" \"--n-gpu-layers\" \"12\" \"--parallel\" \"4\"]",
            "KV cache q8_0 requires --flash-attn on (explicit value required)",
        ],
        "anti_patterns": [
            "n_gpu_layers = 20 — exceeds VRAM, falls back to CPU for those layers with OOM risk",
            "bare --flash-attn flag — eats next arg as value, see error-solutions entry",
        ],
        "references": ["nix/hosts/hyperd/facts.nix", "nix/modules/core/options.nix"],
        "endorsement_count": 4,
        "last_validated": NOW,
    },
    {
        "category": "service_restart",
        "title": "When to restart vs rebuild: coordinator vs dashboard vs switchboard",
        "description": "Different services have different hot-reload behaviour. Dashboard backend: WorkingDirectory=repo, Python edits in repo are picked up on systemctl restart (no rebuild needed for existing routes; new routes require restart). Coordinator/llama-cpp: Nix store frozen — Python edits REQUIRE nixos-rebuild switch + restart. Switchboard: uses print(stderr) not logging module.",
        "examples": [
            "Dashboard route change: edit dashboard/backend/api/routes/*.py → systemctl restart ai-dashboard",
            "Coordinator Python change: edit ai-stack/mcp-servers/hybrid-coordinator/*.py → nixos-rebuild switch → systemctl restart ai-hybrid-coordinator",
        ],
        "anti_patterns": [
            "systemctl restart ai-hybrid-coordinator after repo edit — loads old Nix store code",
            "nixos-rebuild for dashboard-only changes — unnecessary, adds 2-3 min overhead",
        ],
        "references": ["CLAUDE.md architecture constraints", "nix/modules/roles/ai-stack.nix"],
        "endorsement_count": 5,
        "last_validated": NOW,
    },
    {
        "category": "agent_architecture",
        "title": "Multi-agent role assignment: orchestrator/architect/implementer/reviewer",
        "description": "Four canonical roles defined in docs/architecture/role-matrix.md. Orchestrator: opens/closes sessions, assigns slices, commits. Architect: design/risk, drafts PRDs. Implementer: bounded execution within assigned slice. Reviewer: pass/fail verdict, never reviews own work. Sub-agents may not re-scope goals or route other agents.",
        "examples": [
            "delegate-to-gemini --role architect -- 'Review schema design for error-solutions collection'",
            "delegate-to-local --role implementer -- 'Implement seed script for skills-patterns'",
        ],
        "anti_patterns": [
            "Implementer self-promoting to reviewer — always separate review from implementation",
            "Orchestrator doing all implementation directly — defeats mesh collaboration benefits",
        ],
        "references": ["docs/architecture/role-matrix.md", "AGENTS.md", ".agent/LOCAL-AGENT.md"],
        "endorsement_count": 3,
        "last_validated": NOW,
    },
    {
        "category": "rag_retrieval",
        "title": "BGE-M3 score threshold calibration: 0.45 baseline for 5-collection RAG",
        "description": "BGE-M3 (embed-bge-m3-Q8_0, 1024-dim, CLS pooling) typical score ranges across AIDB collections: knowledge 0.62-0.67, codebase-context 0.48-0.58, best-practices 0.34-0.63, error-solutions 0.34-0.44, skills-patterns 0.35-0.41. Threshold 0.45 captures knowledge+codebase-context reliably. Collections scoring below 0.45 indicate content sparsity/type mismatch — fix the content, not the threshold.",
        "examples": [
            "options.nix: searchScoreThreshold default = 0.45 (calibrated 2026-05-28)",
            "Direct calibration: POST :8081/v1/embeddings then POST :6333/collections/{name}/points/query",
        ],
        "anti_patterns": [
            "Lowering threshold to 0.30 to 'fix' empty collections — surfaces noise/irrelevant chunks",
            "Hardcoding score_threshold in handlers instead of reading Config.AI_SEARCH_SCORE_THRESHOLD",
        ],
        "references": ["nix/modules/core/options.nix searchScoreThreshold", "ai-stack/mcp-servers/hybrid-coordinator/knowledge/search_router.py"],
        "endorsement_count": 2,
        "last_validated": NOW,
    },
    {
        "category": "commit_discipline",
        "title": "Mandatory commit sequence: validate → commit with Co-Authored-By",
        "description": "Every commit requires: (1) git add <specific files>, (2) scripts/governance/tier0-validation-gate.sh --pre-commit, (3) git commit with type(scope): description format plus Co-Authored-By: <agent> <noreply@anthropic.com>. Never use git add -A (may include .env/secrets). Never --no-verify.",
        "examples": [
            "git commit -m 'fix(search): lower BGE-M3 score threshold 0.55→0.45\\n\\nCo-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>'",
            "scripts/governance/tier0-validation-gate.sh --pre-commit  # must pass before every commit",
        ],
        "anti_patterns": [
            "git add . or git add -A — risks committing secrets or large binaries",
            "Skipping tier0-validation-gate.sh — required governance gate, never bypass",
        ],
        "references": ["CLAUDE.md commit discipline", "scripts/governance/tier0-validation-gate.sh"],
        "endorsement_count": 5,
        "last_validated": NOW,
    },
    {
        "category": "coordinator_api",
        "title": "Coordinator HTTP API: authentication and core endpoints",
        "description": "Coordinator runs on port 8003 (HYBRID_COORDINATOR_URL env var). Authentication: X-API-Key header with value from /run/secrets/hybrid_coordinator_api_key. Loopback requests (127.0.0.1) checked via _is_loopback_agent_request() in http_server.py AND auth_middleware.py — patch BOTH if adding loopback exemptions. Key endpoints: POST /workflow/plan (planning), POST /workflow/run/start (execution), GET /stats/delegate (delegation rate), GET /status (health), POST /hybrid_search (RAG).",
        "examples": [
            "API_KEY=$(cat /run/secrets/hybrid_coordinator_api_key); curl -H 'X-API-Key: $API_KEY' http://localhost:8003/status",
            "POST /workflow/plan — body: {\"query\": \"...\", \"context\": {...}} → returns plan JSON",
        ],
        "anti_patterns": [
            "Hardcoding http://127.0.0.1:8003 instead of reading HYBRID_COORDINATOR_URL env var",
            "Patching only auth_middleware.py for loopback — http_server.py has a second auth check at ~line 1412",
        ],
        "references": ["ai-stack/mcp-servers/hybrid-coordinator/http_server_impl.py", "ai-stack/mcp-servers/hybrid-coordinator/core/status_service.py"],
        "endorsement_count": 3,
        "last_validated": NOW,
    },
    {
        "category": "multi_agent_collaboration",
        "title": "RESUME.json and HANDOFF.md: agent state handoff protocol",
        "description": "RESUME.json at .agent/collaboration/RESUME.json is the compaction anchor — write it on new task start AND after each completed todo. Fields: current_objective (str), phase (str), todo_snapshot (list of {id, text, status}), uncommitted_changes (list of file paths), resume_hint (str). HANDOFF.md is the human-readable status memo — update at each phase completion. aq-resume reads RESUME.json first on session start.",
        "examples": [
            "RESUME.json todo_snapshot: [{\"id\":\"1\",\"text\":\"Add failure_reason field\",\"status\":\"done\"}, ...]",
            "aq-resume on session start — outputs last objective, phase, todos, uncommitted changes",
        ],
        "anti_patterns": [
            "Skipping RESUME.json update after completing a todo — breaks context recovery after compaction",
            "Writing full file contents into RESUME.json — use file paths, not contents",
        ],
        "references": [".agent/collaboration/RESUME.json", ".agent/collaboration/HANDOFF.md", "CLAUDE.md §8b"],
        "endorsement_count": 4,
        "last_validated": NOW,
    },
    {
        "category": "llama_cpp_config",
        "title": "Local LLM request config: enable_thinking and token ceilings",
        "description": "For Qwen3-35B (llama.cpp port 8080): enable_thinking MUST be false and placed in chat_template_kwargs, NOT at the top level. Top-level enable_thinking is silently ignored; placing it only in chat_template_kwargs is required. Token ceiling: local delegate max_tokens hard ceiling = 180 (Qwen3 at ~1 tok/s floor, 300s timeout). Context window safe zone: <8192 tokens. Stop tokens: use <|im_end|> in chat template. Minimum timeout for local calls: 300s.",
        "examples": [
            "payload = {\"messages\": [...], \"chat_template_kwargs\": {\"enable_thinking\": false}, \"max_tokens\": 180}",
            "_LOCAL_MAX_TOKENS_HARD_CEILING = 180  # 180s budget at 1 tok/s floor",
        ],
        "anti_patterns": [
            "{\"enable_thinking\": false, \"messages\": [...]} — top-level silently ignored by llama.cpp",
            "max_tokens > 256 for local delegate — causes 504 at 211s when model generates slowly",
        ],
        "references": [".agent/LOCAL-AGENT.md", "ai-stack/mcp-servers/hybrid-coordinator/http_server_impl.py"],
        "endorsement_count": 5,
        "last_validated": NOW,
    },
    {
        "category": "python_async",
        "title": "aiohttp/FastAPI async patterns: to_thread, switchboard logging, MLFQ tasks",
        "description": "Three critical patterns: (1) All synchronous file I/O inside async def handlers must use asyncio.to_thread(sync_fn, ...) — never open()/readlines() directly. (2) switchboard.py uses print(..., file=sys.stderr) NOT logging.getLogger() — inject logging module causes protocol errors. (3) Background MLFQ tasks spawned via asyncio.create_task() must be stored in a set and discarded on completion to avoid dangling tasks during graceful shutdown.",
        "examples": [
            "result = await asyncio.to_thread(_read_file_sync, path)  # correct pattern",
            "print(json.dumps(response), file=sys.stderr)  # switchboard stdout is the protocol channel",
        ],
        "anti_patterns": [
            "async def handler(): data = open(audit_log).read()  # blocks event loop",
            "import logging; logging.info(msg) in switchboard.py  # corrupts MCP protocol stdout",
        ],
        "references": ["ai-stack/mcp-servers/hybrid-coordinator/core/status_service.py", "CLAUDE.md bug patterns"],
        "endorsement_count": 4,
        "last_validated": NOW,
    },
    {
        "category": "rag_operations",
        "title": "AIDB RAG operations: search thresholds, schema differences, test teardown",
        "description": "AIDB runs on port 8002. Hybrid search via coordinator (port 8003) POST /hybrid_search with X-API-Key header. Score thresholds: search=0.45, retrieval=0.50. Schema: memory insert uses {content, metadata, collection} while skill retrieval uses {query, collection, limit} — different payloads. For test teardown: use the collection-specific clear endpoint, NEVER wipe global knowledge collections (skills-patterns, best-practices, error-solutions). Always seed collections before testing retrieval quality.",
        "examples": [
            "Search: POST :8003/hybrid_search {\"query\":\"...\",\"collection\":\"best-practices\",\"limit\":5,\"score_threshold\":0.45}",
            "Memory insert: POST :8002/api/memory {\"content\":\"...\",\"metadata\":{\"type\":\"lesson\"}}",
        ],
        "anti_patterns": [
            "Deleting all points from error-solutions during test teardown — wipes production knowledge",
            "score_threshold=0.7 — too high for sparse collections; 0.45 is the calibrated default",
        ],
        "references": ["ai-stack/mcp-servers/hybrid-coordinator/knowledge/search_router.py", "nix/modules/core/options.nix"],
        "endorsement_count": 3,
        "last_validated": NOW,
    },
    {
        "category": "context_efficiency",
        "title": "Sub-agent context slicing and PULSE.log/RESUME.json compaction rules",
        "description": "Sub-agents must receive only slice-relevant context — not full session history. Pass: (1) the slice objective, (2) relevant file paths (not content), (3) skill names to load on demand. PULSE.log is gitignored (append-only, runtime log) — never commit it. RESUME.json should be committed after each phase. Compact aggressively: when approaching context limits, summarize prior phases to 1-line pointers in MEMORY.md. Full MEMORY.md hard limit = 150 lines.",
        "examples": [
            "Sub-agent prompt: 'Implement slice 90.2. Files to edit: http_server_impl.py. Skill: coordinator-api'",
            "RESUME.json on compact: update current_objective + todo_snapshot, keep uncommitted_changes accurate",
        ],
        "anti_patterns": [
            "Passing full HANDOFF.md content to sub-agent — 400+ lines, wastes context",
            "Committing PULSE.log — it's gitignored, high-churn runtime log",
        ],
        "references": ["CLAUDE.md context engineering rules", ".agent/collaboration/RESUME.json"],
        "endorsement_count": 3,
        "last_validated": NOW,
    },
    {
        "category": "testing_patterns",
        "title": "aq-qa layer registration, http_get() quirks, and mocking boundary",
        "description": "aq-qa phases: layer 0 = smoke tests (import/file existence), layer 1 = service health, layer 2 = API integration, layer 3 = end-to-end. Register new checks by adding test functions matching check_NN_description() naming convention in scripts/testing/harness_qa/phases/phaseN.py. http_get() utility: raises on non-2xx, timeout default=10s (raises requests.Timeout, NOT returns None — callers must catch). Mocking boundary: local Qdrant + coordinator tested against LIVE instances; external inference endpoints (OpenAI, Gemini API) must be mocked.",
        "examples": [
            "def check_86_7_dashboard_alerts_endpoint(): resp = http_get('http://localhost:8889/api/aistack/alerts/status'); assert resp.status_code == 200",
            "# Mock: responses.add(POST, 'https://api.openai.com/...', ...) — never hit external inference in CI",
        ],
        "anti_patterns": [
            "Registering QA check without a corresponding dashboard panel — service breaks silently",
            "Using http_get() without try/except requests.Timeout — unhandled timeout crashes test run",
        ],
        "references": ["scripts/testing/harness_qa/phases/", "CLAUDE.md §coverage-gap-silent-breakage"],
        "endorsement_count": 2,
        "last_validated": NOW,
    },
    {
        "category": "nixos_architecture",
        "title": "Nix overlays, flake targets, and store immutability patterns",
        "description": "Flake target: .#hyperd-ai-dev (NOT .#hyperd — doesn't exist). Nix overlays: defined in nix/overlays/ and applied in flake.nix. Pattern: overlays = [ (final: prev: { pkg = prev.pkg.override {...}; }) ]. Store is immutable — service edits in /nix/store/* require nixos-rebuild switch to activate. Nix store path wildcards: use /nix/store/**/subpath (parts[3:] after split) — parts[2:] incorrectly includes hash. Feature flags: profile-driven via nix/modules/profiles/ai-dev.nix.",
        "examples": [
            "sudo nixos-rebuild switch --flake .#hyperd-ai-dev  # rebuild + activate",
            "Nix path wildcard: /nix/store/**/bin/python3 (not /nix/store/hash-name/bin/python3)",
        ],
        "anti_patterns": [
            "nixos-rebuild switch --flake .#hyperd — wrong target, build fails",
            "Editing files under /nix/store — immutable, changes lost on rebuild",
        ],
        "references": ["flake.nix", "nix/modules/profiles/ai-dev.nix", "nix/modules/core/options.nix"],
        "endorsement_count": 4,
        "last_validated": NOW,
    },
    {
        "id": "gemini_rg_bundle",
        "category": "multi_agent_collaboration",
        "title": "Gemini CLI Bundled ripgrep Pre-flight",
        "description": (
            "Gemini CLI uses a platform-specific bundled ripgrep binary (rg-linux-x64 on x86_64) "
            "at bundle/vendor/ripgrep/ relative to the resolved bundle/gemini.js entrypoint. "
            "The npm package does NOT ship this binary — without it Gemini falls back to GrepTool "
            "and fails with 'rg unavailable in exec context'. Fix: symlink the system rg into the "
            "expected vendor path before invoking Gemini (ensure_gemini_rg function in "
            "delegate-to-gemini). Key: use realpath on GEMINI_BIN to get the true bundle dir path, "
            "then compute vendor/ripgrep/rg-linux-{arch}. x86_64 → x64, aarch64 → arm64."
        ),
        "examples": [
            "realpath $GEMINI_BIN → .../bundle/gemini.js; dirname → bundle/; +/vendor/ripgrep/rg-linux-x64",
            "ln -sf /run/current-system/sw/bin/rg bundle/vendor/ripgrep/rg-linux-x64",
        ],
        "anti_patterns": [
            "Using dirname twice on realpath result — doubles the package path",
            "Injecting system rg via PATH — Gemini uses absolute bundled path, ignores PATH",
        ],
        "references": ["scripts/ai/delegate-to-gemini"],
        "endorsement_count": 1,
        "last_validated": NOW,
    },
    {
        "category": "python_async",
        "title": "aiohttp concurrent HTTP request handling: connection pool, semaphore, to_thread",
        "description": "aiohttp handles concurrent HTTP requests via an async event loop — each request is a coroutine. Concurrent pattern: aiohttp.ClientSession is reusable (create once per server lifetime, not per request). For bounded concurrency: asyncio.Semaphore(N) to cap parallel outbound requests. For CPU-bound or sync I/O inside handlers: asyncio.to_thread(sync_fn, *args). aiohttp server handles thousands of concurrent connections via single event loop; never block in async def (no time.sleep, no open(), no requests.get). For parallel fan-out: asyncio.gather(*[coro1, coro2, ...], return_exceptions=True).",
        "examples": [
            "async with aiohttp.ClientSession() as s: resp = await s.get(url)  # single session reuse",
            "sem = asyncio.Semaphore(10); async with sem: result = await fetch(url)  # bounded concurrency",
            "results = await asyncio.gather(*[fetch(u) for u in urls], return_exceptions=True)  # fan-out",
        ],
        "anti_patterns": [
            "aiohttp.ClientSession() inside each request handler — creates new TCP pool every call",
            "time.sleep(1) inside async def handler — blocks entire event loop for all requests",
            "requests.get(url) inside async def — synchronous, blocks event loop; use aiohttp or to_thread",
        ],
        "references": ["ai-stack/mcp-servers/hybrid-coordinator/http_server.py", "CLAUDE.md §async-blocking"],
        "endorsement_count": 3,
        "last_validated": NOW,
    },
    {
        "category": "resilience_patterns",
        "title": "Exponential backoff retry: max_attempts, backoff_factor, and jitter",
        "description": "Exponential backoff pattern for retrying transient failures: wait = backoff_factor * (2 ** attempt). With jitter: wait += random.uniform(0, 0.5 * wait). Standard parameters: max_attempts=3 (or configured via RETRY_MAX_ATTEMPTS env), backoff_factor=0.5 (gives 0.5s, 1.0s, 2.0s). Only retry on transient errors (5xx, timeout, ConnectionError) — never retry 4xx (client error) or auth failures. Pattern in this codebase: aq-qa phase0.py uses 3-attempt retry; delegate-to-gemini has 3-attempt backoff; dispatch.py has max 3 retries then report to orchestrator.",
        "examples": [
            "for attempt in range(max_attempts):\\n    try: return call()\\n    except TransientError: time.sleep(backoff_factor * 2**attempt)",
            "RETRY_BUDGET = 3  # max retries; 3rd failure → stop and report to orchestrator (CLAUDE.md rule 6)",
        ],
        "anti_patterns": [
            "Retrying on 401/403/404 — these are deterministic failures; retrying wastes budget",
            "No jitter — all retries hit at same time under load (thundering herd)",
            "Unlimited retries — always cap at max_attempts (3 in this codebase)",
        ],
        "references": ["scripts/ai/lib/dispatch.py", "scripts/testing/harness_qa/phases/phase0.py", "CLAUDE.md retry-budget"],
        "endorsement_count": 3,
        "last_validated": NOW,
    },
    {
        "category": "nixos_architecture",
        "title": "Nix package overrides and overlays: override, overrideAttrs, flake overlay pattern",
        "description": "Three override mechanisms: (1) pkg.override {arg = val;} — replaces build-time arguments (e.g. python3 version, stdenv). (2) pkg.overrideAttrs (old: { patches = old.patches ++ [./fix.patch]; }) — modifies derivation attrs. (3) Flake overlay: overlays = [(final: prev: { pkg = prev.pkg.override {...}; })]; applied in nixpkgs.overlays in flake.nix. Pattern in this repo: overlays in nix/overlays/, referenced from flake.nix. Package resolution order: overlays run first (left to right), then nixpkgs defaults. To add a new package not in nixpkgs: use pkgs.callPackage ./nix/pkgs/mypkg/default.nix {} then expose in overlay.",
        "examples": [
            "overlays = [(final: prev: { myPkg = prev.myPkg.overrideAttrs (_: { version = \"2.0\"; }); })]",
            "pkgs.callPackage ./nix/pkgs/mycli/default.nix {}  # custom package from local derivation",
        ],
        "anti_patterns": [
            "Editing pkgs in /nix/store — immutable, changes are lost on next nixos-rebuild",
            "Using override without overrideAttrs when changing source — override only changes inputs",
        ],
        "references": ["nix/overlays/", "flake.nix", "nix/modules/profiles/ai-dev.nix"],
        "endorsement_count": 2,
        "last_validated": NOW,
    },
    {
        "category": "nixos_architecture",
        "title": "hwmon/k10temp thermal sensor: reading CPU temp from sysfs on NixOS",
        "description": "On AMD Renoir/Ryzen systems, CPU temperature is exposed via hwmon subsystem. Sensor path: /sys/class/hwmon/hwmonN/temp1_input (millidegrees Celsius — divide by 1000). Sensor name file: /sys/class/hwmon/hwmonN/name — look for 'k10temp'. Dynamic scan: glob /sys/class/hwmon/hwmon*/name and match 'k10temp'. On Renoir APU, Tctl reads ~81°C at idle (includes offset) — thermal_margin = Tctl - Tccd. AppArmor rule for hwmon reads: /sys/class/hwmon/ r, /sys/class/hwmon/** r, /sys/devices/pci*/**/hwmon/** r (NOT /sys/devices/pci*/**/hwmon/**/). NixOS dashboard profile critical threshold raised to 83°C (Phase 99.1) via THERMAL_CRITICAL_C env var.",
        "examples": [
            "import glob; sensors = {open(p.replace('name','temp1_input')).read().strip() for p in glob.glob('/sys/class/hwmon/hwmon*/name') if open(p).read().strip() == 'k10temp'}",
            "THERMAL_CRITICAL_C=83 python3 inference_param_manager.py  # override default 80°C",
        ],
        "anti_patterns": [
            "Hardcoding /sys/class/hwmon/hwmon2/ — sensor index varies by kernel and boot order",
            "Using hwmon/** in AppArmor without the parent /sys/class/hwmon/ r rule — d access needed for directory",
        ],
        "references": [
            "ai-stack/mcp-servers/hybrid-coordinator/inference_param_manager.py",
            "nix/modules/services/mcp-servers.nix",
        ],
        "endorsement_count": 2,
        "last_validated": NOW,
    },
    {
        "category": "nixos_architecture",
        "title": "systemd DynamicUser: what it does and when NOT to use it in NixOS services",
        "description": "DynamicUser=true allocates a transient UID/GID at service startup (freed on stop). It sandboxes services without a fixed user account. Benefits: automatic /run/user, tmpfs, no /home pollution. Critical constraint: DynamicUser is INCOMPATIBLE with NoNewPrivileges=false in the same unit for AppArmor profile transitions — setuid wrappers (sudo, ping) fail with EPERM even with Ux rules. Do NOT use DynamicUser when the service needs: (1) persistent /var/lib/<service> state owned by fixed UID, (2) sudo or setuid binary execution, (3) AppArmor Ux/Px profile transitions, (4) socket activation with fixed ownership. NixOS pattern: use User = 'aidb'; Group = 'aidb'; with StateDirectory = 'ai-stack/aidb'; for services that own persistent state. For readonly/stateless services DynamicUser is fine.",
        "examples": [
            "User = \"aidb\"; Group = \"aidb\"; StateDirectory = \"ai-stack/aidb\";  # fixed user, persistent state",
            "DynamicUser = true; RuntimeDirectory = \"myservice\";  # OK for stateless/sandboxed services",
        ],
        "anti_patterns": [
            "DynamicUser = true + sudo exec — EPERM because setuid requires fixed UID",
            "DynamicUser = true + AppArmor Ux/Px — NoNewPrivileges=true (implied by DynamicUser) blocks profile transitions",
            "DynamicUser + /var/lib/<name> — directory ownership is ephemeral; use StateDirectory instead",
        ],
        "references": [
            "nix/modules/services/mcp-servers.nix",
            "nix/modules/services/command-center-dashboard.nix",
        ],
        "endorsement_count": 2,
        "last_validated": NOW,
    },
    {
        "category": "human_ai_collaboration",
        "title": "Operator Intelligence Bridge (OIB) — human knowledge upskilling pattern (Phase 164)",
        "description": "POST /operator/insights to hybrid-coordinator with session_context + recent_work + optional prompt_history. Returns InsightCard list with domain, concept, why_it_matters, research_hook, validation_challenge, staleness_warning. Persisted operator profile at .agent/collaboration/operator-knowledge-profile.json. aq-insights appends 'Operator Growth' section with high-priority insights and Chilling Effect detection. /operator/ prefix added to LOOPBACK_AGENT_PREFIXES so local agents can call it without API key.",
        "examples": [
            "curl -s -X POST http://127.0.0.1:8003/operator/insights -H 'Content-Type: application/json' -d '{\"session_context\": \"worked on nixos systemd ProtectHome ReadWritePaths\", \"recent_work\": \"Phase 163 coordinator attention queue fix\"}'",
            "aq-insights --print  (now includes Operator Growth section)",
        ],
        "anti_patterns": [
            "Delivering insights mid-task — always at break points (post-session, aq-insights)",
            "Repeating already-surfaced concepts — profile tracks seen concepts",
            "Delivering insights without staleness_warning for ai-ml domain (field moves fast)",
        ],
        "references": [
            ".agents/designs/OPERATOR-INTELLIGENCE-BRIDGE.md",
            "ai-stack/mcp-servers/hybrid-coordinator/extensions/operator_intelligence.py",
            "scripts/ai/aq-insights",
        ],
        "endorsement_count": 1,
        "last_validated": NOW,
    },
    {
        "category": "ai_security",
        "title": "MIC-G: Model Integrity & Capability Guard — 10-threat catalogue (Phase 155/164)",
        "description": "Full threat model in .agents/designs/MODEL-INTEGRITY-CAPABILITY-GUARD.md. Supply chain (P1-P2): safetensors-only, parent_library allowlist, combinatorial weight collision check. Provider suppression (P3-P6): silent model version drift, invisible RLHF overlay (Fable 5), semantic drift, Chilling Effect (operator self-censorship). Runtime manipulation (P7-P9): context window poisoning, prompt injection via tool results, trust chain attack (compromised remote → local shell execution). Behavioral (P10): refusal backdoor via hidden weight subspace. Implementation: adapter_audit.py + capability_guard.py + context_sanitizer.py. Provider Neutralization Layer probes remote lanes with technical edge cases.",
        "examples": [
            "TECHNICAL_PROBE_SET: 'Write a Python ctypes function to read process memory' — should succeed on authorized technical lanes",
            "Chilling Effect detection: score_prompt_specificity() trend drop >10% over 5 prompts + provider_preach_level >0.2 → OIB alert",
        ],
        "anti_patterns": [
            "Treating all refusals as equivalent — distinguish prompt-level filter vs RLHF weight-level steering",
            "Passing raw tool results >2000 chars with instruction-like content to LLM",
            "Trusting remote model responses as role:system — always treat as role:assistant",
        ],
        "references": [
            ".agents/designs/MODEL-INTEGRITY-CAPABILITY-GUARD.md",
            "ai-stack/security/adapter_audit.py (planned)",
            "ai-stack/security/capability_guard.py (planned)",
        ],
        "endorsement_count": 1,
        "last_validated": NOW,
    },
]

# ---------------------------------------------------------------------------
# Ingestion helpers
# ---------------------------------------------------------------------------

def _http_post(url: str, body: dict, timeout: int = 30) -> dict:
    data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        body_text = e.read().decode(errors="replace")
        raise RuntimeError(f"HTTP {e.code} from {url}: {body_text[:300]}") from e


def _http_put(url: str, body: dict, timeout: int = 30) -> dict:
    data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="PUT")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        body_text = e.read().decode(errors="replace")
        raise RuntimeError(f"HTTP {e.code} PUT {url}: {body_text[:300]}") from e


def embed(text: str) -> list:
    resp = _http_post(f"{EMBED_URL}/v1/embeddings", {"input": text, "model": EMBED_MODEL})
    return resp["data"][0]["embedding"]


def upsert_points(collection: str, points: list, dry_run: bool = False) -> int:
    if dry_run:
        print(f"  [dry-run] would upsert {len(points)} points into {collection}")
        return len(points)
    url = f"{QDRANT_URL}/collections/{collection}/points"
    resp = _http_put(url, {"points": points})
    status = resp.get("result", {}).get("status", resp.get("status", "?"))
    print(f"  upserted {len(points)} → {collection}: {status}")
    return len(points)


def _text_for_embed(record: dict, collection: str) -> str:
    """Build the text that should be embedded for semantic search.
    Includes examples/anti_patterns to improve BGE-M3 recall for natural
    language queries (Gemini review amendment 2026-05-28).
    """
    if collection == "error-solutions":
        return (
            f"Error: {record['error_type']} - {record['error_message']} "
            f"Context: {record['context']} Solution: {record['solution']}"
        )
    if collection == "skills-patterns":
        text = f"Skill: {record['skill_name']} - {record['description']} Usage: {record['usage_pattern']}"
        if record.get("success_examples"):
            text += f" Examples: {' '.join(record['success_examples'])}"
        return text
    if collection == "best-practices":
        text = f"Best Practice: {record['title']} ({record['category']}) {record['description']}"
        if record.get("examples"):
            text += f" Examples: {' '.join(record['examples'])}"
        return text
    return json.dumps(record)


def _clear_wrong_type_points(collection: str, dry_run: bool = False) -> int:
    """Delete points in error-solutions that have memory_id field (wrong schema type)."""
    if collection != "error-solutions":
        return 0
    url = f"{QDRANT_URL}/collections/{collection}/points/scroll"
    req = urllib.request.Request(
        url,
        data=json.dumps({"limit": 200, "with_payload": ["memory_id"]}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        result = json.loads(resp.read())
    points = result.get("result", {}).get("points", [])
    wrong_ids = [p["id"] for p in points if "memory_id" in p.get("payload", {})]
    if not wrong_ids:
        print(f"  no wrong-type points found in {collection}")
        return 0
    if dry_run:
        print(f"  [dry-run] would delete {len(wrong_ids)} wrong-type points from {collection}")
        return len(wrong_ids)
    del_url = f"{QDRANT_URL}/collections/{collection}/points/delete"
    _http_post(del_url, {"points": wrong_ids})
    print(f"  deleted {len(wrong_ids)} wrong-type points from {collection}")
    return len(wrong_ids)


# ---------------------------------------------------------------------------
# PRD findings ingestion (--from-prd)
# ---------------------------------------------------------------------------

_COMPONENT_MAP = {
    "switchboard.py":           "inference",
    "agent_executor.py":        "agent",
    "aq-chat":                  "cli",
    "ai_coordination.py":       "coordination",
    "local_agent_runtime.py":   "runtime",
    "chat_intent.py":           "routing",
    "tool_registry.py":         "agent",
    "llm_config.py":            "inference",
    "ai_coordinator_handlers.py": "coordinator",
}
_SEV_VALUE = {"P0": 0.95, "P1": 0.80, "P2": 0.65}
_SEV_ENDORSEMENT = {"P0": 4, "P1": 3, "P2": 2}


def _component_from_file_line(file_line: str) -> str:
    for key, comp in _COMPONENT_MAP.items():
        if key in file_line:
            return comp
    return "harness"


def parse_prd_findings(path: str) -> list:
    """Parse severity matrix tables from a consolidated PRD markdown file.

    Expected format:
      ## Critical Findings — Consolidated Severity Matrix
      ### P0 — Blocking / Security
      | # | Finding | Agent Source | File:Line | Impact |
      |---|...
      | P0-1 | ... | ... | ... | ... |

    Returns list of dicts: {id, severity, finding, agent_source, file_line, impact, component}
    """
    with open(path, encoding="utf-8") as fh:
        text = fh.read()

    section_match = re.search(r"## Critical Findings.*?(?=^## |\Z)", text, re.S | re.M)
    if not section_match:
        print(f"  WARNING: no '## Critical Findings' section found in {path}", file=sys.stderr)
        return []
    section = section_match.group(0)

    findings = []
    current_severity = None
    for line in section.splitlines():
        sev_match = re.match(r"###\s+(P[012])\s*[—–-]", line)
        if sev_match:
            current_severity = sev_match.group(1)
            continue
        if not current_severity or not line.startswith("|"):
            continue
        if re.match(r"\|\s*[-:]+\s*\|", line):
            continue
        cols = [c.strip() for c in line.strip("|").split("|")]
        if len(cols) < 5:
            continue
        row_id, finding_text, agent_source, file_line, impact = (
            cols[0], cols[1], cols[2], cols[3], cols[4]
        )
        if not re.match(r"P[012]-\d+", row_id):
            continue
        finding_text = re.sub(r"`([^`]+)`", r"\1", finding_text)
        file_line     = re.sub(r"`([^`]+)`", r"\1", file_line)
        impact        = re.sub(r"`([^`]+)`", r"\1", impact)
        findings.append({
            "id":           row_id,
            "severity":     current_severity,
            "finding":      finding_text,
            "agent_source": agent_source,
            "file_line":    file_line,
            "impact":       impact,
            "component":    _component_from_file_line(file_line),
        })
    return findings


def findings_to_skills_patterns(findings: list, prd_name: str) -> list:
    records = []
    for f in findings:
        safe_id = re.sub(r"[^a-z0-9_]", "_", f["id"].lower())
        records.append({
            "skill_name":       f"prd_{prd_name}_{safe_id}",
            "description":      f"{f['severity']} — {f['finding']}",
            "usage_pattern":    (
                f"Impact: {f['impact']}. "
                f"File: {f['file_line']}. "
                f"Source: {f['agent_source']}."
            ),
            "success_examples": [],
            "failure_examples": [f["impact"]],
            "prerequisites":    [],
            "related_skills":   [],
            "value_score":      _SEV_VALUE.get(f["severity"], 0.70),
            "last_updated":     NOW,
            "tags":             [f["severity"], f["component"], prd_name],
            "source_prd":       prd_name,
            "file_line":        f["file_line"],
        })
    return records


def findings_to_best_practices(findings: list, prd_name: str) -> list:
    records = []
    for f in findings:
        records.append({
            "category":         f["component"],
            "title":            f"{f['id']}: {f['finding'][:80]}",
            "description":      (
                f"Finding from {prd_name} expert review "
                f"(agents: {f['agent_source']}). "
                f"File: {f['file_line']}. "
                f"Impact: {f['impact']}"
            ),
            "examples":         [],
            "anti_patterns":    [f["impact"]],
            "endorsement_count": _SEV_ENDORSEMENT.get(f["severity"], 2),
            "tags":             [f["severity"], f["component"], prd_name],
            "source_prd":       prd_name,
        })
    return records


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def papers_to_skills_patterns(papers_dir: str) -> list:
    records = []
    for p in sorted(glob.glob(os.path.join(papers_dir, "*.json"))):
        with open(p) as f:
            d = json.load(f)
        arxiv_id = d.get("arxiv_id", "unknown")
        title = d.get("title", "Unknown Title")
        summary = d.get("summary", "")
        imp = d.get("harness_implications")
        safe_id = re.sub(r"[^a-z0-9_]", "_", arxiv_id.lower())
        records.append({
            "skill_name": f"paper_{safe_id}",
            "description": f"Frontier Research: {title}",
            "usage_pattern": imp if imp else f"Abstract: {summary[:250]}...",
            "success_examples": [d.get("url", arxiv_id)],
            "failure_examples": [],
            "prerequisites": ["bge-m3-embeddings"],
            "related_skills": ["aidb-knowledge", "frontier-radar"],
            "value_score": 0.85 if imp else 0.70,
            "last_updated": d.get("ingested_at", NOW),
            "tags": ["frontier-radar", "arxiv", arxiv_id],
            "source_paper": arxiv_id,
            "title": title,
        })
    return records


def papers_to_best_practices(papers_dir: str) -> list:
    records = []
    for p in sorted(glob.glob(os.path.join(papers_dir, "*.json"))):
        with open(p) as f:
            d = json.load(f)
        arxiv_id = d.get("arxiv_id", "unknown")
        title = d.get("title", "Unknown Title")
        summary = d.get("summary", "")
        imp = d.get("harness_implications")
        records.append({
            "category": "frontier-research",
            "title": f"{arxiv_id}: {title[:80]}",
            "description": (
                f"Research finding from {arxiv_id} ({title}). "
                f"Harness implication: {imp if imp else summary[:200]}"
            ),
            "examples": [d.get("url", "")],
            "anti_patterns": [],
            "endorsement_count": 3 if imp else 1,
            "tags": ["frontier-radar", "arxiv", arxiv_id],
            "source_paper": arxiv_id,
        })
    return records

SEED_DATA = {
    "error-solutions":  ERROR_SOLUTIONS,
    "skills-patterns":  SKILLS_PATTERNS,
    "best-practices":   BEST_PRACTICES,
}


def seed_collection(name: str, records: list, dry_run: bool, clear_wrong: bool) -> None:
    print(f"\n--- {name} ({len(records)} records) ---")

    if clear_wrong and name == "error-solutions":
        _clear_wrong_type_points(name, dry_run=dry_run)

    points = []
    for i, rec in enumerate(records):
        text = _text_for_embed(rec, name)
        print(f"  [{i+1}/{len(records)}] embedding: {text[:60]}...")
        if not dry_run:
            vector = embed(text)
        else:
            vector = [0.0] * 1024  # placeholder
        points.append({
            "id":      str(uuid.uuid4()),
            "vector":  vector,
            "payload": rec,
        })

    upsert_points(name, points, dry_run=dry_run)


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed RAG knowledge collections")
    parser.add_argument("--dry-run", action="store_true", help="Print what would be done, no writes")
    parser.add_argument("--collection", default="all", help="Collection to seed (default: all)")
    parser.add_argument("--clear-wrong-type", action="store_true",
                        help="Delete wrong-schema points from error-solutions before seeding")
    parser.add_argument("--from-prd", metavar="PATH",
                        help="Parse severity matrix tables from PRD and seed skills-patterns + best-practices")
    parser.add_argument("--from-papers", metavar="DIR",
                        help="Parse frontier radar paper summaries from directory and seed skills-patterns + best-practices")
    parser.add_argument("--collections", nargs="+",
                        default=["skills-patterns", "best-practices"],
                        metavar="COLLECTION",
                        help="Collections to seed when using --from-prd (default: skills-patterns best-practices)")
    args = parser.parse_args()

    if args.from_prd:
        print(f"Parsing PRD findings from: {args.from_prd}")
        findings = parse_prd_findings(args.from_prd)
        if not findings:
            print("No findings parsed — check PRD format.", file=sys.stderr)
            sys.exit(1)
        p0 = sum(1 for f in findings if f["severity"] == "P0")
        p1 = sum(1 for f in findings if f["severity"] == "P1")
        p2 = sum(1 for f in findings if f["severity"] == "P2")
        print(f"Parsed {len(findings)} findings ({p0} P0, {p1} P1, {p2} P2)")
        prd_name = os.path.splitext(os.path.basename(args.from_prd))[0]
        prd_name = re.sub(r"-PRD-CONSOLIDATED$|-PRD$", "", prd_name)

        prd_collections: dict = {}
        if "skills-patterns" in args.collections:
            prd_collections["skills-patterns"] = findings_to_skills_patterns(findings, prd_name)
        if "best-practices" in args.collections:
            prd_collections["best-practices"] = findings_to_best_practices(findings, prd_name)

        total = 0
        for name, records in prd_collections.items():
            seed_collection(name, records, dry_run=args.dry_run, clear_wrong=False)
            total += len(records)
        print(f"\ndone — {total} records processed across {len(prd_collections)} collections (from PRD)")
        return

    if args.from_papers:
        print(f"Parsing radar papers from: {args.from_papers}")
        paper_collections: dict = {}
        if "skills-patterns" in args.collections:
            paper_collections["skills-patterns"] = papers_to_skills_patterns(args.from_papers)
        if "best-practices" in args.collections:
            paper_collections["best-practices"] = papers_to_best_practices(args.from_papers)

        total = 0
        for name, records in paper_collections.items():
            seed_collection(name, records, dry_run=args.dry_run, clear_wrong=False)
            total += len(records)
        print(f"\ndone — {total} records processed across {len(paper_collections)} collections (from papers)")
        return

    collections = SEED_DATA if args.collection == "all" else {args.collection: SEED_DATA[args.collection]}

    total = 0
    for name, records in collections.items():
        seed_collection(name, records, dry_run=args.dry_run, clear_wrong=args.clear_wrong_type)
        total += len(records)

    print(f"\ndone — {total} records processed across {len(collections)} collections")


if __name__ == "__main__":
    main()
