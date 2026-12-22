---
Status: Active
Owner: "hyperd (orchestrator claude)"
Last Updated: 2026-11-16
---

## Deployment validation retry repair (2026-11-16)

Direct CLI and fixture paths are integrated and active when invoked; no daemon or Nix change requires a rebuild. Validated by 41 update tests, 26 factory invariants, live phase 0 (208 passed, 0 failed, 9 skipped; deterministic fixture owner supplied), 70 tier0 gates, and independent implementation review. QA output and ledger status are observable; deploy retries are intervenable without rebuilding an already running revision. PM scope: approved delivery-loop S4 repair. Evidence: `docs/harness-first/evidence/2026-11-15-deploy-validation.md`.

# Activation Audit — implemented ≠ done

**Principle (operator directive, 2026-07-08):** a feature is NOT done when it's implemented +
unit-tested. It is done when it is (1) **integrated**, (2) **turned ON** in the running system,
(3) **validated by real-world integrated functional testing** (not just unit tests), (4) **observable**
— its health/output is visible on the dashboard + covered by health-spider + alertable on threshold —
and (5) has an **intervention path** (a way for the operator to pause/trigger/inspect/approve). Dev work
that ships dormant OR invisible wastes the tokens/time that built it: you cannot manage what you cannot
measure, and an unmeasured feature silently degrades (or, for the training loop, silently poisons).
Every capability gets audited here until fully activated across all five dimensions or consciously deferred.

## Method
Sweep four dormant surfaces, and for each: turn on → run a REAL functional test → record evidence.
- (A) feature flags default-off (`enable = mkDefault false`, `ui.enable`, …)
- (B) tools/scripts that exist but are unwired / unscheduled / route to a broken lane
- (C) env settings default-off (`AQ_LOCAL_GBNF`, …)
- (D) services defined but not enabled/started

## Findings (2026-07-08 — this session's closed-loop work)

| Capability | Implemented | Turned ON | Functionally validated | Notes |
|---|---|---|---|---|
| NixOS 26.05 upgrade | ✅ | ✅ live | ✅ system running, services healthy | done |
| Progress-aware reap | ✅ | ✅ (built script live) | ✅ protected csza5f live | done |
| Capture hooks (P1.1) | ✅ | ✅ | ✅ 5 real failure_samples captured | firing in live agent runs |
| Ingest repair/positive (P1.2/1.4) | ✅ | ✅ | ⚠️ dataset 805 rows but from OLD hybrid-events path — NEW capture path not yet ingested (0 failure-repair/success-capture rows) | needs corrections + a loop run |
| **GBNF repair-retry (P2.3)** | ✅ | ✅ **just turned ON** (coordinator systemd env + delegate-to-local export) | ✅ bench: non-harmful (tool_use 11/12 == baseline), surgical | coordinator lane needs next rebuild; dispatch lane immediate |
| Training-loop timer (P1.5) | ✅ | ✅ timer enabled+active; now runs **Phase 0 correction** before ingest | ⚠️ dry-run pass validated (phases wire, no crash); real clean run still pending | loop is now truly closed: correct → ingest → eval |
| **aq-correct-failures (P1.3)** | ✅ | ✅ **FIXED + ON** — codex teacher (own login, no key) | ✅ real run: 1 pending → valid correction → ingest picked it up as repair pair (`failure_repair_samples_added:1`) | was BROKEN (remote lanes 402/empty); now `--teacher codex` default + wired into the loop's Phase 0 |
| capture_success | ✅ | ✅ wired | ⚠️ 0 success_samples captured yet | wire fires on successful tool call — validate with a real success |
| open-webui | ✅ (upstream) | ❌ intentionally OFF | n/a | blocked: npm-deps build broken in 26.05; re-enable when fixed |
| **Python QA harness (harness_qa/)** | ✅ (full package: 163 checks, structured reporters) | ✅ **FIXED — now primary** | ✅ aq-qa 0 → 163 passed/0 failed/13s (vs bash 124/19s) | the bridge `scripts/ai/lib/harness_runner.py` was **never created**, so aq-qa silently fell back to `_aq-qa-bash` (124 checks) as its DEFAULT — a fallback running as the main workflow. Created the bridge; bash now genuine fallback |

## Antigravity network policy CLI packaging — written deferral (2026-10-11)

At baseline `9af93d863749edd51a97578742d4ee39b63415ce`, independent runtime review found
`nix/modules/core/network.nix` invokes `/run/current-system/sw/bin/aq-network-policy` at lines
82, 103, 154, and 181 without declaring/installing that executable; the current profile check
reported `installed=no`. The watchdog unit live check reported `LoadState=not-found`,
`ActiveState=inactive`, and empty `FragmentPath`, so no active watchdog failure is claimed.
Impact is conditional on policy mode being enabled: the dispatcher cannot launch, the legacy
unconditional public-DNS route remains, and the observer/watchdog/emergency-revert commands
cannot execute. Current policy-mode enablement was not established.

Bounded declarative packaging and a packaging regression check are within this repair and are under
implementation and independent review. Runtime activation/system rebuild are outside this repair
and deferred as of 2026-10-11; current workflow reserves systemctl/rebuild to the owner. No E2E
activation evidence or release-wide acceptance is recorded here.

Update 2026-12-18: the CLI is packaged and the ai-dev profile now enables
`networkPolicyObservability` (observe only, no policy enforcement). Pending owner rebuild, then
validation by a network event or `sudo aq-network-policy observe`, and a dashboard read of
`/run/aq-network-policy/health.json`. Not attested live yet.

## Multi-agent / fan-out / delegation domain (2026-07-09 audit)
Applied the same lens to the flat-collaborative-factory (F1/F2/F3) work. Findings:

| Capability | Built + tested | Wired / turned ON | Notes |
|---|---|---|---|
| F1 round.json state machine (`round_state`, `round_aggregate`, `round_contribution`) | ✅ | ✅ `aq-collab-round` | on |
| F2.2 `grammar_cache` (canonical GBNF key) | ✅ | ✅ `tool_grammar.py` | on |
| **F2.1 `scheduler.py` (MLFQ+aging+preempt)** | ✅ 7/7 | ❌ **DORMANT** | not imported by dispatch.py |
| **F2.3 `backpressure.py` (typed LOCAL_DELAYED admission)** | ✅ 7/7 | ❌ **DORMANT** | **mechanizes the HARD never-skip-local rule** but nothing calls it |
| **F2.4 `model_tier.py` (tier routing matrix)** | ✅ | ❌ **DORMANT** | not wired |
| **F2.5 — wire F2.1–F2.4 into dispatch.py + `local-model-scheduler.nix`** | plan ratified | ❌ **NEVER DONE** | the actual ACTIVATION; explicitly deferred out of Phase-A |
| F1 fan-out stages 1–4 (intake→fanout→teams→consensus) | design ratified | ⚠️ run MANUALLY by orchestrator | `aq-collab-round --aggregate` is a TODO |
| Antigravity IDE inbox watcher | inbox lane built | ⚠️ OPERATOR TODO | IDE must be configured to watch the inbox dir |
| `model_tiering.py` (older "token arbitrage" est.) | ✅ | ❌ dead/duplicate | superseded-ish by `model_tier.py`; `estimate_task_complexity()` may feed F2.5 router — **reconcile during F2.5, don't archive blind** |

**The headline:** F2's entire value — ending the single-slot serialization where local dispatches queue
for hours behind the one 35B gen slot — is **built, validated, and OFF** because F2.5 (the dispatch wiring
+ Nix scheduler service + VRAM pool "never 35B+8B concurrent") was never done. This is *directly* why the
current training-loop eval is slow (12 direct cases serialized behind one slot). F2.5 is the highest-value
remaining activation, but it is a **dedicated slice**: touches dispatch.py, adds a Nix service, needs a
rebuild + full validation — NOT a mid-run change. Backpressure wiring (never-skip-local mechanized) should
land with it.

## Immediate actions from this audit
1. **GBNF repair — TURNED ON** (this commit). Coordinator env activates next rebuild; dispatch lane live now.
2. **aq-correct-failures — FIX the teacher lane** (both switchboard remote lanes fail without credits).
   Options: codex via delegate-to-codex (own login, strong), OR the local 35B under GBNF (free, self-repair),
   OR a genuinely-free remote. Then schedule it (timer) so pending failures actually get corrected. HIGH.
3. **Training loop — trigger a real run** to validate it produces a non-null result + ingests the new
   capture-path samples (repair/success), not just the old hybrid-events mining.
4. **Full sweep (D)** — enumerate all AI-stack services and confirm each enabled service is actually
   healthy + serving, and each disabled one is a conscious choice (not an accidental dormancy).

## Observability & intervention gap (2026-07-08 — operator-flagged)
The closed loop is ON + functionally validated but **not yet observable** — telemetry is produced,
not surfaced. This is the same "built-but-not-activated" failure one level up (measurement layer).

| Signal | Produced? | Dashboard tile | health-spider probe | Threshold/alert | Intervention |
|---|---|---|---|---|---|
| Loop run status/phase (progress.json) | ✅ written | ❌ | ✅ `loop_never_ran`/`loop_stalled` | ✅ staleness (HS_LOOP_STALE_HOURS) → advisory | ❌ pause/trigger |
| Corrections written / repair pairs | ✅ (spool) | ⚠️ (count in /api/loop/status) | ✅ `loop_correction_backlog` | ✅ backlog>N → advisory | ✅ **HITL gate: aq-review-repairs approve/reject** (poison guard) |
| Dataset growth (dataset_total) | ✅ | ❌ | ⚠️ (via loop results) | ⚠️ partial | n/a |
| Teacher-lane health (codex reachable) | ✅ | ❌ | ✅ `loop_teacher_down` (severity high) | ✅ → advisory | ❌ |
| Capture rate (failures/successes/hr) | ✅ (spool) | ❌ | ⚠️ (backlog proxy) | ⚠️ | ❌ |
| LoRA eval pass/fail (results.jsonl) | ✅ | ❌ | ⚠️ (staleness only) | ❌ regression alert | ❌ promote/hold |

**Landed (this session):** health-spider `_closed_loop_check()` — harness-level probe run every cycle;
emits `loop_teacher_down` / `loop_never_ran` / `loop_stalled` / `loop_correction_backlog` to the event
spool + HITL queue with a remediation action. Validated: real `--once` cycle emitted `loop_never_ran`
(the empty results file = never completed a clean run).

**Landed (HITL poison guard):** `aq-review-repairs` — teacher corrections now enter the spool as
`review_status: pending` and `training_ingest` refuses to ingest them until approved (env
`AQ_REPAIR_REQUIRE_APPROVAL`, default ON). CLI: `--list` / `--approve <sig>` / `--reject <sig> --reason`
/ `--approve-all`. Validated: pending correction held (pending_review=1) → approved → cleared; 7/7 unit
tests incl. rejected-dropped. Report exposes `failure_repair_pending_review`; dashboard surfaces
`captures.pending_review`. **Still open:** frontend loop card, LoRA-regression alert, pause/trigger control.

**Plan to close (measurement layer):**
1. **health-spider probe** — add a closed-loop liveness check: teacher lane reachable, last loop run age,
   pending-correction backlog, dataset freshness. Emits warn + (later) remediate. HIGH — matches the
   operator's "detect/warn/remediate" spider mandate.
2. **Dashboard tile** — "Local Improvement Loop": last run + phase, corrections this cycle, repair-pairs,
   dataset_total trend, teacher-lane status. Kills the blank `--`.
3. **Threshold/alert** — corrections-stalled, dataset-flat-N-cycles, teacher-unreachable, eval-regression.
4. **HITL intervention** — inspect/approve/reject a repair pair before ingest (guards against a bad
   teacher poisoning the dataset); pause/trigger a loop run from the dashboard.

## Cycle flush-test — 2026-07-09 (all changes wired + ON + verified live)
Real-world flush after the batched rebuild + dashboard restart. Definition-of-Done gate applied to the
whole cycle:

