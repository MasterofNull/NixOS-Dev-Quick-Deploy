# Program Progress Plan Tracker Audit — 2026-12-24

**Scope:** All 49 plans in `.agents/plans/*/tracker.json` on `main` (48% rollup) audited against both `main` (`832e8d46c`) and `.agents/delegation/worktrees/live-test-all` (`0d22aacab` + 206 working-tree changes, 48 plans, 49% rollup), plus open PRs `#1013`, `#1015`, `#1021`, `#999`, `#998`, `#996`.

**Anti-Gaming Compliance (Rule 19 & Rule 20):** No `tracker.json` was edited, no status was hand-typed, and no files were archived during this read-only audit. Every classification below is grounded in live `aq-pm-tracker --all-json` projections, `git ls-files`, existing `scripts/testing/test-*` paths, and open PR diffs.

---

## 1. Executive Summary & Systemic Root Cause

| Metric | `main` | `live-test-all` | Notes |
|---|---:|---:|---|
| Tracked plans (`tracker.json`) | **49** | **48** | `public-factory-domain-packs` & `sota-20-layer-factory` are untracked on `main`; `ouros-sota-bringup-20261223` (58%) exists only in `live-test-all` |
| Program rollup | **48%** | **49%** | 0 of 49 plans currently project 100% |
| **Bucket A** — Already Built on `main` | **17** | — | Code & tests exist; capped at `BUILT` (80%) or `IN-PROGRESS` (60%) by missing `detection.wired_caller`, `detection.tests`, and/or owner acceptance |
| **Bucket B** — Superseded / Obsolete | **16** | — | Retire via `mv` to `.agents/archive/20261224-retired-plans/` (Rule 12) |
| **Bucket C** — Landed in `live-test-all` / Open PRs | **5** *(+1 LTA-only)* | — | Completes on merge of `#1013/#1015/#1021/#999/#998/#996` + `live-test-all` + accurate `tracker.json` pointers |
| **Bucket D** — Genuinely Unbuilt High-ROI | **11** | — | Real remaining SOTA capabilities not yet built; pair with upstream/prior-art tools |
| **Total (`main` plans)** | **49** | — | 17 + 16 + 5 + 11 = 49 (100% coverage) |

### Why 0 of 49 Plans Project 100% Today (3 Mechanical Bottlenecks in `aq-pm-tracker`)
1. **P0.9 Activation Cap (`BUILT` 80% — 134 items across 21 plans):** `scripts/ai/aq-pm-tracker` (`_cap_unactivated`) caps any `SHIPPED` item at `BUILT (80%)` unless it has **both** an activation signal (`systemd_unit`, `command`, signed grant, or `detection.wired_caller {file, pattern}`) **and** `detection.tests` (existing repo paths). Inventory trackers (`aqos-services-inventory`, `aqos-capabilities-inventory`, `aqos-tools-inventory`) already have `systemd_unit`/`command` + `accepted`, and are missing **only** `detection.tests`.
2. **Unrecorded Owner Acceptance (`IN-PROGRESS` 60% — 135 items across 23 plans):** When `commit_match` matches landed commits on `main`, `project_item()` caps the item at `IN-PROGRESS (60%)` until `acceptance.status == "accepted"` (via `aq-approve` / `--record-acceptance`) AND P0.9 `wired_caller` + `tests` are present. Plans like `agent-auth`, `aq-decide`, `delivery-loop-simplification`, and `durable-proactive-mesh` have 100% of their slices committed on `main` yet sit flat at 60%.
3. **Untrusted-Author Hold (`UNVERIFIED` 40% — 5 items across 3 plans):** `aqos-requirements-inventory` (`req-foundation-c`, `req-track-s`, `req-herdr`), `capability-integration` (`ci-2`), and `ecc-parity-integration` (`gate-a`) rely solely on PRs `#542–#632` listed in `config/pm-tracker-untrusted-provenance.json` and require an independent review receipt or later trusted commit to clear.

---

## 2. Master 49-Plan Classification Table

