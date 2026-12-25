"""Hybrid sparse (BM25) + dense Reciprocal Rank Fusion (RRF) and optional cross-encoder reranker.

Pure Python standard library implementation with zero extra always-on VRAM.
Optionally delegates final reranking to an OpenAI/Cohere-compatible ``/v1/rerank``
endpoint (for example ``llama.cpp --reranking`` with ``bge-reranker-v2-m3``) when
``RERANK_URL`` is configured, and degrades cleanly back to RRF when unset or
unreachable.
"""

from __future__ import annotations

import http.client
import json
import logging
import math
import os
import re
import urllib.parse
from collections import Counter
from collections.abc import Sequence
from typing import Any

logger = logging.getLogger("hybrid-coordinator.hybrid_rerank")

_COMPOUND_TOKEN_RE = re.compile(r"[A-Za-z0-9_./:-]+")
_SEGMENT_SPLIT_RE = re.compile(r"[/_.:-]+")
_CAMEL_SPLIT_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\b)|[A-Z]?[a-z]+|[0-9]+")

_HIGH_SIGNAL_FIELDS = (
    "file_path",
    "path",
    "relative_path",
    "source_path",
    "symbol",
    "name",
    "title",
    "commit_subject",
    "skill_name",
    "error_type",
)
_BODY_FIELDS = (
    "summary",
    "description",
    "solution",
    "content",
    "text",
    "body",
    "code",
    "snippet",
)


def tokenize_code_aware(text: str) -> list[str]:
    """Tokenize text while preserving snake_case, camelCase, Nix attr paths, and file paths."""
    if not text:
        return []

    tokens: list[str] = []
    for raw in _COMPOUND_TOKEN_RE.findall(text):
        cleaned = raw.strip("._:/-")
        if not cleaned:
            continue

        lowered = cleaned.lower()
        if len(lowered) >= 2:
            tokens.append(lowered)

        # For file paths, also preserve basename and stem as high-specificity tokens.
        if "/" in cleaned:
            basename = cleaned.rsplit("/", 1)[-1].lower()
            if len(basename) >= 2 and basename != lowered:
                tokens.append(basename)
            if "." in basename:
                stem = basename.rsplit(".", 1)[0]
                if len(stem) >= 2 and stem not in {lowered, basename}:
                    tokens.append(stem)

        segments = [seg for seg in _SEGMENT_SPLIT_RE.split(cleaned) if seg]
        if len(segments) > 1:
            for seg in segments:
                seg_lower = seg.lower()
                if len(seg_lower) >= 2 and seg_lower != lowered:
                    tokens.append(seg_lower)
                camel_parts = _CAMEL_SPLIT_RE.findall(seg)
                if len(camel_parts) > 1:
                    for part in camel_parts:
                        part_lower = part.lower()
                        if len(part_lower) >= 2 and part_lower != seg_lower:
                            tokens.append(part_lower)
        else:
            camel_parts = _CAMEL_SPLIT_RE.findall(cleaned)
            if len(camel_parts) > 1:
                for part in camel_parts:
                    part_lower = part.lower()
                    if len(part_lower) >= 2 and part_lower != lowered:
                        tokens.append(part_lower)

    return tokens


def extract_doc_text(doc: dict[str, Any] | str) -> str:
    """Extract searchable text from a raw string or hybrid-coordinator result dict."""
    if isinstance(doc, str):
        return doc

    payload = doc.get("payload")
    payload_dict = payload if isinstance(payload, dict) else {}

    parts: list[str] = []
    for container in (doc, payload_dict):
        for field in _HIGH_SIGNAL_FIELDS:
            val = container.get(field)
            if isinstance(val, str) and val.strip():
                # Repeat high-signal path/symbol identifiers once so exact hits carry clear TF weight.
                stripped = val.strip()
                parts.append(stripped)
                parts.append(stripped)
        files_val = container.get("files")
        if isinstance(files_val, list):
            parts.extend(entry.strip() for entry in files_val if isinstance(entry, str) and entry.strip())
        for field in _BODY_FIELDS:
            val = container.get(field)
            if isinstance(val, str) and val.strip():
                parts.append(val.strip())

    return " ".join(parts)


def _doc_key(doc: dict[str, Any], fallback_idx: int) -> str:
    collection = doc.get("collection")
    doc_id = doc.get("id")
    if collection is not None and doc_id is not None:
        return f"{collection}:{doc_id}"
    if doc_id is not None:
        return str(doc_id)
    return f"idx:{fallback_idx}"


