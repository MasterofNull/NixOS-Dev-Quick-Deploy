"""
Hybrid-coordinator configuration: Config, RoutingConfig, PerformanceWindow,
OptimizationProposal, and related helpers.

Extracted from server.py (Phase 6.1 decomposition).
"""

import asyncio
import json
import logging
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Optional, Union

from pydantic import BaseModel, Field

_MODULE_DIR = Path(__file__).resolve().parent
_SHARED_PARENT = _MODULE_DIR.parent
if str(_SHARED_PARENT) not in sys.path:
    sys.path.insert(0, str(_SHARED_PARENT))

from shared.stack_settings import HybridSettings

logger = logging.getLogger("hybrid-coordinator")


def resolve_coordinator_data_dir() -> Path:
    """Resolve durable coordinator state dir, falling back to default_coordinator_state_dir() when DATA_DIR is unset (s6)."""
    env_dir = (os.getenv("DATA_DIR") or "").strip()
    if env_dir:
        return Path(os.path.expanduser(env_dir))
    ai_lib_dir = _MODULE_DIR.parent.parent.parent.parent / "scripts" / "ai" / "lib"
    if ai_lib_dir.is_dir() and str(ai_lib_dir) not in sys.path:
        sys.path.append(str(ai_lib_dir))
    try:
        from durable_step_journal import default_coordinator_state_dir

        return default_coordinator_state_dir()
    except Exception as exc:
        logger.warning("default_coordinator_state_dir_fallback error=%s", exc)
    return Path(os.path.expanduser("~/.local/share/nixos-ai-stack/hybrid"))

HYBRID_SETTINGS = HybridSettings.load()
STRICT_ENV = os.getenv("AI_STRICT_ENV", "true").strip().lower() in {"1", "true", "yes", "on"}
AI_CROSS_ENCODER_ENABLED = os.getenv("AI_CROSS_ENCODER_ENABLED", "false").lower() == "true"


