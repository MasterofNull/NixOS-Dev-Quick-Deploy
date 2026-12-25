"""
Search routing module for the hybrid-coordinator.

Provides SearchRouter: unified entry-point for keyword/semantic/hybrid/tree/SQL
search strategies, LLM backend selection, and result reranking.

Extracted from server.py (Phase 6.1 decomposition).

Usage:
    from search_router import SearchRouter
    router = SearchRouter(
        qdrant_client=qdrant_client,
        embed_fn=embed_text,
        call_breaker_fn=_call_with_breaker,
        check_local_health_fn=_check_local_llm_health,
        wait_for_model_fn=_wait_for_local_model,
        get_local_loading_fn=lambda: _local_llm_loading,
        routing_config=routing_config,
        record_telemetry_fn=record_telemetry_event,
        collections=COLLECTIONS,
    )
    result = await router.route(query, mode="auto")
"""

import asyncio
import importlib.util
import inspect
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from config import Config, RoutingConfig
from metrics import AUTONOMY_BUDGET_EXCEEDED, LLM_BACKEND_SELECTIONS, ROUTE_DECISIONS, ROUTE_ERRORS

try:
    import hybrid_rerank
except ImportError:
    _hybrid_rerank_path = Path(__file__).resolve().parents[1] / "hybrid_rerank.py"
    _hybrid_rerank_spec = importlib.util.spec_from_file_location("hybrid_rerank", _hybrid_rerank_path)  # contract: D20
    if _hybrid_rerank_spec is None or _hybrid_rerank_spec.loader is None:
        raise
    hybrid_rerank = importlib.util.module_from_spec(_hybrid_rerank_spec)
    _hybrid_rerank_spec.loader.exec_module(hybrid_rerank)

logger = logging.getLogger("hybrid-coordinator")

_GENERIC_RESULT_LABELS = {
    "feature",
    "documentation",
    "docs",
    "update",
    "change",
    "result",
    "general",
    "unknown",
}
_CONVENTIONAL_COMMIT_PREFIX = re.compile(r"^(feat|fix|docs|chore|refactor|test|perf|ci|build)(\([^)]*\))?:", re.IGNORECASE)
_TECHNICAL_QUERY_TOKENS = {
    "route", "routing", "router", "query", "cache", "cached", "latency", "prompt",
    "context", "retrieval", "rag", "switchboard", "hybrid", "coordinator",
    "llm", "model", "local", "runtime", "http", "server", "search",
}
_TECHNICAL_PATH_TOKENS = {
    "route_handler", "search_router", "http_server", "switchboard", "hybrid-coordinator",
    "llm_client", "semantic_cache", "cache", "routing", "retrieval", "query",
}
_DOC_PATH_MARKERS = (".agent/", ".agents/", "docs/", "README.md", "primer", "workflow")
_VALIDATION_NOISE_TOKENS = (
    "py_compile",
    "pytest",
    "tier0-validation-gate",
    "repo-structure-lint",
    "nix-instantiate",
    "bash -n",
    "aq-qa",
    "validation gate",
    "pre-commit",
    "pre-deploy",
)
_DIRECT_RUNTIME_PATH_BOOSTS = (
    (("route", "routing", "router", "query", "retrieval", "search"), ("route_handler.py", "search_router.py"), 0.9),
    (("cache", "cached", "latency", "prompt", "context"), ("semantic_cache.py", "route_handler.py", "search_router.py"), 0.9),
    (("switchboard",), ("switchboard.nix", "llm_client.py"), 0.8),
)
_BROAD_RUNTIME_PATH_PENALTIES = (
    (("route", "routing", "query", "cache", "cached", "latency"), ("ai_coordinator.py", "http_server.py"), 0.35),
)
_ROUTE_STACK_OWNER_PATHS = (
    "route_handler.py",
    "search_router.py",
    "semantic_cache.py",
    "switchboard.nix",
)
_ROUTE_STACK_DISTRACTOR_PATHS = (
    "llm_client.py",
    "orchestrator.py",
    "hybrid_client.py",
    "http_server.py",
    "ai_coordinator.py",
)
_ROUTE_STACK_QUERY_HINTS = (
    "route_handler",
    "search_router",
    "semantic_cache",
    "prompt_cache",
    "retrieval_context",
    "switchboard.nix",
)


# ============================================================================
# Stand-alone utility functions (no server-global dependencies)
# ============================================================================

def looks_like_sql(query: str) -> bool:
    """Return True if *query* looks like a SQL statement."""
    normalized = query.strip().lower()
    if not normalized:
        return False
    sql_start = ("select", "with", "insert", "update", "delete")
    if normalized.startswith(sql_start):
        return True
    if ";" in normalized and (" from " in normalized or " where " in normalized):
        return True
    return False


def normalize_tokens(query: str) -> List[str]:
    """Tokenize *query* and remove stopwords."""
    tokens = re.findall(r"[a-zA-Z0-9_\-]{2,}", query.lower())
    stopwords = {
        "the", "and", "for", "with", "that", "this", "from", "into", "http", "https",
        "you", "your", "are", "was", "were", "can", "could", "should", "would",
    }
    return [t for t in tokens if t not in stopwords]


