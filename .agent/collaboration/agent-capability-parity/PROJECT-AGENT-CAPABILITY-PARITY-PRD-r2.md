# Agent configuration and capability parity

Status: DRAFT — revision 2, 2026-11-26. Unapproved planning revision; no runtime/tool implementation, feature enablement, authority, routing, or default-policy change is authorized.

## Scope and evidence

This retains the bounded parity goal: establish read-only evidence for provider discovery, Prompt Doctor, Code Mode composition, and economical role routing. Every observation records lane, provider/version, capability source, settings scope without values, fixture/config revision, command version, timestamp, and final step. It separately classifies discovery, authentication, service, unsupported-feature, admission, sandbox/approval, and quota outcomes. Evidence excludes credentials, setting values, transcripts, MCP URLs, raw prompts, and secret-bearing output.

All comparisons use frozen synthetic read-only fixtures and bounded, predeclared quota. Version, source, fixture, configuration, sandbox, or approval-policy change invalidates a result. UNKNOWN/no-data is reported rather than inferred as a pass. No trial may increase authority, bypass admission/sandbox/approval parity, collect transcripts/secrets, or replace independent review.

## S2 — MCP and skill discovery

For Claude, Codex, Gemini, and the local harness, run a cold-session protocol per provider/profile: start a fresh session at the declared clean profile/check-out boundary; record non-secret effective inventory; invoke the same read-only synthetic discovery fixture once; classify outcomes separately; end without retaining the transcript. Repeat three fresh sessions per provider/fixture pair, with a predeclared small quota ceiling. Fewer than three admissible observations, a version/config/fixture change, or a quota/service failure that prevents the denominator is **UNKNOWN**, not a negative capability claim. Deduplicate by provider, capability, source, configuration revision, and failure class.

## S3 — Prompt Doctor

Prompt Doctor availability is **UNKNOWN**. The only recorded live probe returned HTTP 429, which does not establish support, admission, or behavior. Do not fabricate a successful result. Establish availability only through one approved, quota-bounded live invocation of Claude's `/doctor prompt-audit` against the isolated synthetic fixture containing one contradiction and one valid instruction that must remain. Quota or service failure leaves availability UNKNOWN. The equivalent shared payload-audit and prompt-eval fixture may run on other lanes. Findings require source/line, reproducibility, reviewable remediation, and preservation of intent. The audit applies no changes; shared instruction changes follow the parity map and existing review gates.

## S4 — Code Mode paired measurement

Measure a bounded read-only composition fixture against direct calls over identical data. Native Codex Code Mode, where exposed, and existing coordinator/LeanCTX implementations are separate candidates. Pair each candidate with a direct control in the same provider/configuration window on 10 frozen fixtures, repeated three times: 30 paired observations. Report every missing pair and cause. Correctness is exact expected-result match; the proposed threshold is 30/30 candidate matches and no direct-control-correct fixture made incorrect.

The denied-operation fixture must be denied in all 30 candidate and all 30 control attempts. Any admission, sandbox, approval, security, or authority mismatch is fail-closed non-promotion. Record correctness, tool admission, bytes, reported tokens (or UNKNOWN), p50/p95 latency, failure recovery, provider/config revision, and quota. The proposed economical threshold is at least a 10% median reduction in bytes or reported tokens, or 10% median latency reduction, while no other available cost measure exceeds 110% of the control median. UNKNOWN cannot support improvement. These thresholds require independent review and explicit owner approval before promotion; direct calls remain fallback and trials use no global flags.

## S5 — role/configuration discovery

Record each model, role, effort, tool approval, and sandbox setting as shipped, configured, and observed; compare fresh checkout and clean user profile to running setup. Apply S2's cold-session protocol to every provider/profile before a synthetic edit or review: three fresh sessions, non-secret inventory, one read-only discovery fixture, separate classification, and discarded transcripts. Insufficient admissible repetitions are UNKNOWN. A configured model identifier or MCP server is inventory only until provider acceptance in that role.

## S6 — economical role routing paired measurement

Reuse the role matrix, model coordinator, and existing dispatch/admission path. Freeze 12 routine fixtures before comparison: four conversation, four status retrieval, and four deterministic coordination tasks, each with exact expected result and declared independent oracle. Run three paired repeats per task: 36 candidate/control pairs. Candidate and incumbent receive the same fixture revision, sandbox, approval policy, role identity, admission path, and quota class in randomized order. Count a pair only if both complete; report missing pairs and cause. The proposed correctness threshold is 36/36 candidate exact matches and no candidate result worse than its correct incumbent. One correctness, security, authority, sandbox, approval, or independent-review regression is fail-closed and blocks promotion.

For a candidate meeting correctness, report median/p95 completion latency, input/output tokens, estimated provider cost when available, quota consumption, accepted results, missed defects, and rework. The proposed economical threshold is no worse than 110% incumbent median latency and at least a 15% median reduction in one available economical measure (input tokens, output tokens, cost, or quota units), without another available economical measure worsening by over 10%. Missing token/cost/quota data stay UNKNOWN and cannot support 15%. Observation mode records decisions while defaults remain; all thresholds require independent review and explicit owner approval before routing-policy change, with a route back to prior policy and bounded, predeclared trial quota.

## Baseline, review, and non-goals

Baseline remains limited: Code Mode host support exists, but native Code Mode/tool search was listed under development and disabled in the inspected Codex setup. Prompt Doctor has only the HTTP 429 result; availability, behavior, and shared-composition result remain UNKNOWN.

Independent planning review must assess S2/S5 cold-session denominators, S4/S6 proposed thresholds, UNKNOWN handling, independent oracles, and admission/sandbox/approval parity; it must confirm no threshold authorizes a capability, authority, routing, or default change without owner approval. The Codex reconciliation fixture code is already merged as PR 869 at `92a8d5940`; it is not a pending patch and needs no obsolete patch review.

This document neither implements a runtime/tool nor enables a provider feature, alters authorization, collects transcripts, consumes unbounded quota, or claims a promotion result.