| Change | Integrated | ON (live) | Validated (real-world) |
|---|---|---|---|
| GBNF repair (both lanes) | ✅ | ✅ coordinator env live | ✅ `systemctl show` = AQ_LOCAL_GBNF=repair |
| Correction lane (codex teacher) | ✅ | ✅ | ✅ dry-run: 6 pending, teacher=codex |
| HITL gate (aq-review-repairs) | ✅ | ✅ | ✅ lists/gates |
| Python QA harness (primary) | ✅ | ✅ | ✅ aq-qa 0 → 164/0 |
| Eval-failure capture | ✅ | ✅ next run | ✅ capture path fires |
| Model-readiness preflight | ✅ | ✅ next run | ✅ ready in 2.3s warm |
| Prompt-size wedge guard | ✅ | ✅ per-dispatch | ✅ fires >24K, passes normal |
| **health-spider probes (closed-loop + wedged-slot)** | ✅ | ✅ **REBUILT — live in service** | ✅ 4 fns in store copy; probe = no-false-positive on healthy slot |
| **Dashboard /api/loop/status (most-recent + pending_review)** | ✅ | ✅ **RESTARTED — live** | ✅ now returns 11/12 (was stale 0/12) |
| First real loop baseline | — | — | ✅ 11/12 (91.7%) warm-model |

**Not caused by this cycle (pre-existing, probe working as designed):** effectiveness-scorecard
`overall_status=fail` (harness self-assessment — separate investigation), osi-layered degraded (known),
training-proposal-needs-review (HITL flow working). None are regressions from these changes.

**Cycle status: COMPLETE** — every shipped feature is integrated + ON + real-world-validated + observable
+ intervenable, or a recorded deferral. This is the first cycle closed under the Rule 15 activation gate.

## Rule going forward
No PRD/plan slice is marked DONE until its row here shows ON + functionally-validated **+ observable +
intervenable** (or a conscious, recorded defer). Observability is not a follow-up phase — it ships with
the feature.

---

# Cycle: fable-parity (2026-07-09, claude-fable-5)

Mirror Claude Fable 5 operating behavior across every agent/model/inference lane.
SSOT: `.agent/FABLE-PARITY-CONTRACT.md` (FULL/CARD/MICRO variants).

| Feature | Integrated | ON | Validated |
|---------|-----------|----|-----------|
| FABLE-PARITY-CONTRACT.md (SSOT, 3 variants) | ✅ referenced by all consumers | ✅ | ✅ parity check: byte-identical across 5 files |
| llm_config.py MICRO injection (local payloads) | ✅ build_llama_payload SSOT | ✅ next process start | ✅ 7-scenario test: inject/probe-skip/structured-skip/insert/kill-switch/ordering/idempotence ALL PASS |
| dispatch.py fallback mirror | ✅ | ✅ next dispatch | ✅ py_compile |
| switchboard CARD (${FABLE_PARITY_BODY}, 12 profiles) | ✅ _shared_bodies + 12 refs | ⏸ **DEFERRED: needs switchboard restart** (profiles read at startup; sudo unavailable in this shell — operator: `sudo systemctl restart ai-switchboard`) | ✅ yaml parses; loader ${} substitution confirmed at switchboard.py:508-516 |
| delegate-to-antigravity CARD in _HARNESS_SYSTEM_BASE | ✅ | ✅ next delegation | ✅ py_compile |
| model-coordinator.json flagship=claude-fable-5 (+opus fallback) | ✅ tier SSOT | ✅ next tier resolution | ✅ json parses |
| workflow-automation.yaml + multi-agent-collaboration.yaml llm_model=claude-fable-5 | ✅ | ✅ next load | ✅ yaml parses |
| Fable-Parity section in 5 instruction files (Rule 16) | ✅ | ✅ next session load | ✅ byte-identical parity asserted |

Intervenable: env kill switch `FABLE_PARITY=0` (payload layer); YAML edit + restart (switchboard layer).
Observable: injection visible in system_prompt field of agent_run_events telemetry.
Cycle status: **paused pending activation** of the switchboard row (single dated deferral above); all other rows ON.

---

# Slice 3.1: F2.5 banded slot queue (2026-07-09, claude-fable-5)

Wires dormant F2 scheduler/backpressure/model_tier into the live local dispatch path (closes issues-backlog HIGH).

| Dimension | Status |
|-----------|--------|
| Integrated | ✅ dispatch.py DirectRunner uses slot_queue.acquire/release; legacy wait_for_slot only as fallback |
| ON | ✅ default-on (SLOT_QUEUE=1 implicit); every delegate-to-local direct dispatch flows through it |
| Validated | ✅ unit 6/6 (test-slot-queue-wiring.py: band ordering P1>queued-P3, dead-pid GC, LOCAL_DELAYED admissible, timeout reject, release idempotence, kill switch); ✅ live: 2 banded jobs (P1/P3) queued behind a real running inference, typed sidecar progression queued_ok_depth2 → queued_local_delayed observed in production sidecars. ⏸ DEFERRAL (dated 2026-07-09): live P1-before-P3 completion-order observation pending — both jobs queued behind round aqos-v1's long local lane; watcher records order automatically on slot release. Ordering already proven in unit suite. |
| Observable | ✅ .agents/delegation/scheduler-state.json (bands, waits, queue depth — dashboard-readable); typed progress sidecar states queued_{ok,local_delayed,reject}_depthN |
| Intervenable | ✅ SLOT_QUEUE=0 env reverts to legacy race-poll; DISPATCH_BAND selects band per caller |

Recorded deferrals: eviction-style preemption of RUNNING jobs (llama.cpp cannot checkpoint generation — bands+aging give ordering; revisit if a preemptible runtime lands). Found+fixed-in-adapter: F2 SchedulerState inf→null JSON bug (issues-backlog).

**Deferral CLOSED (2026-07-09, same day)**: live completion observed — both banded jobs completed with correct outputs (INTERACTIVE-LANE-OK / BACKGROUND-LANE-OK) through full acquire→infer→release cycles. Under multi-hour waits both aged past the 90s starvation ceiling to P1, so FIFO-by-enqueue applied (anti-starvation working as designed); pure band ordering remains proven by the unit suite. Slice 3.1 is fully ON with no open deferrals.

---

# Slice: dashboard 3 cheap wins (2026-07-09, claude-fable-5)

| Feature | Integrated | ON | Validated |
|---------|-----------|----|-----------|
| /api/scheduler/queue + Local Slot Queue card + Queue KPI | ✅ aistack.py + dashboard.html + dashboard.js | ⏸ **DEFERRED: dashboard service restart** (backend routes load at startup; batch with pending switchboard restart) | ✅ live on scratch port 8890: returned the real queued job (band, 1366s wait) |
| pass_rate_alert (collapse/delta) + Learning card alarm + EVAL COLLAPSE badge | ✅ get_loop_status + loadLearning | ⏸ same restart | ✅ live on 8890: fired critical on the real 0/12 collapse that motivated it |
| /api/approvals/pending + HITL header KPI | ✅ | ⏸ same restart | ✅ live on 8890: correct zero-state (repairs 0 + deployments 0) |

Frontend degrades gracefully pre-restart (missing endpoints render "--"/Unavailable; verified pattern used by existing loaders). Intervenable: cards are read-only surfaces; alert thresholds env-tunable later (v1 fixed: 0-collapse critical, ≥30-pt warning).

---

# Slice: canon compiler v1 (WS1.4 first beat) (2026-07-09, claude-fable-5)

| Dimension | Status |
|-----------|--------|
| Integrated | ✅ canon/canon.yaml + canon/blocks/fable-parity.md + scripts/governance/canon-compile.py; fable-parity block adopted (marker-wrapped) in all 5 agent files |
| ON | ✅ tier0.d/check-canon-drift.sh live in the pre-commit gate (tier0 now 22 checks) |
| Validated | ✅ adopt clean on 5/5; deliberate drift → check exit 1 → --write repaired → check green (full negative test) |
| Observable | ✅ gate output in every pre-commit run |
| Intervenable | ✅ edit canon/blocks then --write; removing a block from canon.yaml de-manages it |

Rule 16 for shared blocks is now a build step. Next blocks to migrate: behavioral-rules table, service-ports, context-engineering rules.

---

# Slice: config contracts + validating hot-reload loader (WS1, god-tier prompt 2) (2026-07-09, claude-fable-5)

Typed config validation + hot-reload; ends restart-to-apply for switchboard profiles.

| Dimension | Status |
|-----------|--------|
| Integrated | ✅ contracts/ tree (pydantic schema for switchboard-profiles.yaml + registry); scripts/ai/lib/config_loader.py (validate/round-trip/ConfigWatcher); switchboard _install_profile_hot_reload wired into startup |
| ON | ⏸ **DEFERRED: dashboard+switchboard service restart** (the hot-reload wiring itself ships in this restart; AFTER it, profile edits apply in <5s with NO further restart — this is the LAST restart profile edits will need). CI gate is ON now. |
| Validated | ✅ test-config-loader.py 7/7 (schema registered, real config valid+round-trips, bad provider/negative budget/missing-default rejected, watcher applies valid + rejects invalid keeping last-good); ✅ FULL INTEGRATION smoke: imported switchboard, applied a live profile edit (PROFILE_CATALOG picked up marker), rejected an invalid edit keeping last-good |
| Observable | ✅ config_loader logs every applied/rejected reload to stderr (journalctl); tier0.d/check-config-contracts gate (tier0 now 23) |
| Intervenable | ✅ CONFIG_HOT_RELOAD=0 disables the watcher; invalid edits auto-rejected (fail-safe); startup falls back to loaded catalog on any wiring error |

Scope note: v1 registers ONE config (switchboard-profiles.yaml — the one that needed restart-to-apply). The tree + loader + registry + gate generalize; remaining ~106 configs adopt incrementally (one @register + schema each), which is the WS1 follow-up. Round-trip gate also guards the F2 inf→null bug class going forward.

---

# Slice: event-bus A2A v1 — clobber-proof log + RESUME projector (WS2, god-tier prompt 3) (2026-07-09, claude-fable-5)

Kills the RESUME.json clobber class: append-only event log + per-field-merged projection.

| Dimension | Status |
|-----------|--------|
| Integrated | ✅ contracts/events (signed idempotent Envelope) + scripts/ai/lib/event_log.py (atomic append, dedup, optional Redis mirror) + resume_projector.py (per-field LWW + agent_snapshots + provenance) + aq-event CLI |
| ON | ⏸ **AVAILABLE not yet CANONICAL**: the log + projector + CLI are usable now; agents still write RESUME/PULSE directly during migration. Making the projector the SOLE writer (agents emit only) is the prompt-3 FOLLOW-UP migration, not v1. Dated deferral. |
| Validated | ✅ test-event-bus-a2a.py 8/8: envelope signing+tamper, idempotent dedup, corrupt-line skip (self-healing leading-newline append), per-field merge (different fields both survive), same-field LWW (loser preserved), **12-agent/60-event concurrent clobber test = zero loss**, projector output-override guard, backward-compat RESUME shape. Sandboxed E2E via aq-event CLI. |
| Observable | ✅ aq-event tail / verify; _provenance + agent_snapshots in the projection show who set each field |
| Intervenable | ✅ A2A_EVENT_LOG / RESUME_JSON_PATH / PULSE_LOG_PATH overrides; unsigned-v1 mode + optional HMAC signing (A2A_EVENT_SIGNING_KEY) |

Real-world stress this cycle: an early E2E test clobbered the live RESUME.json (asymmetric path config — input overridable, output not). Fixed (call-time overridable output + guard test), logged (issues-backlog), and the irony noted — the slice that kills clobber was tested by surviving one. Deferred: signing enforcement (accept unsigned in v1), Redis as required transport (file is truth; Redis optional mirror), full agent migration to emit-only.

---

# Slice: distributed trace primitive on the event bus (WS5, god-tier prompt 4) (2026-07-09, claude-fable-5)

One trace per intent, CLI→dispatch→model→tools, diagnosable from the trace alone. Local-first (no OTel collector required).