| # | Plan ID | `main` % | `lta` % | Item Statuses (`main`) | Bucket | Summary / Action |
|---:|---|---:|---:|---|:---:|---|
| 1 | `aqos-services-inventory` | 80% | 80% | BUILT:23 | **A** | All 23 have `systemd_unit` + `accepted`; add `detection.tests` |
| 2 | `aqos-capabilities-inventory` | 77% | 77% | BUILT:8 IN-PROG:1 | **A** | All 9 have `command` + `accepted`; add `detection.tests` + verify `aq-capabilities` |
| 3 | `aqos-tools-inventory` | 69% | 69% | BUILT:13 NOT-START:2 | **A** | 13 have `command` + `accepted`; add `detection.tests`; drop retired `antigravity` & `rtk` |
| 4 | `coordination-safety-worktree-isolation` | 80% | 80% | BUILT:4 | **A** | 4/4 landed & accepted; add `wired_caller` + `tests` |
| 5 | `factory-gate-templates` | 80% | 80% | BUILT:7 | **A** | 7/7 landed & accepted; add `wired_caller` + `tests` |
| 6 | `local-context-supply-chain` | 80% | 80% | BUILT:3 | **A** | 3/3 landed & accepted; add `wired_caller` + `tests` |
| 7 | `portfolio-classification` | 80% | 80% | BUILT:3 | **A** | 3/3 landed & accepted; add `wired_caller` + `tests` |
| 8 | `capability-integration` | 76% | 76% | BUILT:9 UNVERIF:1 | **A** | 9/10 built; add `wired_caller` + `tests` + clear `ci-2` untrusted hold |
| 9 | `approval-control-plane` | 73% | 73% | BUILT:9 DESIGNED:1 | **A** | P0–P4 + UI built & accepted; add `wired_caller` + `tests`; `harden` owner-gated |
| 10 | `factory-shared-toolchain` | 70% | 70% | BUILT:3 IN-PROG:2 | **A** | `aq-tool` + manifest built; add `wired_caller` (`st1`) + `tests` (all 5) |
| 11 | `ecc-parity-integration` | 70% | 70% | BUILT:5 IN-PROG:2 UNVERIF:1 | **A** | 8/8 commits landed; add `wired_caller` + `tests` + clear `gate-a` hold |
| 12 | `network-profile-interoperability` | 66% | 66% | BUILT:4 DESIGNED:1 | **A** | N0–N2 built & accepted; add `wired_caller` + `tests`; `n3` is owner 2-net canary |
| 13 | `agent-auth` | 60% | 60% | IN-PROG:11 | **A** | All 11 slices (`AUTH-S0..S10`) landed on `main`; add `wired_caller` + `tests` + acceptance |
| 14 | `aq-decide` | 60% | 60% | IN-PROG:11 | **A** | All 11 slices (`DEC-S0..S10`) landed on `main`; add `wired_caller` + `tests` + acceptance |
| 15 | `delivery-loop-simplification` | 60% | 60% | IN-PROG:5 | **A** | All 5 slices (`S1..S5`) landed (`aq-land`, `aq-update`); add `wired_caller` + `tests` + acceptance |
| 16 | `durable-proactive-mesh` | 60% | 60% | IN-PROG:6 | **A** | All 6 slices (`dp-0..dp-5`) landed (`aq-triage`/`durable`/`oncalld`); add `wired_caller` + `tests` + acceptance |
| 17 | `aqos-requirements-inventory` | 62% | 62% | BUILT:9 UNVERIF:3 IN-PROG:2 FROZEN:2 | **A** | Program rollup; add `wired_caller` + `tests` on 9 `BUILT`, clear 3 `UNVERIFIED` holds |
| 18 | `approval-inbox-20261002` | 80% | 80% | BUILT:3 | **B** | Superseded by `approval-control-plane` & current CLI owner-act SOP (no inbox command) |
| 19 | `prsi-rsi-merge-20261002` | 80% | 80% | BUILT:7 | **B** | Completed Oct 2026 Ralph PRSI→RSI migration; historical |
| 20 | `rsi-takeover-20261002` | 80% | 80% | BUILT:4 | **B** | Completed Oct 2026 backlog recovery; PRD already archived in `live-test-all` |
| 21 | `maintenance-ci-repair` | 60% | 60% | IN-PROG:1 | **B** | Resolved Nov 2026 `sweep-lanes` bugfix; PRD already archived in `live-test-all` |
| 22 | `health-alert-recovery-20261113` | 10% | 10% | DESIGNED:1 | **B** | Superseded by `aq-alert-to-drop` + `oncalld` TTL + rebuild grace in `ouros-sota-bringup-20261223` |
| 23 | `rebuild-enablement-20261119` | 5% | 5% | DESIGNED:1 NOT-START:1 | **B** | Point-in-time Nov 19 rebuild toggle checklist; superseded by NixOS 26.11 / Linux 7.4 bringup |
| 24 | `next-rebuild-switch-mvp-20261206` | 46% | 46% | IN-PROG:16 DESIGNED:6 | **B** | Point-in-time Dec 6–15 switch list (PRs `#947–#982` merged); remaining 6 absorbed by Waves 1–20 & Ouros bringup |
| 25 | `persona-p3-collapse-20261113` | 10% | 10% | DESIGNED:3 | **B** | `.agent/memory/facts/` exists; superseded by bi-temporal MemoryBroker + chronological facts |
| 26 | `sota-dashboard-cockpit-revamp` | 10% | 10% | DESIGNED:3 | **B** | Superseded by `ouros-sota-bringup-20261223` Slices 2–3 (`aistack_actions.py`, WS/SSE, Tempo waterfall, `ouros-vet`) |
| 27 | `sota-intelligence-intake-mesh` | 20% | 20% | DESIGNED:4 IN-PROG:1 | **B** | Superseded by `frontier-evidence-intake` + Wave 4A `aq-research` v2 (157 sources + 4 APIs) |
| 28 | `frontier-adoption-20261118` | 31% | 31% | DESIGNED:8 IN-PROG:6 | **B** | Nov 18 batch absorbed into `sota-20-layer-factory` & `ouros-sota-bringup-20261223` |
| 29 | `sota-factory-parity-20261112` | 0% | 0% | NOT-START:4 | **B** | Nov 12 early sketch (0 commits); superseded by `sota-20-layer-factory` |
| 30 | `frugal-sota-leadership-20261113` | 29% | 29% | FROZEN:7 IN-PROG:2 | **B** | Concrete slices (`aq-context-packet`, `aq-scoreboard`) landed; F3–F5 superseded by `sota-20-layer-factory` & `public-factory-domain-packs` |
| 31 | `rsi-landing-failure-intake` | 10% | 10% | DESIGNED:2 | **B** | Superseded by PR `#990/#991` (`aq-land` RSI auto-emitters on `main`) + `aq-alert-to-drop` |
| 32 | `system-integrity-recovery` | 51% | 51% | IN-PROG:26 DESIGNED:6 | **B** | Oct 28 post-incident recovery (26/32 landed); remaining ongoing hygiene moved to `ouros-sota-bringup-20261223` & `flake-cve-autofix.yml` |
| 33 | `sota-rounding` | 35% | 35% | IN-PROG:15 DESIGNED:15 FROZEN:1 | **B** | Oct 14 catch-all; active items landed/superseded by Waves 1–20 + Ouros bringup; REA permanently blocked on Linux (macOS/Hopper-only) |
| 34 | `aqos-installer-experience` | 80% | 80% | BUILT:11 | **C** | 11/11 `BUILT` on `main`; completed by PR `#1013` (ISO-2 Calamares), PR `#1015` (unified `ai-dev`), & `live-test-all` first-boot |
| 35 | `sota-20-layer-factory` | 20% | MISSING | FROZEN:12 | **C** | Untracked on `main`; Waves 1–15 landed in `#995`, remainder in `#996/#998/#999/#1021` + `live-test-all` (`aq-bwrap-sandbox`, OPA, MCP pin, LiteLLM) |
| 36 | `frontier-evidence-intake` | 68% | 68% | BUILT:7 IN-PROG:2 NOT-START:1 | **C** | `fa-1..5` built on `main`; `live-test-all` completes Wave 4A (`aq-research` v2), eval baseline, & `aq-bwrap-sandbox` (`fe-8`) |
| 37 | `herdr-agent-operations` | 44% | 44% | BUILT:2 IN-PROG:1 NOT-START:2 | **C** | `h0–h2` on `main`; `live-test-all` + PR `#999` (`aq-kirocrew`, `aq-agent-panel`, Quickshell HUD, `aq-bwrap-sandbox`) complete `h3–h4` |
| 38 | `factory-hook-composition-20261112` | 2% | 2% | DESIGNED:1 NOT-START:5 | **C** | `live-test-all` merges `pr-1007`/`pr-1007-v2` (Claude/Gemini SessionStart hook parity + repo-boundary guard) + `check-consumer-sync.sh` |
| 39 | `public-factory-domain-packs` | 0% | MISSING | NOT-START:7 | **D** | Untracked on `main`; genuinely unbuilt 7-pack community/reciprocity roadmap (DP1–DP7) |
| 40 | `aqos-foundation-c` | 41% | 41% | IN-PROG:6 DESIGNED:1 NOT-START:2 | **D** | Primitives built; `c2sci-activate`, `c6-activate` (SOPS/A1 keys), & `c4` (network confinement) unbuilt |
| 41 | `agent-work-durability-20261119` | 40% | 40% | IN-PROG:6 DESIGNED:4 | **D** | `s0b-retention`, `s3-boot-resume` (`aq-work-resume`), `s6-coordinator-state`, `s7-coordinator-reconcile` unbuilt |
| 42 | `software-dev-factory-rollout` | 33% | 33% | IN-PROG:5 DESIGNED:6 | **D** | `k7` (Mendocino retrofit E2E), `k8` (merge-file update/rollback), `k9–k12` (parity engine, optional layers) unbuilt |
| 43 | `greenlight-gating-20261119` | 30% | 30% | IN-PROG:2 DESIGNED:3 | **D** | `g0-merge-freshness`, `g3-land-modes` (`series\|flood`), `g4-local-ci-parity` unbuilt |
| 44 | `agentic-routing` | 22% | 22% | IN-PROG:2 DESIGNED:6 | **D** | `s2` (risk/complexity classifier + multi-review), `s3`, `p-profiles`, `p-modality`, `p-enforce`, `p-integration` unbuilt |
| 45 | `athena-patterns-20261127` | 22% | 22% | IN-PROG:1 DESIGNED:3 | **D** | `A1` landed; `A2` (topic-drift memory nudge), `A3` (dual-threshold loop budget), `A4` (live enforce) unbuilt |
| 46 | `experience-capture-20261119` | 15% | 15% | IN-PROG:1 FROZEN:1 DESIGNED:10 | **D** | `EC-C1/C2` (per-model/role/version capture & receipt join), `EC-M3`, `EC-P1..P8` (calibrated ranking) unbuilt |
| 47 | `control-plane-consolidation-20261122` | 15% | 15% | IN-PROG:2 DESIGNED:18 | **D** | `S4` (per-model availability API — Rule 18!), `S2/S1b` (sole `aq-land-queue`), `S3` (routing owner), `S7`, `S11` unbuilt |
| 48 | `learning-attribution` | 12% | 12% | FROZEN:1 DESIGNED:3 | **D** | `LA-2` (explicit attribution), `LA-3` (gate learning sinks against poisoned outputs), `LA-4` unbuilt |
| 49 | `security-advisory-catalog-20261209` | 10% | 10% | DESIGNED:4 | **D** | `SAC-S1..S4` (advisory records, OSV/NVD sweeper, `/durable/sweeper` UI, reconcile/revoke) unbuilt |
| *50* | *`ouros-sota-bringup-20261223` (LTA only)* | *MISSING* | *58%* | *IN-PROG:12 (LTA)* | **C** | *All 12 slices implemented & tested in `live-test-all`; needs commit/merge + owner acceptance to hit 100%* |

