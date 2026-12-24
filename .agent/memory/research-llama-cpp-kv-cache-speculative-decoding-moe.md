# Research Brief: llama.cpp KV cache speculative decoding MoE

- **Version**: `aq-research v2.0`
- **Mode**: `frontier` (live=`True`)
- **Generated**: `2026-12-24T09:24:48Z`
- **Local Search**: `397.49 ms`
- **Coordinator**: `http://127.0.0.1:8003`

## Synthesis
Mode=frontier for 'llama.cpp KV cache speculative decoding MoE': found 4 paper(s), 0 research note(s), 5 registry source(s), 4 backlog item(s), 0 RAG hit(s), 6 MemoryBroker fact(s), 8 local doc(s), and 8 prior commit(s) (local search 397.49ms). Live (arxiv=5, hf_daily=5, openalex=5).

## Local Research Papers (.agent/research/papers/)
- `2610.31169v1` — **SARIA: Persistence-Aware KV Caching with Coordinated DRAM--SSD Reload for LLM Agents** (2026-10-22T12:25:27Z)
  - Implications: SARIA Persistence KV Cache: Coordinated DRAM-SSD reload for long-running LLM agent sessions to prevent cold-start latency.
- `2610.32871v1` — **J-Comm: Jacobian-Guided Latent Communication between LLM Agents** (2026-10-23T16:42:38Z)
  - Implications: J-Comm Latent Agent Protocol: Jacobian-guided latent state alignment across local models (Qwen-Antigravity-Codex).
- `2610.32981v1` — **SEMAC: Spherical Energy Matching Ambisonics Codec for Efficient Higher-Order Ambisonics Compression** (2026-10-23T17:59:55Z)
  - Implications: Spherical Codec Compression: High-efficiency perceptual compression methods for edge sensor streams and audio telemetry.
