# Local Model Performance, KV-Cache Warmup, Dual-Tier LiteLLM Routing & Active-Use Wave (2026-12-24)

## Baseline Evidence (Pre-Change)
- `llama-cpp.service` (`Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf`, 22G):
  - `MemorySwapCurrent=0`, cold `2.2 tok/s` / warm `5.6 tok/s`.
  - Launched with `--spec-type draft-mtp --spec-draft-n-max 2`; live `GET http://127.0.0.1:8080/props` reported `"speculative": null` because this GGUF build does not expose active MTP draft heads.
  - `/var/lib/llama-cpp/kv-cache/` existed (`drwxr-x--- llama llama`) with `0` files.
- `llama-cpp-small-resident.service` (`qwen2.5-1.5b-instruct-q6_k.gguf`, 1.4G, `:8083`): active and responsive on CPU with 2 slots.
- `ai-litellm.service` (`:4000`): active, returns `401` when callers omit the master key.

## Changes Shipped
1. **Active Zero-VRAM Speculative Decoding (`ngram-mod`) & Idle KV-Cache Warmup:**
   - Updated `nix/hosts/hyperd/facts.nix` (`llamaCpp.specType = "ngram-mod"`) and `nix/modules/roles/ai-stack.nix` (`effectiveLlamaSpecType`) so `Qwen3.6-35B` uses `--spec-type ngram-mod` when `llamaHasNgramMod` is true.
   - Added `scripts/ai/aq-llama-warm` (packaged in `nix/modules/core/ouros-branding.nix`) and idle-priority systemd oneshot `llama-cpp-kv-warm.service` (`After=llama-cpp.service`, `CPUSchedulingPolicy=idle`, `IOSchedulingClass=idle`, `Nice=19`) that sends a 1-token `build_llama_payload()` warmup (`chat_template_kwargs.enable_thinking=false`) and saves slot 0 to `/var/lib/llama-cpp/kv-cache/ouros-system-prefix.bin` (`--restore` and `--bench` also supported).
2. **Dual-Tier LiteLLM Routing & Auth Helper:**
   - Registered `local-fast` pointing to `config.mySystem.aiStack.smallResident.port` alongside `local-default`/`qwen` in `nix/modules/services/litellm.nix` (zero hardcoded ports).
   - Added `resolve_local_tier(tier="fast"|"deep")` and `build_litellm_headers()` (reads `LITELLM_API_KEY` / `/run/secrets/litellm_master_key` / `/var/lib/ai-litellm/master.key` — never hardcoded) to `ai-stack/mcp-servers/shared/llm_config.py`.
3. **Real Active Consumers for Fast Local Tier:**
   - Wired `scripts/ai/aq-commit-facts` and `scripts/ai/aq-triage --llm` to `resolve_local_tier("fast")` (with automatic graceful fallback to `local-default` `:8080`).
   - Added `SMALL_RESIDENT_PORT` / `SMALL_RESIDENT_URL` to `config/service-endpoints.sh` and updated `contracts/active-wiring-contract-v1.json`.
4. **Local Model Telemetry Endpoint:**
   - Added read-only `GET /api/models/local-perf` in `dashboard/backend/api/routes/models.py` (registered before `/models/{model_id}`), returning live `/props`, `/slots`, active speculative mode, systemd memory/swap bytes, and KV cache directory inventory without leaking raw exceptions.

## Verification
- `python3 scripts/testing/test-local-model-perf-and-routing.py` — PASS
- `nix fmt -- --fail-on-change` — PASS
- `scripts/governance/tier0.d/check-ci-test-coverage.sh` — PASS
- `scripts/governance/tier0.d/check-consumer-sync.sh` — PASS
- `scripts/governance/tier0.d/check-active-wiring.sh` — PASS
- `nix eval --raw "path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath"` — PASS