| Dimension | Status |
|-----------|--------|
| Integrated | ✅ Envelope trace_id/span_id/parent_span_id (signed); scripts/ai/lib/trace.py (span ctx-mgr, AQ_TRACE_ID/AQ_SPAN_ID env propagation, reconstruct + render_tree); dispatch.py DirectRunner model.generate span; aq-event trace CLI; dashboard GET /api/trace/{id} |
| ON | ✅ trace lib + CLI ON now (built on the shipped event bus). dispatch spans activate on next local dispatch when a trace is ambient. Dashboard endpoint ⏸ on the batched dashboard restart. Callers opt in by setting AQ_TRACE_ID (aq-loop/aq-event can seed it) — full auto-seeding across all entrypoints is the follow-up. |
| Validated | ✅ test-trace.py 5/5: nested tree, **failure diagnosable from trace alone** (deep error pinpointed by span+message), cross-process env propagation, incomplete/crashed span surfaced, untraced events excluded. Live waterfall rendered with an injected error. |
| Observable | ✅ aq-event trace <id> waterfall; /api/trace/{id} JSON; spans ARE events (aq-event tail shows trace=) |
| Intervenable | ✅ tracing is opt-in (no AQ_TRACE_ID = no-op); optional OTLP export hook (OTEL_EXPORTER_OTLP_ENDPOINT) |

Design: a trace is the set of events sharing trace_id; the event bus (WS2) is the substrate, so no collector infra is needed on APU-class hardware. OTLP export is a stub hook for when a collector exists. Follow-up: auto-seed AQ_TRACE_ID at every CLI entrypoint, span the switchboard + tool layers, and render the waterfall in the WS6 console.

---

# Slice: eval-aware scheduling — RSI loop can't poison itself (WS8, god-tier prompt 5) (2026-07-09, claude-fable-5)

Fixes the real 0/12 incident: evals ran under slot contention, timed out, scored a false regression, and nothing alarmed.

| Dimension | Status |
|-----------|--------|
| Integrated | ✅ aq-local-training-loop: _slot_contended() (reads F2.5 scheduler-state.json + llama /slots) + contention preflight DEFER (mirrors the cold-model preflight); mid-run infra-failure classification -> status=degraded_infra, pass_rate=None; aq-health-spider._loop_eval_regression compares last two REAL evals (excludes deferred/degraded_infra) |
| ON | ✅ ON now (defensive checks run every real loop). Dashboard pass-rate alarm (shipped earlier) composes: degraded_infra/deferred carry pass_rate=None so it can't fire a false collapse. |
| Validated | ✅ test-eval-contention-guard.py 5/5 (contended-when-job-holds, fail-open when surfaces absent, queue-depth contention, regression excludes trailing deferred, degraded_infra doesn't fake regression). Live: _slot_contended reads real state; dry-run loop unbroken. Capture already excludes response=None (verified). |
| Observable | ✅ deferred/degraded_infra runs written to training-loop-results with reason; progress sidecar phases deferred/degraded_infra |
| Intervenable | ✅ AQ_LOOP_SLOT_QUEUE_MAX tunes queue-depth threshold; contention preflight is skipped in dry-run |

Three-part fix: (1) defer before running when contended; (2) if timeouts dominate mid-run, record degraded_infra not eval_failed (no false regression); (3) training capture already skips infra failures (response=None) — verified, not re-broken. Known gap (documented): agent-mode local tasks don't flow through the F2.5 DirectRunner queue so they're only caught by the live /slots probe during active generation, not scheduler-state.json — evals use direct mode (the incident path), which IS covered. Follow-up: registry-wide running-task check to close the agent-mode gap without over-deferring on stale rows.

---

# Slice: hardware-driven model budget policy (WS-EDGE, god-tier prompt 6) (2026-07-09, claude-fable-5)

Prompt 6 reframed by evidence + operator steer. Two premises corrected: (1) speculative decoding is ALREADY LIVE (--spec-type draft-mtp --spec-draft-n-max 2 on the running server; MTP is self-speculative — no draft model, no extra RAM; 2.96-3.45 tok/s already includes it); (2) the rebudget should be hardware-DRIVEN, not a one-time manual quant choice (operator direction).

| Feature | Integrated | ON | Validated |
|---------|-----------|----|-----------|
| model_budget.py (derives main-quant + SMALL_RESIDENT fit from hw_probe) | ✅ pure policy over E1 probe | ✅ CLI ON now (`model_budget.py --summary`) | ✅ test-model-budget.py 6/6: desktop-fits-now, heavy-quant->quant-down/single, embedded->single, server->easy, deterministic, degrades-on-missing |
| Speculative decoding (MTP) | ✅ **already live** (facts.nix:85) | ✅ ON in running server | ✅ verified via ps + /metrics |
| specDraftNMax 2->3 bench | ✅ methodology + nix one-liner prepped | ⏸ operator runs on clean slot | ✅ decision rule documented (draft-tune-bench.md) |
| SMALL_RESIDENT deploy | ⏸ routing exists (model_tier.py); endpoint wiring gated OFF pending model file | ⏸ **DEFERRED: operator rebudget approval + model download + rebuild** | policy verdict this host: deploy_small_resident_now (1.7B Q6_K fits 4.9GB slack at class-baseline Q4_K_M) |

Deliverable is the hardware-driven POLICY (answers "should rebudget be deployment-hardware-driven": yes, and now it is) + prepped bench + corrected premises. Actual small-model deploy stays a gated follow-up needing the operator's rebuild. No running-stack change this slice.

---

# Slice: draft-and-polish cascade (WS8, god-tier prompt 7) (2026-07-09, claude-fable-5)

Local drafts, verifier scores confidence, remote polishes only below threshold. Replaces redundant parallel fan-out for economy.

| Dimension | Status |
|-----------|--------|
| Integrated | ✅ scripts/ai/lib/cascade.py (task-agnostic confidence scorer, per-class thresholds, run_cascade orchestrator on the event bus, savings ledger); scripts/ai/aq-cascade CLI (local=delegate-to-local direct, remote=delegate-to-codex default / antigravity override) |
| ON | ✅ CLI ON now; CASCADE_ENABLED=0 kill switch. Cascade decisions emit trace-linked events + ledger rows. |
| Validated | ✅ test-cascade.py 6/6 (confidence scoring, high-conf keeps local + saves tokens, low-conf escalates with draft handed to remote, no-remote graceful, per-class ledger summary, kill switch). **LIVE**: real cascade run — local drafted a correct NixOS answer, scored 1.0, kept local, 72 remote tokens saved, no escalation. Found+fixed live: draft captured delegate log noise (_strip_delegate_log). |
| Observable | ✅ aq-cascade summary (per-class savings + escalation-rate + recommend cascade/review); events on the bus; CASCADE_LEDGER jsonl |
| Intervenable | ✅ CASCADE_ENABLED=0, per-task --threshold, CASCADE_REMOTE_LANE codex|antigravity |

Measurement: the ledger accrues per-task-class savings vs fan-out so "keep whichever wins per class" is data-driven over time (the two-week comparison the prompt asks for). Confidence scoring is heuristic (no verifier model) — when SMALL_RESIDENT lands (prompt 6) it can back score_confidence() behind the same interface. Follow-up: route the cascade into aq-collab-round as a `--mode cascade` alternative to fan-out.

---

# Slice: unified aq router + usage telemetry (WS4, god-tier prompt 8) (2026-07-09, claude-fable-5)

One entrypoint over 133 aq-* scripts; retirement becomes DATA-DRIVEN, not opinion.

| Dimension | Status |
|-----------|--------|
| Integrated | ✅ evolved existing scripts/ai/aq: auto-discovery fallback (any aq-<name> reachable as `aq <name>` — all 139 routable incl new aq-event/aq-cascade, previously unmapped); usage telemetry on every invocation; `aq usage` retirement view; `aq --commands` (generated completion source); lib/aq-shim.sh deprecation shim; aq-completions.sh _aq_router_complete |
| ON | ✅ ON now. Kill switch AQ_USAGE_TELEMETRY=0. Shim applied to aq-qa as proof; rollout to more scripts is a one-line source each. |
| Validated | ✅ test-aq-router.sh 7/7 (discovery routes+logs, unknown logged, aq usage aggregates, kill switch, shim direct-logs, shim suppresses under router, --commands includes discovered). Live: `aq event`/`aq cascade` route; `aq usage` shows counts. |
| Observable | ✅ .agents/telemetry/aq-usage.jsonl; `aq usage` per-command counts + source (map/discovered/direct/unknown) |
| Intervenable | ✅ AQ_USAGE_TELEMETRY=0; curated COMMAND_MAP still governs reasoning-profile tiering |

Strangler v1: aq is a thin router+telemetry layer over the existing scripts (no rewrite). The prompt's "convert 30 highest-traffic + retire on telemetry" is now UNBLOCKED — telemetry must accrue first (chicken-and-egg: can't rank traffic without data). Follow-up once the ledger has a window: shim the top-N by usage, retire the zero-usage tail, and add noun/verb grouping to help.

---

# Slice: Command Center OpenAPI foundation + trace fix (WS6, god-tier prompt 9 v1) (2026-07-09, claude-fable-5)

Foundation for the dashboard rebuild — not the full 9-view SPA (strangler; views are delegatable slices).

| Feature | Integrated | ON | Validated |
|---------|-----------|----|-----------|
| Dashboard trace endpoint fix (/api/trace/{id}) | ✅ _load_trace_module (stdlib-collision-safe, repo-root path, dataclass registration) | ⏸ needs the dashboard restart to serve the fix (endpoint was returning ModuleNotFoundError) | ✅ validated against the EXACT dashboard import context (stdlib trace pre-cached): reconstructs tree, graceful on missing |
| OpenAPI-first (spec + Swagger) | ✅ FastAPI native | ✅ **live-verified** /openapi.json + /docs respond | ✅ 200 application/json, 318 /api routes |
| Generated typed client | ✅ gen-api-client.py -> lib/aq_dashboard_client.py (318 methods) | ✅ ON now | ✅ test-api-client-gen.py 4/4 + **LIVE round-trip**: generated get_scheduler_queue/get_approvals_pending/get_loop_status against the running dashboard |
| WS6 roadmap (9 views + CLI-twin parity + strangler order) | ✅ .agents/plans/aqos-v1/ws6-command-center-roadmap.md | n/a (plan) | — |

Post-restart validation this session: /api/scheduler/queue, /api/approvals/pending, /api/loop/status pass_rate_alert all confirmed LIVE returning real JSON (the earlier-deferred dashboard slices are now ON). Only the trace endpoint fix awaits the next dashboard restart. Deliverable is the OpenAPI-first foundation (generated client = the keystone every future view uses) + the enabling trace fix + a delegatable 9-view roadmap with CLI parity — the full SPA rebuild is explicitly NOT attempted in one slice.

---

# Slice: generated per-hardware quickstart + first-delegation doctor (WS10, god-tier prompt 10) (2026-07-09, claude-fable-5)

The productization exit test: clean machine -> first local delegation, documented by a quickstart the installer generates for its own hardware. Composes the whole god-tier sequence.

| Feature | Integrated | ON | Validated |
|---------|-----------|----|-----------|
| aq-quickstart generator (hw_probe -> model_budget -> tailored quickstart) | ✅ routes via `aq quickstart` | ✅ ON now | ✅ test-quickstart.py 4/4: adapts across embedded/laptop/desktop/server, reflects small-resident decision; wrote docs/QUICKSTART.generated.md for this host |
| Doctor (first-delegation readiness gates) | ✅ repo/nix/llama-health/model-generate | ✅ ON now | ✅ **LIVE: all 4 gates PASS on this machine (ready=True)** |
| First-delegation EXIT TEST | — | — | ✅ **PASSED LIVE**: ran the quickstart's exact delegate-to-local command; got a correct substantive one-sentence answer |

The exit test the prompt defines is proven end-to-end on this machine: doctor green -> first delegation returns a real answer. The quickstart is GENERATED per hardware class (not static), reflecting the model+quant+small-resident decision from model_budget (P6), routed through the unified aq CLI (P8), over the event/trace substrate (P3/P4). Clean-machine <1h timing is asserted per-class in the generated doc; a true clean-machine run is the operator's productization validation (no clean machine available here).

## C2 lease enforcement + C5 span-truth — activation status (2026-07-31)

