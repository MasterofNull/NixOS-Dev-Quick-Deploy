# Agent configuration and capability parity

Status: DRAFT, 2026-11-25

## Problem

Four user-level Claude Bash allow rules contained search regexes with `.*`.
Claude interpreted the asterisk as a permission wildcard and warned that
the rule could approve options inserted in the middle of the command.
Project settings and the Home Manager MCP reconciler did not own those rules.
The four rules were removed and a fresh Claude doctor run cleared the warning.
Our existing payload audit measures configuration size, skills, and provider
settings, but did not identify those unsafe allow patterns.

The agent setup can advertise a feature before the active session can call it.
Installation, enablement, provider authorization, and a successful call are
different observations. We need a supported way to answer which lane can use
a capability, what it costs, and what other lanes can reuse from it.

## Scope and ownership

Keep native controls within each provider. Define shared capability contracts
in the existing intake and capability index, and consume measurements through
the existing payload audit and RSI sweep. The provider adapters own effective
configuration and diagnostics. The harness owns discovery, validation
fixtures, normalized evidence, and links to the tracked follow-up.

Each observation identifies the lane, installed provider version, capability,
settings scope, timestamp, and command or fixture version. It records the
last observed step and a reason when discovery, authorization, admission, or
invocation cannot proceed. The evidence excludes setting values, credentials,
session transcripts, MCP URLs, and raw prompts. A successful capability probe
expires when the provider, capability source, or relevant configuration
changes. Equivalent behavior across lanes can use different implementations.

## Slices and acceptance

1. **Claude permission diagnostics.** Extend `aq-payload-audit` and its
   existing regression tests. Use the native warning as diagnostic ground
   truth. If the CLI lacks a safe machine-readable interface, limit static
   checking to the four known warning shapes and test the behavior against
   the installed doctor version. Cover user, shared-project, and local-project
   settings, and prove safe rules stay quiet. Findings identify the file and a
   rule index without including the command text. The read-only audit writes
   findings into the existing RSI sweep. Only a future check for newly
   introduced tracked rules could be enforced by CI, with independent
   review and parity fixtures. Existing user-rule drift is an operational finding.
2. **MCP and skill discovery.** Probe Claude, Codex, Gemini, and the local
   harness. Inventory effective configuration for each active lane. Invoke
   the same read-only fixture where admitted. Surface missing authentication,
   service failure, unsupported features, and provider quota separately.
   Deduplicate by provider, capability, source and failure class so recent
   changes can receive closer RSI monitoring without repeated incidents.
3. **Prompt Doctor.** Run Claude’s `/doctor prompt-audit` against isolated
   synthetic instructions containing a contradiction and a valid instruction
   that must be preserved. Exercise the same fixture through the shared
   payload audit and prompt eval on the other lanes. Require source file and
   line, reproducible finding, reviewable remediation, and preservation of
   intended behavior. Route proposed shared instruction fixes through the
   parity map and existing review gates. The audit never applies changes.
4. **Code Mode.** Measure a bounded, read-only composition fixture against
   direct calls over the same data. Use native Codex Code Mode where exposed
   and test the existing coordinator and LeanCTX tools as separate shared
   implementations. Record correctness, tool admissions, bytes, reported
   tokens, latency, and failure recovery. Include a denied operation and verify
   the same permissions apply inside a composed call. Promote only after
   repeat runs show a useful improvement with no correctness or permissions
   regression. Fall back to direct tool calls. Avoid global flags during trials.

## Delivery and verification

S1 can land independently. Use the existing local checks, Tier0 and required
independent planning and code receipts before publication. Later slices must
demonstrate their normal invocation paths and identify where an RSI finding
is recorded or enforced. A settings listing, enabled flag, or process health
result alone does not establish usable capability. A deployment-wide rollout
needs positive evidence on every claimed lane. The rollback is removal of a
lane binding or probe registration through its owning configuration, with
direct tool access preserved.

Evidence starts with the live Claude permission repair, the current payload
audit measurements, the installed Codex feature listing, and the settings
and invocation checks. Store separate results for each surface. Carry version,
fixture, result, and any reason for a deferred call into the review evidence.

## S5 — Effective Codex and Gemini configuration

Record the source of each model, role, effort, tool approval and sandbox setting
as shipped, as configured and as observed. Compare a fresh checkout and a clean
user profile with the running operator setup. Probe read-only discovery before
a synthetic edit or review. Treat a configured model identifier or registered
MCP server as inventory until the provider accepts it in that role.

