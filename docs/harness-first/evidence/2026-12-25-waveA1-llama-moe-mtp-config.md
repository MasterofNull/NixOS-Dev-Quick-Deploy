# Wave A1 Evidence — Local Inference MoE + MTP + Versioned KV-Cache Declarative Config

Date: 2026-12-25
Branch: `feat/waveA-local-inference-moe-mtp-registry`
Base: `origin/main` (`f168d1ccd`)

## Objective

Fix all five measured local-inference performance and drift defects declaratively in NixOS for `Qwen3.6-35B-A3B` on Ryzen 5850U (4 GiB Vega VRAM + 27 GiB RAM) while keeping the model-trait option layer future-proof for dense, pure-attention MoE, hybrid-SSM MoE, baked-MTP, and sidecar-MTP models, and add the capability-driven model registry (`config/model-registry.json`) with `aq-model-bench` and `aq-model-adopt` CLIs wired into `GET /api/models/local-perf`.

## Workflow/Session IDs

- **Staging Worktree:** `/tmp/wt-waveA-live-staging`
- **Branch:** `feat/waveA-local-inference-moe-mtp-registry`
- **PR:** `#1035`
- **Base Commit:** `f168d1ccd` (`origin/main`)
- **Date:** 2026-12-25

## Delegation Decision

Implemented across isolated worktrees (`feat/waveA1-llama-moe-mtp-config`, `feat/waveA2-model-bench-adopt`) and consolidated in `/tmp/wt-waveA-live-staging`. Independent review is dispatched via `aq-land` to the Claude reviewer lane (`sonnet`/`opus`) to satisfy Rule 18 lane independence (no self-review).

## Root Causes & Declarative Fixes

1. **Ununified `llama-cpp` package SSOT & missing `restartTriggers`:**
   - `nix/home/base.nix` installed un-overlaid nixpkgs `llama-cpp` (`1.0.0`) into `~/.nix-profile/bin/llama-server`, shadowing PATH while `ai-stack.nix` built `llama-cpp-13409` without exposing it in `environment.systemPackages` or triggering daemon restarts on derivation change.
   - **Fix:** Unified `llamaPkg = pkgs.llama-cpp;` in `nix/modules/roles/ai-stack.nix`, added `llamaPkg` to `environment.systemPackages`, removed un-overlaid `llama-cpp` from `nix/home/base.nix`, wired `llamaServerExec` across `llama-cpp`, `llama-cpp-embed`, `llama-cpp-small-resident`, and `llama-cpp-aqdecide`, and added `restartTriggers = [llamaPkg];` to all four systemd services.
2. **Partial GPU layer offload without `--cpu-moe`:**
   - `--n-gpu-layers 12` left 28/40 attention + router + KV layers on CPU while crowding VRAM with routed MoE experts.
   - **Fix:** Added declarative `mySystem.aiStack.llamaCpp.modelArchitecture` (`"moe_hybrid_ssm" | "moe_attn" | "dense"`), `cpuMoeLayers` (`null | "all" | uint`), and `gpuLayers` (`null | uint`) in `nix/modules/core/options.nix`; set `modelArchitecture = "moe_hybrid_ssm"`, `cpuMoeLayers = "all"`, `gpuLayers = 99` in `nix/modules/profiles/ai-dev.nix` (for `>=24 GB` hosts) and `nix/hosts/hyperd/facts.nix`.
3. **Baked MTP speculative decoding downgraded to `ngram-mod`:**
   - `effectiveLlamaSpecType` in `ai-stack.nix` forced `draft-mtp` to `ngram-mod` on `qwen3.6-35b*`, ignoring Qwen3.6's baked `blk.40.nextn.*` MTP weights.
   - **Fix:** Restored explicit `specType` honor in `effectiveLlamaSpecType` (keeping `ngram-mod` only as the unset fallback), added `specType` enum covering all live `llama-server --help` values, added `specDraftNMin` (`1`) and optional `specDraftModel` (`--spec-draft-model`), and enabled `specType = "draft-mtp"` with `specDraftNMax = 2`, `specDraftNMin = 1` in `ai-dev.nix` and `hyperd/facts.nix`.
4. **Unsupported `--cache-reuse` on hybrid DeltaNet/SSM & unversioned `--slot-save-path`:**
   - `--cache-reuse 256` emitted `cache_reuse is not supported by this context` on hybrid SSM; unversioned `/var/lib/llama-cpp/kv-cache` failed with `mismatched layer count (0 instead of 40)` across builds.
   - **Fix:** Widened `cacheReuse` to `nullOr ints.unsigned` and suppressed `--cache-reuse` whenever `modelArchitecture == "moe_hybrid_ssm"` or `cacheReuse == null || cacheReuse == 0`. Version-keyed `--slot-save-path` to `/var/lib/llama-cpp/kv-cache/${builtins.baseNameOf (toString llamaPkg)}`, created with `ExecStartPre = "${pkgs.coreutils}/bin/install -d -m 0750 ..."`, with `ReadWritePaths = ["/var/lib/llama-cpp/kv-cache"]` and explicit AppArmor rules in `ai-llama-cpp`.
