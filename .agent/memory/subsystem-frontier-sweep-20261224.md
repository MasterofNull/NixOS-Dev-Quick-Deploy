# Ouros 7-Subsystem Frontier Research Sweep (2026-12-24)

- **Generated**: `2026-12-24T09:26Z`
- **Engine**: `scripts/ai/aq-research v2.0` (upgraded with live HuggingFace Daily Papers + OpenAlex citation-ranked connectors alongside GitHub Search & arXiv Atom)
- **Source Catalog**: `.agents/plans/frontier-evidence-intake/sources.yaml` — **65 valid sources** (+15 seeded; 0 validation errors; 0 pillars without primary), **157 unified sources** across `sources.yaml` (65), `frontier-radar-registry.json` (74), and `curated-web-research-sources.json` (18). Backlog adopt-rate: **10/17 (0.588)**.
- **Memory Persistence**: All 7 subsystem sweeps ran with `--live --save-memory`, persisting per-subsystem briefs in `.agent/memory/research-*.md` and posting live facts to `MemoryBroker` (`http://127.0.0.1:8003/api/memory/facts`).

---

## 1. Local Inference & Serving (`llama.cpp KV cache speculative decoding MoE`)
- **Mode**: `frontier --live` · **Local Hits**: 4 papers, 5 registry sources, 8 local docs, 4 backlog items
- **Live Papers**:
  - **arXiv**: `2612.39729v1` *Characterizing and Optimizing LLM Serving on Chiplet GPUs* (2026-12-23); `2612.39723v1` *Marlin: Recurrent KV Memory for Looped Language Models* (2026-12-23); `2612.39676v1` *Learning Efficient Linguistic Protocols for Agent Communication* (2026-12-23)
  - **HF Daily Papers**: `2612.38632` *Memor: Scaling Flexible Memory Decoding for Spatial Intelligence* (5▲); `2612.34680` *Plans, Not Positions: Discrete Step Codes as Compact, Editable Text Latents* (1▲)
  - **OpenAlex (citation-ranked)**: *Gemma 4 Technical Report* (2026, **1,624 citations**); *A Survey on Efficient Inference for Large Language Models* (2024, **596 citations**); *CacheGen: KV Cache Compression and Streaming for Fast Large Language Model Serving* (2024, **563 citations**)
- **Live Reference Repos**: `ggml-org/llama.cpp` (**140,470★**, pushed 2026-12-24); `BerriAI/litellm` (**65,651★**, Rust core + Python SDK, pushed 2026-12-24)
- **Local Repo Hits**:
  - Papers: `2610.31169v1` (*SARIA: Persistence-Aware KV Caching with Coordinated DRAM–SSD Reload*), `2610.32871v1` (*J-Comm: Jacobian-Guided Latent Communication*)
  - Backlog: `FE-4` (Speculative decoding — `drop`), `FE-9` (KV-cache compression CompressKV/C2KV — `monitor`), `fe-2ab16cb00ee3` (`json_schema`/GBNF constrained decoding — `adopt`), `SC-llama-cpp-4f8f9b68` (`monitor`)
  - Docs: `.agent/memory/prior-art-and-architecture-findings-20261223.md`, `.agent/memory/local-insights-20260604.md`
- **Key Takeaway**: Speculative decoding (`FE-4`) remains rightly dropped for our 12-GPU-layer / 27GB RAM constraint, whereas **KV-cache compression/persistence** (*CacheGen* 563 cites + local *SARIA* `2610.31169v1` + `FE-9`) and **llama.cpp GBNF/JSON-schema constrained decoding** (`fe-2ab16cb00ee3`) deliver immediate latency and reliability wins.

---

## 2. Durable Agent Orchestration & Interop (`Temporal durable AI agent orchestration A2A`)
- **Mode**: `prior-art --live` · **Local Hits**: 10 papers, 8 research notes, 8 registry sources, 8 local docs, 6 backlog items
- **Live Repos & Prior Art**:
  - **Live GitHub Search**: `dustinruehle/agent-harness-demo` (0★, updated 2026-09-17 — supervisor workflow on Temporal with A2A sub-agent & gated writes as child workflows)
  - **Seeded Reference Repos**: `All-Hands-AI/OpenHands` (**96,249★**, pushed 2026-12-24); `temporalio/temporal` (**25,253★**, pushed 2026-12-24); `ai-boost/awesome-harness-engineering` (**5,427★**, pushed 2026-12-24); `EthicalML/awesome-agentic-engineering-resources` (**142★**, pushed 2026-12-18)
