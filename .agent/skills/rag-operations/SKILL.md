---
name: rag-operations
description: "Query and seed the harness RAG knowledge base (AIDB + Qdrant) through the coordinator ($HYBRID_URL): collection names, score thresholds, /query payloads, /api/memory/facts seeding, dedup rules and a retrieval quality checklist. Use when searching error-solutions/best-practices/skills-patterns, seeding a new fact, or tuning retrieval."
---

# RAG Operations Skill
## Tags
rag, aidb, qdrant, search, seed, collection, embedding, threshold, hybrid_search, retrieval-quality
## When to Use
Searching AIDB for patterns/solutions; seeding new knowledge; understanding collection names;
setting search thresholds; schema for /query vs /hybrid_search; tuning chunking, routing and
retrieval evaluation.

This skill owns the RAG collection names; `coordinator-api` and `domain-shells` link here.

---

## 1. Access Rules

```
AIDB direct ($AIDB_URL) — BLOCKED for agent access by policy. Do not call it directly.
Coordinator ($HYBRID_URL) — ALL RAG queries go through here. Always.
Ports: nix/modules/core/options.nix (SSOT). Never hardcode them.
```

```python
# Correct pattern (URL injected by the Nix module or config/service-endpoints.sh):
COORD = os.environ["HYBRID_URL"]
response = await session.post(f"{COORD}/query", json={"query": text, ...})

# WRONG: calling AIDB directly
response = await session.post(f"{AIDB_URL}/collections/...", ...)  # blocked by policy
```

---

## 2. Collection Names

| Collection | Purpose | Query use case |
|------------|---------|----------------|
| `error-solutions` | Bug patterns + fixes | "What causes X error and how to fix it" |
| `best-practices` | Architectural decisions, correct patterns | "What's the pattern for X" |
| `skills-patterns` | Reusable agent/tool patterns | "How to do X in this codebase" |
| `logic-patterns` | Code/architecture concept index (1288+ entries) | Concept-to-code mapping. Populated by `aq-index-logic-patterns`; absent where it has not run (verify with `GET $QDRANT_URL/collections`) |
| `codebase-context` | File/module context | Finding relevant files for a topic |
| `knowledge` | General knowledge documents | Broad doc lookups |
| `wiki-sections` | Generated wiki sections (see `wiki-navigation`) | Subsystem overviews |
| `interaction-history` | Past agent interactions | Recall of earlier sessions |
| `learning-feedback` | Feedback from the learning loop | Tuning and review signals |
| `qa-patterns` | QA/test patterns | Writing or diagnosing checks |
| `mlops-patterns` | ML/inference ops patterns | Model-serving questions |
| `trading-patterns` | Trading knowledge (see `tradingagents`) | Trading analysis context |
| `osint-intelligence` | Public-source evidence (see `osint-systems`) | OSINT research |
| `agent-memory-episodic`, `agent-memory-semantic`, `agent-memory-procedural` | Memory-broker stores | Agent memory recall |

All collections use BGE-M3 embeddings. Live list: `GET $HYBRID_URL/health` (collections) or
`GET $QDRANT_URL/collections`.

---

## 3. Search Thresholds

```
Score threshold for retrieval:  0.45  (BGE-M3 default, tuned for this codebase)
Score threshold for validation:  0.50  (structured outputs quality check)
```

Results below 0.45 are typically noise. Don't lower the threshold — improve the query text
or the seed content quality.

---

## 4. Query Payload

```python
# Basic search:
payload = {
    "query": "AppArmor rule for FastAPI service with NoNewPrivileges",
    "n_results": 5,
    "score_threshold": 0.45,     # optional, defaults to 0.45
}

# Collection-targeted:
payload = {
    "query": "async blocking in aiohttp handlers",
    "collection": "error-solutions",
    "n_results": 3,
    "metadata_filter": {"fact_type": "solution"},  # optional
}

# Hybrid dense+sparse:
payload = {
    "query": "coordinator delegation 401 error",
    "use_hybrid": True,    # dense + BM25 sparse combined
    "n_results": 5,
}
```

Response shape (observed live, 2026-12-09; check keys before relying on them):
```json
{
  "route": "...",
  "backend": "...",
  "response": "...",
  "results": {
    "semantic_results": [
      {"collection": "error-solutions", "id": "...", "score": 0.764, "payload": {"...": "..."}}
    ]
  }
}
```

---

## 5. Seeding New Knowledge

```bash
# Via script (preferred for batches):
python3 scripts/data/seed-rag-knowledge.py

# Via aq-commit-facts (extracts from recent work automatically):
scripts/ai/aq-commit-facts

# Via coordinator API (for single facts from agent code):
curl -s "${HYBRID_URL:?}/api/memory/facts" \
  -H "Content-Type: application/json" \
  -d '{"content": "pattern text", "source": "agent-fix", "fact_type": "solution"}'

# To sync docs/ into the AIDB catalog so they become searchable (writes to AIDB: dry-run first):
scripts/data/sync-docs-to-ai.sh --docs docs --project NixOS-Dev-Quick-Deploy   # see the project-import skill
```

**Seed triggers** (Rule from system-dev skill):
- Any error that took >10 min to diagnose → `error-solutions`
- Any architectural decision or constraint discovered → `best-practices`
- Any reusable agent pattern → `skills-patterns`

---

## 6. Idempotent Upserts

The seed script uses content-hash deduplication. Re-running it won't create duplicates.
But if you seed slightly different text for the same concept, you'll get duplicate entries
with slightly different embeddings. Before seeding, search for existing entries:

```python
# Check if similar content already exists:
results = await search_collection("error-solutions", "your new pattern text", n=3)
if any(r["score"] > 0.85 for r in results):
    # Very similar entry exists — update it rather than adding new
```

---

## 7. Collection Management

Do NOT directly interact with Qdrant collections during normal operation. For test teardown:
```python
# Only for test cleanup — never in production code:
await coordinator.delete_test_collection("test_collection_name")
```

Never call `qdrant_client.delete_collection()` directly — it bypasses coordinator tracking
and can corrupt the collection registry.

---

## 8. Retrieval Quality Checklist

Merged from the former `rag-techniques` skill (archived 2026-12-09). Four playbooks:

### Chunking and metadata
1. Keep markdown chunks <= 512 tokens; include headings in chunk metadata.
2. Store original relative paths so responses can cite exact files.
3. Record the git commit hash in metadata to detect stale embeddings.

### Retriever routing
1. Use keyword retrieval for config files, vector retrieval for prose-heavy docs.
2. Fall back to `rg` when embeddings return scores below the 0.45 retrieval threshold (section 3). The old
   rag-techniques note used 0.3 cosine; 0.45 is the harness-tuned value and wins on conflict.
3. Emit retrieval statistics (latency, hit rate) to monitoring dashboards.

### Prompt hygiene
1. Restate the user objective and retrieved facts in the system prompt.
2. Ask the model to cite file paths when recommending code changes.
3. Set explicit refusal policies so hallucinations get caught quickly.

### RAG evaluation
1. Log retrieved chunk IDs and scores for every completion.
2. Use synthetic Q&A pairs derived from `docs/` to measure precision and recall.
3. Alert when hit rate drops below 80% or latency exceeds 500 ms.
