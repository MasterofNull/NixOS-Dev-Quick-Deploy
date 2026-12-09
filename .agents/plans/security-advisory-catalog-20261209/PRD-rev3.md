Changes from rev2
=================

Internal findings and external advisories now share one catalog, one provenance contract and one lesson-promotion gate. This revision defines stable `AQ` identifiers, the initial tool-evaluation records, source admission limits, a fixed RAG namespace, CycloneDX validation and cache eviction. Slice 4 names its independent reviewer, lane eligibility and required evidence. Local review concern 5 was a false positive. `scripts/governance/tier0-validation-gate.sh` exists and discovers executable extension checks. The advisory extension is the proposed addition. See `scripts/governance/tier0-validation-gate.sh:1479–1494`.

# Security advisory catalog — PRD revision 3

**Outcome.** For a running NixOS closure or a pinned repository revision, an operator can identify applicable findings, inspect who asserted each fact, distinguish an unverified report from a verified fix, and retrieve defensive lessons backed by independent review and a passing guard. The owner decision of 2026-12-09 governs scope. Implementation, runtime acceptance and owner activation are pending.

## One catalog and evidence contract

Persist versioned records for external advisories, repository issues, AIDB `error-solutions`, RSI incidents, internal reviews and scanner observations in the same store and schema. Existing systems remain evidence sources. Each record has a nonempty `origins[]`. Every assertion, including an alias, disposition, generated explanation or correction, carries its own `origin`. Record origins are the union of assertion origins. A record-level label cannot supply missing assertion provenance.

| Field | Contract |
|---|---|
| `origin.source` | Configured vocabulary initially containing `github-advisory`, `cisa-kev`, `nvd`, `osv`, `nixos-security`, `epss`, `exploit-db`, `vendor-advisory`, `internal-issue`, `internal-error`, `internal-review-finding`, `internal-scan`. Validate additions through configuration. |
| `origin.native_id`, `origin.locator` | Source-native identifier and publisher URL or repository-relative path pinned to a revision. For an incident or broker item, retain its stable native key and a pinned evidence reference. For an evaluation without numbered findings, use report ID plus a stable finding anchor. |
| `origin.retrieved_at`, `origin.kind` | UTC acquisition time and one of `upstream-fact`, `local-observation`, `agent-hypothesis`. Retain source revision or content digest. Preserve earlier assertions, contradictions and withdrawals. |
| Subject and assessment | Package ecosystem, qualified identity, native affected range, patch or release reference where applicable. Identify running closure, CI closure or repository revision separately. Record preconditions, failure mechanism, impact, control and residual risk. Unknowns carry a reason. Draft analysis identifies author, confidence, contrary evidence and next check. |
| Exposure and lifecycle | Assess `affected`, `unaffected` or `unknown` per subject. Track `reported`, `unresolved`, `disputed`, `mitigated`, `false-positive` or `fixed` per exposure, with decision evidence, author and time. Derive staleness independently. |

Allocate `AQ-YYYY-NNNN` transactionally on first acceptance, using UTC year and a sequence padded to at least four digits. A unique source/native key makes retries return the existing AQ ID. Keep AQ IDs stable across edits. Display a verified CVE, GHSA or OSV alias alongside the AQ ID when available. Merge only on publisher-asserted same-vulnerability identity. An agent-proposed internal-to-upstream link stays a hypothesis until an independent reviewer verifies the publisher assertion. Similar wording or a shared package is insufficient. Quarantine conflicting links. Preserve old AQ IDs as redirects and retain package-specific histories after a merge.

A fixed package exposure requires upstream fix or backport evidence and proof that the assessed closure contains it. An internal defect requires a corrective revision and a passing guard on that revision. A mitigation requires a verified control. A false-positive disposition requires evidence of a mismatch. An ignore entry records a triage decision. Reopen on materially changed evidence.

## First internal records

Inventory reports A–H from both `.agents/delegation/outputs/tool-eval-20261209/` directories. The main checkout supplies B, D, E and F. The `tool-parity-eval-20261209` worktree supplies A, B, C, G and H. Compare the two B artifacts by digest and preserve both locators. Pin each imported artifact by revision or by a committed evidence snapshot and digest. Start the six records below as `reported`, with review observations attributed to `internal-review-finding` and inferred mechanisms labeled `agent-hypothesis`. Confirm each against its cited target revision before advancing its lifecycle.