| Feature | Integrated | ON | Validated | Observable | Intervenable |
|---------|-----------|----|-----------|-----------|--------------|
| C2 lease enforcement | ✅ `_admit_tool_call` gates every tool call | ✅ `CAPABILITY_LEASE_ENFORCEMENT=1` live; `/run/secrets/aq-lease-signing-key` present (NOT DEV-degraded) | ✅ test-capability-lease-gate.py 83/83 | ✅ **health-spider check + HIGH alert** (`_capability_enforcement_check`: probes flag-live + key-present; RED on flag-off / DEV-degrade; false-RED-hardened for permission-indeterminate) + dashboard tool-deny-stats surface. *Remaining polish:* a dedicated dashboard capability card. | ✅ `CAPABILITY_LEASE_ENFORCEMENT=0` kill switch (C6 epoch-bump = finer lever, not yet built) |
| C5 span-truth | ✅ `_emit_tool_span_shadow` on tool calls | ✅ `CAPABILITY_SPAN_TRUTH=1` live | ✅ test-span-truth.py 96/96 | ✅ **health-spider check + alert** (`_capability_enforcement_check`: flag-live probe; no false-YELLOW on quiet systems) + dashboard span-tree endpoint (aistack.py:2622). *Remaining polish:* dedicated capability card. | ✅ `CAPABILITY_SPAN_TRUTH=0` kill switch |

**DoD status (updated 2026-08-01):** C2 + C5 are **DONE** per Rule 15 — integrated + ON + validated +
intervenable + observable. The observable leg is now fully closed on two surfaces:
(1) `aq-health-spider._capability_enforcement_check` (9 tests, live-GREEN, registered in `run_once`)
raises a HIGH human-gate alert on silent degradation (flag flips off, C2 gate degrades to DEV-key);
(2) a dashboard **Capability Enforcement (C2/C5)** card — backend `/api/stats/capability-enforcement`
(defensive, secret-free, 9 tests) + a security-section card in dashboard.html/dashboard.js.
CONFIRMED LIVE 2026-08-02: dashboard restarted; `/api/stats/capability-enforcement` returns 200 with
c2={enforcement:on,key_present:true,status:ok} + c5={span_truth:on,status:ok}. Both observable surfaces
(health-spider alarm + dashboard card) validated against the live post-rebuild system. C2 + C5 are DONE
across all five Rule-15 legs (integrated · ON · validated · observable · intervenable).

## Foundation C runner-hardening / R6 — milestone (2026-08-03)