---

## 3. Bucket A — Already Built on `main` (17 Plans)

Every plan below has working code and tests on `main`. None requires speculative new features — only accurate `detection.wired_caller`, `detection.tests`, and (for `IN-PROGRESS` 60% plans) owner acceptance via `aq-pm-tracker --request-acceptance` / `--record-acceptance`.

| Plan ID | Current | Missing Fields in `tracker.json` | Verified Existing Tests / Live Callers on `main` |
|---|---:|---|---|
| `aqos-services-inventory` | 80% | `detection.tests` on all 23 items (`systemd_unit` already present) | `scripts/testing/test-ai-service-health-monitoring.py`, `scripts/testing/harness_qa/phases/phase*.py` |
| `aqos-capabilities-inventory` | 77% | `detection.tests` on all 9 items (`command` already present); verify `cap-discovery-engine` exit | `scripts/testing/test-agent-skill-aidb-docs-lookup.py`, `scripts/testing/test-agentic-workflow-parity.py`, `scripts/testing/test-agent-skill-creator-hardening.py` |
| `aqos-tools-inventory` | 69% | `detection.tests` on 13 `BUILT` items; remove/retire `tool-delegate-antigravity` (retired lane) & `tool-rtk` (superseded by `lean-ctx`) | `scripts/testing/test-aq-delegate-lanes.py`, `scripts/testing/test-aq-loop-review-repair-guard.py`, `scripts/testing/test-pm-tracker-activation-cap.py` |
| `coordination-safety-worktree-isolation` | 80% | `detection.wired_caller` + `detection.tests` on all 4 items | `scripts/testing/test-aq-worktree-reap.py`, `scripts/testing/test-phase0-worktree-state.py`, `scripts/testing/test-multi-agent-coordination.py` |
| `factory-gate-templates` | 80% | `detection.wired_caller` + `detection.tests` on all 7 items | `scripts/testing/test-factory-gate-install.py`, `scripts/testing/test-factory-gate-readiness.py`, `scripts/testing/test-factory-gate-capability-manifest.py` |
| `local-context-supply-chain` | 80% | `detection.wired_caller` + `detection.tests` on all 3 items | `scripts/testing/test-context-assembler.py`, `scripts/testing/test-read-file-gate.py`, `scripts/testing/test-delegate-local-context-packet.py` |
| `portfolio-classification` | 80% | `detection.wired_caller` + `detection.tests` on all 3 items | `scripts/testing/test-pm-tracker-acceptance-authority.py`, `scripts/testing/test-pm-tracker-activation-cap.py`, `scripts/testing/test-pm-tracker-owner-acceptance.py` |
| `capability-integration` | 76% | `detection.wired_caller` + `detection.tests` on all 10 items + independent review receipt to clear `ci-2` untrusted hold | `scripts/testing/test-aq-usage-logging.py`, `scripts/testing/test-autonomous-capability-discovery.sh`, `scripts/testing/test-ai-capability-implementation-backlog.py` |
| `approval-control-plane` | 73% | `detection.wired_caller` + `detection.tests` on 9 `BUILT` items (`prd`, `designs`, `p0..p4`, `p1b`, `deploy-ui`); keep `harden` owner-gated | `scripts/testing/test-approval-request.py`, `scripts/testing/test-approval-recovery.py`, `scripts/testing/test-approval-runbook-engine.py`, `scripts/testing/test-aq-approve-inbox.py` |
| `factory-shared-toolchain` | 70% | `detection.wired_caller` on `st1-installer-contract` + `detection.tests` on all 5 items | `scripts/testing/test-aq-tool.py`, `scripts/testing/test-factory-gate-capability-manifest.py` |
| `ecc-parity-integration` | 70% | `detection.wired_caller` + `detection.tests` on all 8 items + clear `gate-a` untrusted hold + acceptance for `p0-d`/`p2` | `scripts/testing/test-ecc-diagnostics.py`, `scripts/testing/test-ecc-p2-cd-pack-service-coverage.py`, `scripts/testing/test-capability-gap-integration.py` |
| `network-profile-interoperability` | 66% | `detection.wired_caller` + `detection.tests` on `n0`, `n1`, `n2`, `n2-gate`; keep `n3` (two-network canary) owner-gated | Wire to NixOS network module caller (`nix/modules/core/network.nix`) + add/link unit test |
| `agent-auth` | 60% | `detection.wired_caller` + `detection.tests` + owner acceptance on all 11 slices (`AUTH-S0..S10`) | `scripts/testing/test-agent-auth-s5.py`, `scripts/testing/test-agent-auth-s7-s9.py`, `scripts/testing/test-agent-auth-s10.py`, `scripts/testing/test-agent-action-policy.py` |
| `aq-decide` | 60% | `detection.wired_caller` + `detection.tests` + owner acceptance on all 11 slices (`DEC-S0..S10`) | `scripts/ai/aq-decide`, `scripts/testing/test-aq-decide-s5-s6.py`, `scripts/testing/test-aq-decide-s7.py`, `scripts/testing/test-aq-decide-s8.py` |
| `delivery-loop-simplification` | 60% | `detection.wired_caller` + `detection.tests` + owner acceptance on all 5 slices (`S1..S5`) | `scripts/ai/aq-land`, `scripts/maintenance/aq-update`, `scripts/testing/test-aq-land-claim.py`, `scripts/testing/test-aq-land-outcome.py`, `scripts/testing/test-aq-land-pre-review-gate.py` |
| `durable-proactive-mesh` | 60% | `detection.wired_caller` + `detection.tests` + owner acceptance on all 6 slices (`dp-0..dp-5`) | `scripts/ai/aq-triage`, `scripts/ai/aq-durable`, `scripts/ai/aq-oncalld`, `scripts/testing/test-aq-triage.py`, `scripts/testing/test-aq-durable.py`, `scripts/testing/test-aq-oncalld.py` |
| `aqos-requirements-inventory` | 62% | `detection.wired_caller` + `detection.tests` on 9 `BUILT` items; clear 3 `UNVERIFIED` holds (`req-foundation-c`, `req-track-s`, `req-herdr`); re-scope `req-product-d/e` | Program-level rollup referencing `aqos-foundation-c`, `approval-control-plane`, `sota-20-layer-factory`, `herdr-agent-operations` |

