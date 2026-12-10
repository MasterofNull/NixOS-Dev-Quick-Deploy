VERDICT: PASS_WITH_FOLLOWUPS

Reviewer: Simurg@claude/sonnet-5.5, substituting for Gemini (quota exhausted). Author lane was Codex, so independence holds. Subject: PRD-draft.md (66 lines). Date 2026-12-09. Read-only; no live system state checked.

## Findings

| # | Sev | Claim / issue | Evidence | Fix |
|---|-----|---------------|----------|-----|
| 1 | Medium-leaning-Low (follow-up, gates slice 4) | "A trusted review receipt binds lesson digest + evidence + guard" assumes a mechanism that does not exist. `aq-review-receipt` binds a PR review claim (repo, PR, head, tree, base, policy) to a delegation-registry run and is "detection-grade only ... not cryptographically signed". Receipts are not lesson- or guard-shaped. PRD hedges in Open Q2 but slice 4 is still "frozen". | scripts/ai/aq-review-receipt:4-10 | Freeze design as: lessons ship as repo files in a normal PR; the promoter reads only lessons from merged main whose PR has a valid existing receipt; binding = merge commit + receipt id + guard test path. No new receipt type. State that forgery-proofing is not claimed. |
| 2 | Medium-leaning-Low (follow-up, gates OSV part of slice 2) | OSV adapter depends on a closure SBOM the sweeper cannot reach. SBOM is a CI artifact; sweeper is a `systemd.user` unit with no CI credential path. PRD defers this to Open Q1 yet freezes slice 2. | .github/workflows/security.yml:221-230,248-252; nix/modules/services/durable-sweeper.nix:40-56 | Choose the SBOM source in the PRD: local `aq-closure-scan --sbom` against the running closure (scripts/security/aq-closure-scan:7,10, already exists), cached with digest, refreshed daily not per tick. Expect few OSV-eligible PURLs (mostly Nix/generic components); PRD already requires measured coverage, which is right. |
| 3 | Low | aq-qa registration cite imprecise. Lines 6-8 are type imports. Registration is three edits in `scripts/testing/harness_qa/phases/__init__.py`: import block (:14-18), dict (:20-44), `ALL_PHASES` (:57-60). phase72 `_check_72_2` text-checks registration only for phase71, so a new phase has no automatic guard. | phases/__init__.py:6-8,14-18,57-60; phases/phase72.py:91-110 | Cite precisely. Minimal-code option: add the check to the existing `scripts/testing/harness_qa/phases/rsi.py` (already RSI-scoped) and avoid a new module and registration. |
| 4 | Low | aq-qa discovery: `scripts/ai/aq-qa` execs `scripts/ai/lib/harness_runner.py` -> `harness_qa.main` (Python registry) when present; `_aq-qa-bash` is only a fallback if the runner or python3 is missing, and is a hand-written `run_phase_N` list with no advisory/sweeper check. So registering in `scripts/testing/harness_qa/phases/__init__.py` is correct for the primary path; the bash fallback will not run it. | scripts/ai/aq-qa:50-60; scripts/ai/lib/harness_runner.py:2-17; scripts/ai/_aq-qa-bash:907,917 | One sentence in PRD accepting that. |
| 5 | Low | Facts writer limits not mentioned: facts truncated to 500 chars and capped at 8 per call; "queued" counted as stored. No external key or revision upsert exists in the handler, so the "broker-enforced unique key" is new broker work, not extension. A `/memory/supersede` route family exists (candidate for revoke/supersede) and the PRD omits it. | ai-stack/mcp-servers/hybrid-coordinator/memory/memory_service.py:10,53-56,84-90,193 | Store short pointer facts (lesson id, revision digest, repo path) with full text in the repo file; use supersede routes for revocation; scope keyed writes as an explicit slice-4 sub-task with readback verification. |
| 6 | Low | Test gate unnamed. Brief requires a tier0/aq-qa check; PRD says only "offline contract fixtures via the existing tier0 wrapper". | PRD line 54 | Name a fixture test file under scripts/testing/ and its tier0/run-ci-checks registration. |
| 7 | Low | No plan dir / editorial `tracker.json` (Rule 20a), and no explicit Rule 17 model override per slice. | CLAUDE.md Rules 17, 20 | One line each. |
| 8 | Low | State path ambiguity is resolvable from code: `get_state_path` picks `/var/lib/aq-durable-agent` if writable else `~/.local/share/...`; dashboard summary reads both. | scripts/ai/aq-durable-sweeper:44-52; dashboard/backend/api/routes/aistack.py:7638-7643 | Keep "verify live", note both paths already handled. |
| 9 | Low | `durableSweeper.enable` defaults true, interval 60m. "Owner enables scheduling separately" therefore needs a new option defaulting off, wired into `tickRunner` like `--with-radar`; PRD does not say so (Rule 13 declarative). | durable-sweeper.nix:14-20,23-35; aq-durable-sweeper:328 | State a new `advisorySchedule` option, default off. |