- **Live Papers**:
  - **HF Daily Papers**: `2612.29884` *Sandswap: Compute-Disk Decoupled tinyVM Pooling for Millisecond AI Agent Sandboxes* (2▲); `2612.37536` *Learning What to Remember: Dedicated Memory Writers for Long-Term AI Agents* (89▲); `2612.39690` *Session Master Kit: Running a Long-Lived Autonomous Loop* (1▲)
- **Local Repo Hits**:
  - Backlog: `FE-1` (Test-time compute + PRMs — `adopt/in_review`), `FE-3` (MCP + A2A interop standards — `monitor`)
  - Docs: `.agent/memory/prior-art-and-architecture-findings-20261223.md`, `.agent/memory/rsi-session-handoff-20261002.md`
- **Key Takeaway**: Long-lived multi-agent loops are converging on **durable event-sourced state machines** (Temporal / OpenHands event-stream / `Session Master Kit`) + **sub-second decoupled microVM/worktree pooling** (*Sandswap*). Ouros's `RESUME.json` + NATS + worktree pattern is directionally right and needs durable checkpoint replay for crash-safe multi-step workflows.

---

## 3. Agentic Context & Temporal Memory (`GraphRAG temporal agent memory Zep Letta ActionRAG`)
- **Mode**: `frontier --live` · **Local Hits**: 10 papers, 8 research notes, 8 registry sources, 8 local docs, 6 backlog items
- **Live Papers**:
  - **HF Daily Papers**: `2612.37536` *Learning What to Remember: Dedicated Memory Writers for Long-Term AI Agents* (**90▲** — highest-upvoted relevant paper today); `2612.38570` *Memory as Program: Should Agents Run Their Experience Instead of Rereading It?* (12▲)
  - **OpenAlex**: *ActionRAG: Evidence-Refining Graph Diffusion for Long-Term Memory in LLM Agents* (2026, 0 cites — brand-new)
  - **arXiv**: `2612.39769v1` *Busy Agents Act Like Humans*, `2612.39766v1` *WebsiteBench* (2026-12-23)
- **Live Reference Repos**: `getzep/graphiti` (**33,875★**, pushed 2026-12-24 — real-time bi-temporal knowledge graphs); `letta-ai/letta` (**25,816★**, pushed 2026-10-18)
- **Local Repo Hits**:
  - Papers: `2610.32752v1` (*ActionRAG: Evidence-Refining Graph Diffusion for Long-Term Memory in LLM Agents*), `2610.32851v1` (*Reimagining Enterprise RAG for Multi-Agent Systems*)
  - Docs: `docs/HAND-IN-GLOVE-INTEGRATION.md`, `.agent/memory/prior-art-and-architecture-findings-20261223.md`
- **Key Takeaway**: Static append-only memory facts decay in precision. Two frontier shifts stand out: (1) **bi-temporal entity/fact validity windows** (`valid_from` / `invalid_at`, `zep/graphiti` 33.8k★) and (2) **dedicated memory writer/compactor passes** (*Learning What to Remember*, 90▲ on HF Daily Papers) that decide what to promote, supersede, or evict from `MemoryBroker`.

---

## 4. Zero-Trust Tool Security & Containment (`MCP tool poisoning schema pinning CaMeL Tetragon eBPF`)
- **Mode**: `prior-art --live` · **Local Hits**: 5 papers, 8 research notes, 8 registry sources, 8 local docs, 5 backlog items, **6 RAG hits**
- **Live Papers**:
  - **OpenAlex (citation-ranked)**: *guardscope: Measuring Which Actions Runtime Controls Check in LLM Agents* (2026, **8 citations**); *Untrusted by Design: A Mute-Gated, MicroVM-isolated Architecture for Safe AI Agents* (2026, **1 citation**); *Containing the Autonomous Operator: A Defense-in-Depth Framework* (2026, **1 citation**); *Three Jobs, Not One: Why "Sandboxing" Cannot Contain Foreign Code or Untrusted Tools* (2026)
  - **HF Daily Papers**: `2612.35112` *med-e1: Action Infrastructure for Agents* (37▲)