---

## 4. Bucket B — Superseded / Obsolete (16 Plans — Retire via `mv`)

Archive via Rule 12 (`mv` — never `rm`) into `.agents/archive/20261224-retired-plans/`:

1. **`approval-inbox-20261002`** (80%) — Oct 2026 SOP superseded by `approval-control-plane` (P0–P4) and the current CLI owner-act rule (no inbox/queue/approval command per `recursive-self-improvement-sop`).
2. **`prsi-rsi-merge-20261002`** (80%) — Completed Oct 2026 historical migration consolidating Ralph PRSI routes into RSI.
3. **`rsi-takeover-20261002`** (80%) — Completed Oct 2026 one-off RSI backlog recovery (`PROJECT-RSI-TAKEOVER-20261002-PRD.md` already archived in `live-test-all`).
4. **`maintenance-ci-repair`** (60%) — Resolved Nov 2026 `sweep-lanes` exit-capture bugfix (`PROJECT-MAINTENANCE-CI-REPAIR-PRD.md` already archived in `live-test-all`).
5. **`health-alert-recovery-20261113`** (10%) — Single-slice Nov 2026 alert retirement design superseded by closed-loop `aq-alert-to-drop` + `oncalld` TTL + rebuild grace window in `ouros-sota-bringup-20261223`.
6. **`rebuild-enablement-20261119`** (5%) — Point-in-time Nov 19 rebuild checklist superseded by December NixOS 26.11 / Linux 7.4 bringup.
7. **`next-rebuild-switch-mvp-20261206`** (46%) — Point-in-time Dec 6–15 rebuild tracking list (PRs `#947–#982` all merged; remaining 6 items resolved/absorbed by Waves 1–20 and `ouros-sota-bringup-20261223`).
8. **`persona-p3-collapse-20261113`** (10%) — `.agent/memory/facts/` already exists on `main`; memory layer superseded by bi-temporal MemoryBroker + chronological facts in `ouros-sota-bringup-20261223`.
9. **`sota-dashboard-cockpit-revamp`** (10%) — Oct 2026 3-item revamp superseded by `ouros-sota-bringup-20261223` Consolidation Slices 2–3 (`aistack_actions.py` split, WS/SSE live topology, Tempo span waterfall, 11-tab Playwright `ouros-vet`, CodeQL `#3143–#3145`).
10. **`sota-intelligence-intake-mesh`** (20%) — Oct 2026 research ingestion plan superseded by `frontier-evidence-intake` + Wave 4A `aq-research` v2 (157 sources + 4 live APIs + `test-aq-research-v2.py`).
11. **`frontier-adoption-20261118`** (31%) — Nov 18 point-in-time 14-item batch whose viable work was absorbed into `sota-20-layer-factory` and `ouros-sota-bringup-20261223`.
12. **`sota-factory-parity-20261112`** (0%) — Nov 12 early 4-item sketch with 0 commits; completely superseded by `sota-20-layer-factory`.
13. **`frugal-sota-leadership-20261113`** (29%) — Concrete slices (`aq-context-packet`, `aq-scoreboard`, test-pollution guard) already landed on `main`; deferred F3–F5 vision superseded by `sota-20-layer-factory` and `public-factory-domain-packs`.
14. **`rsi-landing-failure-intake`** (10%) — Dec 3 2-item plan superseded by PR `#990/#991` (`aq-land` auto-RSI failure emitters already merged on `main`) + `aq-alert-to-drop`.
15. **`system-integrity-recovery`** (51%) — Oct 28 post-incident recovery program (26/32 items landed on `main`); remaining continuous hygiene (dormant features, security updates) is now governed by `ouros-sota-bringup-20261223` and `.github/workflows/flake-cve-autofix.yml`.
16. **`sota-rounding`** (35%) — Oct 14 31-item catch-all; active items (`aq-confine`, `oncalld`, hooks, `ai-frontier-scan.timer`, `review-disposition` CI, `aq-mcp-conformance`) landed or superseded by Waves 1–20 + Ouros bringup; REA is permanently blocked on Linux (upstream `@morluto/rea` is macOS/Hopper-only).

