# Security advisory catalog MVP — PRD revision 2

## Changes from rev1

| Review finding | Decision |
|---|---|
| 1. Lesson approval | Promote a lesson from merged `main` using the existing PR review receipt, the merge commit and a passing guard at its repository path. The receipt retains its existing PR scope and format. |
| 2. OSV inventory | Generate CycloneDX locally against the running closure with `scripts/security/aq-closure-scan --sbom`. Cache by digest and refresh daily outside the per-page collection loop. |
| 3–4. QA registration and fallback | Extend the registered Python RSI phase. The legacy `_aq-qa-bash` fallback lacks this check and cannot supply activation evidence. |
| 5. Memory and RAG | Keep lesson text in Git. Write short, keyed pointer facts, use the broker’s supersede routes and verify current-state readback. Use UUIDv5 point IDs on the advisory RAG path. |
| 6–7. Delivery gates | Name the fixture suites and tier0 entry point, require an editorial `tracker.json`, and specify an implementer lane and model override for every slice. |
| 8–9. Runtime state and scheduling | Verify the state path selected by the deployed service identity. Add a separate Nix `advisorySchedule` option defaulting to `false`. |

## Outcome and scope

For an identified running NixOS closure, an operator can answer which advisories apply, what evidence supports each disposition, what remains unknown or overdue, and which reviewed defensive lessons have a passing regression guard. This revision freezes the MVP design. Runtime activation and release acceptance require the evidence below.

Extend radar ingestion, the durable sweeper, RSI, the existing dashboard and the existing knowledge clients. Process advisories before radar’s keyword relevance scoring. GHSA and KEV already have fetch branches, while OSV is listed in the registry without an implemented fetch branch. Ordinary research ingestion keeps its existing behavior. See `scripts/ai/aq-radar-ingest:178–216,254–275` and `config/frontier-radar-registry.json:14–17`.

## Record and evidence contract

Use versioned advisory JSON. Each assertion carries its origin, evidence locator, source revision or digest, and observation time in UTC. Unknown values carry a reason.

| Record element | Required content |
|---|---|
| Publisher assertion | Native ID, explicit aliases and relationship types, publisher, advisory URL, publication/modification dates when supplied, retrieval time, withdrawal status, release or patch permalink. Preserve disagreements and prior revisions. |
| Package scope | Ecosystem, qualified package identity, native affected ranges, fixed versions and patch identifiers, each attributed to its publisher. |
| Local observation | Resolved closure store path, build revision when available, SBOM digest and collection time, exact component identity/version, dependency or configuration evidence. Identify CI and running closures separately. |
| Assessment | Exposure per closure and package (`affected`, `unaffected`, `unknown`), defensive design invariant, relevant preconditions, failure mechanism, impact, mitigation and residual risk. Label hypotheses and generated text as drafts with author, confidence, rationale, contrary evidence and next verification date. |
| Identity and history | Stable internal key, preferred display ID in CVE/GHSA/OSV order, alias evidence, prior keys as redirects, decisions with author and time, guard path, assertion, tested revision and run evidence. |
| Lifecycle | Track reported, unresolved, disputed, mitigated, false-positive and fixed per exposure. Staleness is independently derived and retains the previous disposition and date. |

A **fixed** decision requires upstream release or patch evidence and proof that the assessed closure contains the fix or backport. Record an upstream fix as available while closure evidence is pending. A mitigation requires a verified control. A false-positive requires an evidenced identity, range or reachability mismatch. An ignore rule establishes only that someone made a triage decision. Lessons reference pinned source locations and describe defensive invariants at design level. Exclude payloads, reproduction procedures, credentials and private paths.

## Collection and reconciliation

