VERDICT: PASS_WITH_FOLLOWUPS
FREEZE: PLAN_READY_WITH_FOLLOWUPS

Reviewer: Claude Sonnet 5.5 (independent of the Codex author lane). Gemini is out of quota and was not used. Subject: PRD-rev3.md. Read-only review; citations re-checked with sed -n / rg / ctx_read.

## 1. Owner requirements (REV3-REQUIREMENTS)

| # | Requirement | Met? | Evidence |
|---|---|---|---|
| 1 | One catalog, no separate store | Partly | Stated twice (lines 4, 12). The physical store is never named (see M1). |
| 2 | origin on every record and assertion; controlled vocabulary | Yes | Line 12 (per-assertion origin; record origins are the union), line 16 (all 12 sources, extensible by configuration), lines 17-18 (native_id, locator, retrieved_at, kind). |
| 3 | AQ-YYYY-NNNN, aliased to upstream; agent links are hypotheses | Yes | Line 22: publisher-asserted merge only, agent link stays a hypothesis until an independent review, conflicts quarantined, redirects kept. Counter storage is not specified (M1). |
| 4 | Metadata-only extra sources; candidates with ToS; MVP marked | Yes | Lines 45-54: MVP = GHSA/KEV/OSV; NVD, EPSS, Exploit-DB, NixOS/Debian trackers, vendor advisories deferred, each with a ToS-verification precondition. Line 50 forbids dereferencing exploit links and acquiring payloads or PoC code. |
| 5 | Seed records from tool-eval A-H | Yes | Lines 26-39: six records, each with pattern, trigger, mechanism and guard. Start as `reported` and are verified before advancing. |
| 6 | Same review gate for bad-pattern lessons | Yes | Line 67: "Internal and external lessons follow the same gate"; enforced at every export entry including legacy ingestion. |

## 2. Rev2 local-review concerns

- Medium (slice-4 reviewer, artifacts): resolved. Lines 82-84 name the Security Acceptance Reviewer role, eligibility, recorded fields and an exact artifact list.
- Low (uuid5 namespace): resolved. Line 69 fixes the namespace UUID and the name encoding.
- Low (CycloneDX validation): resolved. Line 59 requires an offline schema check pinned by specVersion, with the schema digest pinned in slice 2.
- Low (cache eviction): resolved. Line 60 gives the eviction rule, the pin rules and the integrity rehash.
- Low 5 (tier0 script existence): the "false positive" claim is correct. tier0-validation-gate.sh has the tier0.d extension loop. See L1 for line drift.

## 3. Citation re-verification

