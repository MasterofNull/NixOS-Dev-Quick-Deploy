# Architecture Consolidation PRD Draft — Gemini (`Simurg@gemini`)

- **Status:** Phase 0–1 Draft (Read-Only Discovery + PRD; awaiting consolidation with peer drafts into `.agent/PROJECT-ARCHITECTURE-CONSOLIDATION-PRD.md` and Owner Decision Sheet approval).
- **Extends / Reconciles (no duplicate plan):** `.agents/plans/control-plane-consolidation-20261122/DESIGN.md` (branch `feat/control-plane-consolidation-prd`, rev3 `676d8b301`), `.agents/delegation/outputs/external-review-20261122/{CENSUS-summary.md,codex-critique.md,gemini-synthesis.md}`, `.agents/delegation/outputs/adopt-vs-build-20261122-gemini.md`, `docs/architecture/canonical-kernel-declaration.md`.
- **Repo Licensing (C5 Verified):** `LICENSE` = **AGPL-3.0-or-later**; `COMMERCIAL-LICENSE` = dual-licensed commercial grant by copyright holder; `NOTICE` present.

---

## 1. Phase 0a — Control-Plane Inventory (Verified Against Repo)

Verified from `CENSUS-summary.md`, `config/system-state-authorities.yaml`, `feat/control-plane-consolidation-prd`, and live tree (`origin/main` `bb0f07a47`):

| Area | Components & Paths | State Owned | Decisions Made | Primary Callers |
|---|---|---|---|---|
| **Coordination** | `ai-stack/mcp-servers/hybrid-coordinator`, `ai-stack/orchestration/` (`agent_hq.py`, `delegation_api.py`), `ai-stack/local-orchestrator`, `ai-stack/local-agents`, `scripts/ai/delegate-to-{codex,gemini,local,claude}`, `scripts/ai/aq-collab-round`, `scripts/ai/aq-loop`, `scripts/ai/aq-agent-loop`, `scripts/ai/lib/work_ledger.py` (`#882`) | `TaskRegistry` (`registry.jsonl`), `workflow-sessions.json`, `round.json`, `RESUME.json`, `PULSE.log`, `ledger/*.jsonl` | Task decomposition, lane dispatch, retries/escalation, worktree handback | Operators, orchestrator agents, `ai-stack` systemd units |
| **Routing & Execution** | `ai-stack/switchboard/switchboard.py` (`:461`), `contracts/config/switchboard_profiles.py`, `config/model-coordinator.json`, `scripts/ai/aq-role-route`, `scripts/ai/lib/model_tiering.py`, `config/aq-decide`, `config/factory/risk-tier-policy.json` | Profile catalog, model tier maps, wrapper cooldown files, `lane-eligibility-registry.json` | Model/lane selection, fallback chain, execution routing | Hybrid coordinator, `delegate-*`, `aq-land`, CLI tools |
| **Improvement Loops** | `ai-stack/autonomous-improvement`, `ai-stack/self-improvement`, `ai-stack/meta-optimization`, `ai-stack/real-time-learning`, `ai-stack/autoresearch`, `config/prsi`, `scripts/automation/prsi-orchestrator.py`, `scripts/ai/aq-local-training-loop`, `scripts/ai/lib/eval_integrity.py` (`#886`), `scripts/ai/aq-baseline` (`#878`) | `rsi-incidents.json`, `outcome-receipts.jsonl`, `trajectories.jsonl`, baseline snapshots | When to trigger remediation/RSI, candidate promotion, lesson generation | Timers (`ai-prsi-*`, `ai-prompt-eval`), `aq-rsi`, operators |
| **State & Memory** | `ai-stack/aidb`, `MemoryBroker` (`:8003`), `ai-stack/agent-memory`, `ai-stack/context_memory`, `ai-stack/world-model`, `.agent/collaboration/*`, Qdrant | Postgres/AIDB tables, Qdrant vectors, `.agent/memory/*.md`, `HANDOFF.md` | What to persist, memory recall/eviction, RAG indexing | Coordinator, agents, `aq-hints`, `aq-gap-import` |
| **Governance, Trust & Deploy** | `scripts/ai/aq-land`, `scripts/ai/aq-review-receipt`, `scripts/ai/aq-greenlight` (PR `#887`), `scripts/governance/` (`tier0-validation-gate.sh`, `check-state-authorities.py`), `crates/contract-validator/`, `contracts/events/envelope.py`, `canon/`, `scripts/maintenance/{aq-update,aq-deploy-current}`, `nixos-quick-deploy.sh`, `nrs`/`nrb`/`nrd` | Review receipts (`review-receipts` branch), `system-state-authorities.yaml`, activation/deploy ledger, approval grants | Merge admission, review independence, policy gating, host activation | Pre-commit/CI, `aq-land`, owner CLI |