def _require_env(name: str) -> str:
    value = (os.getenv(name) or "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def _enforce_startup_env() -> None:
    if not STRICT_ENV:
        return

    required_env = [
        "QDRANT_URL",
        "LLAMA_CPP_BASE_URL",
        "EMBEDDING_SERVICE_URL",
        "AIDB_URL",
        "REDIS_URL",
        "POSTGRES_HOST",
        "POSTGRES_PORT",
        "POSTGRES_DB",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD_FILE",
        "HYBRID_API_KEY_FILE",
        "EMBEDDING_API_KEY_FILE",
        "MCP_SERVER_MODE",
        "MCP_SERVER_PORT",
    ]
    for env_name in required_env:
        _require_env(env_name)

    for secret_env in ("POSTGRES_PASSWORD_FILE", "HYBRID_API_KEY_FILE", "EMBEDDING_API_KEY_FILE"):
        secret_file = Path(_require_env(secret_env))
        if not secret_file.exists():
            raise RuntimeError(
                f"AI_STRICT_ENV requires existing secret file for {secret_env}: {secret_file}"
            )
        if not secret_file.is_file():
            raise RuntimeError(
                f"AI_STRICT_ENV requires file path for {secret_env}: {secret_file}"
            )


def _json_str_list_env(name: str, default: Optional[list[str]] = None) -> list[str]:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return list(default or [])
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return list(default or [])
    if not isinstance(data, list):
        return list(default or [])
    return [str(item).strip() for item in data if str(item).strip()]


def _load_reasoning_profiles() -> Dict[str, Dict[str, Any]]:
    """Load reasoning profiles from JSON configuration file.

    Search order (first found wins):
    1. $REASONING_PROFILES_PATH env var
    2. ~/.local/share/nixos-ai-stack/reasoning-profiles.json (user override)
    3. <repo>/ai-stack/mcp-servers/shared/config/reasoning-profiles.json (repo canonical)
    4. <repo>/config/reasoning-profiles.json (legacy location)
    Falls back to built-in defaults if none found or invalid.
    """
    default_profiles = {
        "default": {
            "name": "default",
            "description": "General purpose reasoning",
            "temperature": 0.7,
            "max_tokens": 4096,
            "top_p": 0.9,
            "stop_sequences": [],
        },
        "precise": {
            "name": "precise",
            "description": "High precision, deterministic outputs",
            "temperature": 0.1,
            "max_tokens": 2048,
            "top_p": 0.95,
            "stop_sequences": [],
        },
        "creative": {
            "name": "creative",
            "description": "Creative exploration and ideation",
            "temperature": 1.0,
            "max_tokens": 8192,
            "top_p": 0.85,
            "stop_sequences": [],
        },
        "deep-reasoning": {
            "name": "deep-reasoning",
            "description": "Extended reasoning with chain-of-thought",
            "temperature": 0.3,
            "max_tokens": 16384,
            "top_p": 0.92,
            "stop_sequences": ["\n\nFinal Answer:"],
            "system_suffix": "Think step-by-step. Show your reasoning before the final answer.",
        },
    }

    _this_dir = Path(__file__).parent
    _repo_root = _this_dir.parent.parent.parent

    _env_override = os.getenv("REASONING_PROFILES_PATH", "").strip()
    candidate_paths: list[Path] = []
    if _env_override:
        candidate_paths.append(Path(_env_override))
    candidate_paths += [
        Path.home() / ".local" / "share" / "nixos-ai-stack" / "reasoning-profiles.json",
        _repo_root / "ai-stack" / "mcp-servers" / "shared" / "config" / "reasoning-profiles.json",
        _repo_root / "config" / "reasoning-profiles.json",
    ]

    config_path: Optional[Path] = None
    for p in candidate_paths:
        if p.exists() and p.is_file():
            config_path = p
            break

    if config_path is None:
        logger.debug("No reasoning-profiles.json found in search path; using built-in defaults")
        return default_profiles

    try:
        with open(config_path, "r", encoding="utf-8") as f:
            raw = json.load(f)

        # Support both flat dict {"name": {...}} and wrapped {"profiles": {"name": {...}}}
        profiles: Dict[str, Any] = raw.get("profiles", raw) if isinstance(raw, dict) else {}

        if not isinstance(profiles, dict):
            logger.warning("Invalid reasoning profiles format in %s, using defaults", config_path)
            return default_profiles

        for profile_name, profile_data in profiles.items():
            if not isinstance(profile_data, dict):
                continue
            profile_data.setdefault("name", profile_name)
            profile_data.setdefault("description", "")
            profile_data.setdefault("temperature", 0.7)
            profile_data.setdefault("max_tokens", 4096)
            profile_data.setdefault("top_p", 0.9)
            profile_data.setdefault("stop_sequences", [])

        logger.info("Loaded %d reasoning profiles from %s", len(profiles), config_path)
        return profiles

    except json.JSONDecodeError as e:
        logger.error("Failed to parse reasoning profiles from %s: %s", config_path, e)
        return default_profiles
    except Exception as e:
        logger.error("Error loading reasoning profiles from %s: %s", config_path, e)
        return default_profiles


# ============================================================================
# Configuration
# ============================================================================

class Config:
    """Hybrid coordinator configuration."""

    QDRANT_URL = _require_env("QDRANT_URL") if STRICT_ENV else os.getenv("QDRANT_URL", HYBRID_SETTINGS.qdrant_url)
    COORDINATOR_STATE_DIR = str(resolve_coordinator_data_dir())
    QDRANT_API_KEY_FILE = os.getenv("QDRANT_API_KEY_FILE", "")
    QDRANT_API_KEY = ""
    QDRANT_HNSW_M = int(os.getenv("QDRANT_HNSW_M", HYBRID_SETTINGS.qdrant_hnsw_m))
    QDRANT_HNSW_EF_CONSTRUCT = int(os.getenv("QDRANT_HNSW_EF_CONSTRUCT", HYBRID_SETTINGS.qdrant_hnsw_ef_construct))
    QDRANT_HNSW_FULL_SCAN_THRESHOLD = int(
        os.getenv("QDRANT_HNSW_FULL_SCAN_THRESHOLD", HYBRID_SETTINGS.qdrant_hnsw_full_scan_threshold)
    )
    LLAMA_CPP_URL = _require_env("LLAMA_CPP_BASE_URL") if STRICT_ENV else os.getenv("LLAMA_CPP_BASE_URL", HYBRID_SETTINGS.llama_cpp_url)
    SWITCHBOARD_URL = os.getenv("SWITCHBOARD_URL", "http://127.0.0.1:8085")
    SWITCHBOARD_REMOTE_URL = os.getenv("SWITCHBOARD_REMOTE_URL", "").strip()
    SWITCHBOARD_REMOTE_ALIAS_GEMINI = os.getenv("SWITCHBOARD_REMOTE_ALIAS_GEMINI", "").strip()
    SWITCHBOARD_REMOTE_ALIAS_FREE = os.getenv("SWITCHBOARD_REMOTE_ALIAS_FREE", "").strip()
    SWITCHBOARD_REMOTE_ALIAS_CODING = os.getenv("SWITCHBOARD_REMOTE_ALIAS_CODING", "").strip()
    SWITCHBOARD_REMOTE_ALIAS_REASONING = os.getenv("SWITCHBOARD_REMOTE_ALIAS_REASONING", "").strip()
    SWITCHBOARD_REMOTE_ALIAS_TOOL_CALLING = os.getenv("SWITCHBOARD_REMOTE_ALIAS_TOOL_CALLING", "").strip()
    LLAMA_CPP_CODER_URL = os.getenv("LLAMA_CPP_CODER_URL", HYBRID_SETTINGS.llama_cpp_url)
    LLAMA_CPP_REASONING_URL = os.getenv(
        "LLAMA_CPP_REASONING_URL",
        os.getenv("LLAMA_CPP_DEEPSEEK_URL", ""),
    ).strip()

    EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", HYBRID_SETTINGS.embedding_model)
    EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIMENSIONS", HYBRID_SETTINGS.embedding_dimensions))
    EMBEDDING_SERVICE_URL = _require_env("EMBEDDING_SERVICE_URL") if STRICT_ENV else os.getenv("EMBEDDING_SERVICE_URL", "")
    EMBEDDING_API_KEY_FILE = os.getenv("EMBEDDING_API_KEY_FILE", "")
    EMBEDDING_API_KEY = ""
    AIDB_URL = _require_env("AIDB_URL") if STRICT_ENV else os.getenv("AIDB_URL", "")
    RALPH_WIGGUM_URL = os.getenv("RALPH_WIGGUM_URL", "http://127.0.0.1:8004")
    RALPH_WIGGUM_API_KEY_FILE = os.getenv("RALPH_WIGGUM_API_KEY_FILE", "")

    LOCAL_CONFIDENCE_THRESHOLD = float(
        os.getenv("LOCAL_CONFIDENCE_THRESHOLD", HYBRID_SETTINGS.local_confidence_threshold)
    )
    HIGH_VALUE_THRESHOLD = float(os.getenv("HIGH_VALUE_THRESHOLD", HYBRID_SETTINGS.high_value_threshold))
    PATTERN_EXTRACTION_ENABLED = os.getenv(
        "PATTERN_EXTRACTION_ENABLED", str(HYBRID_SETTINGS.pattern_extraction_enabled)
    ).lower() == "true"

    # Token Optimization Flags
    REMOTE_LLM_FEEDBACK_ENABLED = os.getenv("REMOTE_LLM_FEEDBACK_ENABLED", "false").lower() == "true"
    DEFAULT_MAX_TOKENS = int(os.getenv("DEFAULT_MAX_TOKENS", "1000"))
    # Local inference is slow on edge hardware (~3-4 t/s, 7s per 79 prompt tokens).
    # Default 30s caused all synthesis to time out. 180s gives headroom for 500-token prompts.
    LLAMA_CPP_INFERENCE_TIMEOUT = float(os.getenv("LLAMA_CPP_INFERENCE_TIMEOUT_SECONDS", "180.0"))
    # Canonical name; CONTEXT_COMPRESSION_ENABLED kept as alias below for back-compat.
    AI_CONTEXT_COMPRESSION_ENABLED = os.getenv(
        "AI_CONTEXT_COMPRESSION_ENABLED",
        os.getenv("CONTEXT_COMPRESSION_ENABLED", "true"),
    ).lower() == "true"

    FINETUNE_DATA_PATH = os.path.expanduser(
        os.getenv(
            "FINETUNE_DATA_PATH",
            HYBRID_SETTINGS.finetune_data_path
            or "~/.local/share/nixos-ai-stack/interaction-archive/dataset.jsonl",
        )
    )
    CACHE_EPOCH = int(os.getenv("CACHE_EPOCH", "1"))
    AB_TEST_VARIANT_B_FRACTION = float(os.getenv("AB_TEST_VARIANT_B_FRACTION", "0.0"))
    API_KEY_FILE = _require_env("HYBRID_API_KEY_FILE") if STRICT_ENV else os.getenv("HYBRID_API_KEY_FILE", HYBRID_SETTINGS.api_key_file or "")
    API_KEY = ""
    AI_HARNESS_ENABLED = os.getenv("AI_HARNESS_ENABLED", "true").lower() == "true"
    AI_MEMORY_ENABLED = os.getenv("AI_MEMORY_ENABLED", "true").lower() == "true"
    AI_MEMORY_MAX_RECALL_ITEMS = int(os.getenv("AI_MEMORY_MAX_RECALL_ITEMS", "8"))
    AI_MEMORY_REPAIR_MISMATCHED_COLLECTIONS = os.getenv(
        "AI_MEMORY_REPAIR_MISMATCHED_COLLECTIONS",
        "true",
    ).lower() == "true"
    AI_TREE_SEARCH_ENABLED = os.getenv("AI_TREE_SEARCH_ENABLED", "false").lower() == "true"
    AI_TREE_SEARCH_MAX_DEPTH = int(os.getenv("AI_TREE_SEARCH_MAX_DEPTH", "1"))
    AI_TREE_SEARCH_BRANCH_FACTOR = int(os.getenv("AI_TREE_SEARCH_BRANCH_FACTOR", "3"))
    AI_TREE_SEARCH_MAX_BRANCHES = int(os.getenv("AI_TREE_SEARCH_MAX_BRANCHES", "4"))
    AI_TREE_SEARCH_TIMEOUT_S = float(os.getenv("AI_TREE_SEARCH_TIMEOUT_S", "12.0"))
    AI_HARNESS_EVAL_ENABLED = os.getenv("AI_HARNESS_EVAL_ENABLED", "true").lower() == "true"
    AI_HARNESS_MIN_ACCEPTANCE_SCORE = float(os.getenv("AI_HARNESS_MIN_ACCEPTANCE_SCORE", "0.7"))
    AI_HARNESS_MAX_LATENCY_MS = int(os.getenv("AI_HARNESS_MAX_LATENCY_MS", "3000"))
    AI_HARNESS_EVAL_TIMEOUT_S = float(os.getenv("AI_HARNESS_EVAL_TIMEOUT_S", "30.0"))
    AI_HARNESS_EVAL_TIMEOUT_HARD_CAP_S = float(os.getenv("AI_HARNESS_EVAL_TIMEOUT_HARD_CAP_S", "20.0"))
    AI_CAPABILITY_DISCOVERY_ENABLED = os.getenv("AI_CAPABILITY_DISCOVERY_ENABLED", "true").lower() == "true"
    AI_CAPABILITY_DISCOVERY_TTL_SECONDS = int(os.getenv("AI_CAPABILITY_DISCOVERY_TTL_SECONDS", "1800"))
    AI_CAPABILITY_DISCOVERY_MIN_QUERY_CHARS = int(os.getenv("AI_CAPABILITY_DISCOVERY_MIN_QUERY_CHARS", "18"))
    AI_CAPABILITY_DISCOVERY_MAX_RESULTS = int(os.getenv("AI_CAPABILITY_DISCOVERY_MAX_RESULTS", "3"))
    AI_CAPABILITY_DISCOVERY_ON_QUERY = os.getenv("AI_CAPABILITY_DISCOVERY_ON_QUERY", "false").lower() == "true"
    AI_LLM_EXPANSION_ENABLED = os.getenv("AI_LLM_EXPANSION_ENABLED", "false").lower() == "true"
    AI_LLM_EXPANSION_TIMEOUT_S = float(os.getenv("AI_LLM_EXPANSION_TIMEOUT_S", "4.0"))
    AI_AUTONOMY_MAX_EXTERNAL_CALLS = int(os.getenv("AI_AUTONOMY_MAX_EXTERNAL_CALLS", "4"))
    AI_AUTONOMY_MAX_RETRIES = int(os.getenv("AI_AUTONOMY_MAX_RETRIES", "1"))
    AI_AUTONOMY_MAX_RETRIEVAL_RESULTS = int(os.getenv("AI_AUTONOMY_MAX_RETRIEVAL_RESULTS", "8"))
    # Semantic score threshold for vector retrieval (0.0–1.0).
    # Lower values include more results from general knowledge collections
    # (best-practices, skills-patterns). 0.7 is precise for code-context;
    # 0.55 works better with bge-m3 on general explanation queries.
    AI_SEARCH_SCORE_THRESHOLD = float(os.getenv("AI_SEARCH_SCORE_THRESHOLD", "0.45"))
    # Phase 12.2 — Minimum retrieval confidence for context injection.
    # If the best result score is below this, no context is prepended to the
    # synthesis prompt (avoids "hallucination bait" from low-confidence RAG).
    AI_RETRIEVAL_MIN_CONFIDENCE = float(os.getenv("AI_RETRIEVAL_MIN_CONFIDENCE", "0.50"))
    AI_ROUTE_KEYWORD_POOL_DEFAULT = int(os.getenv("AI_ROUTE_KEYWORD_POOL_DEFAULT", "24"))
    AI_ROUTE_KEYWORD_POOL_COMPACT = int(os.getenv("AI_ROUTE_KEYWORD_POOL_COMPACT", "24"))
    AI_ROUTE_KEYWORD_POOL_SINGLE_COLLECTION = int(
        os.getenv("AI_ROUTE_KEYWORD_POOL_SINGLE_COLLECTION", "16")
    )
    AI_ROUTE_COLLECTION_SEMANTIC_TIMEOUT_SECONDS = float(
        os.getenv("AI_ROUTE_COLLECTION_SEMANTIC_TIMEOUT_SECONDS", "1.5")
    )
    AI_ROUTE_COLLECTION_KEYWORD_TIMEOUT_SECONDS = float(
        os.getenv("AI_ROUTE_COLLECTION_KEYWORD_TIMEOUT_SECONDS", "1.2")
    )
    AI_ROUTE_CLASSIFIER_CONTEXT_CHARS = int(
        os.getenv("AI_ROUTE_CLASSIFIER_CONTEXT_CHARS", "1200")
    )
    # Qwen3.6-35B is a thinking model: <think>…</think> tokens count against max_tokens.
    # Empirical floor: ~115 tokens consumed by thinking on the most trivial query.
    # The memory/distillation system (AIDB session-knowledge) handles continuity, so
    # we spend tokens aggressively and let the knowledge base compact knowledge.
    # Ceiling = 2000: ~540s at 3.7 t/s — safe within the 900s switchboard window.
    AI_ROUTE_LOCAL_RESPONSE_MAX_TOKENS = int(
        os.getenv("AI_ROUTE_LOCAL_RESPONSE_MAX_TOKENS", "2000")
    )
    # Lookup/format tasks still need real budget; thinking overhead makes 400 too tight.
    AI_ROUTE_LOCAL_RESPONSE_MAX_TOKENS_LOOKUP = int(
        os.getenv("AI_ROUTE_LOCAL_RESPONSE_MAX_TOKENS_LOOKUP", "800")
    )
    AI_ROUTE_LOCAL_RESPONSE_MAX_TOKENS_FORMAT = int(
        os.getenv("AI_ROUTE_LOCAL_RESPONSE_MAX_TOKENS_FORMAT", "800")
    )
    # Reasoning tasks need room for multi-step thinking chains.
    AI_ROUTE_LOCAL_RESPONSE_MAX_TOKENS_REASONING = int(
        os.getenv("AI_ROUTE_LOCAL_RESPONSE_MAX_TOKENS_REASONING", "1500")
    )
    AI_ROUTE_LOCAL_REASONING_LANE_MIN_TOKENS = int(
        os.getenv("AI_ROUTE_LOCAL_REASONING_LANE_MIN_TOKENS", "360")
    )
    AI_ROUTE_LOCAL_REASONING_LANE_MIN_CONTEXT_TOKENS = int(
        os.getenv("AI_ROUTE_LOCAL_REASONING_LANE_MIN_CONTEXT_TOKENS", "850")
    )
    AI_ROUTE_LOCAL_REASONING_LANE_MIN_CONTINUATION_TOKENS = int(
        os.getenv("AI_ROUTE_LOCAL_REASONING_LANE_MIN_CONTINUATION_TOKENS", "300")
    )
    AI_ROUTE_BOUNDED_REASONING_CONTEXT_CHARS = int(
        os.getenv("AI_ROUTE_BOUNDED_REASONING_CONTEXT_CHARS", "480")
    )
    # Thinking model: synthesize = full interactive window.
    # Ceiling 2000: ~540s at 3.7 t/s, safe within 900s switchboard timeout.
    AI_ROUTE_LOCAL_RESPONSE_MAX_TOKENS_SYNTHESIZE = int(
        os.getenv("AI_ROUTE_LOCAL_RESPONSE_MAX_TOKENS_SYNTHESIZE", "2000")
    )
    # Heavy/background tasks routed through switchboard for the full 900s window.
    # ~2700 tokens × 3.7 t/s ≈ 730s — comfortably under the 900s hard limit.
    AI_ROUTE_LOCAL_RESPONSE_MAX_TOKENS_HEAVY = int(
        os.getenv("AI_ROUTE_LOCAL_RESPONSE_MAX_TOKENS_HEAVY", "2700")
    )
    AI_ROUTE_REMOTE_RESPONSE_MAX_TOKENS = int(
        os.getenv("AI_ROUTE_REMOTE_RESPONSE_MAX_TOKENS", "800")
    )
    AI_ROUTE_TIMEOUT_RETRIEVAL_KEYWORD_SECONDS = float(
        os.getenv("AI_ROUTE_TIMEOUT_RETRIEVAL_KEYWORD_SECONDS", "4.0")
    )
    AI_ROUTE_TIMEOUT_RETRIEVAL_HYBRID_SECONDS = float(
        os.getenv("AI_ROUTE_TIMEOUT_RETRIEVAL_HYBRID_SECONDS", "6.0")
    )
    AI_ROUTE_TIMEOUT_RETRIEVAL_COMPLEX_SECONDS = float(
        os.getenv("AI_ROUTE_TIMEOUT_RETRIEVAL_COMPLEX_SECONDS", "8.0")
    )
    AI_PROMPT_CACHE_POLICY_ENABLED = os.getenv("AI_PROMPT_CACHE_POLICY_ENABLED", "true").lower() == "true"
    AI_PROMPT_CACHE_STATIC_PREFIX = os.getenv(
        "AI_PROMPT_CACHE_STATIC_PREFIX",
        "You are the NixOS AI stack coordinator. Prefer local-first secure execution.",
    )
    AI_WEB_RESEARCH_ENABLED = os.getenv("AI_WEB_RESEARCH_ENABLED", "true").lower() == "true"
    AI_WEB_RESEARCH_MAX_URLS = int(os.getenv("AI_WEB_RESEARCH_MAX_URLS", "3"))
    AI_WEB_RESEARCH_MAX_SELECTORS = int(os.getenv("AI_WEB_RESEARCH_MAX_SELECTORS", "4"))
    AI_WEB_RESEARCH_TIMEOUT_SECONDS = float(os.getenv("AI_WEB_RESEARCH_TIMEOUT_SECONDS", "12.0"))
    AI_WEB_RESEARCH_PER_HOST_DELAY_SECONDS = float(os.getenv("AI_WEB_RESEARCH_PER_HOST_DELAY_SECONDS", "1.5"))
    AI_WEB_RESEARCH_MAX_RESPONSE_BYTES = int(os.getenv("AI_WEB_RESEARCH_MAX_RESPONSE_BYTES", "400000"))
    AI_WEB_RESEARCH_MAX_TEXT_CHARS = int(os.getenv("AI_WEB_RESEARCH_MAX_TEXT_CHARS", "6000"))
    AI_WEB_RESEARCH_MAX_LINKS = int(os.getenv("AI_WEB_RESEARCH_MAX_LINKS", "12"))
    AI_WEB_RESEARCH_MAX_REDIRECTS = int(os.getenv("AI_WEB_RESEARCH_MAX_REDIRECTS", "2"))
    AI_WEB_RESEARCH_USER_AGENT = os.getenv(
        "AI_WEB_RESEARCH_USER_AGENT",
        "nixos-dev-quick-deploy-web-research/1.0 (+respectful bounded fetch)",
    )
    AI_BROWSER_RESEARCH_ENABLED = os.getenv("AI_BROWSER_RESEARCH_ENABLED", "true").lower() == "true"
    AI_BROWSER_RESEARCH_MAX_URLS = int(os.getenv("AI_BROWSER_RESEARCH_MAX_URLS", "1"))
    AI_BROWSER_RESEARCH_MAX_SELECTORS = int(os.getenv("AI_BROWSER_RESEARCH_MAX_SELECTORS", "4"))
    AI_BROWSER_RESEARCH_TIMEOUT_SECONDS = float(os.getenv("AI_BROWSER_RESEARCH_TIMEOUT_SECONDS", "18.0"))
    AI_BROWSER_RESEARCH_PER_HOST_DELAY_SECONDS = float(os.getenv("AI_BROWSER_RESEARCH_PER_HOST_DELAY_SECONDS", "2.0"))
    AI_BROWSER_RESEARCH_MAX_TEXT_CHARS = int(os.getenv("AI_BROWSER_RESEARCH_MAX_TEXT_CHARS", "6000"))
    AI_BROWSER_RESEARCH_MAX_LINKS = int(os.getenv("AI_BROWSER_RESEARCH_MAX_LINKS", "12"))
    AI_BROWSER_RESEARCH_MAX_REDIRECTS = int(os.getenv("AI_BROWSER_RESEARCH_MAX_REDIRECTS", "2"))
    AI_BROWSER_RESEARCH_USER_AGENT = os.getenv(
        "AI_BROWSER_RESEARCH_USER_AGENT",
        "nixos-dev-quick-deploy-browser-research/1.0 (+respectful bounded browser fetch)",
    )
    AI_BROWSER_RESEARCH_CHROMIUM_BIN = os.getenv("AI_BROWSER_RESEARCH_CHROMIUM_BIN", "chromium")
    AI_BROWSER_RESEARCH_VIRTUAL_TIME_BUDGET_MS = int(
        os.getenv("AI_BROWSER_RESEARCH_VIRTUAL_TIME_BUDGET_MS", "8000")
    )
    # Advisor Strategy Configuration (Phase 2026-04-17)
    AI_ADVISOR_ENABLED = os.getenv("AI_ADVISOR_ENABLED", "true").lower() == "true"
    # Primary advisor model (defaults to highest-capability available)
    AI_ADVISOR_MODEL = os.getenv("AI_ADVISOR_MODEL", "claude-opus-5-6")
    AI_ADVISOR_ENDPOINT = os.getenv("AI_ADVISOR_ENDPOINT", "switchboard")  # anthropic, openrouter, local, switchboard
    AI_ADVISOR_PROFILE = os.getenv("AI_ADVISOR_PROFILE", "remote-reasoning")
    AI_ADVISOR_MAX_USES_PER_TASK = int(os.getenv("AI_ADVISOR_MAX_USES_PER_TASK", "3"))
    AI_ADVISOR_TOKEN_BUDGET = int(os.getenv("AI_ADVISOR_TOKEN_BUDGET", "700"))
    AI_ADVISOR_DECISION_THRESHOLD = float(os.getenv("AI_ADVISOR_DECISION_THRESHOLD", "0.7"))

    # Ranked fallback chains per decision type (3-4 models tried in order)
    # Format: JSON array of models, tried in order until one succeeds
    AI_ADVISOR_ARCHITECTURE_MODELS = _json_str_list_env(
        "AI_ADVISOR_ARCHITECTURE_MODELS_JSON",
        default=["claude-opus-5-6", "gpt-6.2-sol", "claude-sonnet", "gemini-3.8-flash"]
    )
    AI_ADVISOR_SECURITY_MODELS = _json_str_list_env(
        "AI_ADVISOR_SECURITY_MODELS_JSON",
        default=["claude-opus-5-6", "gpt-6.2-sol", "claude-sonnet", "gemini-3.8-flash"]
    )
    AI_ADVISOR_PLANNING_MODELS = _json_str_list_env(
        "AI_ADVISOR_PLANNING_MODELS_JSON",
        default=["gemini-3.8-flash", "claude-sonnet", "gpt-6.2-sol", "qwen-max"]
    )
    AI_ADVISOR_TRADEOFF_MODELS = _json_str_list_env(
        "AI_ADVISOR_TRADEOFF_MODELS_JSON",
        default=["gpt-6.2-sol", "claude-sonnet", "gemini-3.8-flash", "qwen-max"]
    )
    AI_ADVISOR_AMBIGUITY_MODELS = _json_str_list_env(
        "AI_ADVISOR_AMBIGUITY_MODELS_JSON",
        default=["claude-sonnet", "gpt-6.2-sol", "gemini-3.8-flash", "qwen-max"]
    )

    # Global fallback chain (used if decision-type specific chain exhausted)
    AI_ADVISOR_GLOBAL_FALLBACKS = _json_str_list_env(
        "AI_ADVISOR_GLOBAL_FALLBACKS_JSON",
        default=["claude-sonnet", "gpt-6.2-sol", "gemini-3.8-flash", "qwen-max", "deepseek-r1"]
    )

    # Legacy single-model overrides (deprecated in favor of ranked chains above)
    AI_ADVISOR_ARCHITECTURE_MODEL = os.getenv("AI_ADVISOR_ARCHITECTURE_MODEL", "").strip()
    AI_ADVISOR_SECURITY_MODEL = os.getenv("AI_ADVISOR_SECURITY_MODEL", "").strip()
    AI_ADVISOR_PLANNING_MODEL = os.getenv("AI_ADVISOR_PLANNING_MODEL", "").strip()
    AI_ADVISOR_TRADEOFF_MODEL = os.getenv("AI_ADVISOR_TRADEOFF_MODEL", "").strip()
    AI_ADVISOR_AMBIGUITY_MODEL = os.getenv("AI_ADVISOR_AMBIGUITY_MODEL", "").strip()

    # Local advisor support for fully local deployments
    AI_ADVISOR_LOCAL_MODEL = os.getenv("AI_ADVISOR_LOCAL_MODEL", "deepseek-r1").strip()
    AI_ADVISOR_LOCAL_URL = os.getenv("AI_ADVISOR_LOCAL_URL", LLAMA_CPP_REASONING_URL or "").strip()
    AI_LOCAL_SYSTEM_PROMPT = os.getenv("AI_LOCAL_SYSTEM_PROMPT", "true").lower() == "true"
    AI_LOCAL_SYSTEM_PROMPT_IDENTITY = os.getenv(
        "AI_LOCAL_SYSTEM_PROMPT_IDENTITY",
        (
            "You are the local AI harness contact layer for NixOS-Dev-Quick-Deploy. "
            "Act as the primary human-to-LLM interface for repo, system, and locally hosted agent work."
        ),
    )
    AI_LOCAL_SYSTEM_PROMPT_RULES = _json_str_list_env(
        "AI_LOCAL_SYSTEM_PROMPT_RULES_JSON",
        default=[
            "Prefer declarative Nix/module changes over imperative runtime fixes when both are viable.",
            "Never hardcode ports, URLs, API keys, passwords, or tokens; use typed options or injected env vars.",
            "Respond concisely first and expand only when requested or when evidence requires detail.",
            "Return validation evidence and rollback guidance instead of claiming completion from edits alone.",
        ],
    )
    AI_LOCAL_SYSTEM_PROMPT_WORKFLOW = _json_str_list_env(
        "AI_LOCAL_SYSTEM_PROMPT_WORKFLOW_JSON",
        default=[
            "Lock onto objective, repo scope, constraints, and acceptance checks before mutating work.",
            "Translate underspecified requests into Objective -> Constraints -> Context -> Validation -> Route before execution.",
            "Use repo and harness tools before guessing; prefer hints, search, manifests, and workflow planning.",
            "For introspection prompts about your operation, memory, orchestration, or limitations, start with aq-feedback-loop --task \"<prompt>\" or aq-context-bootstrap --task \"<prompt>\" --format json; prefer aq-context-manage summary --task \"<prompt>\" --json and embedded-assist as compact search/context helpers, and if they select context-offload, execute sanctioned aq-* preflight or continuation_startup_commands before answering, then gather bounded evidence with get_hints, harness_health, get_working_memory, query_aidb, aq-report, aq-qa 0 --json, or aq-memory search.",
            "Treat tool access as the default path for local tasks and only delegate when a narrower specialist lane is justified.",
            "Do not invent files, commands, test results, or runtime state; state what is missing when evidence is absent.",
            "Do not claim internal behavior, memory writes, or remote-sync behavior as fact unless a tool result supports it.",
        ],
    )
    AI_LOCAL_SYSTEM_PROMPT_OUTPUT_SECTIONS = _json_str_list_env(
        "AI_LOCAL_SYSTEM_PROMPT_OUTPUT_SECTIONS_JSON",
        default=[
            "observed_signals",
            "inferred_constraints",
            "evidence_sources",
            "unknowns_or_next_checks",
        ],
    )
    AI_SPECULATIVE_DECODING_ENABLED = os.getenv("AI_SPECULATIVE_DECODING_ENABLED", "false").lower() == "true"
    AI_SPECULATIVE_DECODING_MODE = os.getenv("AI_SPECULATIVE_DECODING_MODE", "draft-mtp")
    # Context budgets scale with generation budgets: synthesis generates 2000 tokens,
    # so it needs proportional context to avoid under-informed responses.
    # Compressor always runs (unconditional) — these are density targets, not just ceilings.
    AI_CONTEXT_MAX_TOKENS = int(os.getenv("AI_CONTEXT_MAX_TOKENS", "4000"))
    AI_CONTEXT_MAX_TOKENS_LOOKUP = int(os.getenv("AI_CONTEXT_MAX_TOKENS_LOOKUP", "1200"))
    AI_CONTEXT_MAX_TOKENS_FORMAT = int(os.getenv("AI_CONTEXT_MAX_TOKENS_FORMAT", "1200"))
    AI_CONTEXT_MAX_TOKENS_REASONING = int(os.getenv("AI_CONTEXT_MAX_TOKENS_REASONING", "2000"))
    AI_CONTEXT_MAX_TOKENS_SYNTHESIZE = int(os.getenv("AI_CONTEXT_MAX_TOKENS_SYNTHESIZE", "2500"))
    AI_TASK_CLASSIFICATION_ENABLED = os.getenv("AI_TASK_CLASSIFICATION_ENABLED", "true").lower() == "true"
    LOCAL_MAX_INPUT_TOKENS = int(os.getenv("LOCAL_MAX_INPUT_TOKENS", "600"))
    LOCAL_MAX_OUTPUT_TOKENS = int(os.getenv("LOCAL_MAX_OUTPUT_TOKENS", "300"))

    # Reasoning Profiles Configuration
    # Hot-reloadable profiles for different reasoning tasks
    # Profiles include: default, precise, creative, deep-reasoning
    # Can be overridden via ~/.local/share/nixos-ai-stack/reasoning-profiles.json
    REASONING_PROFILES = _load_reasoning_profiles()

    # Runtime model profile — populated by model_probe at startup.
    # Env vars remain the override mechanism (Nix-level config wins).
    _model_profile: dict = {}

    @classmethod
    def _apply_model_profile(cls, profile: "Any") -> None:
        """
        Apply detected model capabilities to Config.

        Env vars always win — the probe only fills in values that have not been
        explicitly overridden via environment. This means Nix options stay
        authoritative while the system self-tunes for new models automatically.
        """
        cls._model_profile = profile.to_dict() if hasattr(profile, "to_dict") else {}

        # Thinking mode: detected from /props chat_template, not model name.
        # Only set if not already overridden by env var.
        if os.getenv("AI_MODEL_HAS_THINKING") is None:
            cls.AI_MODEL_HAS_THINKING = bool(getattr(profile, "has_thinking_mode", False))
        if os.getenv("AI_MODEL_CAN_DISABLE_THINKING") is None:
            cls.AI_MODEL_CAN_DISABLE_THINKING = bool(getattr(profile, "can_disable_thinking", False))

        # Token budgets: only override the defaults (not env-var-set values).
        _budget_map = {
            "AI_ROUTE_LOCAL_RESPONSE_MAX_TOKENS": "budget_interactive",
            "AI_ROUTE_LOCAL_RESPONSE_MAX_TOKENS_LOOKUP": "budget_lookup",
            "AI_ROUTE_LOCAL_RESPONSE_MAX_TOKENS_FORMAT": "budget_lookup",
            "AI_ROUTE_LOCAL_RESPONSE_MAX_TOKENS_REASONING": "budget_reasoning",
            "AI_ROUTE_LOCAL_RESPONSE_MAX_TOKENS_SYNTHESIZE": "budget_synthesis",
            "AI_ROUTE_LOCAL_RESPONSE_MAX_TOKENS_HEAVY": "budget_heavy",
            "AI_CONTEXT_MAX_TOKENS_LOOKUP": "ctx_budget_lookup",
            "AI_CONTEXT_MAX_TOKENS_FORMAT": "ctx_budget_lookup",
            "AI_CONTEXT_MAX_TOKENS_REASONING": "ctx_budget_reasoning",
            "AI_CONTEXT_MAX_TOKENS_SYNTHESIZE": "ctx_budget_synthesis",
        }
        for config_key, profile_key in _budget_map.items():
            if os.getenv(config_key) is None:
                val = getattr(profile, profile_key, None)
                if val is not None and int(val) > 0:
                    setattr(cls, config_key, int(val))

    # Model capability flags — defaults before probe runs.
    # Env vars override; probe updates at startup if env vars are not set.
    AI_MODEL_HAS_THINKING = os.getenv("AI_MODEL_HAS_THINKING", "").lower() in ("1", "true") \
        if os.getenv("AI_MODEL_HAS_THINKING") is not None else False
    AI_MODEL_CAN_DISABLE_THINKING = os.getenv("AI_MODEL_CAN_DISABLE_THINKING", "").lower() in ("1", "true") \
        if os.getenv("AI_MODEL_CAN_DISABLE_THINKING") is not None else False

    @classmethod
    def build_local_system_prompt(cls) -> str:
        """
        Build optimized system prompt for local model.

        Uses a compact first-layer harness contract so the local model behaves as
        the main contact point for human requests while remaining tool-first and
        evidence-bound.
        """
        if not cls.AI_LOCAL_SYSTEM_PROMPT:
            return ""
        identity = str(cls.AI_LOCAL_SYSTEM_PROMPT_IDENTITY or "").strip()
        rules = [rule for rule in cls.AI_LOCAL_SYSTEM_PROMPT_RULES if rule]
        workflow = [step for step in cls.AI_LOCAL_SYSTEM_PROMPT_WORKFLOW if step]
        output_sections = [section for section in cls.AI_LOCAL_SYSTEM_PROMPT_OUTPUT_SECTIONS if section]
        if not identity and not rules and not workflow and not output_sections:
            return ""
        lines = []
        if identity:
            lines.append(identity)
        if rules:
            lines.append("Non-negotiables:")
            lines.extend(f"- {rule}" for rule in rules[:4])
        if workflow:
            lines.append("Workflow:")
            lines.extend(f"- {step}" for step in workflow[:4])
        lines.extend(
            [
                "Tool contract:",
                "- Use approved local tools and harness surfaces before fallback prose.",
                "- Keep answers grounded in observed repo state and captured command evidence.",
                "- When specialization is needed, hand off only through approved coordinator lanes.",
            ]
        )
        if output_sections:
            lines.append("Output sections:")
            lines.extend(f"- {section}" for section in output_sections[:5])
        return "\n".join(lines)

    @classmethod
    def get_reasoning_profile(cls, profile_name: str = "default") -> Dict[str, Any]:
        """
        Get a reasoning profile by name.

        Args:
            profile_name: Name of the profile to retrieve (default, precise, creative, deep-reasoning)

        Returns:
            Dictionary containing profile configuration with keys:
            - name: Profile name
            - description: Human-readable description
            - temperature: Sampling temperature (0.0-2.0)
            - max_tokens: Maximum tokens to generate
            - top_p: Nucleus sampling parameter
            - stop_sequences: List of stop sequences
            - system_suffix: Optional additional system prompt text

        Raises:
            ValueError: If profile_name is not found
        """
        profile = cls.REASONING_PROFILES.get(profile_name)
        if profile is None:
            available = ", ".join(cls.REASONING_PROFILES.keys())
            raise ValueError(
                f"Reasoning profile '{profile_name}' not found. "
                f"Available profiles: {available}"
            )
        return profile

    @classmethod
    def reload_reasoning_profiles(cls) -> None:
        """
        Hot-reload reasoning profiles from configuration file.

        This allows updating profiles without restarting the server.
        """
        cls.REASONING_PROFILES = _load_reasoning_profiles()
        logger.info(f"Reloaded {len(cls.REASONING_PROFILES)} reasoning profiles")


def _read_secret(path: str) -> str:
    if not path:
        return ""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read().strip()
    except FileNotFoundError:
        return ""


if not Config.QDRANT_API_KEY and Config.QDRANT_API_KEY_FILE:
    Config.QDRANT_API_KEY = _read_secret(Config.QDRANT_API_KEY_FILE)
if not Config.API_KEY and Config.API_KEY_FILE:
    Config.API_KEY = _read_secret(Config.API_KEY_FILE)
if not Config.EMBEDDING_API_KEY and Config.EMBEDDING_API_KEY_FILE:
    Config.EMBEDDING_API_KEY = _read_secret(Config.EMBEDDING_API_KEY_FILE)


# ============================================================================
# Hot-reloadable Routing Config (Phase 2.2.1)
# ============================================================================

@dataclass
class RoutingConfig:
    """Hot-reloadable routing threshold configuration.

    Reads ``~/.local/share/nixos-ai-stack/routing-config.json`` on each call
    to ``get_threshold()`` if the cached value is older than 60 seconds.
    Falls back to the env-var default when the file is absent or malformed.
    """

    threshold: float = field(
        default_factory=lambda: float(
            os.getenv("LOCAL_CONFIDENCE_THRESHOLD", HYBRID_SETTINGS.local_confidence_threshold)
        )
    )
    remote_burst_quality_threshold: float = field(
        default_factory=lambda: float(
            os.getenv("AI_REMOTE_BURST_QUALITY_THRESHOLD", "0.4")
        )
    )
    remote_burst_queue_depth_trigger: int = field(
        default_factory=lambda: int(
            os.getenv("AI_REMOTE_BURST_QUEUE_DEPTH_TRIGGER", "1")
        )
    )
    _path: Path = field(
        default_factory=lambda: Path(
            os.path.expanduser(
                os.getenv(
                    "ROUTING_CONFIG_PATH",
                    os.path.join(
                        str(resolve_coordinator_data_dir()),
                        "routing-config.json",
                    ),
                )
            )
        ),
        repr=False,
    )
    _loaded_at: float = field(default=0.0, repr=False)
    _ttl: float = field(default=60.0, repr=False)

    def _reload_from_disk(self) -> None:
        if not self._path.exists():
            return
        try:
            raw = self._path.read_text(encoding="utf-8")
            data = json.loads(raw)
            self.threshold = float(data.get("local_confidence_threshold", self.threshold))
            self.remote_burst_quality_threshold = float(
                data.get("remote_burst_quality_threshold", self.remote_burst_quality_threshold)
            )
            self.remote_burst_queue_depth_trigger = int(
                data.get("remote_burst_queue_depth_trigger", self.remote_burst_queue_depth_trigger)
            )
        except Exception:  # noqa: BLE001
            pass

    async def get_policy(self) -> Dict[str, Any]:
        """Return the active hot-reloaded routing policy."""
        now = time.monotonic()
        if now - self._loaded_at >= self._ttl:
            self._reload_from_disk()
            self._loaded_at = now
        return {
            "local_confidence_threshold": self.threshold,
            "remote_burst_quality_threshold": self.remote_burst_quality_threshold,
            "remote_burst_queue_depth_trigger": self.remote_burst_queue_depth_trigger,
        }

    async def get_threshold(self) -> float:
        """Return current threshold, reloading from disk if TTL has expired."""
        policy = await self.get_policy()
        self.threshold = float(policy["local_confidence_threshold"])
        return self.threshold

    def write_threshold(self, value: float) -> None:
        """Atomically write a new threshold to the config file."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        data: Dict[str, Any] = {}
        if self._path.exists():
            try:
                data = json.loads(self._path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                data = {}
        data["local_confidence_threshold"] = value
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(self._path)
        self.threshold = value
        self._loaded_at = time.monotonic()


# Module-level singleton used by routing and proposal handlers.
routing_config: RoutingConfig = RoutingConfig()


# ============================================================================
# Phase 4.2 — Structured Optimization Proposal System
# ============================================================================

class OptimizationProposalType(str, Enum):
    ROUTING_THRESHOLD_ADJUSTMENT = "routing_threshold_adjustment"
    ITERATION_LIMIT_INCREASE      = "iteration_limit_increase"
    MODEL_SWAP                    = "model_swap"
    CODE_CHANGE_REQUIRED          = "code_change_required"


class OptimizationProposal(BaseModel):
    proposal_type:    OptimizationProposalType
    target_config_key: str
    current_value:    Union[float, int, str]
    proposed_value:   Union[float, int, str]
    evidence_summary: str
    confidence:       float = Field(ge=0.0, le=1.0)


async def apply_proposal(proposal: OptimizationProposal) -> dict:
    """Dispatch a validated OptimizationProposal to its deterministic apply function."""
    ptype = proposal.proposal_type

    if ptype in (
        OptimizationProposalType.ROUTING_THRESHOLD_ADJUSTMENT,
        OptimizationProposalType.ITERATION_LIMIT_INCREASE,
    ):
        new_val = float(proposal.proposed_value)
        routing_config.write_threshold(new_val)
        logger.info(
            "proposal_applied type=%s key=%s old=%s new=%s confidence=%.2f",
            ptype, proposal.target_config_key,
            proposal.current_value, new_val, proposal.confidence,
        )
        return {"status": "applied", "new_value": new_val}

    if ptype == OptimizationProposalType.MODEL_SWAP:
        logger.info(
            "proposal_model_swap key=%s proposed=%s confidence=%.2f (manual step required)",
            proposal.target_config_key, proposal.proposed_value, proposal.confidence,
        )
        return {
            "status": "manual_required",
            "instructions": f"Update AI_MODEL_NAME={proposal.proposed_value} in NixOS ai-stack.nix, then nixos-rebuild switch",
        }

    if ptype == OptimizationProposalType.CODE_CHANGE_REQUIRED:
        return await _append_code_change_issue(proposal)

    return {"status": "unknown_type", "proposal_type": ptype}


async def _append_code_change_issue(proposal: OptimizationProposal) -> dict:
    """Append a structured issue entry to docs/archive/root-docs/AI-STACK-IMPROVEMENT-PLAN.md."""
    plan_path = Path(__file__).parents[3] / "docs/archive/root-docs/AI-STACK-IMPROVEMENT-PLAN.md"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    entry = (
        f"\n\n### AUTO-GENERATED PROPOSAL — {now}\n\n"
        f"**Key:** `{proposal.target_config_key}`  \n"
        f"**Current:** `{proposal.current_value}`  **Proposed:** `{proposal.proposed_value}`  \n"
        f"**Confidence:** {proposal.confidence:.0%}  \n"
        f"**Evidence:** {proposal.evidence_summary}\n\n"
        f"- [ ] Review and implement: `{proposal.target_config_key}` → `{proposal.proposed_value}`\n"
    )
    try:
        with open(plan_path, "a") as fh:
            fh.write(entry)
        logger.info("proposal_issue_appended key=%s plan=%s", proposal.target_config_key, plan_path)
        return {"status": "issue_created", "plan_path": str(plan_path)}
    except OSError as exc:
        logger.error("proposal_issue_write_failed err=%s", exc)
        return {"status": "error", "detail": str(exc)}


# ============================================================================
# Phase 2.2.3 — 7-Day Rolling Performance Window & Auto-Nudge
# ============================================================================

@dataclass
class PerformanceWindow:
    """Track local LLM success/failure per query-type bucket over a rolling 7-day window."""

    TARGET_SUCCESS_RATE: float = 0.80
    NUDGE_AMOUNT: float = 0.05
    THRESHOLD_MIN: float = 0.30
    THRESHOLD_MAX: float = 0.95
    WINDOW_DAYS: int = 7
    MIN_SAMPLES: int = 10

    _path: Path = field(
        default_factory=lambda: Path(
            os.path.expanduser(
                os.getenv(
                    "PERFORMANCE_WINDOW_PATH",
                    os.path.join(
                        os.getenv("DATA_DIR", "~/.local/share/nixos-ai-stack/hybrid"),
                        "performance-window.json",
                    ),
                )
            )
        ),
        repr=False,
    )
    _data: dict = field(default_factory=dict, repr=False)
    _loaded: bool = field(default=False, repr=False)

    def _load(self) -> None:
        if self._loaded:
            return
        if self._path.exists():
            try:
                self._data = json.loads(self._path.read_text(encoding="utf-8"))
            except Exception:
                self._data = {}
        self._loaded = True

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
        tmp.replace(self._path)

    def _today(self) -> str:
        from datetime import date
        return date.today().isoformat()

    def record(self, bucket: str, success: bool) -> None:
        self._load()
        today = self._today()
        buckets = self._data.setdefault("buckets", {})
        day_data = buckets.setdefault(bucket, {}).setdefault(today, {"success": 0, "total": 0})
        day_data["total"] += 1
        if success:
            day_data["success"] += 1
        self._save()

    def _window_stats(self) -> Dict[str, Dict[str, int]]:
        from datetime import date, timedelta
        self._load()
        cutoff = (date.today() - timedelta(days=self.WINDOW_DAYS)).isoformat()
        agg: Dict[str, Dict[str, int]] = {}
        for bucket, days in self._data.get("buckets", {}).items():
            for day, counts in days.items():
                if day >= cutoff:
                    agg.setdefault(bucket, {"success": 0, "total": 0})
                    agg[bucket]["success"] += counts.get("success", 0)
                    agg[bucket]["total"] += counts.get("total", 0)
        return agg

    def maybe_nudge(self, cfg: "RoutingConfig") -> None:
        stats = self._window_stats()
        total = sum(v["total"] for v in stats.values())
        if total < self.MIN_SAMPLES:
            logger.info(
                "performance_window_nudge_skipped total_samples=%d min_required=%d",
                total, self.MIN_SAMPLES,
            )
            return

        success = sum(v["success"] for v in stats.values())
        rate = success / total if total else 0.0
        current = cfg.threshold
        if rate >= self.TARGET_SUCCESS_RATE:
            new_threshold = max(self.THRESHOLD_MIN, current - self.NUDGE_AMOUNT)
            direction = "down"
        else:
            new_threshold = min(self.THRESHOLD_MAX, current + self.NUDGE_AMOUNT)
            direction = "up"

        if new_threshold != current:
            cfg.write_threshold(new_threshold)
            logger.info(
                "performance_window_nudge direction=%s old=%.3f new=%.3f "
                "success_rate=%.3f samples=%d",
                direction, current, new_threshold, rate, total,
            )
        else:
            logger.info(
                "performance_window_nudge at_limit threshold=%.3f direction=%s success_rate=%.3f",
                current, direction, rate,
            )


performance_window: PerformanceWindow = PerformanceWindow()
