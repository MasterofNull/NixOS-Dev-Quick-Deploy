---
name: llm-config
description: "Rules for building llama.cpp requests in this harness: nested chat_template_kwargs.enable_thinking=false, build_llama_payload() SSOT (ai-stack/mcp-servers/shared/llm_config.py), token-budget chain, switchboard profiles and role:'tool'. Use when writing or debugging local-model payloads, empty or truncated replies, or choosing a switchboard profile."
---

# LLM Config Skill
## Tags
llm, llama, qwen3, build_llama_payload, enable_thinking, chat_template_kwargs, max_tokens,
token_budget, switchboard, profile, model
## When to Use
Writing llama.cpp payloads; configuring inference parameters; seeing empty/truncated responses;
setting up a new agent task; choosing a switchboard profile; token budget questions.

---

## 1. The Mandatory Rule: enable_thinking

```python
# CORRECT — must be in chat_template_kwargs:
payload = {
    "messages": [...],
    "chat_template_kwargs": {"enable_thinking": False},
    "max_tokens": 512,
}

# WRONG — top-level is SILENTLY IGNORED by llama.cpp:
payload = {
    "messages": [...],
    "enable_thinking": False,    # does nothing
    "max_tokens": 512,
}
```

With thinking enabled (the default), Qwen3 emits reasoning tokens that produce an empty
`content` field in the response. The agent receives a blank answer and loops.
**This must be `False` in every llama.cpp request without exception.**

---

## 2. SSOT: build_llama_payload()

All llama.cpp calls MUST use `build_llama_payload()` from `ai-stack/mcp-servers/shared/llm_config.py`
(`scripts/ai/lib/dispatch.py` also calls it). Never construct the payload dict inline.

```python
from shared.llm_config import build_llama_payload  # or import from local path

payload = build_llama_payload(
    messages=messages,        # list of {role, content} dicts
    max_tokens=150,           # optional; env-driven if None
    temperature=0.3,          # optional; default 0.3
    role="implementer",       # optional; injects role system prompt
    task_type="structured",   # optional; also stream=, model=
)
```

`task_type=` values: `structured`, `reasoning`, `research`, `deep_reasoning` (they select the budget/profile
behaviour inside `llm_config.py`; read the function before relying on a specific effect).

The function automatically:
- Injects `chat_template_kwargs: {enable_thinking: false}`
- Applies `LLAMA_MAX_TOKENS` env ceiling
- Adds `stream_options: {include_usage: true}` for token tracking
- Injects role-specific system prompt when `role=` is set

**NEVER re-implement these fields inline** — the SSOT function is the contract.

---

## 3. Token Budget Chain (priority order)

```
1. Explicit caller value (build_llama_payload(max_tokens=N))
2. DIRECT_MAX_TOKENS env var (set by delegate-to-local caller shell)
3. LLAMA_MAX_TOKENS env var (global ceiling, default 1200)
4. Mode default (direct=4096, agent=512, hybrid=768)
5. _LOCAL_MAX_TOKENS_HARD_CEILING (coordinator delegation only; 150 at 2026-12-09)
```

**Coordinator delegation hard ceiling**: `_LOCAL_MAX_TOKENS_HARD_CEILING` at
`ai-stack/mcp-servers/hybrid-coordinator/extensions/ai_coordinator.py:430` caps output for ALL local
profile delegations (`hybrid-coordinator/ai_coordinator.py` is now a re-export shim; a comment in
`ai_coordinator_handlers.py:1535` still says 180). Local generation is slow (about 5 tok/s, see
project-local-agent-status), so multi-minute latencies are expected.

**Direct delegation** via `delegate-to-local --mode direct` uses chain above — no hard ceiling.
Set `DIRECT_MAX_TOKENS=512` for focused tasks to avoid multi-minute waits.

---

## 4. Switchboard Profiles

Always choose the right profile via the `x-ai-profile: <name>` header to the switchboard (`$SWITCHBOARD_URL`;
port SSOT `nix/modules/core/options.nix`).

Current limits drift, so read them live instead of trusting a copied table:
`curl -s "$SWITCHBOARD_URL/health"` (the `profiles` object lists input/output limits and `injectHints`).
Live profiles at 2026-12-09: default, continue-local, local-agent, remote-default, remote-gemini,
remote-free, remote-coding, remote-reasoning, remote-tool-calling, local-tool-calling, embedding-local,
embedded-assist, coordinator-internal, local-coding (the `antigravity-collective` profile also exists; the
Antigravity IDE is retired, so do not select it for new work).

Invariants worth remembering:
- `local-agent` is the profile for agent tasks, PRSI and harness ops, and it injects hints (`injectHints` true; also on `default` and `local-coding`).
- `local-*` profiles target the local llama.cpp server, `remote-*` target remote providers, `embedding-local` is embeddings only.
- Use `remote-coding` for implementation/refactoring, `remote-reasoning` for architecture/policy tradeoffs, `remote-gemini` for discovery/planning/synthesis, `remote-free` for low-cost probing.

**MLFQ priority**: `agent_type=human` in coordinator delegate payload = L0 interactive
priority. Omitting it or using `agent_type=background` = deprioritized under CPU load.

---

## 5. role: "tool" for Tool Results

Qwen3's chat template ONLY recognizes `role: "tool"` for tool call results.
Using `role: "function"` is silently dropped — model never sees the tool result and
hallucinates on every subsequent turn.

```python
# CORRECT:
messages.append({"role": "tool", "content": json.dumps(tool_result)})

# WRONG — silently dropped:
messages.append({"role": "function", "content": json.dumps(tool_result)})
```

---

## 6. Streaming + Token Tracking

```python
# Always use stream=True + stream_options for token tracking:
payload["stream"] = True
payload["stream_options"] = {"include_usage": True}

# Handle the final usage chunk (choices=[] is normal for the usage event):
for chunk in response_iter:
    if chunk.get("choices"):
        # normal token chunk — extract delta.content
    elif chunk.get("usage"):
        # final usage event — extract prompt_tokens, completion_tokens
```

If `stream=False`, token counts are not returned (llama.cpp limitation).

---

## 7. Stop Sequences

For structured output (JSON, code blocks), add stop sequences to prevent hallucination:

```python
payload["stop"] = ["</code>", "```\n\n", "\n\nHuman:", "\n\nUser:"]
```

For Nix expressions, add `"in\n"` to stop after `let ... in` sections if you want
bounded output.