def bm25_lexical_scores(
    query: str,
    docs: Sequence[dict[str, Any] | str],
    *,
    k1: float = 1.5,
    b: float = 0.75,
) -> list[float]:
    """Compute IDF-weighted Okapi BM25 lexical relevance scores aligned with ``docs``."""
    n_docs = len(docs)
    if n_docs == 0:
        return []

    query_tokens = tokenize_code_aware(query)
    if not query_tokens:
        return [0.0] * n_docs

    doc_tokens_list = [tokenize_code_aware(extract_doc_text(doc)) for doc in docs]
    doc_lengths = [len(tokens) for tokens in doc_tokens_list]
    total_length = sum(doc_lengths)
    if total_length == 0:
        return [0.0] * n_docs
    avgdl = total_length / n_docs

    doc_term_freqs = [Counter(tokens) for tokens in doc_tokens_list]
    doc_freq: Counter[str] = Counter()
    for tf_counter in doc_term_freqs:
        for term in tf_counter:
            doc_freq[term] += 1

    query_term_counts = Counter(query_tokens)
    scores: list[float] = []
    for idx, tf_counter in enumerate(doc_term_freqs):
        dl = doc_lengths[idx]
        if dl == 0:
            scores.append(0.0)
            continue
        score = 0.0
        length_norm = 1.0 - b + b * (dl / avgdl)
        for term, q_weight in query_term_counts.items():
            tf = tf_counter.get(term, 0)
            if tf == 0:
                continue
            df = doc_freq[term]
            # Robertson-Sparck Jones smoothed IDF (non-negative even for small candidate pools).
            idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
            tf_component = (tf * (k1 + 1.0)) / (tf + k1 * length_norm)
            score += idf * tf_component * (1.0 + 0.1 * (q_weight - 1))
        scores.append(round(score, 6))

    return scores


def reciprocal_rank_fusion(
    dense_ranked: Sequence[dict[str, Any]],
    lexical_ranked: Sequence[dict[str, Any]],
    k: int = 60,
    dense_weight: float = 0.65,
    lexical_weight: float = 0.35,
) -> list[dict[str, Any]]:
    """Deterministically merge dense and lexical ranked lists using weighted RRF."""
    safe_k = max(1, int(k))
    merged: dict[str, dict[str, Any]] = {}
    dense_ranks: dict[str, int] = {}
    lexical_ranks: dict[str, int] = {}

    for rank, item in enumerate(dense_ranked, start=1):
        key = _doc_key(item, rank - 1)
        if key not in dense_ranks:
            dense_ranks[key] = rank
        if key not in merged:
            merged[key] = dict(item)

    for rank, item in enumerate(lexical_ranked, start=1):
        key = _doc_key(item, len(dense_ranked) + rank - 1)
        if key not in lexical_ranks:
            lexical_ranks[key] = rank
        if key not in merged:
            merged[key] = dict(item)
        elif "bm25_score" in item and "bm25_score" not in merged[key]:
            merged[key]["bm25_score"] = item["bm25_score"]

    fused: list[tuple[float, int, int, str, dict[str, Any]]] = []
    for key, item in merged.items():
        d_rank = dense_ranks.get(key)
        l_rank = lexical_ranks.get(key)
        rrf_score = 0.0
        if d_rank is not None:
            rrf_score += dense_weight / (safe_k + d_rank)
        if l_rank is not None:
            rrf_score += lexical_weight / (safe_k + l_rank)

        enriched = dict(item)
        enriched["rrf_score"] = round(rrf_score, 6)
        enriched["dense_rank"] = d_rank
        enriched["lexical_rank"] = l_rank
        fused.append((
            -enriched["rrf_score"],
            d_rank if d_rank is not None else 10**9,
            l_rank if l_rank is not None else 10**9,
            key,
            enriched,
        ))

    fused.sort(key=lambda row: (row[0], row[1], row[2], row[3]))
    return [row[4] for row in fused]


def _normalize_scores(values: Sequence[float]) -> list[float]:
    if not values:
        return []
    lo = min(values)
    hi = max(values)
    span = hi - lo
    if span <= 1e-12:
        return [1.0 if hi > 0.0 else 0.0 for _ in values]
    return [(v - lo) / span for v in values]