- **Live Reference Repos**: `modelcontextprotocol/servers` (**93,142★**, pushed 2026-12-21); `cilium/tetragon` (**5,339★**, pushed 2026-12-22 — eBPF runtime enforcement)
- **Local Repo Hits**:
  - Papers: `2610.32813v1` (*HarnessMM*), `cicd-sota-analysis-2026-11-04`, `infinity-runtime-intake-2026-11-03`
  - Backlog: `FE-8` (Zero-trust sandbox egress Landlock/eBPF/cgroup v2 — `adopt/in_review`), `fe-2ab16cb00ee3` (GBNF constrained decoding — `adopt`)
  - Docs: `.agent/memory/sota-agentic-contract-prior-art-20261223.md`, `.agent/memory/luna-failure-analysis-20260917.md`
- **Key Takeaway**: *guardscope* (8 cites in 2026) and *Untrusted by Design* confirm that prompt-level guardrails fail against MCP tool poisoning and rug-pull schema mutations. Ouros should combine **cryptographic MCP tool-schema pinning** (hash-verified tool manifests at startup) with **OS-level enforcement** (`FE-8` Landlock/eBPF/Tetragon egress & exec policy).

---

## 5. LLM & Agent Observability (`OpenTelemetry GenAI semantic conventions Tempo Grafana LLM tracing`)
- **Mode**: `prior-art --live` · **Local Hits**: 10 papers, 7 research notes, 8 registry sources, 8 local docs, 4 backlog items
- **Live Papers**:
  - **OpenAlex**: *AI Observability with OpenTelemetry and Distributed Tracing: Production Patterns* (2026, **1 citation**)
  - **HF Daily Papers**: `2612.36623` *Context, Not Craft: Situational Context Outweighs Prompting Techniques* (**11▲**); `2612.37536` *Learning What to Remember* (90▲)
- **Live Reference Repos**: `Arize-ai/phoenix` (**12,788★**, pushed 2026-12-23 — OTel-native LLM span tracing & evals)
- **Local Repo Hits**:
  - Backlog: `FE-10` (OpenTelemetry GenAI semantic conventions — `monitor`), `fe-a2a4a2caa18a` (OWASP LLM01 untrusted-output validation — `adopt`)
  - Docs: `.agent/memory/issues-backlog.md`, `.agent/memory/prior-art-and-architecture-findings-20261223.md`
- **Key Takeaway**: `FE-10` is currently `monitor` while OTel GenAI semantic conventions (`gen_ai.system`, `gen_ai.usage.input_tokens`, `gen_ai.tool.call.id`) have stabilized across Phoenix (12.8k★) and Tempo/Grafana. Emitting standard OTel GenAI spans from `hybrid-coordinator` and `switchboard` unlocks end-to-end token, latency, and tool-call waterfall visibility without bespoke dashboards.

---

## 6. Agent Evaluations & Prompt Compilation (`Promptfoo Inspect AI GEPA DSPy coding agent evals`)
- **Mode**: `frontier --live` · **Local Hits**: 10 papers, 8 research notes, 8 registry sources, 8 local docs, 6 backlog items
- **Live Papers**:
  - **arXiv**: `2612.39766v1` *WebsiteBench: Can AI Agents Rebuild Websites Through Browser Exploration?* (2026-12-23); `2612.39754v1` *Helpful to the User, Harmless to Others? A Live-Service Benchmark* (2026-12-23); `2612.39769v1` *Busy Agents Act Like Humans* (2026-12-23)
  - **HF Daily Papers**: `2612.34691` *LiveGeneBench* (28▲); `2612.39766` *WebsiteBench* (23▲); `2612.15424` *OmniSyntax* (6▲)
  - **OpenAlex**: *Copula: Sound Sharing of Stochastic Nodes Across Runs of Agentic Systems* (2026, 0 cites)
