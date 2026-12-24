# Local Model Performance, KV-Cache Warmup, Dual-Tier LiteLLM Routing & Active-Use Wave (2026-12-24)

## Objective
Activate zero-VRAM speculative decoding (`ngram-mod`) on `llama-cpp.service` (`Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf`), add idle-priority KV-cache prefix warmup & NVMe slot persistence (`llama-cpp-kv-warm.service` + `aq-llama-warm`), register dual-tier LiteLLM routing (`local-fast` + `local-default`) with clean auth/fallback helpers in `shared/llm_config.py`, wire real fast-tier local consumers (`aq-commit-facts`, `aq-triage --llm`), and expose read-only `GET /api/models/local-perf` telemetry.

## Workflow/Session IDs
- PR: `#1029` (`feat/local-model-perf-and-active-use`)
- Author lane: `gemini` (`Simurg@gemini`)
- Independent reviewer lane: `claude` (`claude-sonnet-5-6`, runs `claude-20261224-110941-vl64dh`, `claude-20261224-111620-0ukbai`, `claude-20261224-112207-rbnlom`, `claude-20261224-112900-rxgwcd`)

## Delegation Decision
- Implemented in isolated worktree `/tmp/wt-local-model-perf-and-wiring` branched from `origin/main` by Gemini lane.
- Independently reviewed by Claude (`delegate-to-claude --role review --model-tier balanced --force-budget --wait`); all Medium findings resolved and verified with live measurements before landing.

## Commands Executed
- `nix fmt -- --fail-on-change`
- `python3 scripts/testing/test-local-model-perf-and-routing.py -v`
- `python3 scripts/governance/check-python-types.py --staged`
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`
- `bash scripts/governance/tier0.d/check-consumer-sync.sh`
- `bash scripts/governance/tier0.d/check-active-wiring.sh`
- `bash scripts/governance/tier0.d/check-activation-manifest.sh`
- `bash scripts/governance/tier0.d/check-contracts.sh`
- `bash scripts/governance/tier0.d/check-suspend-resume-contract.sh`
- `FORCE_HARNESS_FIRST_EVIDENCE_GATE=true bash scripts/testing/check-harness-first-pr-evidence-gate.sh`
- `nix eval --raw "path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath"`
- `python3 scripts/ai/aq-llama-warm --timeout 300 --json`
- `python3 scripts/ai/aq-triage --classify "Connection refused to upstream at 127.0.0.1:8080" --unit swb.service --llm --json`

## Validation Evidence
### Baseline Evidence (Pre-Change)
- `llama-cpp.service` (`Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf`, 22G): `MemorySwapCurrent=0`, cold `2.2 tok/s` / warm `5.6 tok/s`, `--spec-type draft-mtp` reported `"speculative": null` (`draft_n_accepted: 0`), `/var/lib/llama-cpp/kv-cache/` had `0` files.
- `llama-cpp-small-resident.service` (`qwen2.5-1.5b-instruct-q6_k.gguf`, 1.4G, `:8083`): active and responsive on CPU with 2 slots.
- `ai-litellm.service` (`:4000`): active, returns `401` when master key is omitted.

### Static & Unit Verification
- `python3 scripts/testing/test-local-model-perf-and-routing.py -v` — 7/7 PASS (including exact byte-for-byte prefix match between `aq-llama-warm` and `dispatch._prepend_grounding()` + `build_llama_payload()`).
- `nix fmt -- --fail-on-change` — PASS.
- `check-python-types.py --staged`, `check-ci-test-coverage.sh`, `check-consumer-sync.sh`, `check-active-wiring.sh`, `check-activation-manifest.sh`, `check-contracts.sh`, `check-suspend-resume-contract.sh` — all PASS.
- `nix eval --raw "path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath"` — PASS; `llama-cpp` `ExecStart` renders `--spec-type ngram-mod`.

### Live Measured Proof (2026-12-24, pre-rebuild host)
- `python3 scripts/ai/aq-llama-warm --timeout 300 --json` (warming `config/local-agent-grounding-micro.md` + `canonical_system_prefix()`):
  - `kv_saved: true`, `saved_tokens: 488`, `filename: ouros-system-prefix-098f7e85.bin` written to `/var/lib/llama-cpp/kv-cache/`.
- Subsequent real `DirectRunner` assembly (`dispatch._prepend_grounding([], None)` + `build_llama_payload(..., max_tokens=120, task_type="code")`) against live `:8080`:
  - `cache_n: 474` / `prompt_n: 15` (**96.9% KV-prefix cache hit**; `prompt_ms: 1208.0ms` vs ~39s cold prefill for 489 tokens).
  - Confirmed pre-rebuild `draft-mtp` had `draft_n: 2, draft_n_accepted: 0` (0% acceptance), validating the switch to `ngram-mod` on rebuild.
- `python3 scripts/ai/aq-triage --classify "Connection refused to upstream at 127.0.0.1:8080" --unit swb.service --llm --json`:
  - Returned sub-second root-cause `llm_hint` from `llama-cpp-small-resident` (`:8083`).

## Rollback Plan
- Revert this squash commit on `main` and rebuild via `aq-deploy-current` (or roll back to the previous NixOS generation).
- Disable KV warmup immediately without rebuild: `sudo systemctl stop llama-cpp-kv-warm.service` and archive `/var/lib/llama-cpp/kv-cache/ouros-system-prefix-*.bin`.
- Revert `llamaCpp.specType` in `nix/hosts/hyperd/facts.nix` if a future GGUF enables working `draft-mtp`.

## Residual Risk
- Low follow-up from Claude review: include active model ID/path in the KV cache filename hash (without changing the prompt) before swapping to another model quant/finetune of the same architecture so `--restore-first` never loads KV state from previous weights.
- Low follow-up: `ngram-mod` activation, `llama-cpp-kv-warm.service`, `local-fast` LiteLLM route, and `GET /api/models/local-perf` take full live effect after the next owner NixOS rebuild.

## Hint Feedback
- `check-harness-first-pr-evidence-gate.sh` and `check-ci-test-coverage.sh` caught missing evidence headings and CI manifest wiring deterministically; independent Claude review caught the `DirectRunner` grounding prefix mismatch and raised live KV-cache reuse to 96.9%.
