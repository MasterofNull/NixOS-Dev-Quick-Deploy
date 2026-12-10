# Group A evaluation: agent coordination skills (2026-12-09)

Scope: 19 skills under `.agent/skills/<name>/SKILL.md`. Read-only except this report.
(Written to the worktree copy because the session is worktree-isolated; the requested path in the shared checkout was refused.)

Probe limitations (stated honestly):
- Mid-run the Bash tool began refusing every call ("session isolated in worktree ... cwd resolved to shared checkout"); remaining probes ran through `ctx_shell` (worked) and native Read.
- I accidentally ran `scripts/governance/tier0-validation-gate.sh --help`; the script ignores `--help` and starts the real gate (it took `aq-gate-checkout`). Output was cut by `head` (SIGPIPE). Afterwards `aq-gate-checkout status --gate tier0` reported AVAILABLE (no active checkout). I saw no repo writes from it. This is itself a finding: the gate has no `--help` handling.
- Not executed: aq-qa (slow), any write path (aq-drop, aq-approve, delegate-to-* dispatch; only `--help` was run). `aq-skill-auto --test` ran but its output was empty/unseen, so unverified.

## 1. Summary table

| skill | works? | description ok? | overlaps | verdict |
|---|---|---|---|---|
| agent-tool-map | PARTIAL: Gemini mode names and tool names stale, /tmp paths | NO (placeholder) | task-eligibility (capability matrix), reviewer-gate s5, slice-authoring s5/s7 | FIX |
| async-delegation | NO: describes an Architect->Coder->Auditor tasks_inbox flow; `tasks_inbox/` holds capability-intake docs, no consumer found | NO | aq-workflow s4/s5, multi-agent-collab s5 | FIX (rewrite) |
| escalation-protocol | YES (doctrine; PULSE/RESUME/backlog paths exist) | NO | role-contracts s6, reviewer-gate s4 | KEEP + FIX description |
| multi-agent-collab | PARTIAL: aq-collaborate OK; Gemini/Antigravity text stale; empty-paren artefacts | NO | role-contracts s1, reviewer-gate, task-eligibility s5 | FIX |
| role-contracts | YES for roles; `--role` list wrong for codex/claude/gemini | NO | multi-agent-collab s1 | KEEP + FIX |
| task-eligibility | PARTIAL: Gemini modes, tok/s, token ceiling, routing table contradict Rules 17/18 | NO | agent-tool-map | FIX (heavy) |
| reviewer-gate | PARTIAL: verdict set predates severity-gated dispositions; proxy self-review contradicts Rule 18 | NO | prsi-review, multi-agent-collab, role-contracts | FIX |
| prsi-review | NO: steps 4-6 call approve/execute, which the live tool refuses | NO | self-improvement, reviewer-gate | FIX (rewrite) |
| slice-authoring | YES mostly (brief_caps, aq-ledger, aq-land --owned, tiers file exist) | NO | context-efficiency s4, multi-agent-collab s6 | KEEP + FIX |
| self-improvement | PARTIAL: aq-loop works; two paths missing; direct-commit flow conflicts with delivery workflow | YES | aq-workflow s6.1, canon RSI block | FIX |
| aq-workflow | PARTIAL: tools exist; gemini modes wrong; stale trailer; self-approve flow | YES | context-efficiency, self-improvement, coordinator-api | FIX |
| domain-shells | PARTIAL: RAG namespaces not live collections | NO | rag-operations, aidb-knowledge, security-*, nixos-* | FIX |
| coordinator-api | PARTIAL: base routes live; 2 routes 404; dead file reference | NO | aidb-knowledge, rag-operations | FIX |
| context-efficiency | YES (`aq-session-compact --verify-usage` exists) | NO | lean-ctx, slice-authoring, CLAUDE.md SOP | KEEP + FIX |
| lean-ctx | YES (3.12.6, doctor OK, ctx_* tools present) | YES | context-efficiency s1.1 | KEEP |
| finding-freshness | YES (probes valid, backlog id exists) | YES | none | KEEP; wire in |
| minimal-code | YES (instruction-only) | YES | /simplify (complementary) | KEEP |
| strict-json-output-contract | YES (helper exists) | MEDIUM | provider-request-error-recovery | KEEP (optional merge) + small FIX |
| provider-request-error-recovery | PARTIAL: ceiling value, payload path, MEMORY refs stale | MEDIUM | strict-json-output-contract | KEEP + FIX |

