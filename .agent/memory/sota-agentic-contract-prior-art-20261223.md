# SOTA AI Agentic System Contract Development — Prior Art & Ouros Integration Blueprint (2026-12-23)

## 1. SOTA Interlocking Protocol & Contract Stack
1. **MCP (Model Context Protocol, Linux Foundation / AAIF):** JSON-RPC 2.0 typed schemas for tools, resources, prompts, and interactive MCP Apps.
2. **A2A (Agent-to-Agent Protocol):** Machine-readable **Agent Cards** (JSON capability manifests) governing multi-agent discovery, task negotiation, and async hand-offs.
3. **AsyncAPI 3.0 + CloudEvents 1.0 + Consumer-Driven Contract Testing (CDCT):** Standard event envelope (`specversion`, `id`, `source`, `type`, `time`, `data`) over `ai-nats` with CI/CD consumer-driven schema validation so producers never break downstream consumers.
4. **OpenTelemetry GenAI Semantic Conventions (`gen_ai.*`, `mcp.*`, `a2a.*`):** Distributed trace propagation across LLM calls, RAG retrievals, MCP tools, and multi-agent delegations into `ai-otel-collector` -> `ai-tempo`.
5. **Externalized Policy-as-Code (OPA/Rego + `conftest`, or AWS Cedar):** Prompts are not policy and passing unit tests do not prove safety; separate intelligence from authority using mathematical policy gates on PRs, event schemas, and runtime tool calls.
6. **Architecture Fitness Functions (Kiali + Backstage pattern):** Cross-reference runtime OTel/NATS traffic against the service catalog (`config/system-state-authorities.yaml`) to flag `IDLE_HEARTBEAT` / 0-traffic services automatically instead of trusting green `/health`.

## 2. Immediate Ouros Integration Targets (Moving Installed Tools Into Active Use)
- **CloudEvents 1.0 + AsyncAPI over `ai-nats`:** Upgrade `scripts/ai/lib/nats_events.py` to emit CloudEvents 1.0 envelopes validated against `contracts/events/ouros-asyncapi.yaml`; wire `ai-hybrid-coordinator`, `delegate-to-*`, `ai-health-spider`, `ai-ralph-wiggum`, `ouros-vet`, `aq-research`.
- **Activate installed `open-policy-agent` + `conftest`:** Add `tier0.d/check-opa-policy.sh` with Rego policies enforcing `active-wiring-contract-v1.json`, port SSOT, and AsyncAPI subject registration.
- **Expand contract coverage:** Grow `config/system-state-authorities.yaml` & `contracts/config` beyond the current 2 endpoints / 9 tools / 1 config and ratchet down the 351 grandfathered boundary exceptions.
- **Kiali-grade live Dashboard:** Feed `ai-tempo` (`gen_ai.*`/`mcp.*`) + `ai-nats :8222/varz` + `/api/telemetry/subsystems` directly into Neural Map & Logic DAG so idle/unwired nodes glow AMBER.
- **Activate `ai-temporal` + `ai-factory-runner` + `promptfoo`:** Execute multi-step waves, PR-drain jobs, and on-demand model evals (`ouros-vet --eval`) through Temporal workflows.
- **A2A Agent Cards:** Publish JSON Agent Cards per lane (`claude`, `codex`, `gemini`, `local-qwen`) consumed by `delegate-to-*` and `aq-collab-round`.