---

## 2. Phase 0b — Decision-Ownership Matrix

`config/system-state-authorities.yaml` currently records **10 of 10** state-authority rows in `SPLIT_BRAIN` (expired deadlines `2026-10-09`), and the census confirms **9 multi-owner decision overlaps** plus **1 orphan**:

| # | Decision Type | Current Owners / Influencers | Status | Target Single Owner (DDD Context) |
|---|---|---|---|---|
| 1 | **Model / profile selection** | `hybrid-coordinator`, `aq-role-route`, `delegate-to-claude`, `model_tiering.py`, `switchboard.py:461` | **OVERLAP** | **K2 Model Execution** (Coordinator routing -> `ResolvedRunPlan`; Switchboard executes only) |
| 2 | **Lane availability & eligibility** | Wrapper cooldown files, `lane-eligibility-registry.json`, `aq-role-route`, `aq-land` | **OVERLAP** | **K2 Model Execution** (per-model availability state + registry; `#874` partially unified `aq-land` reads) |
| 3 | **Task queueing & retry/escalation** | `aq-loop`, Ralph, `aq-agent-loop`, `autonomous-improvement`, PRSI, `aq-collab-round` | **OVERLAP** | **K1 Work Orchestration** (Coordinator + `TaskRegistry` + `work_ledger.py`) |
| 4 | **PR branch mutation** | `aq-land`, ad-hoc land runners, Dependabot, manual agent pushes | **OVERLAP** | **K3 Trust & Integration** (`aq-land` sole protected-branch mutator; `#867` draft-first landed) |
| 5 | **Review independence & approval** | `aq-land` (`--author-lane`), `aq-review-receipt`, commit `Co-Authored-By`, approval control plane | **OVERLAP** | **K3 Trust & Integration** (`aq-review-receipt` + commit-author provenance union + operator grant) |
| 6 | **Health detection & remediation** | `health-spider`, `health-monitor`, `aq-qa`, `qa_check`, `oncalld`, `aq-alerts`, dashboard; 4 remediators (`auto-remediate`, `gap-auto-remediate`, health-spider fix, `oncalld`) | **OVERLAP** | **K5 Evidence, Memory & Learning** (one health verdict pipeline; **ONE** remediator boundary) |
| 7 | **Deploy & host activation timing** | `nixos-quick-deploy.sh`, `aq-update`, `aq-deploy-current`, `nrs`/`nrb`/`nrd`, `system-update-full.sh`, `aq-update-tiers` | **OVERLAP** | **K4 Host Config & Activation** (evaluated Nix options + `aq-update` sole activation ledger) |
| 8 | **Memory persistence & eviction** | Coordinator store/recall, `aq-memory`, AIDB, direct Qdrant writes, `.agent/memory/*` | **OVERLAP** | **K5 Evidence, Memory & Learning** (`MemoryBroker` facade; Qdrant as derived index only) |
| 9 | **Self-modification / learning promotion** | `continuous_learning_daemon`, `meta-optimization`, `aq-local-training-loop`, federated learning, PRSI | **OVERLAP** | **K5 Evidence, Memory & Learning** (Coordinator eval ledger + `eval_integrity.py` `#886` promotion gate; emits **proposals only**, never mutates K1–K4 directly) |
| 10 | **Cross-context import boundary enforcement** | None enforced in CI (`crates/contract-validator` checks schemas/scopes, not cross-context Python imports; `check-state-authorities.py` does not yet ratchet rows to `SINGLE`) | **ORPHAN** | **K3 Trust & Integration** (`crates/contract-validator` + `check-state-authorities.py` in `tier0`) |

