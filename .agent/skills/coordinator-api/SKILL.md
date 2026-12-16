---
name: coordinator-api
description: "Reference for the hybrid-coordinator HTTP API (loopback, port from nix/modules/core/options.nix hybridPort): auth and loopback bypass, key routes, payloads, rate limits, error codes. Use when calling or adding coordinator routes or debugging 401/429."
---

# Coordinator API Skill
## Tags
http, api, auth, coordinator, routes, 8003, loopback, query, memory, control, workflow
## When to Use
Calling coordinator HTTP endpoints; getting 401/403 errors; unsure which route to use; building
payloads for /query, /workflow, /control/ai-coordinator, /memory, /hints.

---

## 1. Connection

```
Base URL:    $HYBRID_URL    (127.0.0.1, never hostname; port SSOT = hybridPort in nix/modules/core/options.nix)
Switchboard: $SWITCHBOARD_URL  (LLM inference gateway, NOT the coordinator; port in options.nix)
AIDB:        $AIDB_URL         (BLOCKED for direct agent access; go through the coordinator endpoints)
```

Never hardcode ports. Code reads the URL from the environment (`os.environ["HYBRID_URL"]`, injected by the
Nix module); shell uses `${HYBRID_URL:?}`. The current values are in `nix/modules/core/options.nix`.

---

## 2. Authentication

```python
# Read key from secrets file (never hardcode):
key_file = os.environ.get("HYBRID_API_KEY_FILE", "/run/secrets/hybrid_coordinator_api_key")
with open(key_file) as f:
    api_key = f.read().strip()

headers = {
    "X-API-Key": api_key,
    "Content-Type": "application/json",
}
```

**Loopback bypass**: Requests from `127.0.0.1` on these path prefixes skip API key auth:
```
/hints          /workflow/      /query          /v1/orchestrate   /v1/
/review/        /discovery/     /control/ai-coordinator/
/control/llm/   /control/agents/ /control/agents  /control/review/
/control/runtimes /control/runtimes/  /memory/   /memory/crystalline/
/learning/      /cache/         /harness/       /parity/
/feedback       /status         /alerts         /stats
/learning/stats /control/safety/ /agent/lifecycle/ /control/reasoning/
/qa/
```

If your route is NOT in this list and you're calling from loopback, you still need the X-API-Key.

**DUAL AUTH WARNING**: loopback prefixes live in `middleware/auth.py` (`_is_loopback_agent_request`);
`http_server_impl.py` may carry its own copy. Search both before adding a route, and update every copy
or the route will get 401 on one code path.

---

## 3. Key Routes

### Query / Search
```
POST /query                          Text query → RAG response
POST /query/hybrid                   Hybrid dense+sparse search
POST /v1/orchestrate                 Full agent orchestration turn
GET  /hints?query=<text>&context=<> Contextual hints for agent prompts
```

### Memory
```
POST /api/memory/facts               Insert memory fact (the bare /memory/facts path is 404)
POST /memory/broker/push             Push to memory broker (loopback agents only)
GET  /memory/broker/status           Broker health
POST /memory/crystalline/            Save crystallized knowledge
GET  /memory/crystalline/search      Search crystallized knowledge
```

### Agent Control
```
POST /control/ai-coordinator/delegate    Delegate task to local agent
GET  /control/ai-coordinator/status      Agent runtime status
POST /control/agents/spawn               Spawn sub-agent
GET  /control/runtimes                   Runtime availability
POST /control/llm/switch                 Switch active model
```

### Workflow
```
POST /workflow/plan                  Create workflow plan
POST /workflow/run/start             Start workflow execution
GET  /workflow/run/{session_id}      Workflow run state
     /workflow/run/{session_id}/team | /consensus | /arbiter | /mode | /isolation   (registered sub-routes)
```

### Health + Status
```
GET  /health                         Basic health (no auth)
GET  /health/detailed                Full service health
GET  /status                         Coordinator status
GET  /stats                          Usage statistics
GET  /metrics                        Prometheus metrics
```

---

## 4. Payload Patterns

### /query
```json
{
  "query": "your search text",
  "collection": "best-practices",        // optional: target specific collection
  "n_results": 5,                        // optional: default 5
  "score_threshold": 0.45,               // optional: BGE-M3 default 0.45
  "metadata_filter": {}                  // optional: filter by metadata fields
}
```

### /control/ai-coordinator/delegate
```json
{
  "task": "your task description",
  "profile": "local-tool-calling",        // switchboard profile
  "max_tokens": 150,                     // must stay at or below _LOCAL_MAX_TOKENS_HARD_CEILING (extensions/ai_coordinator.py:430)
  "role": "implementer",                 // orchestrator|architect|implementer|reviewer
  "agent_type": "human"                  // "human" = L0 interactive priority (bypasses MLFQ deprioritize)
}
```

### /api/memory/facts
Collection names for RAG payloads are owned by `rag-operations`.
```json
{
  "content": "fact text",
  "source": "agent-name",
  "fact_type": "observation",            // observation|decision|error|solution
  "metadata": {"phase": "86", "scope": "apparmor"}
}
```

---

## 5. Rate Limits

```
/query:        30 RPM
/hints:        60 RPM
/workflow:     30 RPM
/search/tree:  20 RPM
/harness/eval: 20 RPM
/a2a:         300 RPM
/ (root):     300 RPM
Exempt:  /health, /metrics, /health/detailed, /health/aggregate
```

---

## 6. Error Patterns

| HTTP code | Cause | Fix |
|-----------|-------|-----|
| 401 | Missing/wrong X-API-Key | Check key file path; add path to LOOPBACK_AGENT_PREFIXES if loopback |
| 429 | Rate limit hit | Implement exponential backoff; use loopback path if from 127.0.0.1 |
| 500 | Coordinator Python error | `journalctl -u ai-hybrid-coordinator -n 20` |
| 503 | LLM slot busy | Retry with backoff; SLOT_WAIT_S handles this in delegate-to-local |
| -1 / timeout | Service down or slow start | Check `systemctl is-active ai-hybrid-coordinator`; cold start = ~5s |