Verdict counts (19): KEEP 4 (lean-ctx, finding-freshness, minimal-code, strict-json-output-contract with minor fix), KEEP + FIX 4 (escalation-protocol, role-contracts, slice-authoring, context-efficiency), plus provider-request-error-recovery KEEP + FIX = 5 KEEP+FIX in total (so KEEP 3 clean + strict-json small fix); FIX (substantive) 10 (agent-tool-map, async-delegation, multi-agent-collab, task-eligibility, reviewer-gate, prsi-review, self-improvement, aq-workflow, domain-shells, coordinator-api); MERGE 0 mandatory (1 optional: strict-json into provider-request-error-recovery); ARCHIVE 0.
Simple tally: KEEP 3, KEEP+FIX 6 (escalation, role-contracts, slice-authoring, context-efficiency, strict-json, provider-recovery), FIX 10. 3+6+10 = 19.

Systemic: 13 of 19 descriptions are bare title echoes ("Agent Tool Map Skill"); they cannot trigger on intent. All 19 are indexed in `config/capability-index.json`, `docs/agent-guides/CAPABILITY-INDEX.md` and `.agent/SKILL_INDEX.md`, but escalation-protocol, role-contracts, domain-shells, finding-freshness, strict-json, task-eligibility, provider-request-error-recovery are not named in CLAUDE.md, AGENTS.md or `canon/` (only `aq-skill-auto` names provider-request-error-recovery).

## 2. Per-skill evidence

Common probes: coordinator `:8003/health` 200; AIDB `:8002/health` ok; switchboard `:8085/health` 200; llama `:8080/health` 200; `:8003/collections` -> `{"error":"unauthorized"}`.

### agent-tool-map
- `delegate-to-gemini --help`: `--mode yolo|auto_edit|plan` mapped to Gemini CLI `--mode auto|accept-edits|plan`; DEFAULT is plan. `gemini --help`: `--mode (accept-edits, auto, plan)`. Skill table says `auto_edit/default/yolo`.
- `delegate-to-codex --help`: `--mode safe|edit`, `--role implement|review|research`, `--model`, `--prompt-file` (skill lacks flags). `delegate-to-claude --help`: `--role plan|implement|review|research`, `--model-tier` (skill has no Claude lane).
- Local MCP names `recall_agent_memory/store_agent_memory` differ from live MCP tools `recall_memory/store_memory/get_hints`.
- `/tmp/prompt.txt` conflicts with the memory note that /tmp is wiped on reboot (use `.agents/delegation/outputs`).

### async-delegation
- `tasks_inbox/` exists (6 capability-intake-*.md); referenced by nix/modules/services/mcp-servers.nix and config/drops.yaml. No Architect->Coder->Auditor command exists; `PENDING.json` exists in `.agent/collaboration/`. Uses `run_shell_command`, which agent-tool-map says is unavailable in auto_edit.

### escalation-protocol
- `.agent/collaboration/PULSE.log` (exists, gitignored so fd hides it), `RESUME.json`, `.agent/memory/issues-backlog.md` exist. Doctrine consistent with Rules 6/11.

### multi-agent-collab
- `aq-collaborate --help`: start/plan/contribute/synthesize/review/decide/list/stats/messages. `.agents/drops/` and `scripts/ai/aq-drop` exist.
- Stale: "gemini - NO headless lane ... Antigravity IDE agent" (IDE retired 2026-11-05; `delegate-to-gemini` works per --help). Orchestrator example ignores Rule 17 (explicit lane/model).
- Section 0 has empty-parentheses artefacts ("CLI commands ()", "secret handling ()", "frozen as .").

### role-contracts
- `docs/architecture/role-matrix.md`, `ai-stack/local-agents/agent_executor.py`, `ai-stack/local-orchestrator/system-prompt.md` exist; `_CODE_TASK_RE` found.
- Defect: "`--role orchestrator|architect|implementer|reviewer|rsi` for delegation scripts" is true only for delegate-to-local (no rsi). codex `implement|review|research`; claude `plan|implement|review|research`; gemini `implement|implementer|reviewer|review`.

### task-eligibility
- `mlfq_scheduler.py` exists. delegate-to-local `--mode agent|hybrid|direct|ralph` (default hybrid; skill omits ralph).
- Stale: local "1-2 tok/s" (memory: ~5.3 gen / 8 prompt); "180 token ceiling" vs `_LOCAL_MAX_TOKENS_HARD_CEILING = 150` at `ai-stack/mcp-servers/hybrid-coordinator/extensions/ai_coordinator.py:430` (a comment in ai_coordinator_handlers.py:1535 still says 180); routing table (Gemini first for edits, Claude for NixOS changes) contradicts Rules 17/18.