---

## 3. Phase 0c — Bespoke-vs-Maintained Audit (C1–C5 Filtered)

All candidates evaluated against **C1** (local-only, no paid APIs), **C2** (no npm/Node.js), **C3** (Nix-native/nixpkgs), **C4** (modest makerspace/student hardware, offline-tolerant), **C5** (AGPL-3.0-or-later compatible). *(Exact 90-day upstream commit counts remain `UNVERIFIED` from `adopt-vs-build-20261122-gemini.md`.)*

| Component | Candidate | C1 Local-Only | C2 No npm | C3 Nix | C4 Footprint | C5 License | What Custom Does That Candidate Can't | Recommendation | Upstream Opportunity |
|---|---|---|---|---|---|---|---|---|---|
| `nixos-quick-deploy.sh` / `aq-update` | **`deploy-rs`** (`v1.0.0`) | PASS | PASS (Rust) | PASS (nixpkgs) | WARN (SSH loopback overhead on single host) | PASS (MPL-2.0) | Single-host NixOS+HM+MCP+QA activation ledger without SSH/flake `deploy.nodes` rewrite | **KEEP** (defer to remote fleet `U8`) | NixOS local-mode / single-privilege activation docs or issue |
| `nixos-quick-deploy.sh` / `aq-update` | **`nh`** (`nix-community/nh`, `v4.5.0`) | PASS | PASS (Rust) | PASS (`programs.nh.enable`) | PASS (lightweight) | PASS (EUPL-1.2; invoked as binary, not linked) | Does not own our activation ledger, pre/post QA, or lock checks | **WRAP** (bounded spike inside `aq-update` for build/diff/dry-activate) | Contribute any NixOS activation-diff or dry-activate edge-case fixes upstream |
| `flake.nix` `devShells` + NixOS modules | **`devenv`** (`v2.4.0`) | PASS | PASS (Rust/Nix) | WARN (separate `devenv-nixpkgs` track) | WARN (extra flake input/eval weight) | PASS (Apache-2.0) | Hardened NixOS systemd services, AppArmor, `sops-nix`, makerspace ISO/host closure | **KEEP** (use plain `flake.nix` `devShells`) | Extract reusable NixOS local-AI devShell/service modules for `nixpkgs` |
| `ai-stack/switchboard` + routing | **`LiteLLM`** (`v1.107.0`*) | PASS (supports Ollama/llama.cpp locally) | PASS (Python) | WARN (heavy Python/Prisma deps) | FAIL/WARN (Postgres+Prisma+master-key proxy overhead) | PASS (MIT core; enterprise parts separate) | Headless CLI OAuth session routing, zero-key local llama.cpp slot/thermal/power gating; **RISK:** Oct 2026 PyPI/Docker compromise + 2026 JWT/secret CVEs | **KEEP** | None directly; keep thin Switchboard behind K2 contract |
| `WorkflowExecutor` + `aq-loop` | **`LangGraph`** (core) | PASS (core runs local models; `langgraph-api` is hosted/paid) | PASS (Python) | PASS (core in nixpkgs) | WARN (adds graph runtime dep) | PASS (MIT core) / **FAIL** (`langgraph-api` Elastic-2.0) | File-based `work_ledger.py` (`#882`) + git worktree isolation + offline thermal/power gates without SDK API-key assumptions | **KEEP** (conditional spike **only** if live durability tests fail `WorkflowExecutor`) | Extract `work_ledger.py` / `eval_integrity.py` as standalone PyPI/flake packages |
| Agent runtime / skills / scheduling | **`OpenClaw`** | WARN (Anthropic OAuth reuse blocked) | **FAIL** (npm/Node.js) | **FAIL** (marked `Insecure` in nixpkgs) | WARN | N/A (rejected by C2) | AppArmor/bwrap containment, independent multi-lane receipts, zero-npm NixOS footprint; severe 2026 CVEs (`CVE-2026-25253`, `CVE-2026-62201`) | **REFERENCE-ONLY** (rejected by C2) | N/A |