**Proposed archive command (execute only after owner approval / dedicated cleanup slice):**
```bash
mkdir -p .agents/archive/20261224-retired-plans
for p in \
  approval-inbox-20261002 prsi-rsi-merge-20261002 rsi-takeover-20261002 \
  maintenance-ci-repair health-alert-recovery-20261113 rebuild-enablement-20261119 \
  next-rebuild-switch-mvp-20261206 persona-p3-collapse-20261113 \
  sota-dashboard-cockpit-revamp sota-intelligence-intake-mesh \
  frontier-adoption-20261118 sota-factory-parity-20261112 \
  frugal-sota-leadership-20261113 rsi-landing-failure-intake \
  system-integrity-recovery sota-rounding; do
  mv ".agents/plans/$p" ".agents/archive/20261224-retired-plans/$p"
done
```

---

## 5. Bucket C — Implemented in `live-test-all` or Open PRs (5 Plans + 1 LTA-Only)

| Plan ID | Current (`main` / `lta`) | Covering PRs / `live-test-all` Deliverables | Required `tracker.json` Updates on Merge |
|---|---:|---|---|
| `aqos-installer-experience` | 80% / 80% | **PR `#1013`** (`nix/iso/aqos-cosmic-iso.nix`, `test-aqos-cosmic-iso-installer.sh`), **PR `#1015`** (unified `ai-dev.nix`, `base.nix`, `flatpak-profiles.nix`), **`live-test-all`** (`aqos-first-boot.nix`, `nixos-quick-deploy.sh`, `test-quick-deploy-fresh-bootstrap.sh`) | Add `detection.wired_caller` + `detection.tests` (`test-aqos-install-plan-schema.py`, `test-aqos-cosmic-iso-installer.sh`, `test-quick-deploy-fresh-bootstrap.sh`) across all 11 items |
| `sota-20-layer-factory` | 20% / MISSING | **PR `#995`** (already on `main`: `factory/factory.yaml`, `contracts/`, `crates/contract-validator`, `config/semgrep/aq-os-taint.yaml`, `config/.ratchet-baseline.json`, `aq-skip-check`, `aq-halt`, `aq-context-packet`, `tests/calibration/`, `factory_scorecard.py`), **PR `#996`** (CodeQL/Semgrep guards), **PR `#998`** (Wave 17 Active Defense), **PR `#999`** (KiroCrew), **PR `#1021`** (`aq-live-oracle`, `aq-yield-report`), **`live-test-all`** (`aq-bwrap-sandbox`, OPA gates, MCP schema pinning, LiteLLM `:4000`) | Track `tracker.json` in git, replace stale `blocker_note`s with real `commit_match` + `wired_caller` + `tests` (`test-aq-skip-check-and-context-quotas.py`, `test-ratchet-and-calibration.py`, `test-codeql-input-validation.py`, `test-aq-live-oracle-and-yield.py`, `test-wave4c-security.py`) |
| `frontier-evidence-intake` | 68% / 68% | `fa-1..5` on `main`; **`live-test-all`** Wave 4A (`scripts/ai/aq-research` v2 + `sources.yaml` + `test-aq-research-v2.py`), `run-eval-baseline.py`, and Wave 4C `aq-bwrap-sandbox` (`test-wave4c-security.py`, covering `fe-8-landlock-egress`) | Add `wired_caller` + `tests` (`test-frontier-backlog.py`, `test-frontier-context.py`, `test-check-frontier-fold.py`, `test-aq-research-v2.py`, `test-wave4c-security.py`) |
| `herdr-agent-operations` | 44% / 44% | `h0–h2` on `main` (`aq-herdr`, `test-herdr-h1-contract.py`, `test-agent-ops-projection.py`); **PR `#999`** (`aq-kirocrew`) + **`live-test-all`** (`aq-agent-panel`, `test-aq-agent-panel.py`, Quickshell HUD, `aq-bwrap-sandbox`) | Wire `h0–h4` to landed panel/HUD/sandbox callers and tests |
| `factory-hook-composition-20261112` | 2% / 2% | **`live-test-all`** (`pr-1007` / `pr-1007-v2`: Claude & Gemini `SessionStart` hook parity, repo-boundary guard, `--format gemini` JSON; `check-consumer-sync.sh`, `aq-guard-fast`, `check-active-wiring.sh`) | Revise tracker scope from bespoke 6-slice hook-manager cache to the landed hook-parity + tier0 guard implementation and link its tests |
| *`ouros-sota-bringup-20261223`* *(LTA only)* | *MISSING / 58%* | **`live-test-all`** (all 12 slices built & tested: `ouros-vet`, `vet-hud-buttons.py`, `test-litellm-routing.py`, `test-aq-research-v2.py`, `test-mcp-pin-gate.py`, `test-wave4c-security.py`, `test-wave4d-frontier.py`, `test-alert-to-drop.py`, `test-a2a-and-litellm-migration.py`) | Commit/land `live-test-all` slices to `main` and record owner acceptance |

