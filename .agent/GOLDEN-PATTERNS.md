# Golden Patterns & Positive Exemplars Catalog

> Canonical positive-trajectory catalog for `NixOS-Dev-Quick-Deploy` — the explicit constructive counterpart to anti-patterns.
> Instead of only forbidding what fails, this catalog encodes what **repeatedly wins** in this repository with measured evidence, enforceable invariants, and one-command scaffolds (`scripts/ai/aq-scaffold`).

---

## Quick Reference

| ID | Golden Pattern | Proven Win (Measured) | Enforcement / Tooling |
|----|----------------|-----------------------|-----------------------|
| **GP-01** | Declarative MoE + MTP + Hybrid-SSM Inference | **2.22x** decode, **4.10x** prefill, **99%** MTP acceptance, **0.00 GiB** swap | `config/model-registry.json`, `nix/modules/services/ai-stack.nix`, `aq-scaffold --kind nix-service` |
| **GP-02** | Mtime + Git-HEAD Fingerprinted Read Cache | **147x** speedup (`11.2s -> 76ms`) on `/api/pm/progress` | `aq-scaffold --kind api-route`, `asyncio.to_thread` |
| **GP-03** | Prototype-First Isolated Worktree Waves | Zero main-checkout drift; single pre-built closure; verified PR landings | `git worktree`, `git+file://${PWD}`, cross-model review, `aq-land` |
| **GP-04** | Fail-Closed Policy-as-Code with Path-Traversal Hardening | **22/22** OPA policy tests passing; zero bypass surface | `config/opa/autonomy-tiers.rego`, immutable policy guard |
| **GP-05** | Active-Wiring + Live-Traffic Proof (Rules 15 & 23) | Eliminates dormant/decorative code; verified non-`/health` traffic | `tier0.d/check-active-wiring.sh`, `aq-scaffold --kind qa-check` |
| **GP-06** | Trace-to-Skill Positive Distillation (AWM + GEPA + RLVR) | Turns verified wins into reusable rules, bandit boosts, and LoRA pairs | `scripts/ai/aq-win-harvest`, `.agent/memory/golden-exemplars.jsonl` |

---

## GP-01: Declarative MoE + MTP + Hybrid-SSM Inference

### Context & Problem
Running large Mixture-of-Experts (MoE) or hybrid-SSM models on memory-constrained workstations (e.g. 27 GiB RAM, bounded VRAM) suffers severe throughput collapse when weights spill to swap or when CLI flags drift across ad-hoc shell scripts.

### Golden Implementation
- Declare model profiles and hardware capability bindings in the single source of truth: `config/model-registry.json`.
- Enable MoE CPU expert offload and Multi-Token Prediction (MTP) speculative decoding declaratively via `--cpu-moe --spec-type draft-mtp`.
- Enforce strict memory discipline in the systemd unit: `MemorySwapMax=0` and `ManagedOOMPreference=avoid` so inference never silently degrades into swap thrashing.
- Pair with `aq-model-bench` / `aq-model-adopt` for reproducible promotion.

### Measured Win & Evidence
- **Decode speed:** `2.22x` speedup over baseline.
- **Prefill speed:** `4.10x` speedup over baseline.
- **Speculative acceptance:** `99%` MTP draft acceptance rate.
- **Swap pressure:** `0.00 GiB` swap usage under sustained load (`MemorySwapMax=0`).
- Reference commit: `683b14d2f` (`feat(local-inference): Wave A declarative MoE+MTP offload, capability model registry & aq-model-bench/adopt`).

### Reuse & Scaffold
```bash
scripts/ai/aq-scaffold --kind nix-service --name my-inference-worker --out nix/modules/services
```

---

## GP-02: Mtime + Git-HEAD Fingerprinted Read Cache

### Context & Problem
Dashboard and coordinator read endpoints that aggregate git state, JSON trackers, or filesystem artifacts repeatedly recompute expensive tree/subprocess walks on every HTTP poll, blocking the async event loop and creating multi-second tail latencies.

### Golden Implementation
- Compute a cheap O(1) cache fingerprint from `(git_head_sha, tuple_of_watched_file_mtimes_and_sizes)`.
- Serve cached Pydantic response payloads immediately when the fingerprint matches.
- On cache miss, offload blocking disk/git I/O via `await asyncio.to_thread(...)` so the FastAPI/aiohttp event loop stays responsive.
- Never cache stale state blindly: any file edit or commit advances the fingerprint automatically.

### Measured Win & Evidence
- **Latency reduction:** `11.2s -> 76ms` on dashboard `/api/pm/progress` (**147x** speedup).
- Zero stale-read regressions because both working-tree file mtimes and `HEAD` SHA invalidate the entry.
- Reference commit: `31607fc0c` (`feat(dev-tracker): Beads-compatible JSONL graph, OpenSpec archive & cached Command Center UI`).

### Reuse & Scaffold
```bash
scripts/ai/aq-scaffold --kind api-route --name pm_summary --out dashboard/backend/api/routes
```

---

## GP-03: Prototype-First Isolated Worktree Waves

### Context & Problem
Parallel multi-agent development in a single working tree causes merge collisions, untracked file pollution, and half-built NixOS activations. Conversely, serializing every slice wastes wall-clock throughput.

### Golden Implementation
- Branch each bounded slice from `origin/main` into a disjoint isolated worktree (`/tmp/wt-<slice>` or `.worktrees/<slice>`) with explicit **Owned Files** boundaries.
- Assemble wave branches into a single pre-built `git+file://${PWD}` staging closure so the owner runs one clean rebuild/switch rather than N fragmented rebuilds.
- Validate live while active, run independent cross-model review (e.g., Claude reviewing Gemini/Codex output — never self-review), and land atomically via `aq-land`.

