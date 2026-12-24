# Wave 4 Prior-Art & Frontier Research Report (2026-12-24)

**Scope:** Pre-implementation prior-art + wider frontier research round for Wave 4 (Convergence, Frontier Research v2, Nix Build Speed, Security Containment, Local Inference & Eval Frontier, Durable Orchestration).

## 1. Existing Repo Papers & Backlog Audited (Previously Disconnected)
Found **19 structured arXiv paper JSONs** in `.agent/research/papers/` and **15+ backlog items** in `.agents/plans/frontier-evidence-intake/BACKLOG.jsonl` that `aq-research` was not querying:
- `2610.31169v1` — **SARIA**: Persistence-Aware KV Caching with Coordinated DRAM–SSD Reload for LLM Agents.
- `2610.32752v1` — **ActionRAG**: Evidence-Refining Graph Diffusion for Long-Term Memory in LLM Agents.
- `2610.32813v1` — **HarnessMM**: Recursive Self-Improvement for Harness Token Efficiency.
- `2610.32851v1` — **Reimagining Enterprise RAG for Multi-Agent Systems**: Knowledge Layer That Organizes Before It Retrieves.
- Backlog items already vetted as `adopt`: `FE-1` (Test-time compute + PRM/Critic), `FE-2` (DSPy/GEPA prompt compilation), `FE-8` (Zero-trust sandbox egress), `fe-2ab16cb00ee3` (GBNF/json_schema constrained decoding), `lanes-owned-scope-gate`, `lanes-token-caps-in-brief`, `yt-checks-over-plans-goal`, `yt-skill-eval-prune`.

## 2. Prior-Art & Frontier Findings by Domain

### A. Security Containment (MCP Tool Poisoning, CaMeL, `bwrap`, Tetragon)
- **MCP Schema Pinning:** Pin SHA-256 hashes of `tools/list` schemas + descriptions at an MCP gateway/proxy to block "rug-pull" tool-poisoning prompt injections before they enter context.
- **CaMeL Dual-LLM Privilege Separation:** Separate Privileged Control LLM (trusted orchestration/AST) from Quarantined Data LLM (untrusted web/RAG/tool outputs) with programmatic taint tracking.
- **OS/Kernel Layer:** `bwrap` mount/net namespaces per sub-agent worktree (hiding `~/.ssh`, `/run/secrets`, `~/.gnupg`) paired with Cilium Tetragon eBPF syscall/egress policies.

### B. Local `llama.cpp` Throughput Frontier (27 GB RAM / 12 GPU Layers)
- **KV Cache Quantization (`-ctk q8_0 -ctv q8_0`):** ~50% KV VRAM/RAM savings with <5% decode penalty and near-zero perplexity loss (avoid `q4_0` dequant slowdown).
- **Re-evaluating `FE-4` (Speculative Decoding):** Previously dropped due to VRAM cost of a separate draft model; 2026 `llama.cpp` now supports **zero-VRAM `--spec-type ngram-mod`** and MTP/constrained-context draft (`-cd`, `-ctkd q8_0`), amortizing MoE expert-weight memory bandwidth!
- **Prefix Caching + MoE Cache Tuning:** Doubles concurrent cached agent slots when paired with `q8_0` KV cache.

### C. Observability, Durable Execution & Evals
- **OpenTelemetry GenAI Semantic Conventions (`gen_ai.*`, `FE-10`):** Emit `gen_ai.agent.name`, `gen_ai.conversation.id`, `gen_ai.usage.*` from LiteLLM + Coordinator + Temporal so Tempo/Grafana and trace-based evals work natively.
- **Temporal Durable Agents:** Move long-running loops (`ralph-wiggum`, `auto-remediate`, `prsi`) to `ai-temporal.service` (`:7233`) for crash-proof resume + 1-click HUD human-approval signals.
- **Promptfoo + Inspect AI + GEPA/DSPy:** Pull OTel traces directly into Promptfoo/Inspect AI for trajectory & faithfulness regression evals, feeding failures into GEPA/DSPy prompt compilation (`FE-2`).

### D. Wider Frontier Net — Newly Surfaced Blind Spots
1. **Termination Lag ("Coding Agents Solve Early but Stop Late", 2026 arXiv):** 38–82% of successful runs land the fix early then degrade/thrash during over-verification. Mitigation: deterministic check-pass → immediate stop rule + hard turn caps (`yt-checks-over-plans-goal`, `lanes-token-caps-in-brief`).
2. **Skill-Eval Pruning (`yt-skill-eval-prune`) & Context Rot Compaction:** Measure skills with-vs-without and prune unused/noisy skills; use structured SQLite/LSM-tree summary compaction instead of flat truncation.
3. **A2A Protocol (`/.well-known/agent-card.json`, `FE-3`):** Complementary horizontal peer-delegation standard alongside vertical MCP.
4. **Nix `lib.fileset.toSource`:** Scopes both Nix service rebuilds (5–10× faster, zero cascading restarts) and clean agent/eval context trees.