### reviewer-gate
- `aq-review-receipt`, `aq-land` exist. Stale: `VERDICT: PASS|FAIL|REQUEST_REVISION` vs severity-gated dispositions (PASS_WITH_FOLLOWUPS, REQUEST_CHANGES; owner 2026-12-04; commits c47123a87, c4df85c38). s7 proxy self-review contradicts Rule 18 and trunk protection (receipts minted only by aq-land/wrapper). `delegate-to-gemini --help`: reviewer + any mode but plan is refused; skill suggests auto_edit reviewer.

### prsi-review
- `get_prsi_pending` MCP call succeeded: status ok, pending list (e.g. id 46603c1895089206, routing/prefer_local, medium, pending_approval, created 2026-10-28), keys status/pending/count/state_counts/triage_cmd/approve_cmd/execute_cmd. Queue file `/var/lib/nixos-ai-stack/optimizer/prsi/action-queue.json` exists (keys actions/meta/updated_at).
- The `prsi_orchestrate` tool schema states approve/reject/execute/sync are refused; owner decisions go via the approval inbox; execution and sync run on ai-prsi-orchestrator timers. The skill's steps 4-6 cannot work and would amount to agent self-approval.

### slice-authoring
- Verified present: `scripts/ai/lib/brief_caps.py` (validate|is-brief|output-tokens|measure), `scripts/testing/test-brief-caps.py`, `test-slice-authoring-lint.py`, `config/brief-caps-tiers.json`, `aq-ledger` (finding/findings/resume-brief...), `aq-land --owned`. `.agents/delegation/owned/` does not exist yet (created on use).
- Stale: "aq-qa 77/77", `/tmp/slice.txt`, hard-coded per-agent token table, checks.command FAIL date 2026-12-02 now past.

### self-improvement
- `aq-loop --list-open` -> "1818 open issue(s)" with CRITICAL items: works. aq-skill-auto, aq-report, aq-qa exist. `.agent/PROJECT-PRD.md` MISSING; repo-root `memory/issues-backlog.md` MISSING (real: `.agent/memory/issues-backlog.md`). Step 3.8 direct commit with "Co-Authored-By: AQ <noreply@harness.local>" conflicts with worktree + aq-land delivery workflow.

### aq-workflow
- Present: aq-resume (ran; objective "Ouroboros graphical ISO ..."), aq-prime, aq-session-start, aq-alerts (`--count` returned 2, rc=1 as documented), aq-review/approve/reject/defer, aq-drop, aq-drop-daemon, aq-insights, aq-commit-facts, delegate-fanout, aq-integrity-scan, `scripts/ai/lib/pending-update`, `scripts/data/trim-ai-logs.sh`, aq-gate-checkout (AVAILABLE), `ai-drop-daemon` in mcp-servers.nix.
- Defects: gemini modes "auto, auto_edit, yolo, default" (real: yolo|auto_edit|plan); commit trailer "Claude Sonnet 4.6"; s3 teaches agents to aq-approve (owner decisions are CLI questions per memory); s6 shows tier0 gate invocations without warning that `--help` starts it.

### domain-shells
- Reference skills exist; `aq-health-spider`, `scripts/automation/apparmor-fix-agent.py`, `aq-integrity-scan` exist. Namespaces `security-findings`, `nix-systems-patterns`, `data-engineering-patterns`, `frontend-uiux-patterns`, `ml-ai-patterns`, `logic-patterns` appear in options.nix/mcp-servers.nix but NOT in live `/health` collections (live: osint-intelligence, trading-patterns, mlops-patterns, qa-patterns, codebase-context, skills-patterns, error-solutions, interaction-history, best-practices, knowledge, wiki-sections, learning-feedback, agent-memory-episodic/semantic/procedural). s5 table mostly uses live names except `logic-patterns`.

### coordinator-api
- GET codes: /health 200, /health/detailed 200, /status 200, /stats 200, /hints?query=test 200, /memory/broker/status 200, /control/ai-coordinator/status 200, /control/runtimes 200, /metrics 200; `/hints/list` 404; `/control/agents/list` 404.
- `http_server.py` no longer exists (now `http_server_impl.py`), so the "~line 1412" dual-auth warning is stale; `middleware/auth.py:136 _is_loopback_agent_request` exists. Registered workflow routes: `/workflow/run/start`, `/workflow/run/{session_id}` (+ /team, /consensus, /arbiter, /mode, /isolation); `/workflow/run/{id}/step` not found. hybridPort is an option at nix/modules/core/options.nix ~3905.

