# SMALL_RESIDENT tier + shared embedding instance (2026-12-03)

Owner-approved 2026-12-03. Implementer: Simurg@claude/sonnet-5.5. Uncommitted, no tier0 (per fixer-common).

## Finding: the shared embedding instance already existed

`llama-cpp-embed` (:8081, bge-m3 Q8_0, pooling cls) is live on this host via the host-class default
(`p14s-amd-ai-workstation.nix` `embeddingServer.enable`). Its callers (switchboard `EMBEDDING_URL`, AIDB/hybrid
`EMBEDDING_SERVICE_URL`, dashboard `EMBEDDINGS_URL`) already point at it. What was missing: a hash pin
(`sha256 = null` in the catalog), a MemoryMax, and a guard against the second `aqDecide.embedder` process.
`aqDecide.embedder` stays off; aq_decide.py has no T1 embedding client, so it has no consumer to wire.

## Changes
- Model pins (sha256 verified against HF LFS oid via `huggingface.co/api/.../tree/main`):
  - Small: `Qwen/Qwen2.5-1.5B-Instruct-GGUF` `qwen2.5-1.5b-instruct-q6_k.gguf` (1464178720 B) `e16d94f3b1eb243f6f6be9eee51090ef5dfd741324394fd5b6e0e425c33df5c7`
  - Embedder: `gpustack/bge-m3-GGUF` `bge-m3-Q8_0.gguf` `950f4a8e5e19477a6d3c26d2f162233c20002c601f75e4b002e3239997821167`;
    `sha256sum /var/lib/llama-cpp/models/embed-bge-m3-Q8_0.gguf` on the live host returns the same hash, so the
    fetch unit stamps metadata and does not re-download.
- Port: `mySystem.ports.smallResident = 8083` (options.nix), wired to `aiStack.smallResident.port` in base.nix.
- Units (ai-stack.nix): `llama-cpp-small-resident-model-fetch` (sha-verified; safety check packaged into the store as `aq-verify-model-safety`, source `scripts/testing/verify-model-safety.sh`) triggered by
  a 2 min timer; `llama-cpp-small-resident.path` starts `llama-cpp-small-resident.service` once the file exists, so
  a missing model never fails a switch. CPU-only (`--n-gpu-layers 0`), 2 threads, ctx 4096, parallel 2.
- Env from Nix: `LLAMA_SMALL_RESIDENT_URL=http://127.0.0.1:8083`, `LLAMA_SMALL_RESIDENT_MAX_TOKENS=512`.
- Consumer: `scripts/ai/lib/model_tier.py` `small_resident_url()`; `scripts/ai/lib/dispatch.py` DirectRunner uses it for
  the slot wait and the chat POST. Fail-open to the main model when env is unset, class is not SMALL_RESIDENT,
  max_tokens exceeds the bound, or `/health` fails.
- Shared embedder guard: assertion that `aqDecide.embedder.enable` and `embeddingServer.enable` are not both true.

## RAM math (`python3 scripts/ai/lib/model_budget.py --summary`)
`desktop 29.2GB, main 35.0B Q4_K_M (20.3GB), slack 4.9GB, deploy_small_resident_now -> Qwen2.5-1.5B Q6_K (1.4GB)`.
Slack = 29.2 - 3.0 OS - 1.0 KV - 20.3 main. Caps added: small 2560M + embed 1536M (measured MemoryPeak 825 MB,
2026-12-03) = 4096M = 4.0 GB <= 4.9 GB slack, leaving 0.9 GB. Expected steady use is lower (1.4 GB weights + ~0.3 GB
for the small unit; ~0.8 GB embed). Host reports `free -g`: 27 GB total, 11 GB available now (page cache included).
GPU layers: small unit 0. The main model's 12 is untouched.

## Existing issue noticed, not changed
The live embed unit runs `--n-gpu-layers 12` (host-class/facts `extraArgs`), so total GPU layers across units is 24,
above the 12 ceiling in CLAUDE.md. Left for owner decision; changing it alters embedding throughput.

## Validation (worktree, no sudo)
- `nix eval --raw path:<wt>#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath` ->
  `/nix/store/jywkq13ka6qbdfxil6qnarwah7a3d5sh-nixos-system-hyperd-26.05.20261116.f684076.drv`