- **Codex projection:** restore the existing activation regression fixture
  using the balanced model from the coordinator policy and a non-default
  timeout fixture. Assert model projection, compaction budget, timeout
  propagation, preservation of the legacy custom MCP server and permissions,
  idempotence, and native CLI parsing. This test repair leaves live settings
  intact.
- **Codex roles:** define which shipped profiles a clean checkout can validate
  and where the operator's overrides live. Current live profiles use
  GPT-5.6 Terra low for exploration, GPT-5.6 Terra medium for implementation,
  and GPT-5.6 Sol high for independent review. Verify each configured role's
  isolation and model admission before considering a replacement.
- **Gemini hooks:** reconcile the producer with Antigravity CLI's named
  hook-group schema. Today both the project and home files fail to load, and
  the existing hook rewrites shell commands. First prove the schema and event
  payload using a harmless fixture. Before enabling any rewrite, prove that
  original tool approval and denied operations remain intact. Establish one
  declarative producer and avoid loading the same hook twice.
- **Gemini roles:** verify native role discovery and advertised model and
  effort identifiers separately from coordinator fallback policy. Capture
  explicit-selection and quota-fallback results. Review role routing before
  changing a default.

## S6 — Model selection by task and consequence

Use the most capable available model for this baseline design, cross-provider
comparison and independent high-consequence review. Start the eventual routing
trial with routine conversation, status retrieval and deterministic coordination
on an economical tier. Route known complex work to a capable lane immediately.
Escalate when a task crosses domain or trust boundaries, requires independent
binding review, encounters contradictory evidence, or exceeds the measured
capability of the initially selected model.

Keep task classification and model choice separate from authority. Escalation
carries the bounded task brief, exact subject, evidence and tracked acceptance
criteria. It preserves checkout isolation, sandbox, approvals, identity, and
review independence. If a stronger eligible lane is unavailable, surface the
blocked role or use an independently eligible substitute under existing policy.
Do not silently lower review requirements or continue retrying the same model.

Reuse the role matrix, model coordinator and current dispatch/admission path.
Measure accepted results, missed defects, rework, time to completion, input and
output tokens, provider quota and cost on paired representative fixtures.
Freeze the fixtures before comparison. Start in observation mode with routing
decisions recorded while existing defaults remain in effect. Adopt a change
after a reviewed comparison and retain a route back to the prior policy.

## Baseline evidence, 2026-11-25 UTC

- Claude 2.1.330 cleared the four permission warnings after targeted removal.
  The fresh session showed four connected MCP servers.
- Codex 0.169.0 reported the configured GPT-6.2 Sol medium baseline and three
  role profiles. Four context profile tests passed. The isolation validator
  passes in the configured checkout; its project configuration input is
  ignored by Git and absent in a clean clone. Two local database integrity
  warnings from doctor remain uncorroborated. The host-only reconciliation
  fixture now renders the configured model and timeout and verifies the
  50,000-token compaction setting. All four fixtures pass with Codex installed.
  The staged patch passed all 71 Tier 0 pre-commit checks. The gate also
  reported an advisory warning from its historical receipt audit.
- Antigravity CLI 1.5.16 loaded zero named hooks from two invalid hook files.
  Three MCP entries were listed and enabled. Three dispatch guard tests and
  six fallback tests passed. An isolated home configuration registered one
  named hook. The legacy control exited zero while registering zero hooks
  and logging a parse error. Registration does not establish execution or
  preservation of approval decisions. The inspected dispatch resolves Argon
  as its default and Hydrogen as its fallback. The role map was visible in
  policy, but its effect on a dispatched task was not demonstrated.
- The current payload audit reported three size/budget findings across
  Claude instructions, Codex instructions and skills. Its ten tests passed.
- Code Mode host support is available. Native Code Mode and its tool search
  are listed as under development and disabled in the inspected Codex setup.
  Claude returned HTTP 429 for the Prompt Doctor probe. Prompt Doctor
  behavior and shared composition still require live fixtures.

## Review subjects

Planning review covers this draft, including the role-admission, approval,
and independent-review requirements in S5 and S6. The separate code review
covers the single-file Codex reconciliation test patch against
`e770789fbc2810c114fd71ec0563b5ffd826f672`. The patch SHA-256 is
`1a1d3e4226a89b7cb54cf63317fcc1d9cd145575ccd1e3320682b4ed11909607`.
Both reviews are pending. Keep the patch local until they are recorded.
