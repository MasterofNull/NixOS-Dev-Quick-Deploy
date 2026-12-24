# Research Brief: MCP server sandboxing and OTel GenAI agentic observability

- **Version**: `aq-research v2.0`
- **Mode**: `prior-art` (live=`True`)
- **Generated**: `2026-12-24T10:14:59Z`
- **Local Search**: `134.95 ms`
- **Coordinator**: `http://127.0.0.1:8003`

## Synthesis
Mode=prior-art for 'MCP server sandboxing and OTel GenAI agentic observability': found 7 paper(s), 8 research note(s), 8 registry source(s), 4 backlog item(s), 0 RAG hit(s), 6 MemoryBroker fact(s), 8 local doc(s), and 8 prior commit(s) (local search 134.95ms). Live (github=5, hf_daily=4, openalex=5).

## Local Research Papers (.agent/research/papers/)
- `2610.32978v1` — **SceneBloom: Agentic Indoor Environment Generation with Realistic and Diverse Layouts for Embodied Learning** (2026-10-23T17:59:21Z)
  - Implications: Synthetic Simulation Environments: Agentic indoor scene layout generation for multi-agent spatial coordination testing.
- `2610.31810v1` — **PaperFormalizer: Author-in-the-Loop Autoformalization of Research Papers in Lean** (2026-10-22T18:46:53Z)
  - Implications: Interactive Formalization: Author-in-the-loop autoformalization of declarative NixOS system contracts and invariants.