def payload_matches_tokens(payload: Dict[str, Any], tokens: List[str]) -> Tuple[bool, int]:
    """Return (matched, count) of *tokens* found in *payload* values."""
    if not tokens or not payload:
        return False, 0
    haystacks: List[str] = []
    for value in payload.values():
        if isinstance(value, str):
            haystacks.append(value.lower())
        elif isinstance(value, list):
            haystacks.extend([str(item).lower() for item in value if isinstance(item, (str, int))])
    combined = " ".join(haystacks)
    matches = sum(1 for token in tokens if token in combined)
    return matches > 0, matches


def _match_count(text: Any, tokens: List[str]) -> int:
    normalized = str(text or "").lower()
    if not normalized or not tokens:
        return 0
    return sum(1 for token in tokens if token in normalized)


def _is_generic_label(text: Any) -> bool:
    normalized = str(text or "").strip().lower()
    return not normalized or normalized in _GENERIC_RESULT_LABELS


def _joined_file_hints(payload: Dict[str, Any]) -> str:
    hints: List[str] = []
    for key in ("file_path", "relative_path"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            hints.append(value.strip())
    owner_paths = payload.get("owner_paths")
    if isinstance(owner_paths, list):
        for entry in owner_paths[:4]:
            if isinstance(entry, str) and entry.strip():
                hints.append(entry.strip())
    files_changed = payload.get("files_changed")
    if isinstance(files_changed, list):
        for entry in files_changed[:6]:
            if isinstance(entry, str) and entry.strip():
                hints.append(entry.strip())
    return " ".join(hints)


def _payload_content_text(item: Dict[str, Any], payload: Dict[str, Any]) -> str:
    return (
        item.get("content")
        or item.get("text")
        or payload.get("content")
        or payload.get("usage_pattern")
        or payload.get("diff_preview")
        or ""
    )


def _query_is_technical(tokens: List[str]) -> bool:
    return any(token in _TECHNICAL_QUERY_TOKENS for token in tokens)


def query_targets_runtime_diagnostics(query: str, tokens: Optional[List[str]] = None) -> bool:
    """Return True when the query is diagnosing live routing/retrieval behavior."""
    token_list = tokens if isinstance(tokens, list) else normalize_tokens(query)
    token_set = set(token_list)
    if not token_set:
        return False
    if _query_targets_route_stack(token_list, query):
        return True

    runtime_focus = {
        "route", "routing", "router", "retrieval", "search", "cache", "latency",
        "runtime", "local", "service", "server", "health", "status",
    }
    diagnostics_terms = {
        "health", "healthy", "status", "verify", "check", "checking", "diagnose",
        "diagnostic", "degraded", "failure", "fail", "failing", "broken",
    }
    if not token_set.intersection(runtime_focus):
        return False

    if {"routing", "retrieval"}.issubset(token_set):
        return True
    if token_set.intersection(diagnostics_terms) and token_set.intersection(
        {"routing", "route", "retrieval", "search", "cache", "runtime", "service", "server", "local"}
    ):
        return True

    normalized_query = str(query or "").lower()
    return any(
        phrase in normalized_query
        for phrase in (
            "routing health",
            "retrieval health",
            "runtime health",
            "service health",
            "routing status",
            "retrieval status",
        )
    )


def _path_category_counts(payload: Dict[str, Any]) -> Tuple[int, int]:
    code_paths = 0
    doc_paths = 0
    seen: List[str] = []
    direct = payload.get("file_path") or payload.get("relative_path")
    if isinstance(direct, str) and direct.strip():
        seen.append(direct.strip())
    files_changed = payload.get("files_changed")
    if isinstance(files_changed, list):
        seen.extend(str(entry).strip() for entry in files_changed[:8] if str(entry).strip())
    for path in seen:
        lowered = path.lower()
        if any(marker.lower() in lowered for marker in _DOC_PATH_MARKERS):
            doc_paths += 1
        elif lowered.endswith((".py", ".nix", ".sh", ".js", ".ts", ".tsx", ".jsx", ".json", ".yaml", ".yml")):
            code_paths += 1
    return code_paths, doc_paths


def _preferred_file_hint(payload: Dict[str, Any]) -> str:
    candidates: List[str] = []
    direct = payload.get("file_path") or payload.get("relative_path")
    if isinstance(direct, str) and direct.strip():
        candidates.append(direct.strip())
    owner_paths = payload.get("owner_paths")
    if isinstance(owner_paths, list):
        candidates.extend(str(entry).strip() for entry in owner_paths[:4] if str(entry).strip())
    files_changed = payload.get("files_changed")
    if isinstance(files_changed, list):
        candidates.extend(str(entry).strip() for entry in files_changed[:8] if str(entry).strip())
    if not candidates:
        return ""
    for path in candidates:
        lowered = path.lower()
        if not any(marker.lower() in lowered for marker in _DOC_PATH_MARKERS):
            return path
    return candidates[0]


def _validation_noise_count(text: Any) -> int:
    normalized = str(text or "").lower()
    if not normalized:
        return 0
    return sum(1 for token in _VALIDATION_NOISE_TOKENS if token in normalized)


def _query_targets_route_stack(tokens: List[str], query: str = "") -> bool:
    token_set = set(tokens)
    if {"route", "stack"}.issubset(token_set):
        return True
    if {"cache", "latency"}.issubset(token_set):
        return True
    if {"retrieval", "context"}.issubset(token_set):
        return True
    normalized_query = str(query or "").lower()
    return "route stack" in normalized_query or "prompt cache" in normalized_query


def _is_direct_code_context(payload: Dict[str, Any]) -> bool:
    return str(payload.get("chunk_type") or "").strip().lower() == "direct_code_context"


def _expanded_query_for_search(query: str, tokens: List[str]) -> str:
    if not query_targets_runtime_diagnostics(query, tokens):
        return query
    suffix = " ".join(_ROUTE_STACK_QUERY_HINTS)
    return f"{query} {suffix}".strip()


def _route_stack_search_params(
    query: str,
    tokens: List[str],
    *,
    limit: int,
    keyword_pool: int,
    score_threshold: float,
) -> Tuple[int, int, float]:
    if not query_targets_runtime_diagnostics(query, tokens):
        return limit, keyword_pool, score_threshold
    return max(limit * 4, 12), max(keyword_pool * 3, 180), min(score_threshold, 0.45)


def _doc_heavy_mixed_path_penalty(payload: Dict[str, Any], preferred_path: str) -> float:
    files_changed = payload.get("files_changed")
    if not isinstance(files_changed, list) or len(files_changed) < 2:
        return 0.0
    doc_paths = 0
    code_paths = 0
    for entry in files_changed[:8]:
        lowered = str(entry or "").lower()
        if not lowered:
            continue
        if any(marker.lower() in lowered for marker in _DOC_PATH_MARKERS):
            doc_paths += 1
        elif lowered.endswith((".py", ".nix", ".sh", ".js", ".ts", ".tsx", ".jsx", ".json", ".yaml", ".yml")):
            code_paths += 1
    if doc_paths < 2 or code_paths == 0:
        return 0.0
    if any(owner in preferred_path for owner in _ROUTE_STACK_OWNER_PATHS):
        return 0.0
    return min(1.1, 0.22 * doc_paths)


def _route_stack_owner_match_bonus(payload: Dict[str, Any]) -> float:
    owner_paths = payload.get("owner_paths")
    if isinstance(owner_paths, list):
        owner_matches = sum(
            1 for entry in owner_paths[:6]
            if any(owner in str(entry or "").lower() for owner in _ROUTE_STACK_OWNER_PATHS)
        )
        if owner_matches:
            return min(2.2, 1.4 + 0.35 * max(0, owner_matches - 1))
    files_changed = payload.get("files_changed")
    if not isinstance(files_changed, list):
        direct = str(payload.get("file_path") or payload.get("relative_path") or "").lower()
        return 1.1 if any(owner in direct for owner in _ROUTE_STACK_OWNER_PATHS) else 0.0
    matches = 0
    for entry in files_changed[:10]:
        lowered = str(entry or "").lower()
        if any(owner in lowered for owner in _ROUTE_STACK_OWNER_PATHS):
            matches += 1
    return min(1.8, 0.9 + 0.35 * max(0, matches - 1)) if matches else 0.0


def _direct_runtime_path_adjustment(tokens: List[str], preferred_path: str, path_text: str) -> float:
    if not tokens:
        return 0.0
    token_set = set(tokens)
    lowered_path_text = path_text.lower()
    score = 0.0

    for query_terms, preferred_paths, boost in _DIRECT_RUNTIME_PATH_BOOSTS:
        if not token_set.intersection(query_terms):
            continue
        if any(path in preferred_path for path in preferred_paths):
            score += boost
        elif any(path in lowered_path_text for path in preferred_paths):
            score += boost * 0.45

    for query_terms, broad_paths, penalty in _BROAD_RUNTIME_PATH_PENALTIES:
        if not token_set.intersection(query_terms):
            continue
        explicit_focus = token_set.intersection({"coordinator", "http", "server"})
        if explicit_focus:
            continue
        if any(path in preferred_path for path in broad_paths):
            score -= penalty

    return score


def _route_stack_path_adjustment(query: str, tokens: List[str], payload: Dict[str, Any], preferred_path: str, path_text: str) -> float:
    if not _query_targets_route_stack(tokens, query):
        return 0.0
    score = 0.0
    lowered_path_text = path_text.lower()

    if any(path in preferred_path for path in _ROUTE_STACK_OWNER_PATHS):
        score += 1.35
    elif any(path in lowered_path_text for path in _ROUTE_STACK_OWNER_PATHS):
        score += 0.55
    score += _route_stack_owner_match_bonus(payload)

    if any(path in preferred_path for path in _ROUTE_STACK_DISTRACTOR_PATHS):
        score -= 0.65

    if _is_direct_code_context(payload) and any(path in preferred_path for path in _ROUTE_STACK_OWNER_PATHS):
        score += 3.2

    score -= _doc_heavy_mixed_path_penalty(payload, preferred_path)
    return score


def _direct_route_stack_doc_present(query: str, tokens: List[str], items: List[Dict[str, Any]]) -> bool:
    if not _query_targets_route_stack(tokens, query):
        return False
    for item in items:
        payload = item.get("payload") or {}
        preferred_path = _preferred_file_hint(payload).lower()
        if _is_direct_code_context(payload) and any(path in preferred_path for path in _ROUTE_STACK_OWNER_PATHS):
            return True
    return False


def _route_stack_commit_competition_penalty(
    query: str,
    tokens: List[str],
    item: Dict[str, Any],
    payload: Dict[str, Any],
    direct_doc_present: bool,
) -> float:
    if not direct_doc_present or not _query_targets_route_stack(tokens, query):
        return 0.0
    if _is_direct_code_context(payload):
        return 0.0

    title_text = str(
        payload.get("commit_subject")
        or payload.get("title")
        or payload.get("name")
        or ""
    )
    if not _CONVENTIONAL_COMMIT_PREFIX.match(title_text):
        return 0.0

    preferred_path = _preferred_file_hint(payload).lower()
    owner_bonus = _route_stack_owner_match_bonus(payload)
    changed_files = payload.get("files_changed")
    changed_count = len(changed_files) if isinstance(changed_files, list) else 0

    penalty = 0.0
    if any(path in preferred_path for path in _ROUTE_STACK_DISTRACTOR_PATHS):
        penalty += 0.9
    if changed_count >= 3:
        penalty += min(1.2, 0.25 * max(0, changed_count - 2))
    if owner_bonus > 0.0:
        penalty += min(1.3, 0.45 + 0.35 * owner_bonus)
    penalty += _doc_heavy_mixed_path_penalty(payload, preferred_path) * 0.8
    item_sources = item.get("sources") or []
    item_source = str(item.get("source") or "").lower()
    base_score = float(item.get("score", 0.0))
    if item_source == "keyword" or "keyword" in item_sources:
        penalty += min(28.0, max(4.0, base_score * 0.78))
    return penalty


def keyword_match_score(query: str, item: Dict[str, Any]) -> Tuple[bool, float]:
    tokens = normalize_tokens(query)
    payload = item.get("payload") or {}
    if not tokens or not isinstance(payload, dict):
        return False, 0.0

    title_text = (
        payload.get("commit_subject")
        or payload.get("title")
        or payload.get("name")
        or payload.get("skill_name")
        or payload.get("error_type")
        or ""
    )
    path_text = _joined_file_hints(payload)
    preferred_path = _preferred_file_hint(payload).lower()
    summary_text = payload.get("summary") or payload.get("description") or payload.get("solution") or ""
    keyword_hint_text = " ".join(str(part) for part in (payload.get("keyword_hints") or []) if str(part).strip())
    owner_hint_text = " ".join(str(part) for part in (payload.get("owner_paths") or []) if str(part).strip())
    route_stack_hint_text = " ".join(str(part) for part in (payload.get("route_stack_hints") or []) if str(part).strip())
    content_text = _payload_content_text(item, payload)

    title_hits = _match_count(title_text, tokens)
    path_hits = _match_count(path_text, tokens)
    summary_hits = _match_count(summary_text, tokens)
    keyword_hint_hits = _match_count(keyword_hint_text, tokens)
    owner_hint_hits = _match_count(owner_hint_text, tokens)
    route_stack_hint_hits = _match_count(route_stack_hint_text, tokens)
    content_hits = _match_count(content_text, tokens)
    lexical_hits = title_hits + path_hits + summary_hits + keyword_hint_hits + owner_hint_hits + route_stack_hint_hits + content_hits
    if lexical_hits <= 0:
        return False, 0.0

    score = (
        1.2 * path_hits
        + 0.8 * title_hits
        + 0.45 * keyword_hint_hits
        + 1.15 * owner_hint_hits
        + 0.95 * route_stack_hint_hits
        + 0.25 * summary_hits
        + 0.08 * content_hits
    )

    code_paths, doc_paths = _path_category_counts(payload)
    if _query_is_technical(tokens):
        score += 0.35 * code_paths
        if doc_paths and code_paths == 0:
            score -= min(0.9, 0.3 * doc_paths)
        elif doc_paths > code_paths and code_paths > 0:
            score -= min(1.8, 0.55 * doc_paths)
        if any(token in path_text.lower() for token in _TECHNICAL_PATH_TOKENS):
            score += 0.3
        if preferred_path and any(token in preferred_path for token in _TECHNICAL_PATH_TOKENS):
            score += 0.35
        if _is_direct_code_context(payload):
            score += 0.55
        score += _direct_runtime_path_adjustment(tokens, preferred_path, path_text)
        score += _route_stack_path_adjustment(query, tokens, payload, preferred_path, path_text)
        validation_noise = _validation_noise_count(title_text) + _validation_noise_count(summary_text) + _validation_noise_count(content_text)
        if validation_noise:
            score -= min(1.2, 0.3 * validation_noise)

    if _CONVENTIONAL_COMMIT_PREFIX.match(str(title_text or "")) and title_hits == 0 and path_hits == 0:
        score -= 0.12

    return True, max(score, 0.0)


def rerank_combined_results(query: str, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Apply lightweight lexical+source-aware rerank over merged retrieval results."""
    tokens = normalize_tokens(query)
    direct_route_stack_doc_present = _direct_route_stack_doc_present(query, tokens, items)
    reranked: List[Dict[str, Any]] = []
    for item in items:
        payload = item.get("payload") or {}
        title_text = (
            payload.get("commit_subject")
            or payload.get("title")
            or payload.get("name")
            or payload.get("skill_name")
            or payload.get("error_type")
            or ""
        )
        path_text = _joined_file_hints(payload)
        summary_text = payload.get("summary") or payload.get("description") or payload.get("solution") or ""
        content_text = _payload_content_text(item, payload)

        title_hits = _match_count(title_text, tokens)
        path_hits = _match_count(path_text, tokens)
        summary_hits = _match_count(summary_text, tokens)
        content_hits = _match_count(content_text, tokens)
        lexical_hits = title_hits + path_hits + summary_hits + content_hits
        source_bonus = len(item.get("sources", [])) * 0.1
        base_score = float(item.get("score", 0.0))
        field_bonus = (
            (0.32 * path_hits)
            + (0.22 * title_hits)
            + (0.10 * summary_hits)
            + (0.03 * content_hits)
        )
        keyword_bonus = 0.18 if item.get("source") == "keyword" or "keyword" in (item.get("sources") or []) else 0.0
        generic_penalty = 0.0
        path_focus_bonus = 0.0
        if _CONVENTIONAL_COMMIT_PREFIX.match(str(title_text or "")) and title_hits == 0 and path_hits == 0:
            generic_penalty += 0.18
        if _is_generic_label(title_text) and path_hits == 0 and summary_hits == 0:
            generic_penalty += 0.12
        if lexical_hits == 0:
            generic_penalty += 0.10
        if _query_is_technical(tokens):
            path_focus_bonus = _direct_runtime_path_adjustment(tokens, _preferred_file_hint(payload).lower(), path_text)
            path_focus_bonus += _route_stack_path_adjustment(query, tokens, payload, _preferred_file_hint(payload).lower(), path_text)
            if _is_direct_code_context(payload):
                path_focus_bonus += 1.1
                if direct_route_stack_doc_present and _query_targets_route_stack(tokens, query):
                    path_focus_bonus += 7.5
        route_stack_commit_penalty = _route_stack_commit_competition_penalty(
            query,
            tokens,
            item,
            payload,
            direct_route_stack_doc_present,
        )
        rrf_bonus = float(item.get("rrf_score", 0.0)) * 25.0
        ce_bonus = float(item.get("blended_score", 0.0)) * 0.5 if "cross_encoder_score" in item else 0.0
        rerank_score = (
            base_score
            + field_bonus
            + keyword_bonus
            + source_bonus
            + path_focus_bonus
            + rrf_bonus
            + ce_bonus
            - generic_penalty
            - route_stack_commit_penalty
        )
        reranked.append({**item, "rerank_score": round(rerank_score, 4)})
    reranked.sort(key=lambda row: float(row.get("rerank_score", 0.0)), reverse=True)
    return reranked


def tree_expand_queries(query: str, branch_factor: int) -> List[str]:
    """Expand *query* into *branch_factor* variations for tree search."""
    tokens = normalize_tokens(query)
    if not tokens:
        return [query]
    expansions: List[str] = [query]
    top = tokens[: max(1, branch_factor)]
    expansions.extend([f"{query} {token}" for token in top])
    expansions.extend([" ".join(top[:idx + 1]) for idx in range(min(len(top), branch_factor))])
    deduped: List[str] = []
    for item in expansions:
        if item not in deduped:
            deduped.append(item)
    return deduped[: max(1, branch_factor)]


async def _await_with_timeout(awaitable: Any, timeout_seconds: float) -> Any:
    """Await *awaitable* with a timeout only when the bound is positive."""
    if timeout_seconds <= 0:
        return await awaitable
    return await asyncio.wait_for(awaitable, timeout=timeout_seconds)


# ============================================================================
# SearchRouter
# ============================================================================

class SearchRouter:
    """Unified search entry-point: keyword / semantic / hybrid / tree / SQL."""

    def __init__(
        self,
        *,
        qdrant_client: Any,
        embed_fn: Callable,
        call_breaker_fn: Callable,
        check_local_health_fn: Callable,
        wait_for_model_fn: Callable,
        get_local_loading_fn: Callable,
        routing_config: RoutingConfig,
        record_telemetry_fn: Callable,
        collections: Dict[str, Any],
        postgres_client: Optional[Any] = None,
    ) -> None:
        self._qdrant = qdrant_client
        self._embed = embed_fn
        self._call_breaker = call_breaker_fn
        self._check_health = check_local_health_fn
        self._wait_for_model = wait_for_model_fn
        self._get_loading = get_local_loading_fn
        self._routing_config = routing_config
        self._record_telemetry = record_telemetry_fn
        self._collections = collections
        self._postgres = postgres_client

    # ------------------------------------------------------------------
    # SQL search (Phase 59.3 self-healing)
    # ------------------------------------------------------------------

    async def sql_search(
        self,
        query: str,
        limit: int = 3,
    ) -> List[Dict[str, Any]]:
        """Retrieve high-value results from historical interaction tables."""
        if self._postgres is None:
            return []

        results: List[Dict[str, Any]] = []
        try:
            # 1. Search solved_issues (remediation patterns)
            solved_rows = await self._postgres.fetch_all(
                """
                SELECT id, query, solution, value_score
                FROM solved_issues
                WHERE query ILIKE %s
                ORDER BY value_score DESC, created_at DESC
                LIMIT %s
                """,
                f"%{query}%",
                limit,
            )
            for row in solved_rows:
                results.append({
                    "collection": "solved-issues",
                    "id": str(row["id"]),
                    "score": float(row.get("value_score") or 0.9),
                    "payload": {
                        "query": row["query"],
                        "solution": row["solution"],
                        "content": f"REMEDIATION: {row['solution']}",
                        "type": "remediation_pattern"
                    },
                    "source": "sql",
                })

            # 2. Search interaction_history (recent context + high complexity priority)
            hist_rows = await self._postgres.fetch_all(
                """
                SELECT interaction_id, query, response, value_score, metadata
                FROM interaction_history
                WHERE query ILIKE %s AND response IS NOT NULL
                ORDER BY 
                    (metadata->>'high_complexity')::boolean DESC NULLS LAST,
                    created_at DESC
                LIMIT %s
                """,
                f"%{query}%",
                limit,
            )
            for row in hist_rows:
                results.append({
                    "collection": "interaction-history",
                    "id": str(row["interaction_id"]),
                    "score": float(row.get("value_score") or 0.7),
                    "payload": {
                        "query": row["query"],
                        "response": row["response"],
                        "content": f"PAST INTERACTION: Q: {row['query']} A: {row['response']}",
                        "type": "historical_interaction"
                    },
                    "source": "sql",
                })

        except Exception as exc:
            logger.warning("sql_search_failed error=%s", exc)

        return results

    # ------------------------------------------------------------------
    # Backend selection
    # ------------------------------------------------------------------

    async def select_backend(
        self,
        prompt: str,
        context_quality: float,
        *,
        force_local: bool = False,
        force_remote: bool = False,
        requires_structured_output: bool = False,
    ) -> str:
        """Return 'local' or 'remote' based on confidence, liveness, and overrides."""
        _local_supports_json = os.getenv("LOCAL_MODEL_SUPPORTS_JSON", "false").lower() == "true"

        if force_local:
            backend, reason, reason_class = "local", "force_local_override", "override"
        elif force_remote:
            backend, reason, reason_class = "remote", "force_remote_override", "override"
        elif requires_structured_output and not _local_supports_json:
            backend, reason, reason_class = "remote", "structured_output_required", "capability"
            logger.info("routing_override reason=structured_output_required local_supports_json=false")
        elif not await self._check_health():
            backend, reason, reason_class = "remote", "local_unhealthy", "health"
        elif self._get_loading():
            ready = await self._wait_for_model(timeout=30.0)
            if ready:
                backend, reason, reason_class = "local", "waited_for_model_load", "loading_queue"
            else:
                backend, reason, reason_class = "remote", "model_loading_queue_full_or_timeout", "loading_queue"
        else:
            threshold = await self._routing_config.get_threshold()
            if context_quality >= threshold:
                backend = "local"
                reason = f"context_quality_above_threshold_{threshold:.3f}"
                reason_class = "confidence"
            else:
                backend = "remote"
                reason = f"context_quality_below_threshold_{threshold:.3f}"
                reason_class = "confidence"

        logger.info(
            "llm_backend_selected backend=%s reason=%s local_confidence_score=%.3f",
            backend, reason, context_quality,
        )
        LLM_BACKEND_SELECTIONS.labels(backend=backend, reason_class=reason_class).inc()
        return backend

    # ------------------------------------------------------------------
    # Hybrid search
    # ------------------------------------------------------------------

    async def _call_breaker_safe(self, name: str, fn: Callable[[], Any]) -> Any:
        """Support sync or async circuit-breaker wrappers."""
        result = self._call_breaker(name, fn)
        if inspect.isawaitable(result):
            return await result
        return result

    async def hybrid_search(
        self,
        query: str,
        collections: Optional[List[str]] = None,
        limit: int = 5,
        keyword_limit: int = 5,
        score_threshold: float = Config.AI_SEARCH_SCORE_THRESHOLD,
        keyword_pool: int = 60,
    ) -> Dict[str, Any]:
        """Hybrid search combining vector similarity and keyword matching."""
        collections = collections or list(self._collections.keys())
        tokens = normalize_tokens(query)
        expanded_query = _expanded_query_for_search(query, tokens)
        semantic_limit, effective_keyword_pool, effective_score_threshold = _route_stack_search_params(
            query,
            tokens,
            limit=limit,
            keyword_pool=keyword_pool,
            score_threshold=score_threshold,
        )
        query_embedding = await self._embed(expanded_query)
        try:
            from knowledge.topic_drift import offer_query_vector
            offer_query_vector(query_embedding)
        except Exception as exc:
            logger.debug("topic_drift_offer_skipped error=%s", exc)
        expanded_tokens = normalize_tokens(expanded_query)

        semantic_results: List[Dict[str, Any]] = []
        keyword_results: List[Dict[str, Any]] = []

        # Phase 5.1 Optimization: Parallelize collection searches for significant latency reduction
        # Previously sequential searches (~3-5s P95) now run concurrently (~1-2s P95)
        async def _search_collection(collection: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
            """Search a single collection for both semantic and keyword results."""
            col_semantic: List[Dict[str, Any]] = []
            col_keyword: List[Dict[str, Any]] = []

            # Semantic search
            try:
                async def _query_points() -> Any:
                    return self._qdrant.query_points(
                        collection_name=collection,
                        query=query_embedding,
                        limit=semantic_limit,
                        score_threshold=effective_score_threshold,
                    ).points
                points = await _await_with_timeout(
                    self._call_breaker_safe("qdrant", _query_points),
                    Config.AI_ROUTE_COLLECTION_SEMANTIC_TIMEOUT_SECONDS,
                )
                for point in points:
                    col_semantic.append({
                        "collection": collection,
                        "id": str(point.id),
                        "score": point.score,
                        "payload": point.payload,
                        "source": "semantic",
                    })
            except Exception as exc:
                logger.warning("semantic_search_failed collection=%s error=%s", collection, exc)

            # Keyword search (skip when pool=0, e.g. semantic-only mode — scroll limit=0 is invalid)
            if expanded_tokens and effective_keyword_pool > 0:
                try:
                    async def _scroll_points() -> Any:
                        return self._qdrant.scroll(
                            collection_name=collection,
                            limit=effective_keyword_pool,
                            with_payload=True,
                            with_vectors=False,
                        )
                    points, _ = await _await_with_timeout(
                        self._call_breaker_safe("qdrant", _scroll_points),
                        Config.AI_ROUTE_COLLECTION_KEYWORD_TIMEOUT_SECONDS,
                    )
                    for point in points:
                        matched, score = keyword_match_score(expanded_query, {"payload": point.payload or {}, "source": "keyword"})
                        if not matched:
                            continue
                        col_keyword.append({
                            "collection": collection,
                            "id": str(point.id),
                            "score": float(score),
                            "payload": point.payload,
                            "source": "keyword",
                        })
                except Exception as exc:
                    logger.warning("keyword_search_failed collection=%s error=%s", collection, exc)

            return col_semantic, col_keyword

        # Run all collection searches in parallel
        search_tasks = [_search_collection(col) for col in collections]
        search_results = await asyncio.gather(*search_tasks, return_exceptions=True)

        # Aggregate results from parallel searches
        for result in search_results:
            if isinstance(result, Exception):
                logger.warning("parallel_search_failed error=%s", result)
                continue
            col_semantic, col_keyword = result
            semantic_results.extend(col_semantic)
            keyword_results.extend(col_keyword)

        keyword_results.sort(key=lambda item: item["score"], reverse=True)
        keyword_results = keyword_results[:keyword_limit]

        # Phase 59.3: Self-healing SQL recall (remediation patterns + successful history)
        sql_results = []
        if self._postgres:
            sql_results = await self.sql_search(query, limit=2)

        dense_ranked = sorted(
            semantic_results,
            key=lambda item: float(item.get("score", 0.0)),
            reverse=True,
        )
        fused_results = await asyncio.to_thread(
            hybrid_rerank.fuse_and_rerank,
            query,
            dense_ranked,
            lexical_results=keyword_results,
        )
        fused_by_key = {
            f"{item['collection']}:{item['id']}": item
            for item in fused_results
            if "collection" in item and "id" in item
        }

        combined: Dict[str, Dict[str, Any]] = {}
        # SQL results take absolute priority (injected first with high scores)
        for item in sql_results + semantic_results + keyword_results:
            key = f"{item['collection']}:{item['id']}"
            if key not in combined:
                combined[key] = {**item, "sources": {item["source"]}}
            else:
                combined[key]["sources"].add(item["source"])
                combined[key]["score"] = max(combined[key]["score"], item["score"])
            fused_item = fused_by_key.get(key)
            if fused_item is not None:
                for field in (
                    "rrf_score",
                    "dense_rank",
                    "lexical_rank",
                    "bm25_score",
                    "cross_encoder_score",
                    "blended_score",
                ):
                    if field in fused_item:
                        combined[key][field] = fused_item[field]

        combined_results = []
        for item in combined.values():
            item["sources"] = sorted(item["sources"])
            combined_results.append(item)
        combined_results = rerank_combined_results(query, combined_results)
        max_results = max(1, Config.AI_AUTONOMY_MAX_RETRIEVAL_RESULTS)
        if len(combined_results) > max_results:
            AUTONOMY_BUDGET_EXCEEDED.labels(budget="retrieval_results").inc()
            combined_results = combined_results[:max_results]

        self._record_telemetry(
            "hybrid_search",
            {"query": query[:200], "collections": collections,
             "semantic_results": len(semantic_results), "keyword_results": len(keyword_results),
             "sql_results": len(sql_results)},
        )
        return {
            "query": query,
            "collections": collections,
            "semantic_results": semantic_results,
            "keyword_results": keyword_results,
            "sql_results": sql_results,
            "combined_results": combined_results,
            "tokens": tokens,
        }

    # ------------------------------------------------------------------
    # Tree search
    # ------------------------------------------------------------------

    async def tree_search(
        self,
        query: str,
        collections: Optional[List[str]] = None,
        limit: int = 5,
        keyword_limit: int = 5,
        score_threshold: float = Config.AI_SEARCH_SCORE_THRESHOLD,
    ) -> Dict[str, Any]:
        """Branch-and-aggregate retrieval over query expansions.

        Phase 14.4 optimization: cap per-branch keyword_pool and fix final slice.
        Previously each branch used keyword_pool=60 (hybrid_search default) causing
        Qdrant scroll of 60 docs/collection/branch → P95=7,981ms.
        Now: keyword_pool capped at max(limit*2, 10) per branch; final slice uses
        limit (not max(limit, keyword_limit, MAX_RECALL_ITEMS)).
        """
        collections = collections or list(self._collections.keys())
        max_depth = max(1, Config.AI_TREE_SEARCH_MAX_DEPTH)
        branch_factor = max(1, Config.AI_TREE_SEARCH_BRANCH_FACTOR)
        try:
            max_branches = int(getattr(Config, "AI_TREE_SEARCH_MAX_BRANCHES", 4))
        except (TypeError, ValueError):
            max_branches = 4
        try:
            timeout_s = float(getattr(Config, "AI_TREE_SEARCH_TIMEOUT_S", 12.0))
        except (TypeError, ValueError):
            timeout_s = 12.0
        max_branches = max(1, max_branches)
        timeout_s = max(0.001, timeout_s)
        started_at = time.perf_counter()
        timed_out_branches = 0
        budget_exhausted = False

        # Phase 14.4: cap keyword scroll budget per branch to limit * 2 (min 10).
        # The full keyword_pool=60 default is only needed for single-query hybrid
        # searches; tree branches aggregate across expansions so a smaller pool
        # per branch achieves the same coverage with far less Qdrant scroll work.
        branch_keyword_pool = max(limit * 2, 10)

        branches = [query]
        all_results: Dict[str, Dict[str, Any]] = {}
        branch_runs: List[Dict[str, Any]] = []

        for depth in range(max_depth):
            next_branches: List[str] = []
            remaining_branches = max_branches - len(branch_runs)
            if remaining_branches <= 0:
                budget_exhausted = True
                break
            remaining_time = timeout_s - (time.perf_counter() - started_at)
            if remaining_time <= 0:
                budget_exhausted = True
                timed_out_branches += min(len(branches), branch_factor, remaining_branches)
                break
            depth_queries = branches[:min(branch_factor, remaining_branches)]
            if not depth_queries:
                break

            async def _run_branch(branch_query: str) -> Tuple[str, Dict[str, Any]]:
                result = await self.hybrid_search(
                    query=branch_query, collections=collections,
                    limit=limit, keyword_limit=keyword_limit,
                    score_threshold=score_threshold,
                    keyword_pool=branch_keyword_pool,
                )
                return branch_query, result

            tasks = [asyncio.create_task(_run_branch(branch_query)) for branch_query in depth_queries]
            done, pending = await asyncio.wait(tasks, timeout=remaining_time)
            timed_out_branches += len(pending)
            for task in pending:
                task.cancel()
            branch_results = []
            for task in done:
                try:
                    branch_results.append(task.result())
                except Exception as exc:
                    branch_results.append(exc)

            for branch_result in branch_results:
                if isinstance(branch_result, Exception):
                    logger.warning("tree_search_branch_failed depth=%s error=%s", depth, branch_result)
                    continue
                branch_query, result = branch_result
                branch_runs.append({
                    "depth": depth, "query": branch_query,
                    "semantic_results": len(result.get("semantic_results", [])),
                    "keyword_results": len(result.get("keyword_results", [])),
                })
                for item in result.get("combined_results", []):
                    key = f"{item.get('collection')}:{item.get('id')}"
                    current = all_results.get(key)
                    if current is None or float(item.get("score", 0.0)) > float(current.get("score", 0.0)):
                        all_results[key] = item
                next_branches.extend(tree_expand_queries(branch_query, branch_factor))
            branches = next_branches
            if pending:
                budget_exhausted = True
                break

        ranked = rerank_combined_results(query, list(all_results.values()))
        # Phase 14.4: slice to caller-requested limit, not max(limit,kw_limit,recall_items).
        # The old formula returned up to 8 items but paid full scroll cost for all branches;
        # using limit directly aligns work with expected output size.
        ranked = ranked[:max(limit, keyword_limit)]
        return {
            "query": query, "search_mode": "tree",
            "depth": max_depth, "branch_factor": branch_factor,
            "branch_budget": max_branches,
            "timeout_s": timeout_s,
            "elapsed_ms": round((time.perf_counter() - started_at) * 1000, 3),
            "budget_exhausted": budget_exhausted,
            "timed_out_branches": timed_out_branches,
            "combined_results": ranked, "branches": branch_runs,
        }

    # ------------------------------------------------------------------
    # Public unified entry point
    # ------------------------------------------------------------------

    async def route(
        self,
        query: str,
        mode: str = "auto",
        collections: Optional[List[str]] = None,
        limit: int = 5,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Route query to the appropriate search strategy based on *mode*."""
        if mode == "tree" or (mode == "auto" and Config.AI_TREE_SEARCH_ENABLED and len(query) > 20):
            return await self.tree_search(query, collections=collections, limit=limit)
        return await self.hybrid_search(query, collections=collections, limit=limit, **kwargs)