| Seed and evidence | Design pattern, trigger and failure mechanism | Guard required to close |
|---|---|---|
| Swallowed fetch error · C:88, `scripts/ai/aq-radar-ingest:214–215` | An upstream authorization or transport failure reaches a catch-and-continue path. Missing data can appear to be a successful empty fetch. | Inject a denied fetch. Assert source failure is visible and its completion watermark stays unchanged. |
| Hardcoded port · D:49 | An endpoint consumer embeds a default. A configured port change disconnects it from the service. | Override the declared port and exercise the consumer against the configured endpoint. |
| Agent-run owner act · B:59 | A skill directs an unattended agent to execute an owner-reserved operation when a repair is needed. | Exercise the instruction path and verify it stops for the owner decision before execution. |
| Raw grep in injected instructions · H:62 | A dispatched payload overrides the project’s search contract, causing delegated discovery to take a different path. | Render the actual payload and verify it directs the delegate to the contracted search tool. |
| Interactive CLI in headless execution · H:31 | A wrapper invokes a command requiring terminal input in a noninteractive job, leaving it blocked or failed. | Run the dispatch without a TTY under a deadline and verify completion or an explicit unsupported-mode result. |
| Reviewer granted edit mode · H:34,66 | Dispatch gives the reviewer write capability over the subject being assessed, weakening independence. | Inspect effective permissions and verify the reviewer cannot modify a disposable review subject. |

Each record retains its own trigger, mechanism, guard, decision history and target revision. Import subsequent backlog, broker, RSI and scanner findings through the same contract. A reported guard proposal remains a draft until it passes.

## Acquisition and source admission

Extend the existing radar registry and ingestion path before keyword relevance scoring. GHSA and KEV have fetch branches. OSV needs an implemented branch for package queries. Preserve ordinary research ingestion. See `config/frontier-radar-registry.json:14–17` and `scripts/ai/aq-radar-ingest:178–216,254–275`.