- `cicd-sota-analysis-2026-11-04` — **cicd-sota-analysis-2026-11-04** (n/a)
  - Summary: 4. Agent-specific testing is thin in public workflows. Only OpenHands has a mock-LLM E2E tier (1/19). Live-model tests are fork-skipped and key-gated (goose, claude-code-action, Op
- `2610.26568v1` — **Reward Objectives for Robust (PO)MDPs: A Law-Preserving Equivalence with (Partially Observable) Games** (2026-10-19T15:23:02Z)
  - Implications: Robust Agent Policy Bounds: Equivalence modeling for partially observable agent loops and failure-mode recovery boundaries.
- `2610.31169v1` — **SARIA: Persistence-Aware KV Caching with Coordinated DRAM--SSD Reload for LLM Agents** (2026-10-22T12:25:27Z)
  - Implications: SARIA Persistence KV Cache: Coordinated DRAM-SSD reload for long-running LLM agent sessions to prevent cold-start latency.
- `2610.32851v1` — **Reimagining Enterprise RAG for Multi-Agent Systems: A Knowledge Layer That Organizes Before It Retrieves** (2026-10-23T16:21:56Z)
  - Implications: Organize-Before-Retrieve: pre-structures system behavioral logic into knowledge graphs before vector search, directly informing AIDB crystalline memory layers.
- `infinity-runtime-intake-2026-11-03` — **infinity-runtime-intake-2026-11-03** (n/a)
  - Summary: - The serverless architecture uses durable messages (the AWS example uses SQS FIFO and one message group per thread), stable IDs/deduplication state, and persisted histories. Model

## Research Notes (research_notes/)
- `research_notes/Autonomous system capability parity/capabilities.md` — A bounded manifest and Nix-declaration scan found the named framework dependencies only in the inactive example template [`templates/nixos-improvements/ai-agent
- `research_notes/Software factory SOTA comparison/runtime-and-local-evidence.md` — | L01 | `nix/modules/services/mcp-servers.nix:2241-2242`; timer/service/coordinator observed `active/inactive/inactive` | Scheduling only; unit type/name and ob
- `research_notes/Autonomous system capability parity/external.md` — | [E2B](https://e2b.dev/docs/sdk-reference/js-sdk/v2.6.2/sandbox) | Provides an isolated cloud sandbox with a Linux environment, filesystem, command execution,
- `research_notes/Autonomous system capability parity/memory.md` — - **Implemented:** `POST /api/memory/facts` accepts structured facts and sends each fact's text to `MemoryBroker` as `semantic` memory; `GET` sends a semantic q
- `research_notes/Autonomous system capability parity/parity-qa0-live.json` — "id": "0.1.1:redis-mcp",
- `research_notes/Software factory SOTA comparison/REPORT.md` — | **OpenAI Codex**, coding threads/automations | Parallel steerable subagents; scheduled/event runs | Parent sandbox/approval inheritance; environment varies |
- `research_notes/Software factory SOTA comparison/coding-factories.md` — | CF-02 | [Claude Code subagents](https://code.claude.com/docs/en/sub-agents) | Separate context, configurable tools/permissions and scoped memory; optional wor
- `research_notes/Autonomous system capability parity/parity-qa6-live.json` — "description": "check-mcp-integrity.sh present and executable"

## Unified Source Matches
- `landlock` [sources.yaml · os-security/primary] Landlock LSM (kernel docs) (https://docs.kernel.org/userspace-api/landlock.html)
- `otel-genai` [sources.yaml · evaluation/primary] OpenTelemetry GenAI semantic conventions (https://opentelemetry.io/docs/specs/semconv/gen-ai/)
- `arize-phoenix` [sources.yaml · evaluation/primary] Arize Phoenix (OTel LLM Observability) (https://github.com/Arize-ai/phoenix)
- `inspect-ai` [sources.yaml · evaluation/primary] UK AISI Inspect AI (https://github.com/UKGovernmentBEIS/inspect_ai)
- `mcp-servers-official` [sources.yaml · agent-architecture/primary] Official MCP Reference Servers (https://github.com/modelcontextprotocol/servers)
- `awesome-agentic-engineering` [sources.yaml · agent-architecture/secondary] Awesome Agentic Engineering Resources (https://github.com/EthicalML/awesome-agentic-engineering-resources)
- `cilium-tetragon` [sources.yaml · os-security/primary] Cilium Tetragon (eBPF Security Observability) (https://github.com/cilium/tetragon)
- `claude-code-changelog` [sources.yaml · agent-architecture/primary] Claude Code changelog (https://code.claude.com/docs/en/changelog)

## Live Connector (github)
- `llm-measurement/otelcol-genai-sketches` (5★, updated 2026-11-12T17:06:37Z) — Track LLM token usage by user, session and model without a metric label for every user. Prometheus or any OTLP metrics backend. (https://github.com/llm-measurement/otelcol-genai-sketches)
- `GoogleCloudPlatform/BQ-OTEL-Exporter` (4★, updated 2026-12-20T20:31:15Z) — High-throughput OpenTelemetry Collector exporter for Google Cloud BigQuery. Stream OTLP traces, logs, and metrics at scale via the Storage Write API. (https://github.com/GoogleCloudPlatform/BQ-OTEL-Exporter)
- `Mandark-droid/genai_otel_instrument` (3★, updated 2026-11-12T16:38:10Z) — GenAI OpenTelemetry Auto-Instrumentation Library A comprehensive wrapper for automatic instrumentation of LLM/GenAI applications Supports all major LLM providers and MCP (Model Context Protocol) tool  (https://github.com/Mandark-droid/genai_otel_instrument)
- `glassflow/rius-sdk-python` (3★, updated 2026-11-09T11:00:41Z) — OpenTelemetry-native agent observability: trace every LLM call, tool call and agent step, with cost per call, alerts, and Claude Code / Codex / Cursor session tracing. Python SDK. (https://github.com/glassflow/rius-sdk-python)
- `agentic-suite/agentsec-agentwatch` (1★, updated 2026-11-29T22:30:25Z) — OTel GenAI telemetry and the open agent security-event schema (https://github.com/agentic-suite/agentsec-agentwatch)

## Live Connector (hf_daily_papers)
- `2612.39625` (51▲) — **Agent-Venus: Advancing the Capability-Safety Frontier in Efficient Agentic Intelligence** (2026-12-23T00:00:00.000Z) [https://huggingface.co/papers/2612.39625]
- `2612.29884` (2▲) — **Sandswap: Compute-Disk Decoupled tinyVM Pooling for Millisecond AI Agent Sandboxes** (2026-12-21T00:00:00.000Z) [https://huggingface.co/papers/2612.29884]
- `2612.34691` (28▲) — **LiveGeneBench: Evaluating Autonomous AI Agents on Prospective Human Genetic Discovery and Mechanistic Translation** (2026-12-21T00:00:00.000Z) [https://huggingface.co/papers/2612.34691]
- `2612.37124` (1▲) — **MAG: Unifying Retrieval, Reranking, and Search Planning through Shared Parameters** (2026-12-22T00:00:00.000Z) [https://huggingface.co/papers/2612.37124]

## Live Connector (openalex)
- **Tracekit: Tamper-Evident Intent-Reasoning-Action Auditing for AI Agents** (2026, 12 citations) [https://arxiv.org/abs/2609.35659]
- **Skill Issue: Lessons from Optimizing Repository SKILLs for Coding Agents** (2026, 6 citations) [https://arxiv.org/abs/2609.12742]
- **Soei: Structured Observability of Evidence and Intent for Multi-Agent AI Software Engineering** (2026, 5 citations) [https://arxiv.org/abs/2610.39468]
- **Forensic Answerability: When Do AI Agent Records Support a Claim?** (2026, 2 citations) [https://arxiv.org/abs/2612.02531]
- **Governing Enterprise AI Traffic at Scale: Design and Operation of a Policy-Driven, Multi-Vendor LLM Gateway on Envoy** (2026, 2 citations) [https://arxiv.org/abs/2610.35509]

## Coordinator RAG Hits
- None

## MemoryBroker Prior Facts
- (other) 2026-12-24 7-Subsystem Frontier Sweep complete (.agent/memory/subsystem-frontier-sweep-20261224.md): aq-research v2 upgraded with live HF Daily Papers + OpenAlex connectors (7/7 tests pass); sources.yaml seeded +15 -> 65 valid sources (157 unified). Top 5 ROI tasks: (1) MCP tool-schema pinning gate, (2) OTel GenAI spans FE-10, (3) MemoryBroker bi-temporal writer/expiry (90-upvote HF paper 2612.37536 + Graphiti 33.9k*), (4) GEPA/DSPy offline prompt compile FE-2, (5) Landlock+Tetragon eBPF egress
- (project) Repo MCP configs .mcp.json, .gemini/settings.json and .agents/mcp_config.json must carry identical server sets; guarded by test-agent-mcp-client-projection.py (fixed 3/7 drift 2026-12-18).
- (scripts) MCP server configs exist in 6 client sites (.mcp.json, .gemini/settings.json, .agents/mcp_config.json, config/agent-mcp-catalog.json, .claude/settings.json mcpServers, ai-stack/continue/config.json); change all in one cycle; test-enabled-external-mcp-candidates guards drift.
- (general) {"function": "read_file", "arguments": {"file_path": "ai-stack/mcp-servers/hybrid-coordinator/knowledge/tooling_manifest
- (general) The MCP bridge test `test_server_discover` was updated because it incorrectly encoded old behavior by expecting protocol version 2026-07-28 without an initialize call.
- (scripts) rea MCP runs via mcp-rea-sandboxed: mcp_tool_filter + aq-confine mcp-readonly --stdio --net none --scratch; REA_MCP_TOOL_FAMILIES narrows 288->178, allowlist ->39 tools.

## Local Docs & Plans
- `.agent/memory/research-mcp-tool-poisoning-schema-pinning-camel-tetragon-ebpf.md` — # Research Brief: MCP tool poisoning schema pinning CaMeL Tetragon eBPF
- `.agent/memory/issues-backlog.md` — [FIXED 2026-11-02] radar-ingest-frontier-scan-cve-and-youtube-blindness — RESOLVED 2026-11-02 in worktree `/tmp/wt-radar-ingest-fix-20261102
- `.agent/memory/workspace-command-center-dev.md` — | **Local Qwen** | `http://127.0.0.1:8080/v1/chat/completions` | `8080` | `llama-server` (llama.cpp) | Qwen3-35B GGUF Q4_K_M, 12 APU GPU lay
- `.agent/memory/luna-failure-analysis-20260917.md` — - Background launchers were dispatched inside the sandbox; `ps` showed no
- `.agent/memory/core-mvp-20260927.md` — - Host workspace status: six services ONLINE. Sandbox DOWN was probe confinement, not a service outage.
- `.agent/memory/research-opentelemetry-genai-semantic-conventions-tempo-grafana-llm-t.md` — - `mcp-servers-official` [sources.yaml · agent-architecture/primary] Official MCP Reference Servers (https://github.com/modelcontextprotocol
- `.agent/memory/wave4-prior-art-frontier-research-20261224.md` — - Backlog items already vetted as `adopt`: `FE-1` (Test-time compute + PRM/Critic), `FE-2` (DSPy/GEPA prompt compilation), `FE-8` (Zero-trus
- `.agent/memory/claude-session-handoff-20261002.md` — - PRSI->RSI merge (`.agents/plans/prsi-rsi-merge-20261002/PLAN.md` + tracker): M1 `1cd5b206` single queue writer; M3 `2aa475c8` coordinator

## Frontier Backlog Matches
- `FE-3` [monitor/new] MCP + A2A interop standards
- `FE-8` [adopt/in_review] Zero-trust sandbox egress (Landlock/eBPF/cgroup v2)
- `FE-10` [monitor/new] OpenTelemetry GenAI semantic conventions (agent observability)
- `lanes-as-dependency` [drop/new] thebpandey/lanes skill as a dependency

## Git History Prior Art
- `1f80a964d fix(deploy): harden fresh-host quick-deploy, services, and refresh model catalog (#1001)`
- `2ae6cd10d fix(kirocrew): enforce rootless Podman + existing-container policy, digest-pinned attestation, --pull=never, and host.containers.internal MCP bridge`
- `42de40c3a feat(wave19): integrate kirodotdev/KiroCrew sandboxed persistent gateway via aq-workspace kiro`
- `a32d3328b fix(pr996): address Codex findings (async probes, env ports, explicit availability), update dispatch test, add evidence`
- `98fe676fe fix(security): resolve CodeQL Critical #3385/#3289, High #3384/#3267, and add Semgrep AP-02/AP-04 guards`
- `8f8b52e17 fix(security): Wave 16b remediate High CodeQL path-injection cluster (#3268-#3288) (#1000)`
- `6cc430c1f feat(factory): SOTA 20-layer factory Waves 1-15 (NixOS 26.11, Linux 7.4, NATS/Temporal/ARTEX/OpenClaw/LiteLLM/Incus/Podman/GameDev/Fabric) (#995)`
- `de180ace5 feat(agents): evaluate and consolidate skills/commands/wrappers; cross-lane config parity (#972)`