---

## 6. Bucket D — Genuinely Unbuilt High-ROI Work (11 Plans)

Ordered by strategic ROI and leverage. **Rule: Adopt proven upstream/prior-art tools rather than writing bespoke replacements.**

| Priority | Plan ID | Unbuilt High-ROI Tasks (Exact IDs) | Why It Matters Now | Recommended Upstream / Prior-Art Tool (No Bespoke Tooling) |
|---:|---|---|---|---|
| **1** | `control-plane-consolidation-20261122` | `S4` (Per-model availability API), `S2`/`S1b` (Shared v3 admission + sole `aq-land-queue`), `S3` (Routing owner), `S7` (Branch-mutation lock), `S11` (Memory facade) | Directly closes Rule 18 (`LANE-AVAILABILITY-NOT-PER-MODEL`) so one exhausted model never stalls its whole provider lane, and eliminates multi-writer race conditions | **LiteLLM Router** (`:4000` model-level cooldowns/fallbacks already in `live-test-all`) + **NATS JetStream** KV/locks (already deployed) |
| **2** | `aqos-foundation-c` | `c2sci-activate` (SOPS key + enable), `c6-activate` (A1 owner key + enable), `c4` (Network confinement) | Primitives (`ALA`, `C2-SCI`, `C6` epoch fence, `TEG`) are already built; activating them turns the capability-lease security spine ON end-to-end | **sops-nix** + **nftables** declarative egress allowlists + **bubblewrap / Landlock** (`aq-bwrap-sandbox` in `live-test-all`) |
| **3** | `agent-work-durability-20261119` | `s0b-retention` (archiver + user timer), `s3-boot-resume` (`aq-work-resume` + linger), `s6-coordinator-state` (`/var/lib`), `s7-coordinator-reconcile` (restart reconcile) | Prevents lost multi-hour agent runs across NixOS rebuilds, sleep, or crashes | **Temporal** durable workflows (already wired in Wave 1–15 / Ouros) + **systemd-tmpfiles / systemd timers** + `zstd` |
| **4** | `greenlight-gating-20261119` | `g0-merge-freshness` (BEHIND → update-branch → re-wait CI), `g3-land-modes` (`--mode series\|flood`), `g4-local-ci-parity` | Eliminates manual PR queue churn and stale-branch merge failures when landing 5–10 PRs in parallel | **GitHub Merge Queue** (native) or **gh CLI** `--auto` + `act` / Nix `flake check` for local-CI parity |
| **5** | `security-advisory-catalog-20261209` | `SAC-S1` (Records & triage), `SAC-S2` (Registry adapters & sweeper), `SAC-S3` (`/durable/sweeper` UI), `SAC-S4` (Promotion/reconcile/revoke) | Turns CVE/advisory tracking into automated VEX triage feeding `flake-cve-autofix.yml` | **osv-scanner** + **vulnix** + **sbomnix** (CycloneDX VEX JSON) — do NOT build a custom CVE DB |
| **6** | `learning-attribution` | `LA-2` (Wire explicit attribution), `LA-3` (Gate learning sinks), `LA-4` (Validate bounded slice) | Blocks unverified or poisoned agent outputs from contaminating MemoryBroker / local fine-tuning / RAG | **OpenTelemetry baggage / traceparent** (already wired in Consolidation Slice 1) + **OpenLineage** event schema |
| **7** | `experience-capture-20261119` | `EC-C1/C2` (Per-model/role/version capture & receipt join), `EC-M3` (Efficiency cards), `EC-P1..P8` (Calibrated ranking & routing weights) | Ground-truth token-yield and pass-rate telemetry per exact model version (pairs directly with `aq-yield-report` in PR `#1021`) | **OTel GenAI semantic conventions** (`otel_genai.py` in `live-test-all`) + **Langfuse** or **Arize Phoenix** (self-hosted) |
| **8** | `agentic-routing` | `s2` (Risk/complexity classifier + multi-review enforcement), `s3` (Assignment defaults), `p-profiles`, `p-modality`, `p-enforce`, `p-integration` | Automates cheapest-correct lane routing (Rule 17) and enforces multi-review on T2/T3 diffs | **LiteLLM Router** + **RouteLLM** / **Semantic Router** (`aurelio-labs/semantic-router`) |
| **9** | `athena-patterns-20261127` | `A2` (Rate-limited topic-drift memory nudge), `A3` (Dual-threshold loop budget), `A4` (Live validation & enforce decision) | Prevents runaway context drift and unbounded tool loops without hard-killing productive runs | **Qdrant** cosine drift check (already running) + **LiteLLM** token/cost budget hooks |
| **10** | `software-dev-factory-rollout` | `k7` (Mendocino retrofit E2E), `k8` (Update with merge-file/rollback), `k9–k12` (Parity engine, canon compile, optional layers) | Proves the factory kit works cleanly on external brownfield repos (natural feeder into `public-factory-domain-packs` DP1) | **Copier** (`copier update` 3-way merge + rollback) + **pre-commit / prek** |
| **11** | `public-factory-domain-packs` | `dp1-portable-core-kit` through `dp7-shared-defensive-commons` (7 packs) | Packages the proven 20-layer factory for external/community reuse, exploit-closure reciprocity, and air-gapped red-vs-blue arenas | **Warp Open Factory Spec** (`factory.yaml`) + **Copier** + **NixOS `nixosTest` / `systemd-nspawn`** + **Schemathesis** + **OPA/Conftest** + **Gatus** |