No materially false evidence. Security posture is strong (fetch allowlist, redirect validation, byte/page bounds, inert text, no auto-suppression, fail-closed on empty/malformed responses). Residual risk: lanes share one Unix user (aq-review-receipt:9-10), so "collector has no promotion credentials" holds only if promotion is a separate step reading merged main (Finding 1). No parallel component is introduced; the only new files are record files and fixtures.

## Citation verification

| Citation | Result |
|---|---|
| aq-radar-ingest:178-216 (GHSA/KEV, `[:limit]`, swallow `except Exception: pass`) | Confirmed; no OSV branch |
| aq-radar-ingest:254-275 (score before write, skip existing filename) | Confirmed (loop starts ~:250) |
| frontier-radar-registry.json:14-17 (osv-dev) | Confirmed; falls to `fetch_security_advisories`, returns [] for unknown source |
| aq-durable-sweeper:31-32, 62-63, 328 | Confirmed; `cursor_tokens` unused elsewhere |
| durable-sweeper.nix:14-20, 48-56 | Confirmed |
| security.yml:221-229, 248ff | Confirmed (SBOM `nix-closure.cdx.json`, upload `nix-closure-scan`); closure equivalence unverified, as PRD says |
| security.yml:157 | Confirmed (grype expiry gate) |
| TRIAGE.md:1-12; .grype.yaml:1-15 | Confirmed |
| rsi_sweep.py:427-454 | Confirmed (stale -> "unknown") |
| seed-rag-knowledge.py:1985-1987, 2012-2014, 2058 | Confirmed (glob *.json, uuid4) |
| memory_service.py:53-90 | Confirmed |
| aistack.py:9861 | Confirmed |
| phases/__init__.py:6-8,57 | Partly wrong: :57 correct, :6-8 are type imports (Finding 3) |

Unverifiable here (PRD flags them): effective timer state, real SBOM ecosystem counts, provider pagination and rate limits.

## Coverage of brief requirements

| Required item | Status |
|---|---|
| Record schema fields incl. stale | Covered |
| Facts vs hypothesis marking | Covered (Origin column) |
| Evidence rules | Covered |
| OSV adapter coverage from SBOM | Covered in method; SBOM source unresolved (F2) |
| Dedup CVE/GHSA/OSV | Covered (publisher-asserted aliases only) |
| Incremental cursors via cursor_tokens | Covered |
| Visible fetch failures | Covered |
| Source freshness | Covered |
| Re-verification of unresolved | Covered |
| Triage import + freshness | Covered |
| Reviewed promotion, idempotent ids | Design covered; receipt and keyed upsert unproven (F1, F5) |
| Dashboard visibility | Covered (existing /durable/sweeper) |
| aq-qa check | Covered, imprecise (F3, F4) |
| Acceptance tests | Covered; test file unnamed (F6) |
| Frozen MVP scope, non-goals | Covered |
| Slices with owner + lane | Covered (generic owners; no explicit model override, F7) |
| Rollback | Covered |
| Owner acts | Covered (rebuild, enable scheduling and promotion) |
| Minimal-code / no new aq- commands | Covered |

## Open-question positions

1. Closure artifact: generate locally with the existing `aq-closure-scan --sbom` (scripts/security/aq-closure-scan:7,10) against the running closure, cache with digest and revision, refresh daily. The CI artifact has no credential path to a user systemd unit. Live-check that the sweeper identity can run it (`_nix_run`, aq-closure-scan:49); if too heavy, run it outside the per-tick path. Expect a small first OSV-eligible count.
2. Receipt and broker: no existing receipt binds lesson and guard digests (aq-review-receipt is PR-scoped and unsigned). Do not invent one; bind via merged-PR receipt + merge commit + guard path. The broker handler has no keyed upsert (memory_service.py:53-90); the supersede routes (:10,193) can handle revocation. Use `uuid5(namespace, lesson_id+collection)` for RAG point ids on the advisory-lesson path only (current seeder uses uuid4, seed-rag-knowledge.py:2058), keeping paper readers compatible.
3. Daily completion and 48h freshness: plausible against an hourly tick but unproven; unauthenticated GHSA limits are tight. Make interval and stale threshold Nix options, use a token only if one already exists via the secrets path (no new key), and tune from the two live timer cycles the PRD already requires.