def optional_cross_encoder_rerank(
    query: str,
    docs: Sequence[dict[str, Any]],
    rerank_url: str | None = None,
    timeout_s: float = 2.0,
    *,
    blend_weight: float = 0.5,
) -> list[dict[str, Any]]:
    """Optionally rerank candidates via an OpenAI/Cohere-compatible ``/v1/rerank`` endpoint.

    No-ops cleanly back to the input ordering when ``RERANK_URL`` is unset,
    invalid, or unreachable.
    """
    baseline = [dict(doc) for doc in docs]
    if not baseline:
        return baseline

    url = (rerank_url if rerank_url is not None else os.environ.get("RERANK_URL", "")).strip()
    if not url:
        return baseline

    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        logger.warning("invalid_rerank_url url=%s", url)
        return baseline

    payload: dict[str, Any] = {
        "query": query,
        "documents": [extract_doc_text(doc) for doc in baseline],
        "top_n": len(baseline),
    }
    rerank_model = os.environ.get("RERANK_MODEL", "").strip()
    if rerank_model:
        payload["model"] = rerank_model

    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    api_key = os.environ.get("RERANK_API_KEY", "").strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    encoded_body = json.dumps(payload).encode("utf-8")
    request_path = parsed.path or "/"
    if parsed.query:
        request_path = f"{request_path}?{parsed.query}"

    conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    conn: http.client.HTTPConnection | None = None
    try:
        conn = conn_cls(parsed.netloc, timeout=max(0.1, float(timeout_s)))
        conn.request("POST", request_path, body=encoded_body, headers=headers)
        response = conn.getresponse()
        raw_body = response.read().decode("utf-8")
        if response.status < 200 or response.status >= 300:
            logger.warning("cross_encoder_rerank_http_error url=%s status=%s", url, response.status)
            return baseline
        body = json.loads(raw_body)
    except (http.client.HTTPException, TimeoutError, OSError, ValueError) as exc:
        logger.warning("cross_encoder_rerank_fallback url=%s error=%s", url, exc)
        return baseline
    finally:
        if conn is not None:
            conn.close()

    raw_results = body.get("results") if isinstance(body, dict) else None
    if not isinstance(raw_results, list):
        raw_results = body.get("data") if isinstance(body, dict) else None
    if not isinstance(raw_results, list) or not raw_results:
        logger.warning("cross_encoder_rerank_empty_response url=%s", url)
        return baseline

    ce_by_index: dict[int, float] = {}
    for entry in raw_results:
        if not isinstance(entry, dict):
            continue
        idx = entry.get("index")
        raw_score = entry.get("relevance_score", entry.get("score"))
        if isinstance(idx, int) and 0 <= idx < len(baseline) and isinstance(raw_score, (int, float)):
            ce_by_index[idx] = float(raw_score)

    if not ce_by_index:
        return baseline

    base_scores = [float(doc.get("rrf_score", doc.get("score", 0.0))) for doc in baseline]
    ce_scores = [ce_by_index.get(idx, min(ce_by_index.values())) for idx in range(len(baseline))]
    norm_base = _normalize_scores(base_scores)
    norm_ce = _normalize_scores(ce_scores)

    clamped_weight = max(0.0, min(1.0, float(blend_weight)))
    scored: list[tuple[float, int, dict[str, Any]]] = []
    for idx, doc in enumerate(baseline):
        blended = (1.0 - clamped_weight) * norm_base[idx] + clamped_weight * norm_ce[idx]
        enriched = dict(doc)
        if idx in ce_by_index:
            enriched["cross_encoder_score"] = round(ce_by_index[idx], 6)
        enriched["blended_score"] = round(blended, 6)
        scored.append((-enriched["blended_score"], idx, enriched))

    scored.sort(key=lambda row: (row[0], row[1]))
    return [row[2] for row in scored]


def fuse_and_rerank(
    query: str,
    dense_results: Sequence[dict[str, Any]],
    lexical_results: Sequence[dict[str, Any]] | None = None,
    *,
    k: int = 60,
    dense_weight: float = 0.65,
    lexical_weight: float = 0.35,
    rerank_url: str | None = None,
    timeout_s: float = 2.0,
    blend_weight: float = 0.5,
) -> list[dict[str, Any]]:
    """Run BM25 lexical scoring, dense+lexical RRF, and optional cross-encoder reranking."""
    pool: list[dict[str, Any]] = []
    seen: set[str] = set()

    dense_ranked: list[dict[str, Any]] = []
    for idx, item in enumerate(dense_results):
        key = _doc_key(item, idx)
        dense_ranked.append(dict(item))
        if key not in seen:
            seen.add(key)
            pool.append(dict(item))

    if lexical_results:
        for idx, item in enumerate(lexical_results):
            key = _doc_key(item, len(dense_results) + idx)
            if key not in seen:
                seen.add(key)
                pool.append(dict(item))

    if not pool:
        return []

    bm25_scores = bm25_lexical_scores(query, pool)
    lexical_candidates: list[tuple[float, int, dict[str, Any]]] = []
    for idx, (item, bm25_score) in enumerate(zip(pool, bm25_scores, strict=True)):
        if bm25_score <= 0.0:
            continue
        enriched = dict(item)
        enriched["bm25_score"] = bm25_score
        lexical_candidates.append((-bm25_score, idx, enriched))

    lexical_candidates.sort(key=lambda row: (row[0], row[1]))
    lexical_ranked = [row[2] for row in lexical_candidates]

    fused = reciprocal_rank_fusion(
        dense_ranked,
        lexical_ranked,
        k=k,
        dense_weight=dense_weight,
        lexical_weight=lexical_weight,
    )
    return optional_cross_encoder_rerank(
        query,
        fused,
        rerank_url=rerank_url,
        timeout_s=timeout_s,
        blend_weight=blend_weight,
    )