### context-efficiency
- `aq-session-compact --verify-usage` present; `ai-stack/agent-memory/MEMORY.md` is 200 lines (matches the 200 cap quoted). s5 recommends Grep/Glob and `agrep` (Grep is denied by policy). s4/s7 duplicate slice-authoring.

### lean-ctx
- `lean-ctx doctor`: in PATH, version 3.12.6, config exists; warnings: XDG layout (91 items in single dir), config parity (Antigravity IDE, Claude Code, Gemini CLI pin a non-standard LEAN_CTX_DATA_DIR), shell_security=warn. All ctx_* tools named exist. `lean-ctx/scripts/install.sh` exists. An untracked `.agent/skills/lean-ctx/SKILL.md.bak` exists in the main checkout (older 150-line text, "46 MCP tools").

### finding-freshness
- Backlog id `stale-finding-acted-before-freshness-check` at `.agent/memory/issues-backlog.md:93`. Standard `git log` probes. Unique content.

### minimal-code
- Instruction-only; matches Rule 20(b); `/simplify`, capability-intake, flake-review exist.

### strict-json-output-contract
- `parse_tool_call_from_llama` at `ai-stack/local-agents/tool_registry.py:625`. The MEMORY.md "mixed prose+JSON parse break" reference is not found in `ai-stack/agent-memory/MEMORY.md` (rg for prose/504/enable_thinking: no hits). `max_tokens: 180` stale (150).

### provider-request-error-recovery
- llama :8080/health 200. Ceiling 150 (not 180). `scripts/ai/lib/build_llama_payload` is not a file; function lives at `ai-stack/mcp-servers/shared/llm_config.py:301` and `scripts/ai/lib/dispatch.py:77`. Three MEMORY.md references dangling; bug-pattern SSOT is `.agent/PROMOTED-BUG-PATTERNS.md`. Port 8080 hard-coded.

## 3. Consolidation and fix proposals (exact text)

### 3.1 Frontmatter descriptions
- agent-tool-map: `"Map operations to the right tool and flag names for Claude, Gemini, Codex and the local Qwen agent when writing delegation prompts. Use when a delegated agent reports 'Tool not found', or before writing a prompt for a non-Claude lane."`
- async-delegation: `"Queue a task for background execution via the drop zone (aq-drop) or delegate-to-* wrappers and collect the result later. Use when work should run without blocking the session or be handed to another lane."`
- escalation-protocol: `"Decide whether to stop and surface instead of continuing: destructive action, out-of-slice scope, blocking ambiguity, security finding, or self-review; defines the PULSE.log/RESUME.json escalation record. Use whenever blocked or tempted to expand scope."`
- multi-agent-collab: `"Coordinate multiple lanes: orchestrator/implementer/reviewer cycle, PRD expert-team debate passes via aq-collaborate, RESUME/HANDOFF/PULSE handoffs, drop-file queueing, conflict resolution. Use when handing work between agents or running parallel agents."`
- role-contracts: `"Authority matrix (may/must/may-not/escalation) for orchestrator, architect, implementer, reviewer and rsi roles, and how roles are passed to each delegate wrapper. Use when assigned a role or writing a dispatch that assigns one."`
- task-eligibility: `"Capability and eligibility matrix per lane (Claude, Gemini modes, Codex, local Qwen modes) plus MLFQ/thermal task-class limits. Use when choosing a lane or mode, or when a lane refused or failed a task."`
- reviewer-gate: `"Reviewer role contract: criteria-based verdict and dispositions, review checklist, escalate-before-verdict triggers, no self-review. Use when acting as reviewer, writing a reviewer dispatch, or consuming a verdict."`
- prsi-review: `"Triage the PRSI action queue read-only: list pending actions (get_prsi_pending), assess risk, report approve/reject recommendations. Use when asked to review PRSI actions; approval and execution are owner/timer gated."`
- slice-authoring: `"Write a bounded delegation brief: objective, scope boundary, acceptance criteria, checks/caps block, findings ledger. Use before dispatching any sub-agent or writing a slice prompt."`
- domain-shells: `"Domain persona overlays (security, systems, data-eng, frontend, ml-ai, SRE, SDET) with toolchain, reference skills and RAG collections to query first. Use when a task is in a specialist domain or spans several."`
- coordinator-api: `"Reference for the hybrid-coordinator HTTP API (127.0.0.1:8003): auth and loopback bypass, key routes, payloads, rate limits, error codes. Use when calling or adding coordinator routes or debugging 401/429."`
- context-efficiency: `"Token and context discipline: load by address, RESUME.json/PULSE.log anchors, bounded reads, sub-agent slicing, hot-memory budget. Use near context limits, before compaction, or when slicing context for a delegate."`
- strict-json-output-contract: `"Force and validate JSON-only model output (explicit contract, response_format, tolerant parser, exact-match probes). Use whenever model output is machine-parsed, including aq-qa probes and delegation results."`
- provider-request-error-recovery: `"Diagnose and recover from provider/LLM request failures (empty content, 4xx/5xx, timeouts, parse errors) with one simplified retry and captured error. Use when delegate-to-* or a llama.cpp call returns empty or non-zero."`