- Evaluated values: `smallResident.enable=true port=8083`; `LLAMA_SMALL_RESIDENT_URL="http://127.0.0.1:8083"`,
  `LLAMA_SMALL_RESIDENT_MAX_TOKENS="512"`; `llama-cpp-small-resident` MemoryMax `2560M`, ExecStart
  `... --port 8083 --model /var/lib/llama-cpp/models/qwen2.5-1.5b-instruct-q6_k.gguf --ctx-size 4096 --parallel 2 --threads 2 --n-gpu-layers 0 --metrics`;
  `llama-cpp-embed` MemoryMax `1536M`; embed sha256 pinned; `aqDecide.embedder.enable=false`;
  ai-switchboard env `EMBEDDING_URL=http://127.0.0.1:8081`, `LLAMA_CPP_URL=http://127.0.0.1:8080`;
  prometheus scrape job `llama-cpp-small-resident` present.
  (The worktree has no gitignored `deploy-options.local.nix`; secrets wiring is not part of this eval.)
- `python3 scripts/testing/test-small-resident-embedder-consumers.py` -> `PASS small-resident routing (5 cases) + switchboard embedding consumer`
  (DirectRunner to stub small/main servers; SMALL class goes to small, MID class / over-budget / env unset / dead small server go to main;
  switchboard `_get_semantic_similarity` posts to `EMBEDDING_URL/v1/embeddings`).
- Fail-before: same test with `origin/main` dispatch.py + model_tier.py -> `AssertionError: ([], ['/v1/chat/completions'])`.
- Regression: test-model-tier PASS count unchanged, `test-constrained-decoding` PASS, test-model-budget `ALL PASS`, `test-local-inference-budget` `18/18`.

## Review fixes (MVP mode, independent review of head eb2cb31f)
- HIGH: llama-cpp-small-resident.service now has an ExecCondition that re-hashes the GGUF against the pin (a mismatch skips the start instead of serving it); the path unit now triggers the hash-verifying fetch unit, and the fetch unit starts the server after verification (ExecStartPost), so a replaced file is also re-verified.
- MEDIUM: the fetch unit has Restart=on-failure with RestartSec=10min, so an exhausted download is retried.
- MEDIUM: model_tier.small_resident_url takes the prompt size and keeps a request on the main model when prompt/3 + max_tokens + 256 exceeds one slot (LLAMA_SMALL_RESIDENT_SLOT_TOKENS = ctxSize / parallel); test case 2b2 added to test-small-resident-embedder-consumers.py.
- MEDIUM: verify-model-safety.sh pickle scan keeps byte boundaries (" 80 04 "); regression bytes 18 00 41 added to test-model-safety-packaging.py.
- LOW: sha256 pin is lower-cased before comparison (uppercase pins in options.nix are accepted).
- Gate-driven: dispatch.py model_tier import carries `# contract: D01` (check-contracts boundaries); the L2B golden live_source_manifest hash for dispatch.py was refreshed.
- Not live-validated: systemd ordering (path -> fetch -> server) needs a rebuild (owner act); nix-instantiate --parse of ai-stack.nix passes.

## Owner acts (rebuild)
`sudo nixos-rebuild switch --flake .#hyperd-ai-dev`, then wait ~2 min for the fetch timer (or
`sudo systemctl start llama-cpp-small-resident-model-fetch`), then `curl -s 127.0.0.1:8083/health`.

## Objective

Add the SMALL_RESIDENT model tier with hash-pinned models, memory caps and a shared-embedder guard.

## Follow-up model verification

Each fetcher stores its provenance in its own root-owned systemd state directory.
When a legacy model needs a receipt, the fetcher copies it, verifies the copy and
publishes that same file. The server checks the current SHA-256 pin at startup.
The fetch service retries failed downloads and starts the model service after
verification. It no longer depends on a path unit that can retrigger on an
existing file. The dashboard preserves root ownership of the model directory.

The packaging regression, Bash syntax check and both Nix module parse checks
passed. The offline Nix system dry run also passed from an isolated snapshot
with the host's local overrides. The changed services still need live validation
after activation.

## Workflow/Session IDs

Worktree `small-resident-20261203`, 2026-12-03. No harness run-start workflow ID was recorded for this slice.

## Delegation Decision

Bounded slice delegated by the orchestrator; independent review and landing go through `aq-land`.

## Commands Executed

`nix eval --raw path:<wt>#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath`, `python3 scripts/ai/lib/model_budget.py --summary`, and `python3 scripts/testing/test-small-resident-embedder-consumers.py` (PASS, basedpyright 0 errors, ruff clean).

## Validation Evidence

The 'Validation' section and the RAM math above.

## Rollback Plan

Revert the commit and rebuild; the small-resident units and ports disappear.

## Residual Risk

See 'Existing issue noticed': the live embed unit runs 12 GPU layers beside the main model, above the 12-layer ceiling in total; left for an owner decision. Live behaviour is not attested until the owner rebuild.

## Hint Feedback

None.