1. **Schedule and state.** Add `mySystem.aiStack.durableSweeper.advisorySchedule`, a boolean defaulting to `false`. When enabled, the existing `tickRunner` passes a proposed `--with-advisories` flag to `tick`. Add positive Nix options for advisory completion interval and stale threshold, initially 24 and 48 hours. The existing sweeper defaults to enabled with a 60-minute tick. It selects `/var/lib/aq-durable-agent` when writable and otherwise uses user-local state. The dashboard considers both locations. Verify the selected path and matching dashboard observation under the deployed user, including when both locations contain state. See `nix/modules/services/durable-sweeper.nix:14–56`, `scripts/ai/aq-durable-sweeper:44–52` and `dashboard/backend/api/routes/aistack.py:7638–7643`.
2. **Local inventory.** Resolve `/run/current-system` once. Run `scripts/security/aq-closure-scan --target <resolved-store-path> --sbom <temporary-file>` as the sweeper identity. The command also runs Grype, so measure its runtime and tool access. Validate the CycloneDX output, hash its bytes and publish the cache atomically under that digest with closure identity and generation time. Refresh daily, and invalidate the current-closure association immediately on a target change. Reuse the cache across pages and ticks. On generation failure retain the previous inventory with its original identity and age, expose the failure and keep current coverage unknown. CI artifacts remain evidence for their own built closure. See `scripts/security/aq-closure-scan:114–126,455–458`.
3. **Coverage.** Enumerate unique versioned package URLs and query OSV only for validated ecosystem/name/version mappings, including PyPI, npm, crates.io and Go where present. Record total components, PURL types, eligible identities, successful queries and unsupported, ambiguous or versionless entries. A Nix derivation name alone cannot establish upstream identity. Publish measured counts even if eligible coverage is zero. Distinguish a validated empty query result from an unqueried package.
4. **Incremental acquisition.** Key `cursor_tokens` by source, query scope and adapter version. Use supported GHSA pagination with an overlapping modification window and stable tie-breaking, complete snapshot digests for KEV, and SBOM digest plus package/page position for OSV. Requery unchanged packages on subsequent cycles. Serialize competing ticks and persist records atomically before advancing a cursor. Replay an interrupted page idempotently. A partial cycle retains its last complete watermark.
5. **Failure and freshness.** Per source retain last attempt, last complete success, age, pages, accepted/rejected counts, backlog, sanitized failure and next retry. Validate source-specific response structure before accepting an empty result. Distinguish throttling, timeout, malformed responses, unavailable adapters and missing inventory. Honor retry-after and bound bytes, pages and runtime. Allowlist configured publisher endpoints, revalidate redirects and treat upstream text as inert data. One source’s success cannot clear another’s failure.
6. **Identity and triage.** Join only publisher-asserted same-vulnerability aliases. Preserve separate package histories across late merges. Quarantine contradictory aliases and placeholders. Import triage rows and Grype ignores with repository path, revision, locator, package, rationale, expiry and digest. Retain unmatched entries. Reconcile daily and reopen on changed package, advisory or patch evidence. Recheck unresolved/disputed exposures at least weekly. Flag expired, ambiguous, undated or overdue decisions independently of feed health. Preserve the existing Grype expiry gate and policy. See `.agents/plans/cve-triage-20261002/TRIAGE.md:1–12`, `.grype.yaml:1–15` and `.github/workflows/security.yml:157`.

## Lesson promotion and revocation

A draft stays in the advisory record. An author submits the defensive lesson as a repository file in a normal PR, with its stable lesson ID, evidence references and guard path. A separate promotion step reads merged `main`. For each revision it must:

1. Resolve the merged PR and merge commit on `main`. Verify the existing review receipt against its reviewed repository, PR, head, tree, base and policy, including independent reviewer identity, acceptable verdict and revocation status.
2. Compare the reviewed and merged lesson, evidence references and guard contents. Verify the guard passed against the merge commit and record the run locator. Require the current approved contents on `main` to match the candidate. Missing evidence, a later material edit or a revoked receipt blocks export.
3. Persist the binding **receipt ID + merge commit + guard path**, together with lesson revision digest and run evidence. Apply this check at every advisory export path, including legacy advisory-shaped records entering generic ingestion. The existing receipt is detection-grade and unsigned. Shared Unix identity limits its tamper resistance. See `scripts/ai/aq-review-receipt:4–10`.

**MemoryBroker.** Store a pointer containing stable lesson ID, revision digest and repository path. Keep full text in the merged file. Validate pointer length before sending and batch at most eight facts per call. The handler truncates at 500 characters and counts `queued` as stored. Slice 4 must implement and verify atomic keyed, revision-aware pointer writes for advisory facts. Use the existing `/memory/supersede*` route family to retire prior or revoked revisions. Read back by logical key and verify exactly one current pointer for an approved lesson and zero for a revoked lesson. A queued response remains pending. See `ai-stack/mcp-servers/hybrid-coordinator/memory/memory_service.py:53–90,193–194`.