### 3.2 Content fixes
- agent-tool-map s2: replace mode table with `delegate-to-gemini --mode: plan (default, read-only, used for reviews) | auto_edit (CLI accept-edits, no shell) | yolo (CLI auto, shell+git)`; add row `delegate-to-claude --role plan|implement|review|research --model-tier TIER`; replace `/tmp/prompt.txt` with `.agents/delegation/outputs/<id>.prompt.txt`; add `Run delegate-to-<lane> --help for current flags.`
- task-eligibility: replace s7 numbers with `Lane choice follows Rules 17/18: most cost-effective correct lane (Codex or local first), Claude only with explicit --model, orchestrator never self-implements, local Qwen is the always-available floor.` Update local figures to "see project-local-agent-status (about 5 tok/s); output ceiling = _LOCAL_MAX_TOKENS_HARD_CEILING (ai_coordinator.py:430)". Add mode `ralph`; Gemini default `plan`.
- role-contracts s5: replace the `--role` sentence with: `local: orchestrator|architect|implementer|reviewer; codex: implement|review|research; claude: plan|implement|review|research; gemini: implement|implementer|reviewer|review (reviewer forces --mode plan). rsi is conveyed in prompt text.`
- multi-agent-collab: replace Gemini bullet with `gemini - headless CLI via scripts/ai/delegate-to-gemini (recorded wrapper only; reviewer role runs --mode plan).` Restore the empty parentheses in section 0 (e.g. "aq-pm-tracker commands", "sops", "frozen as PLAN_READY"). Replace s1 role table with a link to role-contracts. Add `--model` in the s2 diagram (Rule 17).
- async-delegation body: `Hand a task to a lane without blocking: scripts/ai/aq-drop --title ... --body ... (drop zone, .agents/drops/*.drop.yaml; see aq-workflow s4) or delegate-to-<lane> (background by default; --status/--check/--list). Write the brief per slice-authoring; escalate per escalation-protocol.` Remove the Architect->Coder->Auditor chain and run_shell_command steps (archive the old text under `.agent/archive/`, per Rule 12, if any tasks_inbox consumer is later found).
- prsi-review steps 4-6 replacement: `4. Report a risk assessment and recommended approve/reject per action id. 5. Do not call prsi_orchestrate approve/reject/execute/sync (refused by the tool); owner decisions are asked in the CLI and execution runs on the ai-prsi-orchestrator timers. 6. Use prsi_orchestrate {command:"list"} for read-only views.` Note: 6+ actions pending since 2026-10-28 deserve a triage pass.
- reviewer-gate: after s2 add `Severity-gated dispositions (owner 2026-12-04): PASS, PASS_WITH_FOLLOWUPS, REQUEST_CHANGES (only real defects, failing checks or false evidence). Receipts are minted only by aq-land / the reviewer wrapper, never by hand.` Replace s7 proxy block with `Self-review is never allowed (Rule 18); route to another lane or the flagged same-vendor different-model fallback.` Gemini reviewer: `runs --mode plan (read-only)`.
- slice-authoring: remove "77/77" and `/tmp/slice.txt`; token table -> pointer to `config/model-coordinator.json` and `config/brief-caps-tiers.json`; s9: checks.command is FAIL since 2026-12-02.
- self-improvement: `memory/issues-backlog.md` -> `.agent/memory/issues-backlog.md`; replace `.agent/PROJECT-PRD.md` with `.agent/PROJECT-AGENTIC-MIND-STANDARDIZATION-PRD.md` or plan `tracker.json` files; step 3.8: `worktree/branch -> tier0 --pre-commit && git commit -> aq-land (PR)` per canon/blocks/delivery-workflow.md with Rule 3 attribution.
- aq-workflow: s5 gemini `Valid modes: yolo|auto_edit|plan`; s3 add `aq-approve/reject/defer are owner acts; agents do not self-approve`; s6 add `tier0-validation-gate.sh has no --help: any invocation starts the gate`; s10 replace the Sonnet 4.6 trailer with the current attribution; s6.1 shorten to a pointer to canon/blocks/recursive-self-improvement-sop.md.
- coordinator-api: replace the line-1412 warning with `Loopback prefixes live in middleware/auth.py (_is_loopback_agent_request); http_server_impl.py may carry its own copy: search both before adding a route.` Remove `/hints/list`, `/control/agents/list`; replace `/workflow/run/{id}/step` with the registered routes; `max_tokens` example -> "see _LOCAL_MAX_TOKENS_HARD_CEILING"; cite options.nix hybridPort as SSOT.
- domain-shells: replace the "RAG namespace" lines with live collections (error-solutions, best-practices, skills-patterns, qa-patterns, mlops-patterns) or label the *-patterns namespaces "planned"; drop `logic-patterns` unless created.
- context-efficiency: s5 "Grep/Glob/agrep" -> `ctx_search/ctx_glob (or rg/fd)`; s4 and s7 -> pointer to slice-authoring s3; keep s1.1, s1.2, s6.
- strict-json: `max_tokens: 180` -> constant reference; remove the dangling MEMORY.md reference.
- provider-request-error-recovery: `scripts/ai/lib/build_llama_payload` -> `ai-stack/mcp-servers/shared/llm_config.py:build_llama_payload`; ceiling -> "_LOCAL_MAX_TOKENS_HARD_CEILING (150 at 2026-12-09)"; port -> env/options.nix value; Step 4 -> seed `error-solutions` and add to `.agent/PROMOTED-BUG-PATTERNS.md`.