### OpenClaw Feature-Parity Diff (`REFERENCE-ONLY` per C2)

| Capability | OpenClaw Reference Pattern | NixOS-Dev-Quick-Deploy Equivalent | Parity Status & Gap |
|---|---|---|---|
| **Agents** | Multi-agent persona/role sessions | `delegate-to-{codex,gemini,local,claude}`, `aq-collab-round`, `role-matrix.md` | **Stronger here** (independent review receipts + worktree isolation); gap: unify 6 loop queues under K1 |
| **Tools** | Plugin tool registry + MCP | `ai-stack/mcp-servers/*`, `lean-ctx`, `aq-tool` (pinned nixpkgs on-demand) | **Stronger here** (no npm, AppArmor/bwrap); gap: add skeptical-prior trust scoring for external MCP tools |
| **Skills** | Skill library + skill marketplace (ClawHub) | `.agent/skills/*/SKILL.md` + `capability-intake` security gate | **Stronger security here** (avoids ClawHub supply-chain attacks); gap: `skill-eval-prune` (frontier item 5) |
| **Scheduling** | Heartbeat / cron agent wakes | Systemd timers (`ai-*`, `aq-*`), `aq-work-resume` (S3) | **Parity via NixOS systemd** (more reliable/declarative); gap: finish S3 boot-resume + single queue |
| **Memory** | Persistent session + vector memory | `AIDB`, `MemoryBroker`, Qdrant, `RESUME.json`, `work_ledger.py` (`#882`) | **Parity**, but `SPLIT_BRAIN` across writers; gap: route all writes through `MemoryBroker` facade (DO-7) |

---

## 4. Phase 1 — Target Architecture PRD (Consolidated 5-Context DDD + Contracts)

### 4.1 Goals & Non-Goals
- **Goals:** (1) Collapse all 9 overlapping decisions and 10 `SPLIT_BRAIN` rows to **1 owner per decision** (overlap = 0, orphan = 0); (2) route 100% of cross-context interactions through versioned `contracts/` enforced by `crates/contract-validator` + `tier0`; (3) codify C1–C5 build-vs-adopt ADRs; (4) establish the §5b upstream-first contribution register and workflow.
- **Non-Goals:** Adding paid/hosted APIs (C1), npm/Node.js (C2), speculative new features, or big-bang rewrites.