Verified accurate:
- config/frontier-radar-registry.json:14-17 (osv-dev entry).
- scripts/ai/aq-radar-ingest:178-216 (GHSA and KEV branches only; no OSV branch; `except Exception: pass` at 214-215). 254-275 (the `cve_national_authorities` dispatch).
- nix/modules/services/durable-sweeper.nix:14-56 (tickRunner with no advisory flag; `intervalMinutes` is the only option).
- scripts/ai/aq-durable-sweeper:44-52 (state path fallback).
- dashboard/backend/api/routes/aistack.py:7638-7643 (system path, then home path).
- scripts/security/aq-closure-scan:114-126 and 455-458 (`--sbom`, `--target`).
- scripts/ai/aq-review-receipt:4-10 (detection-grade, shared Unix identity).
- memory_service.py:53-90 (8 facts per call, 500 characters, `queued` counted as stored) and 193-194 (superseder routes).
- .grype.yaml:1-15, TRIAGE.md:1-12 and security.yml:157 (the grype-ignore-expiry gate).
- Seed evidence: D:49 (hardcoded 127.0.0.1:8003), H:31 (aq-delegate launches the interactive TUI), H:34,66 (Codex reviewer sandbox bypass and edit mode), B:59 (the skill's steps run `nixos-rebuild`/`systemctl`).
- gpt-6.2-sol appears in config/model-coordinator.json and in evidence files.

Findings on citations:
- L1: tier0-validation-gate.sh:1479-1494 has drifted. The main checkout is now 1545 lines and the tier0.d loop sits at about 1469-1486. The cite was right for the 1535-line version. The main checkout is changing under other sessions. Cite by symbol (`TIER0D`) instead of line numbers.
- L2: seed-rag-knowledge.py:1985-1987 and 2012-2014 point at `papers_to_*` loaders. They are weak anchors for the ingestion path. The one concrete fact, that the current code uses `uuid.uuid4()` at line 2058, is right, but the PRD never says why that line matters. Add one clause.
- L3: the "swallowed fetch error" seed cites C:88, which describes a swallowed 401 in aq-trading (`curl -sf`), not the radar-ingest catch. Both are real. Cite the seed as two anchors, or cite C:88 as the same pattern and `aq-radar-ingest:214-215` as the target. The H:62 anchor is dense; the grep fix is at the line 115 payload reference.
- L4: the evidence directories are not tracked. C and H exist only in the worktree. Line 28 already says to pin by committed snapshot and digest. Make this a slice-1 entry gate.

## 4. Risks

- M1 (Medium): the catalog's physical store and the AQ counter are never named. The PRD says "same store and schema" and "transactionally", but a reviewer cannot verify "no separate store" or "reuses existing state". Candidates are the existing durable-sweeper state, Postgres, or AIDB; that is a design decision. Slice 1 must name the store. It must reuse existing state. If it is not a new database, it must say which one, and the AQ sequence must live in the same transaction scope as the record insert. A JSON state file under a shared Unix identity cannot give "transactional AQ allocation" without a lock design. Add this as a slice-1 pre-condition that is frozen before coding starts.
- M2 (Medium): scope and UI. Owner direction of 2026-11-27 (memory: core MVP before GUI rework, UI only for honesty fixes) conflicts with slice 3's dashboard panel with origin filters. Slice 3's RSI CheckResult and API extension are consistent with that direction. The panel should be explicitly deferred or labeled an honesty/visibility fix. A feature freeze note from 2026-10-27 may still apply; confirm it is lifted.
- Security, source admission: the exploit-DB posture is sound. It is deferred, allowlisted to metadata, never dereferences links, and treats source text as inert. Gap: the controlled vocabulary lists `exploit-db` and `epss` while the adapters are deferred. Say that vocabulary membership does not enable an adapter. The configuration should fail closed on an unadmitted source.
- Fail-closed: schema-invalid or missing SBOM fails inventory acquisition; prior evidence is preserved and coverage is marked unknown; partial failure keeps the previous watermark. Good. The radar ingest `except: pass` is called out as a seed, and slice 2 must also fix it for the OSV and GHSA branches; the PRD implies this through "distinguish successful empty result from missing coverage". Make it an explicit slice-2 acceptance item.
- Unverified claims: slice 2 relies on `aq-closure-scan` working as the sweeper user, which is stated as "measure runtime and verify tool access". That is correctly framed as a task, not a fact. Dashboard state-path agreement is framed as "verify". The Debian tracker source name is "to register". No claim is stated as proven that is not.
- Lesson gate: the receipt is detection-grade only. The PRD says so (line 67) and does not overclaim. The PRD should say in one clause that receipt verification, not receipt possession, is the gate.

## 5. Freeze

PLAN_READY_WITH_FOLLOWUPS. Requirements 2-6 are fully met. Requirement 1 is met in intent but not checkably.

Frozen-scope conditions (not blockers to freezing the plan; both must be settled before slice 1 coding):
1. M1: name the store and the AQ counter location, reusing existing state; add a concurrency acceptance test against that store.
2. M2: mark the slice-3 panel as visibility-only or deferred; confirm the freeze status.

Followups: L1 to L4; the vocabulary versus adapter enablement clause; an explicit `except: pass` fix in slice 2.