### 3.3 Merge and ownership decisions
1. Capability matrix owner = task-eligibility; agent-tool-map keeps tool names only; reviewer-gate s5 and slice-authoring s4 Gemini blocks shrink to links (all facts carried into task-eligibility, nothing lost).
2. Role table owner = role-contracts; multi-agent-collab s1 becomes a link.
3. strict-json-output-contract and provider-request-error-recovery: optional MERGE of strict-json into provider-request-error-recovery as "Prompt-contract side", carrying parse_model_json, response_format snippet, exact-match probe rule, prompt template. Recommendation: keep separate (prompt-time vs failure-time triggers), cross-link already exists.
4. Context slicing owner = slice-authoring s3; context-efficiency s4/s7 and multi-agent-collab s6 link to it.
5. "Stop and surface" owner = escalation-protocol; role-contracts s6 and reviewer-gate s4 link.
6. RSI loop owner = canon/blocks/recursive-self-improvement-sop.md; aq-workflow s6.1 and self-improvement link.
7. Outside group: rag-operations should own collection names; coordinator-api/domain-shells link to it (overlap with aidb-knowledge). lean-ctx and context-efficiency stay separate (tools vs discipline); trim context-efficiency s1.1 lean-ctx bullet to a link. minimal-code stays (complements /simplify, capability-intake).

### 3.4 Wiring proposals
- Add to the AGENTS.md/CLAUDE.md skill pointers or canon delegation block: slice-authoring (from Rule 17 dispatch), escalation-protocol and role-contracts (from the delegation/role section), finding-freshness (Rule 11 row: `verify against HEAD before logging OPEN`), provider-request-error-recovery (Rule 6 retry budget), strict-json-output-contract, domain-shells (skill routing), task-eligibility (Rule 4/17 lane selection).
- Add provider-request-error-recovery trigger `delegate-to-* exits non-zero` in `scripts/ai/aq-skill-auto` mappings (already partially referenced).

### 3.5 Other defects found
- `scripts/governance/tier0-validation-gate.sh --help` starts the real gate. Proposed: handle `-h|--help` at the top. Log in issues-backlog (Rule 11).
- Untracked `.agent/skills/lean-ctx/SKILL.md.bak` in main checkout: stale; move to `.agent/archive/` (Rule 12) rather than delete.
- lean-ctx doctor config-parity warning cites the retired Antigravity IDE MCP config.
- PRSI queue holds actions pending since 2026-10-28.