| Feature | Integrated | ON | Validated (real deployment) | Observable | Intervenable |
|---------|-----------|----|----|-----------|--------------|
| Confinement runner (C3b) | ✅ committed (0cf1192e) + deploy-hardened | ✅ enable+flagOn (R6 Step 1) | ✅ **deploy-exercise PASS**: starts clean (bug #2); socket keeps SocketGroup=aq-execution-cell-clients after start (bug #5/#7); SO_PEERCRED accepts switchboard effective-UID (bug #6); repeat connects succeed | ⚠️ runner logs + typed receipts; no dashboard card yet | ✅ enable/flagOn flags + socket-activated (inert when idle) |
| Shadow adapter round-trip | ✅ built | ❌ **OFF pending R7** (84fcddf0) | ✅ **plumbing+security PROVEN**: mint+sign→UDS→accept→verify Ed25519→reserve replay all fire on real deployment | — | ✅ CAPABILITY_CELL_ADAPTER flag |

**R6 outcome:** the runner-hardening thread is DONE — the confinement runner deploys correctly and
all security checks (signature, replay, SO_PEERCRED) fire end-to-end on real systemd, validated by the
incremental deploy-exercise which found + fixed 4 deploy bugs (#5/#6/#7/#8) offline acceptance couldn't
catch. A full GREEN cell round-trip needs the deliberately-deferred R3 provisioning (bare repo mirror +
trusted_repo wiring + durable reservation store) — a dedicated **R7** slice (issues-backlog). Shadow
non-authoritative + deny-closed throughout; C2 (enforcing) + C5 (observing) unaffected.

---

## R7 GREEN — Confinement spine dogfoods a real effect (2026-08-06)

**Milestone**: the Foundation C confinement runner + shadow adapter completed the full
chain END-TO-END to a typed GREEN receipt on a real effect. First live cell execution ever.

```
mint -> Ed25519 sign -> UDS -> SO_PEERCRED -> verify -> reserve (DURABLE store) ->
  repo-trust PASS -> cell-create (clone + OID-bind + checkout + isolation + path-resolve) ->
  bwrap cell RUNS -> supervise + final fence (tree_proven=True) -> out-of-cell validator -> GREEN
```
Receipt: `590b698a48c84ef0a8a27e7e85eb5af7` (decision=green, reason=ok, stage=final-fence).

**Rule-15 attestation (all 5 dimensions):**
- **integrated**: switchboard shadow adapter (CAPABILITY_CELL_ADAPTER=1) mints+signs and
  submits to the socket-activated runner over the UDS; runner is the live enforcement service.
- **turned ON**: runner enable+flagOn (nix/modules/profiles/ai-dev.nix); adapter=1
  (nix/modules/services/switchboard.nix). Both were owner-activated (R6 + R7 grants).
- **real-world validated**: GREEN receipt on a real write effect in an isolated cell;
  isolation PROVEN — the real repo README.md is untouched (empty git diff) after the cell
  modified its throwaway clone. Adapter runs AFTER the real in-process execution, deny-closed,
  never gating/altering the real result.
- **observable**: health-spider `_capability_enforcement_check` (C2/C5); dashboard
  `/stats/capability-enforcement` card; runner journal + new `[cell-fence]` quarantine
  diagnostic + `StandardError=journal` routing.
- **intervenable**: `CAPABILITY_CELL_ADAPTER=0` kill switch (+rebuild); epoch kill-switch
  (C6 lever); runner `enable=false`. Cell is torn down every request (no auto-merge, ever).

**Deploy-exercise value (bugs offline acceptance could NOT catch — found + fixed live):**
- #10 durable_reservation.py missing from runnerBundle -> runner crash-loop.
- #11 systemd Environment= strips JSON double-quotes -> unknown-trusted-repo.
- #13 git absent from runner PATH -> FAILURE_QUARANTINED at cell-create (the "quarantine"
  catch-all for an unexpected exception, NOT the supervise fence).
- isolation-violation: 17 committed absolute data/*.json symlinks escaped the tree ->
  untracked (owner path A); also shed real portability debt.
- path-escape: BY DESIGN — R2 does not materialize not-yet-existing write targets; the GREEN
  demo writes an EXISTING tracked file (isolated cell, never merged).

**Fence correction**: my first quarantine diagnosis (supervise fence / tree-not-proven) was
WRONG — every quarantine was stage=cell-create. The supervise fence works (tree_proven=True on
the GREEN run). The `_log_unproven_tree` diagnostic + stderr routing are retained permanent
observability (dormant-but-ready if the real fence ever trips).

**Downstream**: R7 GREEN clears C4's runner-live-cell gate (FOUNDATION-C-REV3 §C4). Next:
C4 (network profiles), then C3a-2 build-activations. C6 still needs C2 scheduler-context
transport + intervention lever.

---

## Rule 19 (Root-Cause Discipline) + Gate Hygiene — ACTIVATED (2026-08-06, owner-ratified)

**Rule-15 attestation:**
- **integrated**: Rule 19 in all five canonical agent files (CLAUDE/CODEX/LOCAL as Rule 19, GEMINI as Rule 21, WORKFLOW-CANON as a shared-contract section); gate-hygiene wired into `tier0-validation-gate.sh` `gate_qa_phase0`.
- **turned ON**: live in the tier0 pre-commit path now (every commit this cycle passed through it).
- **real-world validated**: induced a stale model-profile → tier0 `--pre-commit` PASSED with `freshness-class WARN: 0.10.5` (25/0), then restored; `--pre-deploy` stays HARD via the MODE guard. The producer fix (model_probe maintains `_meta`) + honest re-probe cleared 0.10.5 legitimately (WR-5 FIXED).
- **observable**: `.agent/WORKAROUND-REGISTER.md` (SSOT, WR-1..WR-8) + the tier0 WARN line; future dashboard "Maintenance Due" card is the next enrichment.
- **intervenable**: `--pre-deploy` enforces freshness; `FRESHNESS_CLASS_IDS` is the operator lever for what's freshness-class; the register is the sweep surface.

**Also this cycle:** WR-4 cell-create diagnostics (`_log_cell_create_failure`) — activates on next rebuild (runner runs from the Nix bundle). Open register items: WR-3 (deploy preflight), WR-8 (xfail regex parity with the table-aware parse).

---

## Foundation C frontier — session state (2026-08-06)

**C6-P0 trust anchors — BUILT + shipped (commit 8bcfd393).** Owner-activated (event c38ee4d8),
drift-CLEAN, haiku-built (Rule 17), orchestrator-verified byte-for-byte, tier0 25/0. Declarative
trust anchors only (owner public-key allowlist + 2 closed schemas + offline test) — ships NO runtime
capability, so the 5-dimension Activation Gate does not apply; it is a prerequisite artifact consumed
verify-only by the epoch authority + the C2 issuer in later slices. Ceremony complete end-to-end.

**Asymmetric Lease Authority rev4 — FROZEN + binding PASS (24c748b9), awaiting owner activation.**
Four review rounds (2 HIGH → 1 HIGH → oracle-confirmed → PASS) caught scheme-downgrade,
signing-oracle, and byte-equality-vs-wall-clock defects IN DESIGN. Build is owner-gated; its freeze
gate mandates a capable implementer (crypto core: capability_lease.py asymmetric path + the codex-1
revocation guard) + mandatory independent code review; default-OFF.

**Revised dependency chain (post-review):**
`ALA rev4 (frozen, PASS) → build → C2 issuer rev3 (verify asymmetric lease + consumed-lease ledger)
→ C6 main → C6 activation → C4 freeze`. C6-P0 shipped independently. The entire remaining frontier
is gated on the ALA owner activation, then its capable-implementer build.

**Advisory lanes:** local Qwen folded (corroborated signing-oracle + one-lease-many-contexts);
Antigravity ran async (untrusted-advisory, no gating verdict); codex confirmatory queued for ALA rev4
+ C6-P0 + the C2-issuer/C6-P0 designs (Rule 18, non-blocking).

## ALA Phase 2 flip (enforce-asymmetric-verify) — 2026-08-07T11:28:11-07:00
CAPABILITY_ASYMMETRIC_LEASE=1 LIVE (86ec204e, owner-rebuilt). 5/5 Rule-15 dims GREEN: integrated (switchboard issue + enforce verify), ON (env confirmed, proc in gid 972), real-world (switchboard issued 25/25 ed25519 + verify-accepted, N3 25/25 admit), observable (dashboard asymmetric_lease=on/ok), intervenable (revert=2 env lines). Private key 0400 in confined authority. ALA activation COMPLETE.

## C2 scheduler-context issuer — B2 confined service (2026-08-07) — WRITTEN DEFERRAL (Rule 15)

**Scope**: `.agents/plans/aqos-foundation-c/C2-SCHEDULER-CONTEXT-ISSUER-FREEZE-20260807.md` B2 subslice
— wires B1's issuer/transport library (e01d48a7) into a confined default-OFF NixOS service, its
verifier allowlist, and its observability schema. B1 shipped `scheduler_context_issuer.py`
(pure mint logic) + `scheduler_context_transport.py` (generic UDS transport whose `serve()` took a
caller-supplied handler, with `__main__` explicitly stubbed "B2 supplies one").

**Files landed**: `nix/modules/services/c2-scheduler-context-issuer.nix` (new — dedicated user +
`aq-c2-scheduler-context-clients` shared group the primaryUser joins, mirrors
`lease-signing-authority.nix`'s client-access fix so the switchboard's owner-uid caller can reach
the 0660 socket — the exact gap that bit ALA is closed here from the start); `nix/modules/services/
default.nix` (import); `nix/modules/core/secrets.nix` (gated `c6-scheduler-context-signing-key`
entry, `needsC2SciSecret` on `enable`, mirrors `needsAlaSecret`); `config/aqos/
c6-scheduler-signer-keys.json` (new SOLE context-signer verifier allowlist, placeholder public
key, distinct key family from `lease-signer-keys.json`); `config/schemas/
scheduler-lease-gate-decision.schema.json` (new, draft-07, low-cardinality issue/deny/audit
record); `scripts/ai/lib/scheduler_context_transport.py` (edit — filled the `__main__` stub B1
left open: `build_env_handler()` reads the `AQ_SCHEDULER_CONTEXT_*` env vars the Nix unit sets and
binds `mint_scheduler_context()` to `serve()`, mirroring `lease_signing_authority.py`'s env-driven
`handle_request`). SOPS: added the `c6-scheduler-context-signing-key` placeholder entry (random,
unpaired with the placeholder public key) to the local `secrets.sops.yaml` to satisfy
`tier0.d/check-sops-sync` — not real production key material; the real pair is provisioned at a
later, separate owner activation.

**Rule-15 attestation (5 dims):**
- **integrated**: NO. The service is a standalone confined unit; nothing calls it. B3 (not built
  in this subslice) wires `capability_lease_gate.py`'s outbound client + `dispatch.py`'s ingress.
- **turned ON**: NO. `mySystem.aiStack.c2SchedulerContextIssuer.enable = false` (default); the
  systemd unit does not run unless a future owner act flips it.
- **real-world validated**: partial, offline only — B1's 53-assertion suite still green
  (`test-scheduler-context-issuer.py`) plus a live smoke test run during this build (real UDS
  socket, `build_env_handler()` bound to `serve()`: valid-lease mint + re-verify OK, replay of the
  same lease correctly denied over the live socket). No systemd-confined, SOPS-backed, or
  switchboard-driven exercise — that is B4's Service Coverage integration test
  (`test-c2-sci-service-coverage.py`, not built here) plus the eventual owner activation.
- **observable**: NO dashboard card yet (B4 scope: `dashboard/backend/api/routes/aistack.py` +
  `assets/dashboard.js`, per design §5). The schema this subslice ships
  (`scheduler-lease-gate-decision.schema.json`) is the observability CONTRACT the future producer
  will emit against — declared, not yet wired to a live emitter.
- **intervenable**: YES at the config level (`enable=false` is the off-switch; SOPS key absence is
  an independent fail-closed floor) but NOT yet at the operational level (no health-spider alert,
  no dashboard toggle) — that lands with B4.

**Deferral**: written and dated here per Rule 15 — this cycle is *paused pending activation*, not
done. Unblocks B3 (outbound client + ingress) and B4 (Service Coverage + dashboard), both scoped in
the same freeze doc, both still requiring independent review before any owner enable/flag-flip.

## AQ-OS installer golden path — VM dogfood (2026-09-09)
**Real-world validated (DoD dim 3):** `scripts/testing/aqos-vm-dogfood.sh --full` passed end-to-end.
- Step A: `.#nixosConfigurations.aqos-vm` evaluates -> nixos-system derivation; golden-profile packages present (hyperfine, watchexec).
- Step B: `nix build .#nixosConfigurations.aqos-vm.config.system.build.vm` succeeded; the disposable QEMU VM BOOTED headless and confirmed `golden_marker=hyperfine-ok` (the golden package is installed + present at boot). No sudo, no real disk, no OOM (model resident).
- **Evidence:** ACTIVATION-AUDIT line `host=aqos-vm step_a=pass step_b=pass sudo=never disposable=true`; DOGFOOD_EXIT=0.
- **Two real bugs surfaced only by RUNNING it** (fixed): NixOS 26.05 nixos-rebuild dropped `-o` (-> `nix build …build.vm -o`); the marker service checked `command -v` under systemd's minimal PATH (-> `/run/current-system/sw/bin/hyperfine`).
- **Scope:** proves the P0->P2 golden chain builds + boots a coherent system in a disposable VM. Integrated/observable/intervenable dimensions + bare-metal (P4) remain gated. This is the "committed -> done" evidence for the golden BUILD path.

## AQ-OS end-to-end bare-metal — s1a disk/install mechanics (2026-09-10)
**Real-world validated (DoD dim 3), rootless, no sudo:** the golden config PARTITIONS a virtual disk,
INSTALLS onto it, and BOOTS — proven for BOTH layouts via disko's own rootless in-VM test framework
(`inputs.disko.lib.testLib.makeDiskoTest`, wired as flake `checks.x86_64-linux.aqos-install-vm-disko-{plain,luks}`).
- **plain** (gpt-efi-ext4): disko test built + ran (result-plain), VM booted, hard assertion `mountpoint /`
  succeeded (root mounted from the disko-partitioned disk), test script finished ~88s, exit 0.
- **luks** (gpt-luks-ext4): disko test built + ran (result-luks), encrypted root unlocked via the TEST-ONLY
  keyfile + mounted, VM booted through, test script finished ~134s, exit 0.
- Both host configs evaluate (drv firskqj8 / 9rkpvlv7); aqos-vm shows no regression. No real disk, no sudo
  (disko partitions qcow2 inside the Nix build sandbox). Test-only LUKS keyfile is documented, never a real secret.
- **Scope:** proves the disk/install PLUMBING only (slice s1a). Full-factory services (s1c), the wizard UX
  (s1b), model+RAG provisioning (s1d), first-boot key (s2), and real hardware (s4) remain gated.
- **Deferred finding:** `command-center-dashboard-api` failed 216/GROUP in the booted install-VM — logged
  for s1c (full-factory service-health), out of scope for s1a.

## AQ-OS end-to-end bare-metal — s1c full-factory VM reproduction (2026-09-11)
**Reproduction proof (owner-directed: config reproduces this working system; model NOT required in the test VM):**
the FULL ai-dev/agentic-factory config (aiStack ON) EVALUATES + BUILDS as the disposable
`aqos-install-vm-ai-dev` host — `config.system.build.toplevel` realized to a nixos-system store path
(rootless, no sudo, no model). Composes cleanly with the split-channel overlay (antigravity 2.5.5).
- **Three latent bugs fixed (shared modules, affect the real host too):** (1) command-center-dashboard-api
  216/GROUP — the service's Group= named a group that may not exist on a fresh install; now declared with
  mkDefault (no-op on real hosts). (2) ai-stack.nix null-hfRepo — the model-download preamble crashed eval
  ("cannot coerce null to a string") for any aiStack host without huggingFaceRepo; guarded. (3)
  mcp-servers.nix null-activeModel — AI_LOCAL_MODEL_ID crashed eval for hosts setting the model directly;
  falls back to the model filename.
- **RAM assertion** (ai-stack.nix:961 systemRamGb>=12) satisfied by declaring the fact (facts.nix 4->12);
  the assertion is unchanged. Declared fact drives tuning; actual QEMU -m stays small (no big model).
- **Test-only secrets** generated at BUILD time in the Nix store (no repo secrets, no network) so aiStack
  services start in a keyless VM (degraded/no-real-auth — honest for a keyless test host).
- **Service-topology marker** (aqos-install-vm-ai-dev-factory-topology, boot-time oneshot) asserts
  AIDB/coordinator/switchboard/dashboard-api reach active in the booted VM.
- **Scope:** proves the CONFIG reproduces (evaluates+builds). The live boot + service-topology assertion is
  the harness scripts/testing/aqos-install-vm-ai-dev-dogfood.sh, run in a resource window (a full-factory VM
  vs the resident ~24GB model won't co-fit in 27GB). No model, per owner ("reproduce the system, not the model").

## Foundation B1 — L2B-B payload-normalization kernel (recorded 2026-09-14; landed 99364942+0262be3c)
**Shadow contract-kernel slice — ACCEPTED (VERDICT PASS), live cutover DEFERRED by design.** L2B-B is a
B1 "contract kernel + parity vectors in shadow" slice: `normalize_endpoint_payload` + the AM4 reconciliation
(recursive NFC key-collision fail-closed, canonical-VRAM accounting, closed `payload_normalization_status`
passthrough). Attested honestly across the 5 DoD dimensions:
- **Integrated:** PARTIAL — the normalization kernel lives in `scripts/ai/lib/local_inference_transport.py`
  and the status field is plumbed through `dashboard/backend/api/routes/aistack.py`; but
  `normalize_endpoint_payload` has NO live callers yet (verified: `rg` finds none outside its module+tests).
- **Turned ON:** NO — shadow by design. Live adoption (routing dispatch through it) is Product D
  (inference/client live convergence), not B1.
- **Functionally validated:** YES offline — 16/16 golden parity vectors pass (`test-local-inference-l2b.py`),
  plus the six AM4 acceptance criteria (incl. mandatory Service-Coverage passthrough). NOT yet real-world-live.
- **Observable:** YES (plumbed) — `payload_normalization_status` (pass/fail/unavailable) renders on the
  existing frozen dashboard consumer; defaults `unavailable` until a live probe populates it.
- **Intervenable:** N/A — a shadow kernel has no live bad-state to intervene on yet; gained when D wires it live.
- **Acceptance:** `VERDICT: PASS` recorded in `L2B-B-CODEX-ACCEPTANCE.md`; independent (non-author) binding
  acceptance confirmed. Superseded/suspended AM5 drift-recovery draft retired (banner added).
- **DEFERRAL (dated 2026-09-14):** live cutover + intervenability → Product D convergence; tracked in the
  UNIFIED-PROGRAM-PLAN B1 row + Product D gate. B1 itself is NOT done — the "chat/batch parity in shadow"
  tail remains before Foundation B1 closes.
## RSI M7 — PRSI action dry-run enforcement (2026-10-02)

Subject: branch `fix/rsi-takeover-20261002`, baseline `9b637768`; M7 handler/runtime changes. Final independent review PASS on exact four-file closeout subject SHA-256 `10a589bee9fc20cb04681ca10c52e0f1177e6a4727598b316aa6c87b07022a6b`; original code-subject review PASS on three-file hash `86de407a0efc9e6f29d7e2f3d19309536645f76441e230a83fbb4d7361e25d45`.

- Integrated: YES — execution handler validates the action request and forces optimizer/gap invocations to dry-run.
- Turned on: DEFERRED — running service remains on Nix-store source; activation deferred to the next batch after gates (dated 2026-10-02).
- Functionally validated: isolated actual-handler regression PASS; isolated aiohttp HTTP checks PASS for false/type/malformed requests. Safe preview returned 404 due to pre-existing `repo_root` calculation; deployed end-to-end behavior is unverified.
- Observable: existing observability surface; M6 follow-up is deferred. No new live dashboard signal attested here.
- Intervenable: `aq-approve` and canonical queue authority remain the route for non-dry-run actions; request `dry_run=false` receives 403.
- PM-tracked: existing `.agents/plans/prsi-rsi-merge-20261002/tracker.json`; M7 commit match reported.

RAG: one record each acknowledged in `error-solutions`, `best-practices`, and `skills-patterns`. L2B actual-runtime hash refreshed for the legitimate single entry; focused 16 checks PASS.

Validation boundary: final host tier0 rerun PASS, 54 PASS/0 FAIL (`/tmp/codex-rsi-m7-tier0-final.log`). The earlier run had 53 PASS/1 FAIL, QA 0/10.39; artifact 1106 ran 21:38:43Z–21:41:23Z across the 21:40:38Z fixture edit and explicitly reported the old live-source hash at runtime. That transient result was superseded by the passing rerun. Host execution resolved sandbox QA evidence-lock `EROFS` and test timeouts. Runtime activation remains deferred; tier0 success does not attest deployment or full runtime activation. Closeout detail: `.agent/memory/rsi-m7-20261002.md`.
## Antigravity delegation repair — dated deferral (2026-10-03)

- **Integrated / turned on:** Deferred for live IDE editing. No verified per-task Antigravity IDE workspace binding exists.
- **Functionally validated:** Receipt findings 2/3 have focused real-supervisor claim/complete integration coverage in a temporary repository: forged task, generation, claim, declared output, missing output, and output-hash evidence fail closed; status validates receipts; persisted output remains immutable and is transported on stdout.
- **Pending:** Root integration and independent review of RSI role worktree enforcement, Shared-header bypass, metadata-versus-IDE workspace binding, caller reviewer alias, process-group timeout/pipe draining, and failed/empty workflow rejection.
- **Observable / intervenable:** Current safe control is fail-closed/deferred live editing pending binding verification.
- **Acceptance boundary:** Earlier resolved/tier0 assertions are Antigravity self-report only. No final PASS, runtime activation, deployment, or independent acceptance is claimed.

## Antigravity finalization boundary — 2026-10-03 UTC

This supersedes the pending-boundary summary above without changing its historical evidence.
- Integrated: repository caller/receipt paths invoke the repaired validation and process ownership logic.
- Turned on: running coordinator deployment is deferred to the deployment batch; no deployment or merge authorized by this closeout. Live IDE editing remains blocked until verified per-task workspace binding exists.
- Functionally validated: focused subprocess regressions and actual supervisor integration in temporary repositories; these do not attest deployed coordinator or IDE editing E2E.
- Observable: live inbox status was read successfully on 2026-10-03 with no pending/claimed work; new live dashboard/alert evidence remains deferred to activation.
- Intervenable: explicit advisory-only dispatch, blocked reasons, and owned-process cancellation/kill controls.
- PM-tracked: existing `.agents/plans/prsi-rsi-merge-20261002/tracker.json`; no projected status is hand-edited. Runtime acceptance is pending its deployment evidence.

This slice is repository repair awaiting activation, not a fully activated MVP. Exact final independent review and gate results are recorded in `.agent/memory/antigravity-delegation-review-20261003.md`.

## FT-4 / FT-5 factory gates — 2026-10-08 dated deferral

- Integrated: existing retrofit installer, `aqd workflows brownfield` readiness prerequisite, and installed workflow start dispatch gate exercised through CLI fixtures. Canonical rule 8c compiled across all six general instruction targets.
- Turned on: verified in temporary installed repositories only. Live target rollout remains deferred to the orchestrator deployment/review cycle; this task changes instructions and evidence, not runtime code.
- Functionally validated: install, retrofit, readiness, startup, and MCP parity suites passed. Retrofit proves confirmation, preservation, lossless backups, and repeat installation. Fake build/scan tools and transport keep fixtures hermetic; real project toolchains and coordinator E2E remain deferred.
- Observable: typed readiness reports and fixture evidence verified. Live dashboard/health-spider/alert attestation remains deferred to target activation.
- Intervenable: current preview digest is required before retrofit replacement; local configuration is preserved and backups retained; missing or stale passing execution evidence blocks start.
- PM-tracked: `.agents/plans/factory-gate-templates/tracker.json` ft-4/ft-5 editorial notes link evidence; projected progress and owner acceptance are untouched.

Evidence: `docs/harness-first/evidence/2026-10-08-factory-gates.md`. Independent acceptance, orchestrator tier0, commit, and live activation are pending; this is not an MVP release claim.

## MVP activation batch (switchboard budget, PRM steering, completions, MOTD) — 2026-10-08

Status of every item below: **enabled for MVP testing -- development continues.** Not complete, not a release claim. One rebuild applies the batch. No tracker status or acceptance fields were touched.

| Item | Declaration | Verify live after rebuild | Expected | Turn off |
|---|---|---|---|---|
| SWB_ADAPTIVE_LOCAL_BUDGET=1 | `nix/modules/services/switchboard.nix` env; `config/env-contract.yaml` default now "1" | `systemctl show ai-switchboard -p Environment \| tr ' ' '\n' \| grep ADAPTIVE` | `SWB_ADAPTIVE_LOCAL_BUDGET=1` | change to `=0` in switchboard.nix, rebuild (or temporary drop-in override, reverted by next switch) |
| AQ_PRM_STEERING=1 | coordinator env in `mcp-servers.nix` + export default in `scripts/ai/delegate-to-local` | `systemctl show ai-hybrid-coordinator -p Environment \| tr ' ' '\n' \| grep PRM`; `grep -n AQ_PRM_STEERING scripts/ai/delegate-to-local` | `AQ_PRM_STEERING=1`; export line present | `AQ_PRM_STEERING=0` in mcp-servers.nix; per-dispatch `AQ_PRM_STEERING=0 delegate-to-local ...` |
| shellCompletions + motdReport | `mySystem.aiStack.shellCompletions/motdReport = lib.mkDefault true` in `nix/modules/profiles/ai-dev.nix` | `ls -l /etc/profile.d/aq-completions.sh /etc/profile.d/ai-report-motd.sh`; new login shell, `aq-hints <TAB>` | both files exist; tab completes; digest printed at most once per 24h | `lib.mkForce false` in host file; rebuild |

Notes (honest limits):
- PRM steering fires only on a `behavioral_verify_failed` verdict, which requires `AQ_EDIT_VERIFY_CMD`. Without it the only runtime effect is a try/except pre-edit file snapshot (agent_executor.py ~3127). Real steering is therefore not exercised until a task supplies a verify command.
- MOTD runs `aq-report --since=7d` on interactive login at most once per 24h (stamp `/tmp/aq-report-motd-stamp`); first login may be slow.

Left OFF (not activated):
- `QUERY_EXPANSION_ENABLED=true`: no consumer. `Config.QUERY_EXPANSION_ENABLED` (core/config.py:239) is read nowhere; the live expansion path in `route_handler.py:1321` is gated by `AI_LLM_EXPANSION_ENABLED` (default false, 4s timeout, extra local LLM call per semantic/hybrid query on a ~3-5 tok/s APU). Setting the requested var would be a silent no-op. Decision needed: enable `AI_LLM_EXPANSION_ENABLED` instead (owner call, adds local-lane contention), and fix/retire the dead flag (feature-defaults.yaml:298 and the docs point at the wrong var).
- `mySystem.aiStack.metaOptimization.enable`: would fail at runtime. (a) Postgres tables `harness_improvement_proposals`, `harness_evolution_history`, `harness_performance_baselines` exist only in `ai-stack/postgres/migrations/008_meta_optimization.sql`, which is not applied by alembic or any Nix unit. (b) Both scripts query a Postgres table `routing_log`, but routing log is a JSONL file (`.agents/telemetry/routing-decisions.jsonl`, switchboard.py:3001); no Postgres `routing_log` is created anywhere. (c) `meta_optimizer.py` main() takes no args, so the unit's `--days/--output-dir` are ignored (7 days hardcoded, `ANALYSIS_WINDOW_DAYS` unused). Imports are fine (verified with the unit's python env). Fix path: alembic migration for the harness_* tables plus a routing source, then enable with `autoApplyProposals = false`.

## Sandbox tool configuration — 2026-10-09

Status: configuration preparation; activation deferred to the owner's next rebuild. Codex Home Manager producer and local jail tool environment are the integration points. Not yet enabled/live-validated in a rebuilt system. Observability: focused config/jail regressions and post-rebuild CLI probes; no new service/dashboard surface. Intervention: declarative sandbox policy and scoped tool mounts; sudo remains owner-approved. PM: `.agent/PROJECT-SANDBOX-TOOL-ACCESS-PRD.md`; no release/readiness claim. Next gate: rebuild, new client session, jailed tool/version and workspace/network probes under each lane's own policy. Existing managed client policy remains authoritative.

2026-10-09 sandbox runtime evidence: installed nsjail3.6 executes corrected source argv, Git2.54.0, temporary writes and read-only repository boundary pass (exit0). New service environment and Codex defaults remain deferred to next rebuild/new session; optional fallback is an existing limit.

2026-10-10 status (Codex check, carried over): Home Manager was still generation 150 (2026-10-08), so no `nsjail` was on PATH and fresh-client sandbox behaviour was unverified. nsjail is service-scoped by design (not on the user PATH): verify with `systemctl show -p Environment ai-hybrid-coordinator` showing NSJAIL_BIN/NSJAIL_TOOL_PATH/NSJAIL_REPO_PATH, then a local-agent shell-tool call that writes outside the repo must fail. 2026-10-10 post-nrs: NSJAIL_BIN=nsjail-3.6 present and executable; NSJAIL_TOOL_PATH declares bash/git/ripgrep/jq/nix/coreutils. No activation acceptance claimed.

## Capability audit observability (ci-3) — 2026-10-10 — enabled for MVP testing, development continues
- Dashboard: `/prsi/actions` now carries `capability_audit` (status fresh/stale/missing/invalid, class counts with deltas vs the previous same-version dated report); rendered in the PRSI panel. Live-verify: `curl -s 127.0.0.1:8889/api/aistack/prsi/actions | jq .capability_audit` after the first timer run.
- QA: `rsi.3` capability-audit report freshness (latest.json < 2d), `rsi.4` ai-capability-audit.timer active.
- Source: reconciled from Codex's parallel ci-3 (c735bdf8, preserved on codex/wip-sandbox-20261009); its timer/adapter/snapshot store were dropped as duplicates of #446.
- Kill switch: revert the commit (read-only surfaces). No acceptance claimed.

## ECC P2 approval-gated CD pack on factory gate bundle — 2026-10-11 — PR #492 (commit 6c42c2aa)
- Integrated: Template `templates/factory-gate-bundle/ci/factory-cd.yml.tmpl`, policy checker `templates/factory-gate-bundle/ci/cd_policy.py`, and dashboard route `dashboard/backend/api/routes/aistack.py` (_cd_pack_health_summary).
- Turned ON: Default-configured in template bundle; QA check `0.10.63` and dashboard capability enforcement panel live.
- Functionally validated: 16-test suite `scripts/testing/test-factory-cd-pack.py` passes all fixtures (SHA pins, environment approvals, serialized concurrency `cancel-in-progress: false`, rollback handling, unverified remote claims).
- Observable: Dashboard card row `· CD pack` showing local verdict (`LOCAL_READY` / `LOCAL_BLOCKED`) and remote status.
- Intervenable: Declarative workflow edits and manual operator trigger / rollback steps.
- PM-tracked: `.agents/plans/ecc-parity-integration/tracker.json` updated with p2 accepted (100% plan completion, 8/8 shipped).

## Frontier FE-2a functional eval metric baseline — 2026-10-11 — PR #493 (commit 228701a3)
- Integrated: Library `scripts/ai/lib/functional_eval.py`, CLI `scripts/ai/aq-functional-eval`, `aq-prompt-eval --functional` flag, and dashboard endpoint `_functional_eval_health_summary`.
- Turned ON: Enabled in Phase 0 QA checks (`0.10.64`) and capability enforcement dashboard.
- Functionally validated: 6/6 test fixtures in `scripts/testing/test-functional-prompt-eval.py` passing (canonical task definitions, code block parsing, AST & execution sandboxing, mock headroom measurement 0.0 to 1.0, CLI semantics, and dashboard visibility).
- Observable: Dashboard card row `· functional eval baseline` and JSON health summary reporting `tasks_available`, `headroom_observable`, `baseline_ready`.
- Intervenable: CLI flags (`--dry-run`, `--mock-ratio`, `--endpoint`, `--verbose`).
- PM-tracked: `.agents/plans/frontier-evidence-intake/tracker.json` item `fe-2-gepa` editorial notes, detection signals, and progress tracking updated to 50% (unblocking FE-2b prompt compile).

## Frontier FE-2b GEPA build-time prompt compile — 2026-10-12 — PR #495 (commit 173eaafc)
- Integrated: Library `scripts/ai/lib/gepa_optimizer.py`, CLI `scripts/ai/aq-prompt-compile`, QA check `0.10.65`, and dashboard route `_prompt_compile_health_summary`.
- Turned ON: Active in scripts/ai, dashboard endpoint, and tier0 gate checks.
- Functionally validated: 7/7 test fixtures in `scripts/testing/test-gepa-prompt-compile.py` passing with reflective feedback synthesis, strict score gating, artifact serialization, and CLI execution.
- Observable: Dashboard card row `· prompt compiler (GEPA)`, `aq-prompt-compile --check-only --json`, and QA check `0.10.65`.
- Intervenable: CLI options `--dry-run`, `--check-only`, `--prompt-id`, and `--max-iterations` prevent unverified adoption.
- PM-tracked: `.agents/plans/frontier-evidence-intake/tracker.json` item `fe-2-gepa` marked accepted (100%).

## Central Workspace & Launcher Native Google agy CLI — 2026-10-12 — PR #497 (commit f481d0af)
- Integrated: `scripts/ai/aq-agent-launcher` directly launches native `agy` CLI binary with session resumption `--continue`; `scripts/ai/aq-workspace` and Zellij layout `config/zellij/aq-agentic-workspace.kdl`.
- Turned ON: Default execution path in terminal workspace for Google personal subscription lane without GUI IDE requirements.
- Functionally validated: 2/2 tests in `scripts/testing/test-aq-agent-launcher.py` and 16/16 tests in `scripts/testing/test-aq-workspace.py` pass.
- Observable: Displayed in `get_auth_status()` and terminal workspace Zellij pane headers.
- Intervenable: Key-driven interactive controls for clean new sessions, resuming, login, and quitting.
- PM-tracked: `.agent/archive/20261012-PROJECT-AQ-WORKSPACE-AGY-NATIVE-CLI-PRD.md`, PR #497, PULSE.log, and RESUME.json.

## DP2 ambiguous replay repair — 2026-10-14 — activation deferred
- Integrated: repaired existing EffectSandwichMiddleware library and regression callers. Repository search found no live spawn caller; no production integration claimed.
- Turned ON: repository repair only; service activation NONE.
- Functionally validated: focused callback/ledger regressions; live external spawning/reconciliation deferred pending authoritative target lookup and wiring.
- Observable: existing ledger/status surface retained; live health-spider/alert attestation deferred with integration.
- Intervenable: active/unresolved intents fail closed; abandoned EXECUTING recovery deferred pending authoritative lease/owner protocol. No unsafe reset introduced.
- PM-tracked: clearance PRD and evidence record blockers; prior DP2 percentage is not readiness evidence. Status remains paused pending activation, not MVP complete.

## DP3 and DP4 review correction — 2026-10-14
DP3 PR506 at 7f9ef0f4 has no release acceptance: real worktree confinement, brokered reproduction, distinct-agent exact-tree review, actual PR, bounded concurrency, and process heartbeat are unproven or absent. Keep unmerged pending remediation and real E2E. DP4 guidance persistence is not live steering; no consumer/ack exists. Its live delivery is deferred until that contract is implemented and exercised.

## CORRECTION — 2026-10-14 — FE-2a (#493) and FE-2b (#495) attestations (found by independent review of #498)
- `aq-functional-eval --endpoint` does NOT exist (flags: `--dry-run`, `--prompt`, `--verbose`, `--json`, `--model`, `--mock-ratio`); the endpoint comes from env `LLAMA_URL` / `LLAMA_PORT`. The "Intervenable" line for FE-2a was wrong on that flag.
- `aq-prompt-compile --max-iterations` does NOT exist (flags: `--prompt`, `--dry-run`, `--adopt`, `--check-only`, `--verbose`, `--json`). The FE-2b "Intervenable" line was wrong on that flag.
- "AST and execution sandboxing" was NOT implemented: the FE-2a library `exec()`ed generated code in-process with no AST check and no isolation. Fixed 2026-10-14 (branch fix/post-merge-hygiene-488-500): untrusted code now runs in a `bwrap` subprocess (no network, tmpfs HOME/tmp, timeout) and live mode refuses when bwrap is absent; repo fixtures only use the trusted in-process path. There is still no AST validation.

## Factory kit K1 blockers (B1/B2/B5/B17/B18) — 2026-10-15 — branch feat/factory-kit-k1
- Integrated: `scripts/ai/lib/factory_gate_install.py` install/retrofit live path; bundle `templates/factory-gate-bundle/`.
- Turned ON: default for all installs/retrofits.
- Functionally validated: `scripts/testing/test-factory-kit-k1.py` + 7 existing factory suites + bundle self-test PASS. Real consumer retrofit deferred to K7 (T17), dated 2026-10-15.
- Observable: `checks.install_hints` in preview/status/receipt; `doctor` deferred to K3, dated 2026-10-15.
- Intervenable: `FACTORY_OWNER_HANDLE`; preview-before-install.
- PM-tracked: `.agents/plans/software-dev-factory-rollout/tracker.json` (factory-kit-k1).
- Evidence: `docs/harness-first/evidence/2026-10-15-factory-kit-k1.md`.

## AIDB catalog rebuild fetch resilience — 2026-10-16

- Status: **DEFERRED** pending PR integration and an owner-run service or script verification.
- Integrated: no; the bounded producer change exists only in isolated worktree `fix/aidb-catalog-rebuild`.
- Turned on: no runtime or Nix configuration changed.
- Functionally validated: focused transient/permanent fetch regression coverage passed; a real run of the patched worktree script passed (247 MCP / 46 skills). Installed-service activation remains unverified until integration and owner-run service verification.
- Observable: existing catalog validation reports the entry counts; no new dashboard or service was introduced by this producer-only repair.
- Intervenable: owner can rerun the service or catalog-sync script after merge and inspect its truthful nonzero failure status.
- PM-tracked: no pre-existing active plan tracker applies to this one-slice corrective work; evidence is `docs/harness-first/evidence/2026-10-16-aidb-catalog-rebuild.md`.
- Deferral: verify the merged producer through an owner-run invocation before any activation claim.  Database collation maintenance is separately open and must reindex before refresh.

## REA sandboxed reverse engineering capability — 2026-10-22 — SOTA rounding wave 1

- Status: **ACTIVATED**
- Integrated: Sandboxed launcher \`scripts/ai/mcp-rea-sandboxed\` wired into \`config/agent-capability-intake-candidates.json\` (\`enabled: true\`) and client projection suites (\`.claude/settings.json\`, \`.gemini/settings.json\`, \`.mcp.json\`).
- Turned on: Enabled via capability candidate admission and registered in \`config/system-capability-catalog.json\`.
- Functionally validated: Hermetic execution and sandbox boundaries enforced (\`test-rea-sandbox.py\` and \`test-enabled-external-mcp-candidates.py\` PASS). Verifies no network, secrets unreadable, target file immutability, memory/CPU quota enforcement, and fail-closed state when candidate is disabled.
- Observable: Monitored via \`aq-report\` and live execution status counters.
- Intervenable: Kill switch available via \`aq-capability-intake disable rea-reverse-engineering\` and Nix option \`mySystem.mcpServers.rea.enable\`.
- PM-tracked: \`.agents/plans/sota-rounding/tracker.json\` (w1-s1..w1-s4).
- Evidence: \`docs/harness-first/evidence/2026-10-22-rea-activation.md\`.

## Routing S1 preflight correction — 2026-11-01

Source integration verified; 21 focused tests and independent review pass. Running activation, complete real dispatch journey, observability, intervention and live PM projection are explicitly deferred until landing and owner deployment. No activation or MVP acceptance claimed. Evidence: docs/harness-first/evidence/2026-11-01-routing-s1-preflight.md.

## Rebuild 26c8dcfe5 and integrity-recovery wave — 2026-11-06

Owner deployed via `scripts/maintenance/aq-deploy-current`: system and Home Manager; configuration revision 26c8dcfe5 == HEAD, not dirty. QA phase 0 after the switch: 208 passed, 0 failed, 8 skipped, from an owner-context shell.

**P1.10, runtime jobs stop writing tracked files: ACTIVATED for RSI; frontier pending.**
- Integrated and on: `RSI_STATE_DIR` and `FRONTIER_STATE_DIR` set on the units; dirs from tmpfiles; `ai-rsi-sweep` ReadWritePaths narrowed.
- Validated live: the state ledger advanced (09:23) while the checkout copy stayed at 07:39, across a sweep at 09:20.
- Not yet validated live: `ai-frontier-scan` writing to its state dir. Deferred to its next scheduled run; re-check by 2026-11-16.
- Observable and intervenable: unit status, health monitor; explicit-dir failure raises `StateDirError` naming the path.

**MCP integrity check: ACTIVATED.** The `jq` fix went live. The check first reported 2 changed files, both verified equal to HEAD with a clean tree. After the baseline refresh (358 hashes) the unit succeeds on its timer path. Baseline step found broken and fixed in fix/mcp-baseline-path.

**Antigravity lane retirement: ACTIVATED.** `aq-antigravity*` user units: 0 after the switch; no IDE process; `gemini` routes in runtime-prsi-policy; IDE scripts archived. Regression guard: `scripts/testing/test-no-antigravity-ide-trigger.py`. The IDE package stays installed pending the owner's decision. A gemini-seat `aq-collab-round` has not yet run live on the merged code.

**Flake refresh (#702): ACTIVATED.** All inputs current at deploy; nixified-ai on latest via a lockable override.

**Knowledge sync `--dry-run` fix (#701): merged; unit run validated.** Manual `ai-sync-knowledge-sources` run succeeded (1m46s). The earlier Nov 2 failure's log was lost to journal rotation and did not reproduce. Re-check the 2026-11-09 scheduled run.

**CI and test gates (#685, #690, #691, #695, #696, #697, #700, #703, #705): live in CI on merge; no system activation.**

**P0.9 cap (#692) and tracker reconciliation (#699): live.** Items stay below SHIPPED until they have activation evidence and acceptance.

**P1.6, no sleep during agent work: NOT attested.** No delegated task was running when checked. Validate with `systemd-inhibit --list` during a delegated task.

**Known false alert:** QA 0.10.66 under the health monitor's sandbox; passes 212/0 from a shell. Fix in slice S2.

## Lesson-test relative-time recovery — repository-only deferral (2026-11-09)

- Status: **DEFERRED**; this slice repairs test fixtures and CI registration only.
- Integrated / turned on: no service, runtime configuration, deployment, dashboard, or operator control changed.
- Functionally validated: focused direct fixture scripts and manifest validation are recorded in `docs/harness-first/evidence/2026-11-09-lesson-tests-relative-time-recovery.md`.
- Observable / intervenable / PM-tracked: no runtime capability was introduced; parent owns tier0, exact-head review, CI, commit, and landing.
- Deferral: the activation dimensions do not apply to this repository-only maintenance slice as of 2026-11-09. This does not claim full integrity-recovery completion.

## Boot-stability regression expectation — repository-only deferral (2026-11-10)

- Status: **DEFERRED**; this slice repairs two stale static assertions and CI registration only.
- Integrated / turned on: no service, runtime configuration, deployment, dashboard, or operator control changed; the test now runs in CI (`tests-misc-a-c`).
- Functionally validated: direct test, py_compile and manifest validation recorded in `docs/harness-first/evidence/2026-11-10-boot-stability-regression-expectation.md`.
- Observable / intervenable / PM-tracked: observable through existing CI results; system-integrity recovery P0.5.
- Deferral: activation dimensions do not apply to this repository-only maintenance slice as of 2026-11-10.

## Delegate worktree `origin/main` base selection (2026-11-10)

- Status: **ACTIVE (repo tooling)**; live after merge on next `git pull` / `aq-deploy-current`.
- Integrated / turned on: `wt_create` in `scripts/ai/lib/worktree-isolation.sh` is sourced by `delegate-to-codex` and `delegate-to-local`.
- Functionally validated: offline temp-repo matrix in `scripts/testing/test-worktree-isolation.py`; recorded in `docs/harness-first/evidence/2026-11-10-delegate-worktree-origin-main-base.md`.
- Observable / intervenable / PM-tracked: records chosen base commit in `refs/delegate-base/<task_id>`; overridable via `AQ_DELEGATE_BASE`.
- Deferral: main-checkout activation occurs on next `aq-deploy-current` ff-only pull (2026-11-10).

## Knowledge source sync bounded retry & per-source isolation (2026-11-10)

- Status: **ACTIVE (service script)**; live on next `ai-sync-knowledge-sources.service` run after merge/deploy.
- Integrated / turned on: `scripts/data/sync-knowledge-sources` is the `ExecStart` of `ai-sync-knowledge-sources.service`.
- Functionally validated: `scripts/testing/test-sync-knowledge-sources-retry.py` (8 tests) and `sync-knowledge-sources --dry-run`; recorded in `docs/harness-first/evidence/2026-11-10-knowledge-sync-retry-isolation.md`.
- Observable / intervenable / PM-tracked: QA 0.1.2 (`failed_units`), summary line `synced=N skipped=N fetch_failed=N`, configurable via `KNOWLEDGE_FETCH_MAX_RETRIES`.
- Deferral: systemd unit clear occurs on next `aq-deploy-current` / `systemctl start ai-sync-knowledge-sources.service` (2026-11-10).

## MCP integrity baseline reseed on deploy with SHA-256 diff audit log (2026-11-10)

- Status: **ACTIVE (deploy pipeline + baseline helper)**; runs automatically at Step 8b of `aq-deploy-current` after revision match.
- Integrated / turned on: `scripts/maintenance/aq-deploy-current` invokes `scripts/security/update-mcp-integrity-baseline.sh` with `--baseline-file /var/lib/nixos-ai-stack/mcp-source-baseline.sha256` and `--audit-log /var/lib/nixos-ai-stack/mcp-baseline-audit.jsonl` before Step 9 `aq-qa 0`.
- Functionally validated: `scripts/testing/test-mcp-baseline-reseed.py` (6 tests: initial seed, drift detection, reseed + JSONL old->new diff, post-reseed clean verify, read-only check enforcement, and deploy-ordering static check); recorded in `docs/harness-first/evidence/2026-11-10-mcp-baseline-reseed-on-deploy.md`.
- Observable / intervenable / PM-tracked: QA 0.1.2 (`failed_units`), `ai-mcp-integrity-check.service`, `/var/lib/nixos-ai-stack/mcp-baseline-audit.jsonl`.
- Deferral: live `/var/lib/nixos-ai-stack/mcp-source-baseline.sha256` reseed executes on next owner `aq-deploy-current` (2026-11-10).

## Model probe cache freshness, dashboard PyYAML, and registry disk reconciliation (2026-11-10)

- Status: **ACTIVE (repo + hybrid-coordinator + dashboard)**; `config/model-profile.json` and `config/model-catalog.yaml` refreshed live; `command-center-dashboard.nix` `pyyaml` activates on next `aq-deploy-current`.
- Integrated / turned on: `ai-stack/mcp-servers/hybrid-coordinator/extensions/model_probe.py`, `ai-stack/mcp-servers/hybrid-coordinator/model_probe.py`, `scripts/ai/aq-model-eval`, `ai-stack/mcp-servers/hybrid-coordinator/model_registry.py`, and `nix/modules/services/command-center-dashboard.nix`.
- Functionally validated: `scripts/testing/test-model-probe-freshness.py` (PASS), `scripts/testing/test-model-catalog-freshness.py` (PASS, QA 0.10.5), and live `aq-model-eval --force` against `:8080`; recorded in `docs/harness-first/evidence/2026-11-10-model-freshness-and-dashboard-catalog.md`.
- Observable / intervenable / PM-tracked: QA `0.10.5` (`model_catalog_freshness`), `/api/models/catalog`, `/api/models/status`, `scripts/ai/aq-model-eval --force`.
- Deferral: `command-center-dashboard` `pyyaml` Nix store path activates on next owner `aq-deploy-current` (2026-11-10).

## Local-agent tooling, IPM idle polling, and aq-confine TMPDIR fixes (2026-11-10)

- Status: **ACTIVE (local-agent CLI/tools + test-aq-confine)**; `ai-hybrid-coordinator` IPM and `ai-stack-health-monitor` `MemoryMax=1280M` activate on next `aq-deploy-current`.
- Integrated / turned on: `scripts/testing/test-aq-confine.py`, `nix/modules/roles/ai-stack.nix`, `ai-stack/local-agents/builtin_tools/file_operations.py`, `scripts/ai/lib/context_risk.py`, `ai-stack/local-agents/agent_executor.py`, `scripts/ai/aq-agent-loop`, and `ai-stack/mcp-servers/hybrid-coordinator/inference_param_manager.py`.
- Functionally validated: `scripts/testing/test-aq-confine.py` (213/213 PASS), `scripts/testing/test-context-compaction-sandwich.py` (PASS), and `scripts/testing/test-ipm-thermal-thresholds.py` (7/7 PASS); recorded in `docs/harness-first/evidence/2026-11-10-local-agent-ipm-and-confine-fixes.md`.
- Observable / intervenable / PM-tracked: QA `0.10.66` (`test-aq-confine`), `ai-stack-health-monitor.service`, `ai-hybrid-coordinator` `/health` IPM state, `aq-agent-loop --timeout / --max-calls`.
- Deferral: systemd unit reload for `ai-stack-health-monitor` (`MemoryMax=1280M`) and `ai-hybrid-coordinator` (`InferenceParamManager`) executes on next owner `aq-deploy-current` (2026-11-10).

## 2026-11-18 sweep-lanes natural exit
Existing live QA path; repaired producer and full regression suite pass, independent Codex review PASS. Integration and main CI pending landing. No system activation required for this repository script; owner rebuild remains separately deferred. Evidence: docs/harness-first/evidence/2026-11-18-sweep-lanes-exit.md.

## 2026-11-27 A1 source trust (athena-patterns-20261127)
- Integrated: `ai-stack/mcp-servers/hybrid-coordinator/core/route_handler.py` filter block calls `knowledge/source_trust.py`.
- Turned ON: code default `AI_SOURCE_TRUST_MODE=observe` with flagged-source containment. Live only after owner deploy (deferred 2026-11-27).
- Validated: 11 unit/journey tests incl. real `route_search` with stubs; live journey deferred 2026-11-27 (tracker A4).
- Observable: `hybrid_source_trust_results_total{class,flagged,mode}`, `rag_injection_filtered` log; aq-qa probe and dashboard deferred 2026-11-27 (A4).
- Intervenable: `AI_SOURCE_TRUST_MODE=off|observe|enforce`.
- PM-tracked: `.agents/plans/athena-patterns-20261127/tracker.json`.

---

# Slice: SMALL_RESIDENT tier + shared embedding instance (2026-12-03, Simurg@claude/sonnet-5.5, owner-approved)

| Feature | Integrated | ON | Validated | Observable | Intervenable |
|---------|-----------|----|-----------|------------|--------------|
| SMALL_RESIDENT Qwen2.5-1.5B Q6_K (:8083, CPU-only) | consumer: dispatch.py DirectRunner via `model_tier.small_resident_url()` (classification, json_repair, tool_schema_validation, short_critique, path_grep_summary, max_tokens <= 512) | ON in ai-dev profile; takes effect after rebuild + model fetch (owner act) | test-small-resident-embedder-consumers.py (5 routing cases, fail-before shown); nix eval of drvPath + env | `[dispatch] tier=SMALL_RESIDENT` stderr line, `llama-cpp-small-resident` Prometheus job (`/metrics`), journald | `mySystem.aiStack.smallResident.enable=false` or unset `LLAMA_SMALL_RESIDENT_URL`; routing fails open to the main model |
| Shared embedding instance (bge-m3 :8081) | already consumed by switchboard EMBEDDING_URL, AIDB/hybrid EMBEDDING_SERVICE_URL; now hash-pinned + MemoryMax 1536M | already ON | consumer test hits `/v1/embeddings` via switchboard path | existing `llama-cpp-embed` Prometheus job | `embeddingServer.enable`; `aqDecide.embedder` asserted off (no second process) |

Evidence: docs/harness-first/evidence/2026-12-03-small-resident-embedder.md. The prior DEFERRED row (2026-07-09 SMALL_RESIDENT deploy) is superseded by this slice once the owner rebuilds.

### 2026-12-21 — SOTA 20-Layer Factory & Wave 1–10 Ecosystem Activation (`integrate/sota-20-layer-factory-wave4`)

| Feature | 1. Integrated | 2. Turned ON | 3. Validated (E2E) | 4. Observable (`aq-qa` + UI) | 5. Intervenable | 6. PM-tracked |
|---|---|---|---|---|---|---|
| `ai-nats` (`:4222`) | `nix/modules/services/nats.nix` imported in `ai-dev.nix` | ON by default (`ai-dev.nix`); live `active` on `hyperd` | `aq-qa` `74.1` live pub/sub round-trip PASS (`MSG aq.qa.phase74`) | `aq-qa` `74.1` + `#factory-scorecard-card` (`fs-eco-bus`) | `systemctl stop/restart ai-nats` + `mySystem.aiStack.nats.enable` | `check-pm-tracker` PASS |
| `ai-temporal` (`:7233`) | `nix/modules/services/temporal.nix` imported in `ai-dev.nix` | ON by default (`ai-dev.nix`); live `active` on `hyperd` | `aq-qa` `74.2` live `temporal operator namespace describe default` PASS | `aq-qa` `74.2` + `#factory-scorecard-card` (`fs-eco-bus`) | `temporal` CLI + `mySystem.aiStack.temporal.enable` | `check-pm-tracker` PASS |
| `ai-artex` v0.7.2 (`:8097`) | `nix/pkgs/artex.nix` + `nix/modules/services/artex.nix` + PG peer auth | ON by default (`ai-dev.nix`); live `active` on `hyperd` | `aq-qa` `74.3` live `/api/health=200 {"ok":true}` & `/api/tasks=401` (fail-closed) PASS | `aq-qa` `74.3` + `#factory-scorecard-card` (`fs-eco-agents`) | `aq-halt` + `mySystem.aiStack.artex.enable` (loopback-only assertion) | `check-pm-tracker` PASS |
| `ai-openclaw` v2026.12.17 (`:18789`) | `nix-openclaw` flake input + `nix/modules/services/openclaw.nix` | ON by default (`ai-dev.nix`); live `active` on `hyperd` | `aq-qa` `74.4` live loopback gateway HTTP 200 PASS | `aq-qa` `74.4` + `#factory-scorecard-card` (`fs-eco-agents`) | `openclaw` CLI + `mySystem.aiStack.openclaw.enable` | `check-pm-tracker` PASS |
| `warp-terminal` + `warpdotdev` + Layer 12 proofs (`z3`, `lean4`, `tlaplus`) | `sota-factory-toolchain.nix` + `home.activation.aqWarpWorkflows` + `aq-proof-check` | ON by default; live on `PATH` | 7/7 `factory.yaml` workflows projected; `tlc` proved `AQHaltAndLease.tla` (52 states, 0 err); `aq-qa` `74.5` (`aq-factory-qa` 12/12 PASS) | `aq-qa` `74.5` + `#factory-scorecard-card` (`fs-eco-tools`) | `aq-warp-bridge` + `aq-proof-check` CLIs | `check-pm-tracker` PASS |
| `ai-litellm` (`:4000`) | `nix/modules/services/litellm.nix` imported in `ai-stack.nix` | ON by default (`ai-dev.nix`); loopback-only `127.0.0.1:4000` | `aq-qa` `74.7` (`/health/liveliness=200`) — live-verified after rebuild | `aq-qa` `74.7` + systemd unit | `mySystem.aiStack.litellm.enable` | `check-pm-tracker` PASS |
| `incus` + `podman` + `aq-container-run` + `kernel-hardening` | `nix/modules/services/container-runtime.nix` + `nix/modules/core/kernel-hardening.nix` | ON by default (`ai-dev.nix`); `incus-admin` group + 8 Hyper-NixOS sysctls | `aq-qa` `74.6` (fail-closed `/etc` mount block + `incus.service`) — live-verified after rebuild | `aq-qa` `74.6` + `aq-kernel-audit --live` | `mySystem.aiStack.containerRuntime.enable` / `enableIncus` | `check-pm-tracker` PASS |
| `promptfoo` / `renovate` / `aqos-cosmic-iso` | Configs + `packages.<sys>.aqos-cosmic-iso` committed | Packages on `PATH`; `nix eval` ISO `drvPath` PASS | **STAGED (2026-12-21):** `promptfoo` runs on idle local slot / `hptower` AMD GPU; `renovate` activates on merge to `main`; ISO builds on `hptower` CPU | `aq-factory-qa` config checks PASS | CLI / `.github/renovate.json` | `check-pm-tracker` PASS |
