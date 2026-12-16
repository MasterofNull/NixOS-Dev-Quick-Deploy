---
name: provider-request-error-recovery
description: "Diagnose and recover from provider/LLM request failures (empty content, 4xx/5xx, timeouts, parse errors) with one simplified retry and captured error. Use when delegate-to-* or a llama.cpp call returns empty or non-zero."
metadata:
  doc_type: skill
  id: provider-request-error-recovery
  title: Provider Request Error Recovery
  status: active
  tags: [delegation, error-handling, llama-cpp, provider, retry]

---

# Skill: provider-request-error-recovery

## Origin
Promoted from auto-generated stub (gap pattern count=124, failure_class=`provider_request_error`).
Pattern observed across delegation feedback — highest-frequency unaddressed gap in training data.

## Problem Pattern
When a provider call fails (local llama.cpp, Gemini, Codex), agents retry with the same payload,
producing repeated failures. Root causes are usually one of: context overflow, malformed payload,
empty content due to thinking tokens, or rate/timeout limits. The fix is always: diagnose first,
simplify payload, then retry once.

## When to Use
- Any delegation or API call returns empty response, HTTP 4xx/5xx, or JSON parse error
- `delegate-to-local` / `delegate-to-gemini` / `delegate-to-codex` exits non-zero
- aq-qa probe returns unexpected or empty output
- Model response is empty string despite HTTP 200 (thinking token bleed)

## Guidance

### Step 1 — Capture the specific failure
Do not retry blind. Log the full response before doing anything:
```bash
# For llama.cpp direct:
curl -sf "${LLAMA_URL:?}/v1/chat/completions" -d "$payload" 2>&1 | python3 -c "
import json, sys
r = sys.stdin.read()
try: d = json.loads(r); print(json.dumps(d, indent=2)[:2000])
except: print('RAW:', r[:1000])
"
```

Classify the failure:
| Symptom | Root Cause | Fix |
|---------|-----------|-----|
| Empty `content` field, HTTP 200 | Thinking tokens enabled | Add `chat_template_kwargs: {"enable_thinking": false}` |
| HTTP 400 | Malformed payload (bad role, null field) | Inspect payload structure |
| HTTP 413 / context error | Prompt too long | Reduce `max_tokens`, truncate prompt |
| Timeout / 504 | Token budget too large | Cap `max_tokens` at or below `_LOCAL_MAX_TOKENS_HARD_CEILING` for local |
| `json.JSONDecodeError` on 200 | Model prepended prose before JSON | Use `rfind('{"function"')` extraction |

### Step 2 — Simplify the payload
- Reduce `max_tokens`: local hard ceiling = `_LOCAL_MAX_TOKENS_HARD_CEILING` (150 at 2026-12-09)
- Strip any thinking-mode flags
- Shorten the prompt: remove examples, reduce context, state the task in ≤3 sentences
- For aq-qa probes expecting simple output: use a single-sentence prompt, e.g. `"Respond with the word OK only."`

### Step 3 — Single retry
Retry exactly once with the simplified payload. If it fails again → stop, report to orchestrator
with the captured error details. Never loop on the same failure (RETRY BUDGET rule: max 3 total).

### Step 4 — Seed the fix
If you discover a new provider-specific failure mode, seed it to the `error-solutions` RAG collection
and add it to `.agent/PROMOTED-BUG-PATTERNS.md`.

## References
- Known patterns (504 = token budget too large; mixed prose+JSON parse break; `enable_thinking` must be nested in `chat_template_kwargs`): `.agent/PROMOTED-BUG-PATTERNS.md`
- `ai-stack/mcp-servers/hybrid-coordinator/extensions/ai_coordinator.py:430`: `_LOCAL_MAX_TOKENS_HARD_CEILING`
- `ai-stack/mcp-servers/shared/llm_config.py:build_llama_payload` SSOT (also `scripts/ai/lib/dispatch.py:77`)
- Companion skill: `strict-json-output-contract`