**RAG.** On the advisory path only, upsert with `uuid5(fixed_namespace, canonical_encoding([lesson_id, collection]))`. Keep the namespace and encoding stable across revisions. Store the revision and promotion binding as metadata. Reconcile each sink independently after interruption and verify through its current retrieval path. An unchanged repeat creates zero additional facts or points. Revocation removes the lesson from current retrieval and preserves its audit history. Existing paper ingestion retains its ID behavior. See `scripts/data/seed-rag-knowledge.py:1985–1987,2012–2014,2058`.

## Operator visibility and QA

Extend the existing `/durable/sweeper` response and panel with per-source completion age, failures and retry, closure identity and measured OSV coverage, overdue triage, unresolved/disputed exposures, draft/approved/pending lesson counts and evidence links. RSI reports stale or unavailable observations as unknown. Operators retry through the existing tick and revise dispositions through reviewed repository changes. See `dashboard/backend/api/routes/aistack.py:9861` and `scripts/ai/lib/rsi_sweep.py:427–454`.

Add a `CheckResult` to `scripts/testing/harness_qa/phases/rsi.py`. Trace a persisted advisory observation through RSI and the dashboard API and compare identity, age and error state. RSI already has the import, phase-map entry and `ALL_PHASES` membership in `scripts/testing/harness_qa/phases/__init__.py:14–18,20–44,57–60`. The Python runner is the primary `aq-qa` path. When Python or its runner is missing, `_aq-qa-bash` runs its own phase list without advisory coverage. Record that gap explicitly and require Python-path output for acceptance.

## Delivery and acceptance

Maintain `.agents/plans/security-advisory-catalog-20261209/tracker.json` with editorial slice ownership, dependencies and evidence references. `aq-pm-tracker` projects status. Each dispatch explicitly sets the listed model override.

| Slice | Owner · lane · model override | Deliverable and named offline gate under `scripts/testing/` |
|---|---|---|
| 1 | Security data maintainer · Codex · `gpt-6.2-sol` | `test_advisory_records.py` covers aliases, collisions, multi-package dispositions, provenance, expiry, missing fix evidence and reopening. |
| 2 | Sweeper maintainer · Codex · `gpt-6.2-sol` | `test_advisory_collection.py` covers all three sources, empty/malformed pages, throttling, SBOM cache and closure changes, unsupported identities, crash/replay, concurrent ticks, default-off scheduling and fake-clock freshness. |
| 3 | RSI/dashboard maintainer · Codex · `gpt-6.2-sol` | `test_advisory_visibility.py` traces persisted observations, stale state, isolated source failure and recovery across RSI and dashboard. Ship the integration check and panel with first collection activation. |
| 4 | Knowledge maintainer · Codex · `gpt-6.2-sol` | `test_advisory_promotion.py` covers merged-review binding, forged draft approval, changed evidence, failed guard, revocation, queued facts, partial writes, concurrent replay and current retrieval from both sinks. Independent security review is required. |

Register these suites through a proposed executable `scripts/governance/tier0.d/check-advisory-catalog` (new), invoked by `scripts/governance/tier0-validation-gate.sh --pre-commit`. Add each suite to the gate in its owning slice. The wrapper discovers executable extension checks. See `scripts/governance/tier0-validation-gate.sh:1469–1484`.

The owner authorizes the rebuild and scheduling activation, then promotion separately. Capture two real timer cycles, including a completed sweep, under the deployed identity. Record closure and SBOM digest, measured coverage, source watermarks, rate limits, cursor progression, dashboard readback and Python `aq-qa` output. Exercise controlled failure and recovery on isolated state. Demonstrate draft rejection, approved export, duplicate-free replay and revocation through both retrieval paths. Measure the daily completion and 48-hour freshness targets before accepting them operationally. Independent acceptance applies to one exact revision.

For rollback, pause promotion, supersede erroneous pointers and reconcile RAG by stable ID. Disable advisory scheduling declaratively and rebuild. Retain cursors, records and evidence for replay. The MVP excludes new daemons, scanners, receipt types, automated remediation and automatic suppressions. Live validation and owner activation remain pending.