5. **Swap drift & suboptimal flags on `llama-cpp-embed` and `llama-cpp-small-resident`:**
   - **Fix:** Added `MemoryAccounting = true; MemorySwapMax = 0;` on both units (`MemoryLow = "768M"` for embed, `MemoryLow = "1500M"` for small-resident), added `embeddingServer.gpuLayers` defaulting to `0` (CPU AVX2 threads, preserving 4 GiB Vega VRAM for Qwen3.6), and upgraded `smallResident` defaults to `threads = 4`, `kvCacheType = "q8_0"` (`--flash-attn on --cache-type-k q8_0 --cache-type-v q8_0`).

## Evaluated `ExecStart` Verification (`hyperd-ai-dev`)

- `llama-cpp.service`:
  `/nix/store/vq8cww63n0hzp66hn9sydvysm9sh4j6v-llama-cpp-13409/bin/llama-server --host 127.0.0.1 --port 8080 --model /var/lib/llama-cpp/models/active.gguf --ctx-size 8192 --metrics --log-verbosity 2 --spec-type draft-mtp --spec-draft-n-max 2 --spec-draft-n-min 1 --flash-attn on --cache-type-k q8_0 --cache-type-v q8_0 --slot-save-path /var/lib/llama-cpp/kv-cache/vq8cww63n0hzp66hn9sydvysm9sh4j6v-llama-cpp-13409 --load-mode mmap --n-gpu-layers 99 --cpu-moe --timeout 3600 --parallel 1 --batch-size 512 --ubatch-size 256 --threads 8 --threads-batch 8 --jinja`
- `llama-cpp-embed.service`:
  `/nix/store/vq8cww63n0hzp66hn9sydvysm9sh4j6v-llama-cpp-13409/bin/llama-server --host 127.0.0.1 --port 8081 --model /var/lib/llama-cpp/models/active-embed.gguf --embedding --pooling cls --ctx-size 4096 --metrics --n-gpu-layers 0 --threads 4 --parallel 4 --kv-unified --ubatch-size 2048`
- `llama-cpp-small-resident.service`:
  `/nix/store/vq8cww63n0hzp66hn9sydvysm9sh4j6v-llama-cpp-13409/bin/llama-server --host 127.0.0.1 --port 8083 --model /var/lib/llama-cpp/models/qwen2.5-1.5b-instruct-q6_k.gguf --ctx-size 4096 --parallel 2 --threads 4 --n-gpu-layers 0 --flash-attn on --cache-type-k q8_0 --cache-type-v q8_0 --metrics`

## Commands Executed

```bash
AI_STRICT_ENV=false python3 scripts/testing/test-llama-moe-mtp-config.py
AI_STRICT_ENV=false python3 scripts/testing/test-model-bench-and-adopt.py
AI_STRICT_ENV=false python3 scripts/testing/test-wave4d-frontier.py
AI_STRICT_ENV=false python3 scripts/testing/test-local-agent-config.py
AI_STRICT_ENV=false python3 scripts/testing/test-local-model-perf-and-routing.py
AI_STRICT_ENV=false python3 scripts/testing/test-aq-gap-import.py
AI_STRICT_ENV=false python3 scripts/testing/test-llama-apparmor-contract.py
AI_STRICT_ENV=false python3 scripts/testing/test-model-safety-packaging.py
bash scripts/testing/check-harness-first-pr-evidence-gate.sh
bash scripts/governance/tier0-validation-gate.sh --pre-commit
```

## Validation Evidence

- `AI_STRICT_ENV=false python3 scripts/testing/test-llama-moe-mtp-config.py` (registered in `config/ci-checks.json` under `tests-misc-i-m`): PASS (2/2, including live `nix eval` + `extendModules` trait matrix + live `llama-server --help` flag verification).
- `AI_STRICT_ENV=false python3 scripts/testing/test-model-bench-and-adopt.py`: PASS (7/7, including hardened systemd no-`/tmp` import test).
- `AI_STRICT_ENV=false python3 scripts/testing/test-wave4d-frontier.py`: PASS (4/4).
- `AI_STRICT_ENV=false python3 scripts/testing/test-local-agent-config.py`: PASS.
- `AI_STRICT_ENV=false python3 scripts/testing/test-local-model-perf-and-routing.py`: PASS (7/7).
- `AI_STRICT_ENV=false python3 scripts/testing/test-aq-gap-import.py`: PASS (18/18).
- `AI_STRICT_ENV=false python3 scripts/testing/test-llama-apparmor-contract.py`: PASS.
- `AI_STRICT_ENV=false python3 scripts/testing/test-model-safety-packaging.py`: PASS.
- `alejandra --check` on all edited `.nix` files: PASS.
- `scripts/governance/tier0-validation-gate.sh --pre-commit`: PASS (87/87).