### 4.2 Target Bounded Contexts (5 Contexts — Converged with `control-plane-consolidation-20261122/DESIGN.md`)
1. **K1 — Work Orchestration:** Sole owner of task decomposition, dispatch lifecycle, worktree/queue retries, and durable work ledger. *Aggregates:* `TaskRegistry`, `WorkflowExecutor`, `work_ledger` (`#882`), `planning-round`. *Glossary:* Dispatch, Slice, Worktree, Ledger Event, Resume Policy.
2. **K2 — Model Execution:** Sole owner of model/lane routing (`ResolvedRunPlan`), per-model availability/quota state, and inference execution (`Switchboard` executes only; never routes). *Aggregates:* `model-coordinator.json`, `lane-eligibility-registry.json`, `SwitchboardProfile`. *Glossary:* Lane, Model Pool, ResolvedRunPlan, Execution Receipt.
3. **K3 — Trust & Integration:** Sole owner of policy/approval grants, independent review verification (derived from commit-author union, not just `--author-lane`), `aq-greenlight` (`#887`), and protected-branch admission (`aq-land`). *Aggregates:* Schema-2 Review Receipt, Approval Grant, State-Authority Ratchet. *Glossary:* Author Set, Verified Receipt, Greenlight, Admission.
4. **K4 — Host Config & Activation:** Sole owner of declarative NixOS configuration (`options.nix`) and host activation/deploy ledger (`aq-update`; `aq-deploy-current` as thin stage; raw `nrs` aliases fenced). *Aggregates:* Evaluated Flake Closure, Activation Ledger. *Glossary:* Closure, Activation, Generation, Dry-Activate.
5. **K5 — Evidence, Memory & Learning:** Sole owner of QA/health verdicts, **single** remediation boundary, `MemoryBroker` facade (Qdrant as derived index), and learning/eval promotion (`eval_integrity.py` `#886` + `aq-baseline` `#878`). Emits **proposals only** to K1–K4. *Aggregates:* Evidence Event, Memory Fact, Baseline Snapshot, Promotion Verdict. *Glossary:* Proposal, Baseline Cache Key, Holdout, Futility Breaker.

### 4.3 Context Map

```mermaid
flowchart LR
  K1["K1: Work Orchestration\n(Coordinator + TaskRegistry + Ledger)"]
  K2["K2: Model Execution\n(Routing Plan + Switchboard)"]
  K3["K3: Trust & Integration\n(aq-land + Receipts + Contract Validator)"]
  K4["K4: Host Config & Activation\n(Nix Options + aq-update)"]
  K5["K5: Evidence, Memory & Learning\n(MemoryBroker + QA + Eval Integrity)"]

  K1 -->|"ResolvedRunPlan (v1)"| K2
  K2 -->|"ExecutionReceipt (v1)"| K1
  K1 -->|"LandingRequest (v1)"| K3
  K3 -->|"AdmissionVerdict + Receipt (v2)"| K1
  K3 -->|"ActivationRequest (v1)"| K4
  K1 & K2 & K3 & K4 -->|"Immutable Envelope (contracts/events/envelope.py)"| K5
  K5 -.->|"Proposals Only (ACL — never direct mutation)"| K1
  K5 -.->|"Proposals Only (ACL — never direct mutation)"| K4
```

### 4.4 Contract Design & CI Enforcement
- **Schemas & Envelopes:** Versioned request/response contracts under `contracts/`; all cross-context events extend `contracts/events/envelope.py` (`Envelope`, `extra="forbid"`, `event_id` idempotency key, optional HMAC-SHA256 `sig`, `trace_id`/`span_id`).
- **Enforcement (`crates/contract-validator` + `tier0`):**
  1. Extend `crates/contract-validator` (`src/main.rs`, `src/scope_gate.rs`) with a cross-context import boundary checker (mapping context root directories -> forbidding direct internal imports bypassing `contracts/`).
  2. Wire into `scripts/governance/tier0-validation-gate.sh` in **warn mode** first (Phase 2.1), then flip to **fail mode** after wrapping/migration (Phase 2.5).
  3. Enable `check-state-authorities.py --staged-regressions` occurrence ratchet to drive all 10 `SPLIT_BRAIN` rows -> `SINGLE`.
  4. Add explicit CI checks forbidding paid-API-only requirements (C1) and npm/Node.js runtime dependencies (C2).

### 4.5 ADRs to Create (on Phase 1 Approval)
`docs/architecture/adr/` does not exist yet — create on approval:
- `ADR-001-five-bounded-contexts-and-single-owner-ratchet.md`
- `ADR-002-deploy-keep-aq-update-wrap-nh-spike-defer-deploy-rs.md`
- `ADR-003-devshell-keep-flake-reject-devenv.md`
- `ADR-004-routing-keep-switchboard-reject-litellm.md`
- `ADR-005-orchestration-keep-workflow-executor-defer-langgraph.md`
- `ADR-006-runtime-reject-openclaw-reference-only.md`
- `ADR-007-upstream-first-contribution-and-dual-license-clearance.md`