### Measured Win & Evidence
- Multi-wave SOTA deliveries (Waves B/E/F/G/H/J in `#1036`, Waves 6–9 in `#1034`) landed with zero main-checkout contamination and clean bisectable commit history.
- Enforces Owner Prototype-First SOP (2026-12-21) and Behavioral Rule 18 (agent-agnostic roles).

### Reuse & Verification
```bash
git fetch origin main
git worktree add -b feat/<slice> /tmp/wt-<slice> origin/main
```

---

## GP-04: Fail-Closed Policy-as-Code with Path-Traversal Hardening

### Context & Problem
Ad-hoc `if` checks scattered across scripts silently fail open when an input is malformed, missing, or crafted with `../` path traversal or shell metacharacters.

### Golden Implementation
- Express autonomy boundaries and authorization rules in declarative Rego policy (`config/opa/autonomy-tiers.rego`) with `default allow := false`.
- Validate all user/agent-supplied names and paths against strict allowlists (`^[a-zA-Z][a-zA-Z0-9_-]{1,63}$`) and canonicalize paths (`Path.resolve()`) before any filesystem write.
- Guard policy files with immutable/integrity checks and execute the full OPA policy test suite in Tier-0 / CI.

### Measured Win & Evidence
- **22/22** OPA autonomy-tier tests passing continuously in `config/opa/autonomy-tiers.rego`.
- Zero path-traversal or fail-open regressions across governed CLI and policy boundaries.
- Reference commit: `b0e39b87c` (`feat(sota): Waves B/E/F/G/H/J ... & OPA Autonomy (#1036)`).

### Reuse & Verification
- Every scaffolded generator (`aq-scaffold`) validates `--name` and target paths fail-closed before touching disk.

---

## GP-05: Active-Wiring + Live-Traffic Proof (Rules 15 & 23)

### Context & Problem
Code that compiles and passes unit tests can still be dead on arrival: never imported by a live caller, left disabled in NixOS options, or only checked via a trivial `/health` 200 stub.

### Golden Implementation
- Every new service, route, daemon, or tool declares a `wiring_contract` identifying:
  1. **Active caller** (real runtime consumer, systemd unit, or CLI entrypoint).
  2. **Non-`/health` live traffic proof** (an `aq-qa` check exercising real functional behavior).
  3. **Automated regression test** runnable offline in CI.
- Gate every commit with `tier0.d/check-active-wiring.sh` and distinguish `ACTIVE_TRAFFIC` from `IDLE_HEARTBEAT` honestly.

### Measured Win & Evidence
- Eliminates decorative/dormant feature drift across the harness (Behavioral Rules 15 & 23).
- Reference commits: `b2b9b4e4d` (production wiring waves 1–2) and `bf6f9b474` (Semgrep silent-200 guard).

### Reuse & Scaffold
```bash
scripts/ai/aq-scaffold --kind qa-check --name my_feature --out scripts/testing/harness_qa/phases
```

---

## GP-06: Trace-to-Skill Positive Distillation (AWM + GEPA + RLVR)

### Context & Problem
Most engineering loops only log failures (post-mortems and bug backlogs). Winning runs, clean refactors, and measured speedups evaporate from session memory instead of compounding into future agent defaults.

### Golden Implementation
- Harvest verified positive signals continuously from merged `feat`/`perf`/`fix` commits, `.reports/*.json` benchmarks, and `.agent/memory/golden-exemplars.jsonl` using `scripts/ai/aq-win-harvest`.
- Distill each win into an **Agent Workflow Memory (AWM) / GEPA** structured exemplar (`win_id`, `timestamp`, `pattern_id`, `scope`, `summary`, `measured_delta`, `reusable_rule`, `source_ref`).
- Track **Positive Momentum Metrics** (`total_exemplars`, `recent_7d_wins`, `golden_pattern_coverage`, `top_scopes`, `momentum_score`) and optionally seed MemoryBroker (`POST :8003/api/memory/facts` with `golden:` tag) so future routing bandits, GEPA evaluators, and RLVR/LoRA training pairs bias toward proven winning trajectories.

### Measured Win & Evidence
- Closes the positive-trajectory flywheel alongside `f168d1ccd` (GEPA live evaluator & SAC-S4 advisory promotion) and `b79d744ca` (trajectory collector).
- Converts historical repository wins into machine-readable exemplars in under 1 second with zero external dependencies.

### Reuse & Execution
```bash
# Preview harvested exemplars and momentum score
./scripts/ai/aq-win-harvest --dry-run --json

# Persist to .agent/memory/golden-exemplars.jsonl and print summary
./scripts/ai/aq-win-harvest --summary

# Optionally seed MemoryBroker (:8003) with golden: facts
./scripts/ai/aq-win-harvest --seed-memory --summary
```

---

## The Positive-Trajectory Flywheel

```
  1. Scaffold with GP invariants (aq-scaffold)
                 │
                 ▼
  2. Build in isolated worktree (GP-03) + fail-closed policy (GP-04)
                 │
                 ▼
  3. Prove live non-/health traffic (GP-05) + measure delta (GP-01/GP-02)
                 │
                 ▼
  4. Harvest verified wins into AWM/GEPA exemplars (aq-win-harvest, GP-06)
                 │
                 └──────► Feeds MemoryBroker, routing bandits & future scaffolds
```