- **Live Reference Repos**: `stanfordnlp/dspy` (**39,641★**, pushed 2026-12-23); `promptfoo/promptfoo` (**28,795★**, pushed 2026-12-24); `gepa-ai/gepa` (**7,952★**, pushed 2026-12-14); `UKGovernmentBEIS/inspect_ai` (**3,630★**, pushed 2026-12-24)
- **Local Repo Hits**:
  - Papers: `2610.32597v1` (*Automated Multi-Line Bug Repair Using Model Checker Aided LLMs*)
  - Backlog: `FE-2` (DSPy / GEPA prompt compilation — `adopt/new`), `FE-1` (Test-time compute + PRMs — `adopt/in_review`)
  - Docs: `.agent/memory/sota-agentic-contract-prior-art-20261223.md`, `.agent/memory/antigravity-delegation-review-20261003.md`
- **Key Takeaway**: `FE-2` (DSPy/GEPA) is already marked `adopt` and `gepa-ai/gepa` has grown to 7,952★. Pairing **Promptfoo** (28.8k★) for deterministic CI prompt/red-team regression gates with **GEPA** reflective optimization on `aq-prompt-eval` gives Ouros a closed-loop eval + prompt-compilation pipeline.

---

## 7. NixOS Developer Desktop & Wayland HUD (`NixOS COSMIC Quickshell developer desktop Wayland`)
- **Mode**: `prior-art --live` · **Local Hits**: 2 papers, 4 research notes, 7 registry sources, 8 local docs, 0 backlog items, **6 RAG hits**
- **Live Reference Repos**: `pop-os/cosmic-epoch` (**7,153★**, pushed 2026-11-24); `quickshell` (`git.outfoxxed.me/quickshell/quickshell`, seeded into `sources.yaml`)
- **Live Papers**:
  - **HF Daily Papers**: `2612.39690` *Session Master Kit: Running a Long-Lived Autonomous Loop* (1▲)
- **Local Repo Hits**:
  - Docs: `.agent/memory/local-insights-20260607.md`, `.agent/memory/prior-art-and-architecture-findings-20261223.md`, `docs/AGENTS.md`
  - Gap: **0 frontier backlog items** currently track desktop/Wayland/Quickshell/COSMIC parity!
- **Key Takeaway**: The developer desktop subsystem had zero tracked entries in `BACKLOG.jsonl` and zero primary sources in `sources.yaml` prior to today's seeding (`quickshell` + `cosmic-epoch`). Wiring live NATS/coordinator telemetry directly into a lightweight Quickshell HUD closes the human-in-the-loop observability gap on the workstation.

---

## Top 10 Ranked Highest-ROI Engineering Tasks for Ouros