### 4.6 §5b Upstream Contribution Workstream (Verified Repo Reality)
- **Important path correction:** `scripts/upstream/dev` and `scripts/upstream/track` are **executable Bash scripts**, NOT directories (`scripts/upstream/track` stores state in `.upstream/`). Therefore:
  - **Register path:** `.upstream/REGISTER.json` (git-tracked, or `config/upstream-register.json` symlink-free SSOT) — do NOT attempt to create `scripts/upstream/track/REGISTER.json`.
  - **Working clones:** `.upstream/dev/` (git-ignored).
- **Initial mined candidates (from `WORKAROUND-REGISTER.md`, flake overlays, and §3c):**
  1. `crates/contract-validator` — Extraction candidate (standalone Rust crate / flake).
  2. `scripts/ai/lib/eval_integrity.py` + `work_ledger.py` — Extraction candidates (standalone Python stdlib packages).
  3. `nix/modules/services/*` (local AI / MCP / `llama-cpp` hardening modules) — `nixpkgs` module candidates.
  4. Local flake patches/overlays & `nh` spike fixes — Upstream fix candidates.
- **Hard gates:** Owner license clearance (`license_cleared: owner`, mandatory because repo is dual-licensed AGPL-3.0 + Commercial), upstream AI-policy compliance, max 3 open PRs per upstream repo, owner approval before any external PR/issue/publish, plus `aq-qa` check + dashboard panel for carried-patch age (Service Coverage Contract).

### 4.7 Migration & Rollback
- Strict order: **Contracts + validator (warn) -> Wrap behind ACL -> Consolidate 1 decision/slice (`deprecate -> shim -> migrate -> remove`) -> Adopt (`nh` spike behind flag) -> Enforce (validator fail mode) -> Retire deprecated components (owner-approved)**.
- Rollback: every wrapper/shim preserves the legacy code path until its dated sunset; flipping the validator back to warn mode or removing the `nh` spike flag restores prior behavior without data loss.

---

## 5. Owner Decision Sheet (STOP Gate — Approval Required Before Phase 2)

1. **Consolidation Base (Rule 2):** Merge/reconcile this Phase 0–1 draft with Claude's `feat/control-plane-consolidation-prd` (`676d8b301`) into `.agent/PROJECT-ARCHITECTURE-CONSOLIDATION-PRD.md` rather than maintaining two competing plans? *(Recommended: YES)*
2. **Build-vs-Adopt Verdicts (C1–C5):** Confirm `KEEP` for `deploy-rs` (defer to remote `U8`), `devenv`, `LiteLLM`, `LangGraph` (defer unless durability gap proven); `REFERENCE-ONLY` for `OpenClaw` (C2); and bounded `WRAP` spike for `nh` inside `aq-update`? *(Recommended: YES)*
3. **ADR Directory:** Create `docs/architecture/adr/` for `ADR-001`..`ADR-007`? *(Recommended: YES)*
4. **Upstream Register Path & License Policy (§5b):** Place the tracked upstream register at `config/upstream-register.json` (since `scripts/upstream/track` is an executable script, not a directory) and require explicit per-item owner clearance before releasing any AGPL-3.0/Commercial code under MIT/Apache-2.0? *(Recommended: YES)*
5. **Extraction Candidates:** Which bespoke components (if any) do you want queued for standalone extraction: `crates/contract-validator`, `eval_integrity.py` / `work_ledger.py`, or keep internal for now? *(Recommended: keep internal until K1–K5 contracts stabilize, then extract `crates/contract-validator` first)*
6. **Component Retirements (Approval-Gated):** Confirm that deprecating/retiring overlapping loop queues (`aq-loop`/Ralph), duplicate remediators, and raw `nrs` aliases will each be presented for sign-off at their respective cutover slice? *(Recommended: YES)*
