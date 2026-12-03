# gemini — round contribution (recorded from headless dispatch)

_From dispatch `gemini-20261122-221831-wz4lcb` (delegate-to-gemini, plan mode)._

**Outcome:** The 5-context consolidation direction (`K1`–`K5`), adopt-vs-build criteria/verdicts, and zero-new-service external-review convention are sound, but the draft (`1d259d809`) requires revision before freeze due to **three P0 internal contradictions** (K2 vs. A1 routing owner, a duplicate governance registry citing withdrawn `O1`, and conflicting execution orders across §Sequencing, §MVP freeze, D9, and `tracker.json`) plus **three P1 design/eligibility defects**.

*(Review scope note: the prompt's inlined artifact truncated at line 76 mid-row `A2`; lines 65–247 of [DESIGN.md](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md) and [tracker.json](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/tracker.json) were read directly at head `1d259d809` alongside primary repository sources.)*

---

## Assessment by Review Dimension

1. **5-Context Map (`K1`–`K5`) & Aggregate Mapping (`A1`–`A8`):**
   - `K1`–`K5` cleanly map all 10 `SPLIT_BRAIN` ledger rows in [config/system-state-authorities.yaml](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/system-state-authorities.yaml) and align with [canonical-kernel-declaration.md](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/docs/architecture/canonical-kernel-declaration.md).
   - **Defect (P0-1):** `K2` (`DESIGN.md:53`) assigns routing decisions and `ResolvedRunPlan` to `coordinator` (matching owner-adjudicated `routing-model-execution` at [system-state-authorities.yaml:301](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/system-state-authorities.yaml#L301)), but `A1` (`DESIGN.md:75`) and Past-work mapping (`DESIGN.md:153-155`) still carry over the pre-reconciliation census text assigning routing ownership to `switchboard` and demoting `coordinator` to a consumer.

2. **Single-Owner Registry (`config/decision-ownership.json`) & `DO-1`..`DO-7`:**
   - **Defect (P0-2):** Proposing `config/decision-ownership.json` + `check-decision-ownership.py` + a cross-check generator duplicates [system-state-authorities.yaml](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/system-state-authorities.yaml) (`OBJECT_CEILING = 128`, currently 10 rows, [check-state-authorities.py:61](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/scripts/governance/check-state-authorities.py#L61)) and contradicts frozen [single-owner-guards-20261119/DESIGN.md](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/single-owner-guards/.agents/plans/single-owner-guards-20261119/DESIGN.md#L128-L186) ("no new registry"). It also cites withdrawn `O1` (`concern/role/shim_of` in the capability catalog, explicitly withdrawn at line 132 in favor of `config/entry-point-shims.yaml`).
   - **Defect (P1-3):** `DO-5` has no check specification; `DO-2` must explicitly exempt author topic-branch pushes and `aq-review-receipt`'s `review-receipts` orphan-branch push ([aq-review-receipt:262](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/scripts/ai/aq-review-receipt#L262)); `S2` must fix **both** [aq-land:396](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/scripts/ai/aq-land#L396) and [aq-review-receipt:118,181](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/scripts/ai/aq-review-receipt#L118-L181) and define fail-closed handling when commits have only a human git author and no lane `Co-Authored-By` trailer.

3. **Slice Order, MVP Freeze (`S0`–`S4` + `S1b`), & `tracker.json`:**
   - **Defect (P0-3):** §Sequencing (`DESIGN.md:191`) runs `S5` (`aq-update-unified`) second before `S1b`/`S2`–`S4`, whereas §MVP freeze (`DESIGN.md:213`) and `D9` (`DESIGN.md:236`) freeze `S0`–`S4` + `S1b` as integrity MVP and defer `S5` until after the feature freeze exits. `S1b` also duplicates `aq-land-runner.service` from frozen [agent-work-durability-20261119/DESIGN.md](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/agent-work-durability-20261119/DESIGN.md#L76). [tracker.json](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/tracker.json) is out of sync (`D1`–`D8` vs `D1`–`D10`, stale `C1`–`C8` IDs, `S12` MVP-boundary audit placed in `followon`).

4. **Lane Assignments (Rule 17 & Rule 18):**
   - **Defect (P1-2):** `S1` (`Codex implementer; sonnet override; Claude non-author reviewer`) risks Claude self-review; `S2` splits implementation/tests across Codex + Sonnet (violating Rule 17 cost order and tainting both lanes as authors); `S8` defaults to Sonnet without Codex/local first; `S9` (`Codex + sonnet`) names two authors and no reviewer; `S3`/`S5`–`S11` omit explicit non-author reviewers; and `D10` frames local Qwen catch-up as a `reviewer` seat even though `local` has no `reviewer` grant in [lane-eligibility-registry.json:87-112](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/lane-eligibility-registry.json#L87-L112) or [aq-role-route:114](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/scripts/ai/aq-role-route#L114).

5. **Claim-Verification Table Audit (Primary-Source Updates):**
   - Per `DESIGN.md:113` (`VERIFIED` requires a non-claimant lane), Gemini **cannot self-verify** its own web-research rows (`DESIGN.md:117-126`) — those remain `UNVERIFIED` until Codex/Claude verifies primary upstream sources.
   - **Independent updates from primary repository files:**

| Claim in `DESIGN.md` | New Status | Primary Source |
|---|---|---|
| Ten of ten ledger rows are `SPLIT_BRAIN` (`:127`) | **VERIFIED** | [config/system-state-authorities.yaml](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/system-state-authorities.yaml#L48-L509) — all 10 rows are `SPLIT_BRAIN` + `ADJUDICATED` (and all 10 `resolution_deadline` dates expired `2026-10-09`). |
| `aq-land:396` compares declared `Author-lane` (`:128`) | **VERIFIED (+extended)** | [scripts/ai/aq-land:396-403](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/scripts/ai/aq-land#L396-L403); same check also exists in [scripts/ai/aq-review-receipt:118,181](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/scripts/ai/aq-review-receipt#L118-L181). |
| `lib/model_tiering.py` reads `config/model-coordinator.json` (`:18`) | **REFUTED** | [scripts/ai/lib/model_tiering.py:28,38-49](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/scripts/ai/lib/model_tiering.py#L28-L49) — defines `MODEL_COORDINATOR` unused and hardcodes `_LANE_MODEL_KEYS` / `_CLAUDE_MODEL_FOR_COMPLEXITY`. |
| `switchboard.py:461` keeps its own profile catalog (`:18`) | **VERIFIED (path fix)** | Confirmed at [ai-stack/switchboard/switchboard.py:461](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/ai-stack/switchboard/switchboard.py#L461) (`_load_profile_catalog`); note [system-state-authorities.yaml:297](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/system-state-authorities.yaml#L297) still points to stale `ai-stack/mcp-servers/switchboard/switchboard.py`. |
| No `model-coordinator` schema on `main` (`:31`) | **VERIFIED (naming catch)** | Missing on disk, but [config/model-coordinator.json:7](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/model-coordinator.json#L7) has dangling `"$schema": "./schemas/model-coordinator-schema.json"` (hyphen vs. `DESIGN.md:75`'s dot). |
| Capability catalog `concern/role/shim_of` (`O1/R2`) stays entry-point registry (`:90`) | **REFUTED** | [single-owner-guards-20261119/DESIGN.md:132,145,186](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/single-owner-guards/.agents/plans/single-owner-guards-20261119/DESIGN.md#L132-L186) — `O1` was explicitly withdrawn; `R2` uses `config/entry-point-shims.yaml`. |
| `delegation-task-record.schema.json` is an active A2 contract (`:76`) | **REFUTED (inactive/stale)** | [config/schemas/delegation-task-record.schema.json:4,13](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/schemas/delegation-task-record.schema.json#L4-L13) — explicitly `INACTIVE`/unauthorized (M2B not authorized) and `lane` enum omits `gemini` (still lists `antigravity`). |
| `capability-lease.schema.json` is "already enforced piecemeal" (`:83`) | **REFUTED (overstated)** | [config/schemas/capability-lease.schema.json:5](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/schemas/capability-lease.schema.json#L5) — report-only; no evaluator/executor consumes it yet. |

6. **Adopt-vs-Build Verdicts & "Replace, Never Run Both":**
   - Candidate verdicts (`nh` and conditional `LangGraph` as `ADAPT/SPIKE`; `OpenClaw`, `LiteLLM`, `deploy-rs`, `colmena`, `devenv` as `KEEP-CUSTOM/PUSHBACK`) are well-reasoned and properly gated on independent claim verification.
   - **Gap (P2-1):** `S5` puts `nh` "behind a flag first" without defining the flag's sunset / raw `nixos-rebuild` removal cutover, risking a permanent dual engine violating "replace, never run both".

7. **Activation / Dormancy Risk (Rules 15 & 23):**
   - **Defect (P1-1):** Citing inactive/stale schemas (`delegation-task-record.schema.json`, `qa-provider-probe-contract.schema.json` missing `gemini` at [line 13](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/qa-provider-probe-contract.schema.json#L13), report-only `capability-lease.schema.json`), not renewing expiring grants in [lane-eligibility-registry.json](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/lane-eligibility-registry.json#L22) (all 27 expire `2026-11-26`), and failing to tie `DO-*` checks to existing `phase0.py` QA/dashboard coverage create direct dormancy and surprise-expiry risk.

8. **Does It Add Any New Service?**
   - **No new runtime daemon/service** is introduced by the consolidation or external-review cultivation convention (`docs/architecture/external-reviews/` + `aq-collab-round` + 3-line PRD header).
   - **Two guardrails required:** `S1b` must reuse `aq-land-runner.service` from `agent-work-durability-20261119` (no second runner unit), and `S1` must drop `config/decision-ownership.json` + `check-decision-ownership.py` + the cross-check generator (P0-2) so it adds no duplicate governance control plane.

---

## Numbered Findings

1. **[P0] Reconcile `K2` vs. `A1` routing owner and `ResolvedRunPlan` scope (`DESIGN.md:53,62,75,153-155,201`).**
   - `K2` and owner-adjudicated [system-state-authorities.yaml:301](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/system-state-authorities.yaml#L301) give routing decisions + `ResolvedRunPlan` to `coordinator` and generation-only to `switchboard`, while `A1` and Past-work mapping still assign routing ownership to `switchboard` and demote `coordinator` to a consumer. `S3` also omits `ResolvedRunPlan` (contradicting `:62`) and uses `model-coordinator.schema.json` (dot) against [config/model-coordinator.json:7](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/model-coordinator.json#L7)'s `model-coordinator-schema.json` (hyphen).
   - **Required fix:** Update `A1`, Past-work mapping, and `S3` so `coordinator` owns routing/`ResolvedRunPlan` and `switchboard` owns generation; either add `ResolvedRunPlan` to `S3` or explicitly defer it; align the schema filename with `model-coordinator.json:7`.

2. **[P0] Eliminate the duplicate `decision-ownership.json` registry and withdrawn `O1` citation (`DESIGN.md:87-95,198,233`).**
   - Creating `config/decision-ownership.json`, `check-decision-ownership.py`, and a cross-check generator while leaving `DO-3` in `check-state-authorities.py` creates a second governance control plane and contradicts frozen [single-owner-guards-20261119/DESIGN.md:128,132,186](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/single-owner-guards/.agents/plans/single-owner-guards-20261119/DESIGN.md#L128-L186) (which explicitly withdrew `O1` and forbade a new registry).
   - **Required fix:** Flip `D6`'s default to extend [system-state-authorities.yaml](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/system-state-authorities.yaml) (`OBJECT_CEILING = 128`) and its single `check-state-authorities.py --staged-regressions` checker (adding an optional rule/scope discriminator if needed for read/decision guards like `DO-1`/`DO-4`/`DO-6`). Replace the withdrawn `O1` reference with `config/entry-point-shims.yaml` (`R2`).

3. **[P0] Resolve conflicting execution orders across §Sequencing, §MVP freeze, `D9`, `S1b`, and `tracker.json` (`DESIGN.md:191,199,210,213,236`; `tracker.json:19-32`).**
   - §Sequencing runs `S5` (`aq-update-unified`) right after `S1`, while §MVP freeze and `D9` defer `S5` past MVP and past the feature freeze; `S1b` re-specifies a durable land runner already designed in `agent-work-durability-20261119`; `tracker.json` drifts on `D1`–`D8`, `C1`–`C8`, and `S12` phase.
   - **Required fix:** Unify on one explicit sequence (clearly stating whether `S5` is before or after `S1b`–`S4` under the feature freeze), scope `S1b` to verify/wire `agent-work-durability`'s `aq-land-runner.service` + Dependabot `@dependabot recreate` path, move `S12` into the MVP exit gate (or explicitly exclude it from MVP declaration per `mvp-delivery-sop`), and sync `tracker.json` (`D1`–`D10`, `K1`–`K5`/`A1`–`A8`).

4. **[P1] Fix dormant/stale contract references and Service Coverage / expiry risks (`DESIGN.md:76,81,83,202`).**
   - `delegation-task-record.schema.json` is explicitly `INACTIVE`/unauthorized and omits `gemini`; `qa-provider-probe-contract.schema.json:13` omits `gemini`; `capability-lease.schema.json:5` is report-only; all 27 grants in [lane-eligibility-registry.json](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/lane-eligibility-registry.json) expire `2026-11-26`.
   - **Required fix:** Base `A2` on active [agent-dispatch-envelope.schema.json](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/schemas/agent-dispatch-envelope.schema.json#L17) (which includes `gemini`) or explicitly gate M2B authorization + enum update in `S4`; add `gemini` to `qa-provider-probe-contract.schema.json` in `S6`; correct `A9`'s enforcement claim; note `lane-eligibility-registry.json` renewal before `2026-11-26`; and map `S1`–`S4` checks to existing `phase0.py` QA + dashboard surfaces (Service Coverage Contract).

5. **[P1] Fix Rule 17/18 lane assignment, self-review, and eligibility conflicts (`DESIGN.md:197-210,237`).**
   - `S1` risks Claude self-review; `S2` uses Sonnet for tests alongside Codex (cost-order breach + taints both lanes as authors); `S8` skips Codex/local; `S9` assigns two authors and no reviewer; `S3`/`S5`–`S11` omit reviewers; `D10` assigns `local` a `reviewer` catch-up seat despite `local` lacking `reviewer` eligibility.
   - **Required fix:** Assign one cheapest-eligible author lane per slice (Codex/local first, explicit rationale if Sonnet) plus an explicit disjoint reviewer lane; classify `local` catch-up as `architect`/advisory, not `reviewer`.

6. **[P1] Tighten `DO-1`, `DO-2`, `DO-5`, and `S2` commit-author derivation specs (`DESIGN.md:75-78,91-94,200`).**
   - `DO-5` has no check definition (receipt-minting ownership is already in `single-owner-guards` `R1`; review independence is a runtime/CI admission check in `aq-review-receipt` + `aq-land`).
   - `DO-2` must allow normal topic-branch pushes and `aq-review-receipt`'s `review-receipts` push.
   - `S2` must update **both** `aq-land:396` and `aq-review-receipt:118,181`, preserve backward-compatible verification for existing schema-2 receipts, and fail closed when commits lack lane-identifiable trailers (e.g., git author = human owner `hyperd` -> union with declared `--author-lane`, never empty-set pass).
   - `DO-1` alone will not stop hardcoded model dicts like [model_tiering.py:38-49](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/scripts/ai/lib/model_tiering.py#L38-L49) or [aq-role-route:84-105](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/scripts/ai/aq-role-route#L84-L105) — require the contract test to verify all consumer model/lane keys against `model-coordinator.json`.

7. **[P2] Bound the `nh` behind-a-flag window and clarify EUPL-1.2 scope (`DESIGN.md:107,203,229`).**
   - Add an explicit sunset/removal criterion for the `nh` spike flag in `S5` (either cut over and retire raw `nixos-rebuild`/`home-manager switch` calls inside `aq-update` or remove the flag) to uphold "replace, never run both" and Rule 23. Note in `D2` that invoking an unmodified `nh` binary from nixpkgs differs legally from linking/modifying EUPL-1.2 code.

8. **[P2] Apply the primary-source claim-verification updates above (`DESIGN.md:18,31,115-130`).**
   - Upgrade the `SPLIT_BRAIN` row to `VERIFIED`, refute the `model_tiering.py` read claim, fix the stale `switchboard.py` path, and keep all Gemini-originated external CVE/OAuth/version rows `UNVERIFIED` until Codex/Claude checks primary upstream sources.

9. **[P3] Keep `D8` provisional and do not bundle unrevised `experience-capture` as frozen in `S1` (`DESIGN.md:198,235`).**
   - Mark `D8`'s default remediator provisional pending `S6` measurement. Since `experience-capture-20261119` carries two open `REVISE` verdicts ([COORDINATION.md:26](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/outputs/external-review-20261122/COORDINATION.md#L26)), either land it explicitly tagged `DRAFT (REVISE open)` in `S1` or defer landing its PRD until revised ahead of `S10`.

---

Reviewer: `Simurg@gemini/Gemini 4`
Disposition: `REVISE`