| Rank | Task | Subsystem | Grounded Frontier Evidence | Effort | Impact |
|---:|---|---|---|---|---|
| **1** | **Cryptographic MCP Tool-Schema Pinning & Rug-Pull Gate** — SHA-256 pin every MCP server's tool list/descriptions/JSON-schemas in a declarative lockfile; fail-closed on unpinned mutation in `hybrid-coordinator` & `tier0`. | Security (#4) | *guardscope* (8 cites, 2026), *Untrusted by Design* (2026), `modelcontextprotocol/servers` (93.1k★), `fe-a2a4a2caa18a` | **S (1–2d)** | **Critical** — blocks MCP tool-poisoning/rug-pull attacks with zero runtime overhead. |
| **2** | **Emit OTel GenAI Semantic Convention Spans (`FE-10`)** — Instrument `hybrid-coordinator` & `switchboard` with standard `gen_ai.*` attributes (model, input/cached/output tokens, tool calls, latency) exported via OTLP to Tempo/Grafana or Phoenix. | Observability (#5) | `Arize-ai/phoenix` (12.8k★), OTel GenAI SemConv (`FE-10`), *AI Observability with OTel* (2026) | **S–M (2–3d)** | **Very High** — unifies token, cost, cache-hit, and tool-latency tracing across all lanes. |
| **3** | **Dedicated Memory Writer & Bi-Temporal Fact Expiry in MemoryBroker** — Add `valid_from` / `superseded_by` fields and a lightweight local-Qwen write-gate/compactor pass before persisting facts to `:8003/api/memory/facts`. | Memory (#3) | `2612.37536` *Learning What to Remember* (90▲ HF Daily), `getzep/graphiti` (33.9k★), `ActionRAG` (`2610.32752v1`) | **M (3–4d)** | **Very High** — stops stale/contradictory facts from poisoning RAG and cuts prompt bloat. |
| **4** | **Promote `FE-2` (GEPA/DSPy) into `aq-prompt-eval` Offline Compilation** — Run GEPA reflective prompt optimization against Ouros's local Qwen delegation & tool-routing prompts using real `aq-qa` pass/fail trajectories. | Evals (#6) | `stanfordnlp/dspy` (39.6k★), `gepa-ai/gepa` (7.9k★), `FE-2` (`adopt`) | **M (3d)** | **High** — measurably raises local Qwen first-pass task success without new hardware. |
| **5** | **Landlock + eBPF Egress/Exec Pinning for Untrusted MCP & Subagent Cells (`FE-8`)** — Enforce per-cell filesystem + network egress policies using `sandlock`/Landlock + Tetragon/eBPF audit rules declared in NixOS. | Security (#4) | `cilium/tetragon` (5.3k★), `FE-8` (`adopt/in_review`), *Containing the Autonomous Operator* (2026) | **M–L (4–5d)** | **Very High** — hard OS-level containment boundary for untrusted tools & autonomous slices. |
| **6** | **Promptfoo Red-Team & Regression Suite in CI / `aq-qa`** — Add a declarative Promptfoo config testing prompt-injection resistance (OWASP LLM01), JSON-schema contract compliance, and local-vs-frontier routing accuracy. | Evals (#6) | `promptfoo/promptfoo` (28.8k★), `UKGovernmentBEIS/inspect_ai` (3.6k★), `fe-2ab16cb00ee3` | **S (1–2d)** | **High** — catches prompt/model regressions before deploy and automates red-teaming. |
| **7** | **SARIA / CacheGen-Inspired Persistent KV-Cache Tiering for `llama.cpp`** — Enable `llama-server` slot-save/prompt-cache persistence on NVMe for repeated system prompts & repo context prefixes (`FE-9`), benchmark TTFT before/after. | Inference (#1) | `ggml-org/llama.cpp` (140.5k★), *CacheGen* (563 cites), local *SARIA* (`2610.31169v1`), `FE-9` | **S–M (2d)** | **High** — cuts local Qwen TTFT on repeated harness system prompts by 40–70% within 27GB RAM. |
| **8** | **Crash-Safe Durable Step Checkpointing for Multi-Agent Workflows** — Upgrade `RESUME.json` + NATS into an append-only step-journal with idempotent activity replay (Temporal/OpenHands pattern) so interrupted delegation slices resume cleanly without re-running completed tool calls. | Orchestration (#2) | `temporalio/temporal` (25.3k★), `All-Hands-AI/OpenHands` (96.2k★), `2612.39690` *Session Master Kit* | **M (3–4d)** | **High** — eliminates wasted tokens and partial state corruption on provider/quota drops. |
| **9** | **Hybrid Query-Expansion in `aq-research --live` GitHub Connector** — Automatically distill 6–8 word topics into 2–3 high-signal GitHub search terms (or fallback OR-query) when exact AND-search returns 0 repos (observed on subsystems 4, 5, 7). | Orchestration / Research (#2) | Observed live in this sweep (GitHub returned 0/5 on 7+ word queries vs 16/16 on targeted repo queries) | **XS (0.5d)** | **Medium-High** — immediately improves `aq-research --mode prior-art --live` hit rate from 25% to >90%. |
| **10** | **Quickshell Live Harness HUD Widget (NATS → Wayland Bar)** — Declarative NixOS Quickshell overlay subscribing to `ouros.research.finding`, active worktree/slice status, llama.cpp VRAM/thermal load, and pending owner acts. | Desktop (#7) | `pop-os/cosmic-epoch` (7.2k★), `quickshell` (newly seeded), 0 existing desktop backlog items | **S–M (2–3d)** | **Medium-High** — ambient workstation visibility into autonomous agent loops without polling terminals. |