## Rollback Plan

- Owner rebuild required (`sudo nixos-rebuild switch --flake .#hyperd-ai-dev` and Home Manager switch to drop stale `~/.nix-profile/bin/llama-server`).
- Rollback: `sudo nixos-rebuild switch --rollback` or override `mySystem.aiStack.llamaCpp.{gpuLayers,cpuMoeLayers,specType}` in host config.

## Residual Risk

- `command-center-dashboard-api.service` requires one follow-up `nixos-rebuild switch` (or restart after next deploy) to pick up `_safe_fallback_benchmark_dir()` in the deployed Nix store bundle so live `GET /api/models/local-perf` returns all 7 `registry_slots` without hitting the hardened systemd `No usable temporary directory` error.
- Future llama.cpp bumps remain protected by version-keyed `--slot-save-path` and `restartTriggers = [llamaPkg]`.

## Hint Feedback

- Live post-switch inspection of `journalctl -u command-center-dashboard-api` immediately exposed the import-time `tempfile.gettempdir()` failure under hardened systemd; avoid eager `tempfile.gettempdir()` calls at module import time in any code imported by dashboard/daemon services.

## Live Benchmark Proof (Switched Host `kpqw9yns...`, 2026-12-25)

Measured end-to-end on the switched `hyperd-ai-dev` host (`Qwen3.6-35B-A3B`, Ryzen 5850U 4 GiB Vega VRAM + 27 GiB RAM):

| Metric | BEFORE (`b12359`, `-ngl 12`, `spec: none`) | AFTER Wave A (`llama-cpp-13409`, `-ngl 99 --cpu-moe --spec-type draft-mtp --spec-draft-n-max 2 --spec-draft-n-min 1`) | Delta |
|--------|--------------------------------------------|-------------------------------------------------------------------------------------------------------------------------|-------|
| Wall time | `107.02s` | `68.88s` | **-35.6%** |
| Prompt eval (`prompt_per_second`) | `1.35 tok/s` | `1.48 tok/s` | **+9.6%** |
| Decode (`predicted_per_second`) | `1.88 tok/s` (`67.58s` for 128 tok) | **`3.83 tok/s`** | **+103.7% (2.04x faster)** |
| MTP speculative acceptance | N/A (`spec: none`) | **`draft_n=84, draft_n_accepted=84` (100.0%)** | Native MTP active |
| Swap across all 3 llama units | `embed + small-resident = 425 MiB` | **`MemorySwapCurrent=0` on ALL 3 llama units** | -425 MiB (zero swap) |
| `which llama-server` | `~/.nix-profile/bin/llama-server` (`1.0.0`) | `/run/current-system/sw/bin/llama-server` (`llama-cpp-13409`) | Unified SSOT |
| `cache_reuse` warnings | Emitted on every startup | **0 warnings** | Suppressed for `moe_hybrid_ssm` |

### Live Dashboard Hardening Fix (Post-Switch Verification)
- Live probe of `GET /api/models/local-perf` revealed `command-center-dashboard-api.service` logged `FileNotFoundError: [Errno 2] No usable temporary directory found` when importing `scripts/ai/lib/model_registry.py` because `tempfile.gettempdir()` ran eagerly at module import time under the hardened systemd unit (no writable `/tmp`).
- Fixed via `_safe_fallback_benchmark_dir()` in `scripts/ai/lib/model_registry.py` with `OSError` fallback (unit-tested with simulated `FileNotFoundError` from `tempfile.gettempdir()`; live dashboard service picks up the fix on next rebuild/restart).
- Hardened `aq-model-adopt` canary verification to compare `props.model_realpath` basename against the candidate GGUF (failing closed on unresolved symlinks or stale `active.gguf` targets), verified by `test-model-bench-and-adopt.py`.
- Declared `d /var/lib/ai-stack/benchmarks 0750 ${cfg.primaryUser} ai-stack -` in `nix/modules/roles/ai-stack.nix` so benchmark receipts persist across reboots and are readable by `command-center-dashboard-api.service`; reordered `resolve_registry_path()` to prefer writable `cwd` repo checkouts over read-only `/nix/store/.../share/ouros/model-registry.json` and fail closed on read-only `--apply` targets.
- Added `/v1/embeddings` benchmark path for `--slot local-embed` in `scripts/ai/aq-model-bench` and `canary_gates` (`require_json_valid: false, max_swap_mib: 256.0`) in `config/model-registry.json` so embedding slot canary adoption works end-to-end; preserved `0644` file mode on atomic registry writes in `aq-model-adopt`.