- `cicd-sota-analysis-2026-11-04` — **cicd-sota-analysis-2026-11-04** (n/a)
  - Summary: | 13 | Eval / benchmark jobs | gemini-cli (5 workflows), langgraph (2), goose (sweep) = 3/19 | google-gemini/gemini-cli:eval-pr.yml:5-14,92,157-160 (regression run on steering path

## Research Notes (research_notes/)
- None

## Unified Source Matches
- `arxiv-cs-lg` [sources.yaml · local-inference/primary] arXiv cs.LG (recent) (https://arxiv.org/list/cs.LG/recent)
- `llama-grammars` [sources.yaml · structured-safety/primary] llama.cpp GBNF grammars (https://github.com/ggml-org/llama.cpp/blob/master/grammars/README.md)
- `arxiv-cs-cl` [sources.yaml · context-memory/primary] arXiv cs.CL (recent) (https://arxiv.org/list/cs.CL/recent)
- `llama-cpp` [sources.yaml · local-inference/primary] ggml-org/llama.cpp (https://github.com/ggml-org/llama.cpp/releases)
- `xgrammar` [sources.yaml · structured-safety/primary] mlc-ai/xgrammar (https://github.com/mlc-ai/xgrammar)

## Live Connector (arxiv)
- `2612.39729v1` — **Characterizing and Optimizing LLM Serving on Chiplet GPUs** (2026-12-23T18:48:25Z) [https://arxiv.org/pdf/2612.39729v1]
- `2612.39723v1` — **Marlin: Recurrent KV Memory for Looped Language Models** (2026-12-23T18:46:32Z) [https://arxiv.org/pdf/2612.39723v1]
- `2612.39699v1` — **Compact Spatiotemporal Representations via Summary Tokens for Human Intracranial Recordings** (2026-12-23T18:34:36Z) [https://arxiv.org/pdf/2612.39699v1]
- `2612.39676v1` — **Learning Efficient Linguistic Protocols for Agent Communication** (2026-12-23T18:26:43Z) [https://arxiv.org/pdf/2612.39676v1]
- `2612.39675v1` — **Where does the charge go? Encrypted quantum cloning under a conservation law** (2026-12-23T18:25:15Z) [https://arxiv.org/pdf/2612.39675v1]

## Live Connector (hf_daily_papers)
- `2612.38632` (5▲) — **Memor: Scaling Flexible Memory Decoding for Spatial Intelligence** (2026-12-23T00:00:00.000Z) [https://huggingface.co/papers/2612.38632]
- `2612.35478` (2▲) — **DMap: Efficient Dense Matching and Bundle Adjustment for Accurate 3D Reconstruction** (2026-12-21T00:00:00.000Z) [https://huggingface.co/papers/2612.35478]
- `2605.10764` (1▲) — **Break the Brake, Not the Wheel: Untargeted Jailbreak via Entropy Maximization** (2026-12-21T00:00:00.000Z) [https://huggingface.co/papers/2605.10764]
- `2612.34680` (1▲) — **Plans, Not Positions: Discrete Step Codes as Compact, Editable Text Latents** (2026-12-21T00:00:00.000Z) [https://huggingface.co/papers/2612.34680]
- `2612.23584` (4▲) — **A Gated MLP Is a Mixture of Rank-1 Experts** (2026-12-20T00:00:00.000Z) [https://huggingface.co/papers/2612.23584]

## Live Connector (openalex)
- **Gemma 4 Technical Report** (2026, 1624 citations) [https://arxiv.org/abs/2607.02770]
- **A Survey on Efficient Inference for Large Language Models** (2024, 596 citations) [http://arxiv.org/abs/2404.14294]
- **Mobile Edge Intelligence for Large Language Models: A Contemporary Survey** (2025, 575 citations) [https://doi.org/10.1109/comst.2025.3527641]
- **CacheGen: KV Cache Compression and Streaming for Fast Large Language Model Serving** (2024, 563 citations) [https://doi.org/10.1145/3651890.3672274]
- **A Review on Edge Large Language Models: Design, Execution, and Applications** (2025, 492 citations) [https://doi.org/10.1145/3719664]

## Coordinator RAG Hits
- None

## MemoryBroker Prior Facts
- (other) Wave 4 Prior-Art & Frontier Research (2026-12-24): Audited 19 existing repo arXiv papers (SARIA KV-cache, ActionRAG, HarnessMM, Enterprise Multi-Agent RAG) + BACKLOG.jsonl; live frontier net identified MCP schema SHA-256 pinning + CaMeL taint separation, llama.cpp q8_0 KV cache + zero-VRAM ngram-mod speculative decoding (re-opens FE-4), OTel gen_ai.* semantic conventions + Temporal durable loops + Promptfoo/Inspect AI trace evals + GEPA/DSPy, Termination-Lag early-stop guards + skill-eval prunin
- (general) The system experienced a model speed slowdown potentially caused by a cold cache or a regression in llama.cpp build 9222.
- (phase54-memory-recall) llama.cpp inference port
- (inference) AMD UMA llama.cpp tuning: --load-mode mmap double-buffers weights across page cache and UMA heaps causing swap thrashing; use --no-mmap + --flash-attn on + --cache-type-k/v q8_0 + systemd cgroup v2 MemoryAccounting=true, MemoryLow=14G, MemorySwapMax=0 (avoid --mlock on 27GB UMA).
- (general) Local inference behavior for llama.cpp is described in sections tagged "[local-inference]".
- (general) llama.cpp was pinned to version b12503 (2026-11-18) before being bumped to b13409.

## Local Docs & Plans
- `.agent/memory/local-insights-20260604.md` — The system exhibits strong routing efficiency with 99.6% of queries handled locally and a healthy cache hit rate of 86.6%, indicating effect
- `.agent/memory/ouros-ux-and-os-polish-lessons.md` — - **Unified Agents Panel:** One compact panel tracking all subscription accounts + local `llama.cpp` models via collector JSON snapshots.
- `.agent/memory/workspace-command-center-dev.md` — | **Local Qwen** | `http://127.0.0.1:8080/v1/chat/completions` | `8080` | `llama-server` (llama.cpp) | Qwen3-35B GGUF Q4_K_M, 12 APU GPU lay
- `.agent/memory/prior-art-and-architecture-findings-20261223.md` — ## 1. AMD UMA `llama.cpp` Swap & Throughput
- `.agent/memory/wave4-prior-art-frontier-research-20261224.md` — - `2610.31169v1` — **SARIA**: Persistence-Aware KV Caching with Coordinated DRAM–SSD Reload for LLM Agents.
- `.agent/memory/token-burn-20260927.md` — 56 token_usage_record entries before 15:00: 6,320,393 input; 6,163,584 cached input (97.52%); 16,694 output including 1,903 reasoning output
- `.agent/memory/issues-backlog.md` — [DONE] gemini-antigravity-ide-24kb-prompt-truncation-and-storage-migration — RESOLVED 2026-09-27: Fixed severe agent drift and missing histo
- `.agent/memory/local-insights-20260607.md` — The NixOS-Dev-Quick-Deploy harness is operating in a healthy state with high routing efficiency and strong retrieval performance. Local rout

## Frontier Backlog Matches
- `FE-4` [drop/new] Speculative decoding
- `FE-9` [monitor/new] KV-cache compression (CompressKV / C2KV)
- `fe-2ab16cb00ee3` [adopt/new] json_schema/GBNF constrained decoding (llama.cpp)
- `SC-llama-cpp-4f8f9b68` [monitor/new] Source changed: ggml-org/llama.cpp

## Git History Prior Art
- `1f80a964d fix(deploy): harden fresh-host quick-deploy, services, and refresh model catalog (#1001)`
- `6cc430c1f feat(factory): SOTA 20-layer factory Waves 1-15 (NixOS 26.11, Linux 7.4, NATS/Temporal/ARTEX/OpenClaw/LiteLLM/Incus/Podman/GameDev/Fabric) (#995)`
- `6500cec26 chore(flake): refresh all inputs (2026-12-10) and adapt disko install-VM checks (supersedes #937) (#977)`
- `5a2645823 feat(delegation): record the serving model in every registry row (#901)`
- `60df2e0be fix(llama-cpp): force --load-mode mmap for b12503; canon: release-note review on every version change (#841)`
- `c828e442e fix(aq-hints): keep unrelated tool errors fallback-only, order fallbacks last, make the relevance test hermetic (#954)`
- `6b76f9436 fix(ci): nix flake check can fail again (aarch64 dev shells evaluate) (#697)`
- `e8629a084 fix(security): fast-lane ffmpeg 9 / nmap / grafana; Xen-free libvirt; install-only "leaf" fast-lane mode`