---

## 7. Recommended Execution Sequence (Fastest Path to Honest 100%)

1. **Step 1 — Retire Bucket B (16 plans):** Move the 16 superseded/resolved plan dirs to `.agents/archive/20261224-retired-plans/` in one atomic cleanup PR. *Immediate effect: shrinks active portfolio from 49 → 33 plans and removes dead noise.*
2. **Step 2 — Land Bucket C (PRs `#996`, `#998`, `#999`, `#1013`, `#1015`, `#1021` + `live-test-all`):** Merge the 6 open PRs and `ouros-sota-bringup-20261223`, updating the 5 Bucket C `tracker.json` files with real `commit_match`, `wired_caller`, and `tests`.
3. **Step 3 — Clear Bucket A P0.9 Caps (17 plans):** Add verified `detection.wired_caller` and `detection.tests` pointers (from Section 3) across the 17 already-built plans, clear the 5 `UNVERIFIED` holds via independent review receipts, and batch owner acceptance (`--request-acceptance` / `--record-acceptance`) for the 4 fully-landed 60% plans (`agent-auth`, `aq-decide`, `delivery-loop-simplification`, `durable-proactive-mesh`). *Effect: lifts all 17 Bucket A + 5 Bucket C plans to 90–100% honestly.*
4. **Step 4 — Execute Top Bucket D Slices (11 plans):** Tackle Priority #1 (`control-plane-consolidation` `S4` per-model availability via LiteLLM), #2 (`aqos-foundation-c` SOPS/A1 activation + `c4` nftables confinement), #3 (`agent-work-durability` Temporal reconcile + `aq-work-resume`), #4 (`greenlight-gating` merge freshness + merge queue), and #5 (`security-advisory-catalog` via `osv-scanner`/`vulnix`/`sbomnix`), then iterate through #6–#11.