| Source | MVP decision and admission constraint |
|---|---|
| GHSA, CISA KEV, OSV | **Include.** Use advisory metadata, KEV snapshot membership and package-query results. Preserve source attribution, modification dates, withdrawals, applicable notices and rate limits. Distinguish a successful empty result from missing coverage. |
| NVD | Defer enrichment. Before enabling, verify API limits, attribution requirements and terms covering the selected fields. |
| FIRST EPSS | Defer. Admit score, score date, reference and attribution after verifying reuse terms for the selected daily dataset. A probability is distinct from observed exploitation. [FIRST EPSS FAQ](https://www.first.org/epss/faq) |
| Exploit-DB | Defer. Verify licensing and access terms for the specific metadata index. Allowlist availability, publisher-stated maturity and reference URL only. Never dereference exploit links or acquire payloads, PoC code or reproduction steps. |
| NixOS and Debian security trackers | Defer. Verify each tracker’s data license, attribution and redistribution terms independently. Register Debian’s source name in configuration before ingestion. |
| Vendor advisories | Defer. Approve each publisher endpoint and its access, quotation and redistribution terms before enabling its adapter. |

Additional adapters use the same registry, field allowlist, per-source freshness and failure reporting. Keep exploit and vulnerability database enrichment metadata-only. Treat source text as inert. Validate redirects against configured endpoints, bound response size, pages and runtime, and sanitize logged failures.

## Inventory, replay and freshness

1. **Scheduling.** Add `mySystem.aiStack.durableSweeper.advisorySchedule`, default `false`. When enabled, the existing timer passes `--with-advisories` to `tick`. Initial completion interval is 24 hours and stale threshold is 48 hours, both positive Nix options. Verify which state directory the deployed identity selects and that the dashboard reads that same state when both system and user-local directories exist. See `nix/modules/services/durable-sweeper.nix:14–56`, `scripts/ai/aq-durable-sweeper:44–52` and `dashboard/backend/api/routes/aistack.py:7638–7643`.
2. **CycloneDX validation.** Resolve `/run/current-system` once per inventory. Run `scripts/security/aq-closure-scan --target <resolved-store-path> --sbom <temporary-file>` as the sweeper user. This also invokes Grype. Measure runtime and verify tool access. Require `bomFormat` equal to `CycloneDX` and validate the entire JSON document offline against a pinned official schema selected by exact `specVersion`. Pin the deployed generator’s verified version and schema digest in slice 2. Missing, unsupported and schema-invalid versions fail inventory acquisition. See `scripts/security/aq-closure-scan:114–126,455–458`.
3. **Cache.** Publish validated bytes atomically by digest. Bind the digest to closure identity, schema digest and generation time. Rehash bytes on every open and revalidate on schema-policy change. Regenerate daily and immediately on closure change or integrity failure. A failed refresh preserves prior evidence and marks current coverage unknown. After successful publication, evict unreferenced blobs older than seven days. Keep the active inventory and inventories pinned by open assessments or in-flight work. Preserve historical digest, closure and validation metadata after eviction.
4. **OSV coverage.** Query deduplicated, versioned package URLs with validated upstream mappings. Count total components, eligible identities, successful queries and unsupported, ambiguous or versionless entries. Record zero eligible identities explicitly. CI inventory applies only to its own closure.
5. **Replay.** Serialize competing ticks. Key cursors by source, scope and adapter version. Use overlapping modification windows and stable pagination for GHSA, complete snapshot digests for KEV, and SBOM digest plus query position for OSV. Requery unchanged packages in subsequent cycles. Commit records before advancing cursors. Interrupted pages replay idempotently. Per source expose last attempt, last complete success, age, counts, backlog, sanitized failure and next retry. Honor retry-after and retain the previous complete watermark on partial failure.
6. **Triage.** Import repository triage and Grype ignores with revision, package, rationale, expiry and digest. Retain unmatched decisions. Reconcile daily and revisit unresolved or disputed exposures at least weekly. Flag ambiguous, undated, expired or overdue decisions independently of feed health. Preserve the existing expiry gate. See `.agents/plans/cve-triage-20261002/TRIAGE.md:1–12`, `.grype.yaml:1–15` and `.github/workflows/security.yml:157`.

## Lesson promotion and revocation

Internal and external lessons follow the same gate. Keep full defensive lesson text in a merged repository file. From merged `main`, verify the independent receipt against repository, PR, head, base, tree, policy, verdict and revocation state. Compare reviewed and merged lesson, evidence references and guard contents. Require a passing guard run on the merge commit and matching current approved contents. Bind receipt ID, merge commit, lesson digest, guard path and run locator. Enforce this at every advisory export entry, including legacy generic ingestion. The existing unsigned receipt has limited tamper resistance under a shared Unix identity. See `scripts/ai/aq-review-receipt:4–10`.

MemoryBroker receives keyed pointers containing lesson ID, revision digest and repository path, each at most 500 characters and at most eight per request. Implement atomic revision-aware writes, supersede previous or revoked pointers and verify current readback. `queued` remains pending. RAG uses `uuid5(UUID("6f18d328-71a5-4d8e-99b8-8a77f2449cd2"), name)` where `name` is the compact JSON array `[lesson_id,collection]`, in that order, with `ensure_ascii=False`, no whitespace and UTF-8 encoding for hashing. Store revision and review binding as metadata. Reconcile each sink independently. Replay yields one current pointer and one point per intended collection. Revocation yields zero current results and preserves history. See `ai-stack/mcp-servers/hybrid-coordinator/memory/memory_service.py:53–90,193–194` and `scripts/data/seed-rag-knowledge.py:1985–1987,2012–2014,2058`.

## Delivery and acceptance

Each bounded slice uses the Codex implementer lane with explicit model override `gpt-6.2-sol`. Maintain editorial `tracker.json` in the plan directory and project status with `aq-pm-tracker`. Register each named suite under `scripts/testing/` through the proposed executable `scripts/governance/tier0.d/check-advisory-catalog` (new). Run the existing tier0 wrapper with `--pre-commit`.

| Slice and owner | Deliverable and acceptance suite |
|---|---|
| 1 · Security data maintainer | Unified records, six seeds and triage. `test_advisory_records.py` covers assertion provenance, ID allocation under replay and concurrency, alias conflicts, package-specific history, expiry and reopening. |
| 2 · Sweeper maintainer | Registry adapters, scheduling, inventory and replay. `test_advisory_collection.py` covers all MVP feeds, schema rejection, cache corruption and eviction, closure changes, empty and malformed results, throttling, partial failure, concurrent ticks and default-off behavior. |
| 3 · RSI/dashboard maintainer | Extend `/durable/sweeper`, its panel and registered Python RSI `CheckResult`. Show origin filters, per-source age and retry, closure coverage, overdue and disputed exposures, lesson states and evidence links. `test_advisory_visibility.py` traces persisted observations through RSI and the API during failure and recovery. Ship the panel and integration check with first collection activation. The Bash QA fallback lacks this check. |
| 4 · Knowledge maintainer | Gate export, reconcile sinks and revoke. `test_advisory_promotion.py` covers draft rejection, receipt and content mismatches, failed guards, replay, concurrent writes, queued responses, interrupted promotion, revocation and both current retrieval paths. |

**Slice 4 reviewer.** Assign an independent **Security Acceptance Reviewer** from a lane different from the author’s. Eligibility requires verified read-only access to the exact Git subject, receipt verification, test and guard outputs, and both sinks’ retrieval evidence. Record reviewer identity, lane, effective mode and verdict. If a lane lacks these capabilities, route to another eligible independent lane.

The reviewer examines the exact PR diff, including promotion entry points, `memory_service.py`, `scripts/data/seed-rag-knowledge.py`, `test_advisory_promotion.py` and the tier0 extension. Inspect the actual receipt and its verifier `scripts/ai/aq-review-receipt`, reviewed head/base/tree, merge commit, merged lesson and evidence files, guard file, merge-revision passing run, suite and tier0 outputs, and before/after MemoryBroker and RAG retrievals for approval, replay and revocation. Bind the verdict to these artifacts and their revisions. Missing evidence leaves acceptance pending.

**Activation and rollback.** Owner authorization gates rebuild and scheduling, then promotion separately. Capture two real timer cycles including a completed sweep, deployed identity and state path, closure and SBOM digests, cursor progression, measured coverage, source ages, dashboard readback and Python `aq-qa` output. Exercise controlled failure and recovery on isolated state. Demonstrate draft rejection, approved export, duplicate-free replay and revocation through both sinks. Verify daily completion and the 48-hour freshness target before release acceptance. To roll back, pause promotion, supersede erroneous pointers, reconcile RAG by stable ID and disable scheduling declaratively through an owner-authorized rebuild. Retain catalog records, cursors and audit evidence.