# Research Brief: MCP tool poisoning schema pinning CaMeL Tetragon eBPF

- **Version**: `aq-research v2.0`
- **Mode**: `prior-art` (live=`True`)
- **Generated**: `2026-12-24T09:25:14Z`
- **Local Search**: `230.64 ms`
- **Coordinator**: `http://127.0.0.1:8003`

## Synthesis
Mode=prior-art for 'MCP tool poisoning schema pinning CaMeL Tetragon eBPF': found 5 paper(s), 8 research note(s), 8 registry source(s), 5 backlog item(s), 6 RAG hit(s), 6 MemoryBroker fact(s), 8 local doc(s), and 8 prior commit(s) (local search 230.64ms). Live (github=0, hf_daily=5, openalex=5).

## Local Research Papers (.agent/research/papers/)
- `cicd-sota-analysis-2026-11-04` — **cicd-sota-analysis-2026-11-04** (n/a)
  - Summary: 3. Cost control for scarce minutes is explicit in the leaders: fast PR tier vs full post-merge tier (openai/codex:README.md:5-33), label-gated heavy Nix build (zed-industries/zed:n
- `2610.32813v1` — **HarnessMM: Recursive Self-Improvement for Harness Token Efficiency** (2026-10-23T15:47:47Z)
  - Implications: HarnessMM: Guarded decision reuse to eliminate redundant model reasoning invocations after tool execution, saving up to 60% harness tokens.
- `infinity-runtime-intake-2026-11-03` — **infinity-runtime-intake-2026-11-03** (n/a)
  - Summary: - Infinity is presented as an Apache-2.0 research runtime from the AWS/UC Berkeley Hydro effort. A slice loads persisted history and processes input; asynchronous tool calls end th
- `2610.31810v1` — **PaperFormalizer: Author-in-the-Loop Autoformalization of Research Papers in Lean** (2026-10-22T18:46:53Z)
  - Implications: Interactive Formalization: Author-in-the-loop autoformalization of declarative NixOS system contracts and invariants.
- `2610.32836v1` — **Compressed Boolean Matrix Multiplication using Bicliques** (2026-10-23T16:10:07Z)
  - Implications: Fast Sparse Context Graph Routing: Compresses boolean reachability matrices in lean-ctx and call-graph indexers.

## Research Notes (research_notes/)
- `research_notes/Autonomous system capability parity/memory.md` — - **Implemented:** `POST /api/memory/facts` accepts structured facts and sends each fact's text to `MemoryBroker` as `semantic` memory; `GET` sends a semantic q
- `research_notes/Autonomous system capability parity/capabilities.md` — | Mastra | Partial: native MCP tool registry and pgvector retrieval | No direct admission or dependency evidence in the bounded scan | Unknown |
- `research_notes/Autonomous system capability parity/external.md` — | [LangGraph](https://langchain-ai.github.io/langgraphjs/how-tos/persistence-postgres/) | Persists graph state with checkpointers for thread-scoped continuity,
- `research_notes/Autonomous system capability parity/parity-qa0-live.json` — "id": "0.1.1:redis-mcp",
- `research_notes/Autonomous system capability parity/parity-qa6-live.json` — "description": "tool-audit.jsonl has 228 entries"
- `research_notes/Software factory SOTA comparison/REPORT.md` — | **Claude Code**, interactive teams/subagents | Separate contexts or experimental shared tasks/mail | Claims and optional worktrees; teammate resume limitation
- `research_notes/Software factory SOTA comparison/coding-factories.md` — | CF-02 | [Claude Code subagents](https://code.claude.com/docs/en/sub-agents) | Separate context, configurable tools/permissions and scoped memory; optional wor
- `research_notes/Autonomous system capability parity/parity-qa1-live.json` — "description": "AIDB schema tables present"

## Unified Source Matches
- `cilium-tetragon` [sources.yaml · os-security/primary] Cilium Tetragon (eBPF Security Observability) (https://github.com/cilium/tetragon)
- `mcp-servers-official` [sources.yaml · agent-architecture/primary] Official MCP Reference Servers (https://github.com/modelcontextprotocol/servers)
- `ebpf` [sources.yaml · os-security/primary] cilium/ebpf (https://github.com/cilium/ebpf)
- `landlock` [sources.yaml · os-security/primary] Landlock LSM (kernel docs) (https://docs.kernel.org/userspace-api/landlock.html)
- `mcp-spec` [sources.yaml · agent-architecture/primary] Model Context Protocol spec (https://modelcontextprotocol.io/specification)
- `sandlock-releases` [sources.yaml · os-security/primary] multikernel/sandlock releases (https://github.com/multikernel/sandlock/releases)
- `arxiv-cs-ai` [sources.yaml · agent-architecture/primary] arXiv cs.AI (recent) (https://arxiv.org/list/cs.AI/recent)
- `claude-code-changelog` [sources.yaml · agent-architecture/primary] Claude Code changelog (https://code.claude.com/docs/en/changelog)

## Live Connector (github)
- None (error: no results)

## Live Connector (hf_daily_papers)
- `2612.32866` (0▲) — **ZipSRAdamW: Masterless 4-Bit AdamW via Emb32/LN32 Protection, Zero-Division Preconditioner-Space Stochastic Rounding, and Single-Pass Fused Triton Kernels** (2026-12-20T00:00:00.000Z) [https://huggingface.co/papers/2612.32866]
- `2612.35112` (37▲) — **med-e1: Towards Building Action Infrastructure for Medical Agents by Recursive Self-Improvement** (2026-12-21T00:00:00.000Z) [https://huggingface.co/papers/2612.35112]
- `2612.34691` (28▲) — **LiveGeneBench: Evaluating Autonomous AI Agents on Prospective Human Genetic Discovery and Mechanistic Translation** (2026-12-21T00:00:00.000Z) [https://huggingface.co/papers/2612.34691]
- `2612.37522` (21▲) — **Whole-Body Coordination in Mobile Manipulation: When, How, and to What End?** (2026-12-22T00:00:00.000Z) [https://huggingface.co/papers/2612.37522]
- `2612.29884` (2▲) — **Sandswap: Compute-Disk Decoupled tinyVM Pooling for Millisecond AI Agent Sandboxes** (2026-12-21T00:00:00.000Z) [https://huggingface.co/papers/2612.29884]

## Live Connector (openalex)
- **guardscope: Measuring Which Actions Runtime Controls Check in LLM Agent Systems** (2026, 8 citations) [https://arxiv.org/abs/2611.15223]
- **Untrusted by Design: A Mute-Gated, MicroVM-isolated Architecture for Safely Operating AI Agents in Banks and Enterprises** (2026, 1 citations) [https://doi.org/10.2139/ssrn.7773805]
- **Containing the Autonomous Operator: A Defense-in-Depth Framework and Reference Architecture for Securing AI Agents on Kubernetes** (2026, 1 citations) [https://arxiv.org/abs/2610.02861]
- **Three Jobs, Not One: Why "Sandboxing" Cannot Contain Foreign Code or Witness Its Own Execution** (2026, 0 citations) [https://doi.org/10.5281/zenodo.21935890]
- **Вдосконалений метод захисту конфіденційних даних при впровадженні агентних систем штучного інтелекту в інформаційно-комунікаційних системах** (2026, 0 citations) [https://er.kai.edu.ua/handle/KAI/72133]

## Coordinator RAG Hits
- [knowledge] (score=0.5034029) ice" "~@privileged"]; MemoryMax = "1G"; StandardOutput = "journal"; StandardError = "journal"; }; environment = { NPM_SECURITY_LOG_LOOKBACK_HOURS = toString cfg.deployment.npmSecur
- [knowledge] (score=0.49942076) # Signed, Sealed, Leaked: Trust Beyond Signature for MCP Toolchains **Authors**: Yichiet Aun, Mohammed A. Alhartomi, Jing Jie Tan, Waqas Nadeem, Adeb Salh **Published**: 2026-11-04
- [knowledge] (score=0.4993156) t"] == 0 and ecc["unsafe_tool_count"] == 0 one_report = run_json("audit", "semgrep-mcp", "--json") assert len(one_report["reports"]) == 1 assert one_report["reports"][0]["id"] == "
- [knowledge] (score=0.4975966) ))[:5] return self.search_tools("", capabilities=target_caps, max_results=5) def get_estimated_cost(self, tool_id: str) -> float: """Get estimated cost for a tool invocation.""" to
- [knowledge] (score=0.4973131) # EVOMAL: Self-Poisoning in Self-Evolving Coding Agents **Authors**: Xiaodong Wu, Yu Shi, Qi Li, Zhimin Zhao, Xiangman Li **Published**: 2026-08-26 **Categories**: cs.CR, cs.AI **L
- [skills-patterns] (score=0.4504735)

## MemoryBroker Prior Facts
- (general) {"tool": "read_file", "status": "success", "result": "{\"success\": true, \"content\": \"{\\n  \\\"$schema\\\": \\\"./sc | {"function": "read_file", "arguments": {"file_path": "config/suggested-ai-repo-candidates.json"}}
- (other) Wave 4 Prior-Art & Frontier Research (2026-12-24): Audited 19 existing repo arXiv papers (SARIA KV-cache, ActionRAG, HarnessMM, Enterprise Multi-Agent RAG) + BACKLOG.jsonl; live frontier net identified MCP schema SHA-256 pinning + CaMeL taint separation, llama.cpp q8_0 KV cache + zero-VRAM ngram-mod speculative decoding (re-opens FE-4), OTel gen_ai.* semantic conventions + Temporal durable loops + Promptfoo/Inspect AI trace evals + GEPA/DSPy, Termination-Lag early-stop guards + skill-eval prunin
- (general) PAST INTERACTION: Q: MCP tool poisoning schema pinning CaMeL Tetragon eBPF A: - mcp_handlers.py [20/54] [ai-stack/mcp-servers/hybrid-coordinator/extensions/mcp_handlers.py#ch...] (score=2.16, source=keyword)
- tool_registry.py [12/12] [ai-stack/local-agents/tool_registry.py#chunk11] (score=2.08, source=keyword)
- exception handler — ai-stack/mcp-servers/hybrid-coordinator/workflow/workflow_session_handler... [ai-stack/mcp-servers/hybrid-coordinator/workflow/workflow_session_han...] (score=2.00,
- (scripts) rea MCP runs via mcp-rea-sandboxed: mcp_tool_filter + aq-confine mcp-readonly --stdio --net none --scratch; REA_MCP_TOOL_FAMILIES narrows 288->178, allowlist ->39 tools.
- (scripts) MCP tool_allowlist is enforced at runtime by scripts/ai/lib/mcp_tool_filter.py (NDJSON JSON-RPC proxy, fail-closed, -32601 on disallowed tools/call); allowlists must be a subset of the committed tool_snapshot in config/snapshots/.
- (general) The subagent aa34667d8196db97e completed its task with 158,033 tokens and 122 tool uses.

## Local Docs & Plans
- `.agent/memory/sota-agentic-contract-prior-art-20261223.md` — 1. **MCP (Model Context Protocol, Linux Foundation / AAIF):** JSON-RPC 2.0 typed schemas for tools, resources, prompts, and interactive MCP
- `.agent/memory/claude-session-handoff-20261002.md` — - PRSI->RSI merge (`.agents/plans/prsi-rsi-merge-20261002/PLAN.md` + tracker): M1 `1cd5b206` single queue writer; M3 `2aa475c8` coordinator
- `.agent/memory/luna-failure-analysis-20260917.md` — - Use deterministic tools for hashing, status, and schema validation; validate
- `.agent/memory/token-burn-20260927.md` — Repeated inference over growing context (context size × model-request count), amplified by a premium main model and full-history delegation.
- `.agent/memory/pr-recovery-20261126.md` — Prevention slice: real producer regressions, hosted manifest ownership and staged Python checks pass; full tier0 passed 73/0. Independent Ge
- `.agent/memory/workspace-command-center-dev.md` — - Real-time action triggers (`[STEER]`, `[PAUSE]`, `[RESUME]`, `[KILL]`), quick-dispatch toolbar with role selector, and live `<think>` Note
- `docs/AGENTS.md` — - `scripts/testing/check-mcp-health.sh`
- `.agent/memory/issues-backlog.md` — [FIXED 2026-11-02] radar-ingest-frontier-scan-cve-and-youtube-blindness — RESOLVED 2026-11-02 in worktree `/tmp/wt-radar-ingest-fix-20261102

## Frontier Backlog Matches
- `FE-3` [monitor/new] MCP + A2A interop standards
- `FE-8` [adopt/in_review] Zero-trust sandbox egress (Landlock/eBPF/cgroup v2)
- `FE-10` [monitor/new] OpenTelemetry GenAI semantic conventions (agent observability)
- `fe-2ab16cb00ee3` [adopt/new] json_schema/GBNF constrained decoding (llama.cpp)
- `fe-a2a4a2caa18a` [adopt/new] OWASP LLM01 untrusted-output validation

## Git History Prior Art
- `1f80a964d fix(deploy): harden fresh-host quick-deploy, services, and refresh model catalog (#1001)`
- `2ae6cd10d fix(kirocrew): enforce rootless Podman + existing-container policy, digest-pinned attestation, --pull=never, and host.containers.internal MCP bridge`
- `42de40c3a feat(wave19): integrate kirodotdev/KiroCrew sandboxed persistent gateway via aq-workspace kiro`
- `a32d3328b fix(pr996): address Codex findings (async probes, env ports, explicit availability), update dispatch test, add evidence`
- `98fe676fe fix(security): resolve CodeQL Critical #3385/#3289, High #3384/#3267, and add Semgrep AP-02/AP-04 guards`
- `6cc430c1f feat(factory): SOTA 20-layer factory Waves 1-15 (NixOS 26.11, Linux 7.4, NATS/Temporal/ARTEX/OpenClaw/LiteLLM/Incus/Podman/GameDev/Fabric) (#995)`
- `de180ace5 feat(agents): evaluate and consolidate skills/commands/wrappers; cross-lane config parity (#972)`
- `c828e442e fix(aq-hints): keep unrelated tool errors fallback-only, order fallbacks last, make the relevance test hermetic (#954)`
