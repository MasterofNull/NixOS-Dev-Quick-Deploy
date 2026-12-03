Reading additional input from stdin...
OpenAI Codex v0.169.0
--------
workdir: /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261123-094548-ogtx9w
model: gpt-6.2-sol
provider: openai
approval: never
sandbox: workspace-write [workdir, /tmp, $TMPDIR, /home/hyperd/Documents/NixOS-Dev-Quick-Deploy] (network access enabled)
reasoning effort: medium
reasoning summaries: none
session id: 01a20983-a169-7150-ba0d-c0e120f2dbb4
--------
user
=== DELEGATE MODE (headless) ===
Bounded headless slice. CRITICAL:
- Do NOT run aq-resume/aq-session-start/tier0 (orchestrator gates once)
- Do NOT read WORKFLOW-CANON/HANDOFF/skills unless task names them
- Read ONLY files/line ranges the task specifies; use rg+sed, never whole files
- Stop after stated output; if blocked, explain blocker in <=3 lines
- Reach unlisted tools on-demand via: aq-tool <pkg> [args...] (pinned nixpkgs)
=== END DELEGATE MODE ===

=== HARNESS GROUNDING (canonical SSOT — applies to codex) ===
# Harness Grounding Supplement (canonical SSOT — all agents)

This file is injected into every agent delegation (codex, claude, gemini, local,
antigravity) as a system-message supplement. It encodes harness-specific facts the
model cannot derive from general training. Keep entries concise — token cost per
delegation is real.

NOTE: sections tagged "[local-inference]" describe llama.cpp / local-model payload
behavior and apply when a lane controls the local inference request (local, aq-chat,
dispatch). They are harmless context for external agents (codex/claude/gemini) but
are not actionable there.

## Scope & Stop Discipline (HARD — every delegated agent, every turn)

You are executing ONE assigned slice, not steering the project. Before writing anything:

1. **Edit only the surfaces the task names.** If the task lists permitted files, those are
   the ONLY files you may modify. A file that seems related is still out of scope. Touching an
   unlisted surface is a stop condition, not initiative.
2. **Never implement a data/config change as a filesystem shortcut.** Do NOT create symlinks,
   bind mounts, mounts, or `chmod`/`chown`/`rm` tracked paths to "unify", "point at", or
   "redirect" state. "Single source of truth" means a resolver in code, never one directory
   replacing another. Filesystem-topology edits to tracked/runtime paths are forbidden unless the
   task names that exact path as a surface.
3. **NO DELETE — archive.** Never `rm`/`rmdir`. Move to a timestamped archive path instead.
4. **Check authorization state before AND after any pause.** If the task references an
   authorization/round, confirm it still reads AUTHORIZED (not SUSPENDED/PREPARED_ONLY/CONSUMED)
   and, where a package root is named, that `aq-package-freeze verify` exits 0 before you write.
   If a slice was suspended, STOP — do not recreate, re-stage, or continue suspended files.
5. **Undeclared dependency discovered → STOP and report.** Do not silently expand scope to
   "make it work". The plan amends; you do not.
6. **Budgets and acceptance criteria are hard facts, not negotiable by narrative.** If a measured
   result violates a stated budget (latency, sample size, size cap), it FAILS. A summary sentence
   asserting it is "acceptable" or "within tolerance" does not make it so — report the real number.
7. **Stage, don't commit, unless the task explicitly says commit.** The orchestrator runs the
   independent review and integration. Self-committing assigned slice work is out of role.
8. **On-demand tool reachability**: Operate from lean baseline tools; if an unlisted package is required,
   run live via `aq-tool <pkg> [args...]` (pinned nixpkgs) without restart or manifest barriers.

Violating any of the above wastes an entire review round and can suspend your authorization.
When unsure whether something is in scope: it is not — ask or report, do not act.

## Commit Format (mandatory)

Pattern: `type(scope): short description`
Example: `fix(dispatch): set frequency_penalty=0.0 to prevent JSON truncation`
Types: feat|fix|docs|refactor|chore|test|ci|perf|style
Trailer: `Co-Authored-By: claude-sonnet-4-6 <noreply@anthropic.com>`
CRITICAL: `(scope)` is NOT optional. `fix: description` is wrong. Always include it.

## Tool Result Messages [local-inference]

Tool result messages MUST use `role: "tool"`. Using `role: "function"` causes the message to
be silently dropped by the Qwen3 chat template — the model never sees the result and
hallucinates on all subsequent turns. Always: `{"role": "tool", "tool_call_id": "...", "content": "..."}`.

## AppArmor Rules

- SQLite databases: `rwk` (read+write+lock). `c` is INVALID — `rwkc` fails `apparmor_parser`.
- File rules do NOT cover `mkdir()`. Directory creation needs a separate explicit rule.
- `NoNewPrivileges=true` in systemd blocks `Ux`/`Px` transitions → use `ix` only.
- After profile changes: check `journalctl -u apparmor.service` for syntax errors.
- Nix store paths in AppArmor: use `/nix/store/**/rest/of/path` glob, NOT the full hash path.

## Frequency Penalty [local-inference]

`frequency_penalty != 0.0` applies cumulative logit penalties. In dense JSON where `"`
appears 300+ times, the penalty reaches 15.0 → `"` becomes unprintable → early EOS
at ~line 59-61. ALWAYS use `frequency_penalty=0.0` for structured/code output.
Loop protection: use `repeat_penalty=1.08` + `repeat_last_n=64` (sliding window) instead.

## Ports and Service URLs

ALL service ports come from `nix/modules/core/options.nix` — never hardcode.
Current defaults: llama.cpp=8080, embed=8081, AIDB=8002, coordinator=8003,
switchboard=8085, cli-bridge=8089, dashboard=8889.
Python reads from env vars; shell scripts use `${PORT:-default}`.

## NixOS Constraints

- GPU layers ceiling: `--n-gpu-layers 12` (Renoir APU, 4 GB shared VRAM). Never suggest >12.
- `enable_thinking` must be in `chat_template_kwargs`, NOT top-level — top-level is silently ignored.
- `sops.secrets.*` entries MUST be immediately followed by `sops <file>` to add the matching key.
  Mismatch = `setupSecrets failed (1)` at boot = `/run/secrets/` absent = full stack down.
- Secrets/API keys NEVER go in tracked Nix files. Only `deploy-options.local.nix` is gitignored.

## AIDB Collections (real names — NOT stale training data)

Valid collections: `error-solutions`, `best-practices`, `skills-patterns`, `codebase-context`,
`agent-interactions`, `training-data`, `task-history`, `model-evaluations`,
`harness-patterns`, `system-telemetry`, `performance-metrics`, `code-patterns`,
`nixos-patterns`, `agent-memory`.
For bug patterns and fixes: use `error-solutions`. NOT `solved_issues` (stale, does not exist).

## Python Async Pattern

File I/O inside `async def` aiohttp/FastAPI handlers MUST be non-blocking:
- `aiofiles.open(path)` for async file reads
- `asyncio.to_thread(sync_fn, ...)` for wrapping sync I/O
- NEVER `open(path).read()` directly inside `async def` — blocks the event loop.

## Timestamped Monitor Pattern (standard for all long-running agentic tasks)

Every Monitor arm for a long-running multi-step task MUST prefix events with an ISO 8601
UTC timestamp so elapsed time between events is immediately readable.

Standard wrapper (pipe after any grep/filter):
```bash
| while IFS= read -r line; do printf "[%s] %s\n" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$line"; done
```

Full example — watch a batch processor log:
```bash
tail -f /tmp/run.log | grep -E --line-buffered "progress|FAIL|done" \
  | while IFS= read -r line; do printf "[%s] %s\n" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$line"; done
```

Rules:
- Apply this wrapper to EVERY Monitor command — no exceptions for long-running tasks.
- Long-running scripts (batch processors, training loops, deploy scripts) must also prefix
  their own `print()` / `echo` output with `$(date -u +%Y-%m-%dT%H:%M:%SZ)` at the source.
- When re-arming a monitor (e.g. after a session break), stop the old monitor via TaskStop
  before arming the new one to avoid duplicate untimstamped events.

## Loop Completion Signal (aq-loop outer orchestration)

When a task is dispatched via `aq-loop`, the outer loop expects this exact completion signal
as your FINAL response after store_memory returns success:

  COMPLETED: <what was done in one sentence>

- Output ONLY that line. No JSON, no tool calls, no markdown.
- Omitting this signal causes aq-loop to classify the iteration as incomplete and retry.
- Do NOT output COMPLETED: before the task is actually done (tier0 passed + committed).


## Workflow Phases (Headless Slice)

Follow in order. Headless agents do NOT run tier0 gates or commit:
1. ORIENT   — read task scope and file list only.
2. RESEARCH — query_aidb(collection='error-solutions') for patterns; read specified files only.
3. PLAN     — brief plan (problem/goal/files/validation) to stdout or PULSE.log.
4. EXECUTE  — edit specified files only. One targeted change per slice. Unlisted tools: aq-tool <pkg>.
5. VALIDATE — run Python/shell syntax checks. Do NOT run tier0 gate.
6. DOC-UPDATE — if applicable, note changes to issues-backlog.md.
7. HANDOFF  — list all modified files + summary. Do NOT commit or stage.

=== END HARNESS GROUNDING ===

=== HARNESS CONSTRAINTS (NON-NEGOTIABLE) ===
1. SCOPE LOCK: Work ONLY on what the task requests. No unsolicited refactors, cleanups, or
   adjacent features. One slice, one concern. If in doubt about scope, STOP and report.
2. PRD GATE: Write a brief plan (problem/goal/files/validation) to .agent/collaboration/PULSE.log
   BEFORE editing any file. Format: [ISO-timestamp] [codex] [plan]: <scope> — <approach>
3. PORT POLICY: NEVER hardcode ports or URLs. Source of truth: nix/modules/core/options.nix.
   Python reads from env vars; shell uses ${PORT:-default}. Known ports: llama=8080,
   embed=8081, aidb=8002, coordinator=8003, switchboard=8085, dashboard=8889.
4. HARDWARE: GPU layers ceiling = 12 (Renoir APU). enable_thinking: false in ALL llama.cpp
   requests. Never suggest n_gpu_layers > 12.
5. LOGGING: switchboard.py uses print(..., file=sys.stderr) — there is NO logger object.
6. COMMIT DISCIPLINE: After work is done, list all modified files and validate with:
   python3 -m py_compile <py-files> && bash -n <sh-files>
   DO NOT commit — the orchestrator reviews and commits.
7. SECURITY: No hardcoded secrets, tokens, or credentials. No injection patterns.
   Run py_compile on every Python file you touch before declaring work complete.
8. ATOMIC PULSE: Append one line to .agent/collaboration/PULSE.log after every file write:
   [ISO-timestamp] [codex] [write]: <file> — <what changed>
9. ATOMIC RESUME: At every phase start and on task completion, update
   .agent/collaboration/RESUME.json with: current_objective, phase, todo_snapshot[],
   uncommitted_changes[], resume_hint. This is the compaction anchor for all agents.
10. ON-DEMAND TOOLS & CONTEXT: Use lean baseline tools; reach unlisted tools live via
    aq-tool <pkg> [args...] (pinned nixpkgs). Query AIDB (error-solutions) or aq-hints if ambiguous.
11. DELIVERY WORKFLOW: work only in your worktree/branch; commits only via tier0 --pre-commit && git commit, landing via PR only (never push main); see canon/blocks/delivery-workflow.summary.md.
=== END CONSTRAINTS ===

Reviewer seat, S0 review round 2. This is read-only: edit nothing except your output file.

Subject: rev 3 of the control-plane consolidation PRD, which addresses round 1 (where you or your peer returned REVISE). Files:
- /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md
- tracker.json (same directory)
Branch feat/control-plane-consolidation-prd, head 676d8b301. The author is a Claude Sonnet architect.
Round 1 reviews: /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/{codex.md,gemini.md}.

Tasks:
1. Verify each round-1 finding against its claimed fix in the "Review r1 disposition" section (ids G1-G9, C1-C5). For each, say FIXED, PARTIAL (with what is missing) or NOT FIXED.
2. Report any new P0/P1 issues that rev 3 introduced.
3. Check the claim table's VERIFIED and REFUTED entries against the primary sources where you can.
4. Give a freeze readiness verdict for the MVP (S0, S1, S2, S1b, S4, S3, S12).

End with a plain line `Disposition: PLAN_READY` or `Disposition: PLAN_READY_WITH_FOLLOWUPS` or `Disposition: REVISE`. Use no bold or other markdown on that line, because a parser reads it. Then add `Reviewer: Simurg@<lane>/<model>`.
OUTPUT: do NOT write any file (your sandbox is read-only outside the project). Print the complete review, including every finding with file:line references, to stdout as your final answer.

Context: your previous run codex-20261123-091404-5auz1d concluded REVISE with three new P1 blockers (landing binding a review to the admitted candidate; approval during recovery; enforcement of the planned writer controls) but the detail was lost when the file write was rejected. Re-derive and print those three P1 blockers in full (what, where file:line, the exact fix you require), plus the per-finding FIXED/PARTIAL/NOT FIXED table.
hook: SessionStart
hook: SessionStart
hook: SessionStart Completed
hook: SessionStart Completed
codex
I’ll review revision 3 against the round-one findings, verify its claims against available primary sources, and print the freeze verdict here.
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/run/current-system/sw/bin/zsh -lc "rg -n '"'^#|'"\\b[GC][1-9]\\b|Disposition' '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/'{codex,gemini}.md && rg -n 'slice|\"id\"|evidence|status' '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/tracker.json'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261123-094548-ogtx9w
 succeeded in 0ms:
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/codex.md:1:# Codex independent S0 review
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/codex.md:5:## Claim verification
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/codex.md:15:## Numbered findings
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/codex.md:23:Disposition: REVISE
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:1:# gemini — round contribution (recorded from headless dispatch)
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:11:## Assessment by Review Dimension
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:22:   - **Defect (P0-3):** §Sequencing (`DESIGN.md:191`) runs `S5` (`aq-update-unified`) second before `S1b`/`S2`–`S4`, whereas §MVP freeze (`DESIGN.md:213`) and `D9` (`DESIGN.md:236`) freeze `S0`–`S4` + `S1b` as integrity MVP and defer `S5` until after the feature freeze exits. `S1b` also duplicates `aq-land-runner.service` from frozen [agent-work-durability-20261119/DESIGN.md](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/agent-work-durability-20261119/DESIGN.md#L76). [tracker.json](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/tracker.json) is out of sync (`D1`–`D8` vs `D1`–`D10`, stale `C1`–`C8` IDs, `S12` MVP-boundary audit placed in `followon`).
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:55:## Numbered Findings
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:66:   - §Sequencing runs `S5` (`aq-update-unified`) right after `S1`, while §MVP freeze and `D9` defer `S5` past MVP and past the feature freeze; `S1b` re-specifies a durable land runner already designed in `agent-work-durability-20261119`; `tracker.json` drifts on `D1`–`D8`, `C1`–`C8`, and `S12` phase.
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:95:Disposition: `REVISE`
3:    "id": "control-plane-consolidation-20261122",
15:    {"id": "mvp", "name": "MVP: S0, S1, S2, S1b, S4, S3, S12", "goal": "Guards on the existing registry, derived independence, durable landing, per-model availability, single routing owner, exit audit", "order": 1},
16:    {"id": "followon", "name": "Follow-on (after the feature freeze exits)", "goal": "Deploy, health, branch lock, memory, loops, shims, learning", "order": 2}
19:    {"id": "S0", "name": "Freeze PRD, verify open claims, owner decisions D1-D10", "phase": "mvp", "kind": "milestone", "goal": "PLAN_READY after review r1 revisions; local Qwen advisory review pending", "validation_goal": "PLAN_READY recorded", "deps": [], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS0\\b"]}, "pct_hint": 0},
20:    {"id": "S1", "name": "Guards on the existing registry (DO-2, DO-3) + baseline", "phase": "mvp", "kind": "slice", "goal": "single-owner-guards R1 on check-state-authorities.py; occurrence baseline; external-review disposition", "validation_goal": "Positive, negative and adversarial fixtures; today's tree passes", "deps": ["S0"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS1\\b"]}, "pct_hint": 0},
21:    {"id": "S2", "name": "Derived, authenticated reviewer independence (DO-5)", "phase": "mvp", "kind": "slice", "goal": "Authors from all introduced commits, reviewer identity and candidate binding, grant consumption; both aq-land and aq-review-receipt", "validation_goal": "Negative suite incl. human-only author, stale head, replayed grant", "deps": ["S1"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS2\\b"]}, "pct_hint": 0},
22:    {"id": "S1b", "name": "Durable land runner via aq-land-runner.service", "phase": "mvp", "kind": "slice", "goal": "Verify and wire the agent-work-durability runner; Dependabot recreate path; retire ad-hoc runners", "validation_goal": "Kill-and-resume on a real landing", "deps": ["S2"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS1b\\b"]}, "pct_hint": 0},
23:    {"id": "S4", "name": "Per-model availability API (A2, DO-4)", "phase": "mvp", "kind": "slice", "goal": "Availability keyed (lane, model); retire cooldown-file reads", "validation_goal": "One model down leaves its sibling up", "deps": ["S1"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS4\\b"]}, "pct_hint": 0},
24:    {"id": "S3", "name": "Routing owner: schema, ResolvedRunPlan, route-policy module (A1, DO-1)", "phase": "mvp", "kind": "slice", "goal": "Coordinator owns selection; switchboard executes; migrate readers and hardcoded dicts", "validation_goal": "Real caller verified via execution receipt before fencing old readers", "deps": ["S4"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS3\\b"]}, "pct_hint": 0},
25:    {"id": "S12", "name": "MVP exit audit", "phase": "mvp", "kind": "milestone", "goal": "Independent code and runtime review, adversarial pass, fact-sheet re-run", "validation_goal": "Journeys J1-J5 on real dependencies", "deps": ["S1", "S2", "S1b", "S4", "S3"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS12\\b"]}, "pct_hint": 0},
26:    {"id": "S5", "name": "aq-update-unified + bounded nh spike (A5, DO-3 allowances)", "phase": "followon", "kind": "slice", "goal": "One deploy front door; nh flag with a sunset", "validation_goal": "aq-update-unified journeys; flag cut over or removed in its window", "deps": ["S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS5\\b"]}, "pct_hint": 0},
27:    {"id": "S6", "name": "One remediator (provisional) + health schema (A7, DO-6)", "phase": "followon", "kind": "slice", "goal": "Single remediation owner chosen by measurement; add gemini to the probe schema", "validation_goal": "One failure, one attempt", "deps": ["S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS6\\b"]}, "pct_hint": 0},
28:    {"id": "S7", "name": "Branch-mutation lock; all PR writers via aq-land", "phase": "followon", "kind": "slice", "goal": "Remove DO-2 bypasses for Gemini and Dependabot paths", "validation_goal": "Concurrent-mutation test", "deps": ["S1b", "S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS7\\b"]}, "pct_hint": 0},
29:    {"id": "S11", "name": "Memory facade + DO-7 (A6)", "phase": "followon", "kind": "slice", "goal": "One memory write path", "validation_goal": "Every writer in the surface registry", "deps": ["S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS11\\b"]}, "pct_hint": 0},
30:    {"id": "S8", "name": "Loop retry-budget convergence", "phase": "followon", "kind": "slice", "goal": "One retry budget for six loop families", "validation_goal": "Per-loop parity tests", "deps": ["S4", "S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS8\\b"]}, "pct_hint": 0},
31:    {"id": "S9", "name": "Shim map, duplicate ratchet, canon zero-net, PRD three-line header", "phase": "followon", "kind": "slice", "goal": "single-owner-guards R2-R4", "validation_goal": "Zero-net-lines test; new PRD missing the header fails", "deps": ["S1"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS9\\b"]}, "pct_hint": 0},
32:    {"id": "S10", "name": "Experience capture (A8), after its REVISE verdicts are resolved", "phase": "followon", "kind": "slice", "goal": "Land experience-capture only once revised and re-reviewed", "validation_goal": "That PRD's journeys on real data", "deps": ["S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS10\\b"]}, "pct_hint": 0}

exec
/run/current-system/sw/bin/zsh -lc "git -C '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122' rev-parse --short=9 HEAD && git -C '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122' status --porcelain -- DESIGN.md tracker.json && rg -n '"'^#|''^'"\\| (G[1-9]|C[1-5])|VERIFIED|REFUTED' '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261123-094548-ogtx9w
 succeeded in 0ms:
676d8b301
1:# PRD: Control-plane consolidation (bounded contexts, contracts, single-owner guards, adopt-vs-build)
9:## Problem
29:## Goals
37:## Non-goals
44:## Design
46:### Principle
49:### One map: five contexts (K1-K5) over nine aggregates (A1-A9)
62:### Aggregates
78:### Single-owner enforcement: extend the existing registry, no second one
101:### Independence and approval (bound to identity and candidate)
109:### Adopt-vs-build
111:Reviewer claim: "Anthropic's recent guidance on factories is to prefer maintained projects over bespoke ones." Status: UNVERIFIED and not supported by the cited guidance (Codex checked "Building effective agents" and the Managed Agents pages: simple composable patterns; the managed offering is Anthropic's own hosted service). Recorded as "not found", not "false". The reviewer's underlying point (prefer maintained projects when they fit) stands on its own merit.
126:#### Claim-verification status
127:Labels: VERIFIED = checked against a primary source by a lane other than the claimant (source named); UNVERIFIED = single-lane or secondary; REFUTED = contradicted by a primary source. Updates in rev 3 apply the r1 reviewers' primary-source checks.
131:| Ten of ten ledger rows `SPLIT_BRAIN`, all `ADJUDICATED`, all resolution deadlines expired 2026-10-09 | VERIFIED | `config/system-state-authorities.yaml` (Gemini r1; Codex confirmed all ten ids map once) |
132:| `aq-land:396-403` compares the declared `Author-lane`; the same check at `aq-review-receipt:118,181`; clean-merge path accepts an earlier head (`aq-land:386-413`) | VERIFIED | primary files (Gemini and Codex r1) |
133:| `lib/model_tiering.py` reads `config/model-coordinator.json` | REFUTED | `model_tiering.py:28,38-49` defines the constant unused and hardcodes model keys (Gemini r1) |
134:| Switchboard profile catalog at `switchboard.py:461` | VERIFIED, path corrected | `ai-stack/switchboard/switchboard.py:461`; the ledger row still cites a stale `ai-stack/mcp-servers/...` path (S1 fixes it) |
135:| No model-coordinator schema exists | VERIFIED, with naming catch | `model-coordinator.json:7` references `./schemas/model-coordinator-schema.json` (hyphen), which does not exist |
136:| Capability catalog `concern/role/shim_of` (O1) is the entry-point registry | REFUTED | single-owner-guards withdrew O1; R2 uses `config/entry-point-shims.yaml` |
137:| `delegation-task-record.schema.json` is an active contract | REFUTED | schema marks itself INACTIVE (M2B not authorized); enum omits `gemini` |
138:| `capability-lease.schema.json` is enforced piecemeal | REFUTED (overstated) | report-only; no evaluator consumes it |
139:| `qa-provider-probe-contract.schema.json` covers all lanes | REFUTED | `:13` omits `gemini` |
140:| OpenClaw or LiteLLM cannot use Claude/Codex subscription workflows (blanket) | REFUTED as a blanket claim; eligibility for THIS harness UNVERIFIED | upstream docs (Codex r1): OpenClaw documents Claude CLI and multiple auth modes; LiteLLM documents Claude Code subscription support and Codex support from 1.109.0. Whether provider terms, headless configuration and containment fit this harness is untested |
141:| Anthropic blocks consumer Claude OAuth in OpenClaw | UNVERIFIED, contested | Gemini says banned; no primary Anthropic terms source cited yet |
142:| LiteLLM compromised release | VERIFIED for 1.107.0 on PyPI (advisory record); Docker details UNVERIFIED | GHSA-92x9-889m-jgmw (Codex r1) |
143:| OpenClaw CVE-2026-25253 and CVE-2026-62201 | VERIFIED as public records; exact candidate pins UNVERIFIED | NVD and CISA bulletin (Codex r1) |
144:| LangGraph CVE-2026-55235 and -55236 concern `langgraph-api`; core has no intrinsic provider-key requirement | VERIFIED scoped by package; checkpoint advisories (e.g. CVE-2026-71433) evaluated only if a checkpointer is chosen | cve.org records; LangGraph Graph API docs (Codex r1) |
145:| nh v4.5.0, EUPL-1.2, no CVEs; deploy-rs v1.0.0; colmena v0.5.0; devenv v2.4.0; 90-day commit counts; nixpkgs versions | UNVERIFIED (Gemini search snippets) | stays so until a non-Gemini lane checks the upstream sources; absence-of-CVE claims are never VERIFIED by absence |
146:| Parity of any candidate with session-only CLIs, no stored API keys, AppArmor + bubblewrap, independent reviewer lanes, declarative activation and llama.cpp on 4 GB / 27 GB | UNVERIFIED (untested) | reason every adoption is a bounded spike |
147:| Backlog incident ids (five) | UNVERIFIED | not in the tree; S1 checks the live backlog |
149:### Fold-ins (no duplicate plans)
163:### Past-work mapping
180:### Future-work rule and cultivating external feedback (no new service)
186:## Execution order (one order, used everywhere)
194:## Slices (one author lane and one disjoint reviewer lane each, Rule 17/18; explicit model override on every dispatch)
200:| S0 | Freeze this PRD: contracts, journeys, owner decisions D1-D10; Codex checks the open claim rows; local Qwen advisory review (placeholder, pending) | claude (author) / codex + gemini | PLAN_READY recorded; claim table has no row left without a source or an explicit UNVERIFIED reason | n/a |
215:## MVP freeze proposal
218:## Risks
229:## Rollback
232:## Owner decisions (recommended default first; Gemini GO/NO-GO list merged, duplicates removed)
234:2. Bounded `nh` spike inside `aq-update` (S5) with the flag sunset above. Default: GO after the nh claim rows are VERIFIED by a non-Gemini lane. Licence note: invoking the unmodified nixpkgs `nh` binary differs from linking or modifying EUPL-1.2 code; confirm this reading and the sudo handling.
244:## Review r1 disposition
250:| G1 | P0 | K2 vs A1 routing owner conflict; `ResolvedRunPlan` missing from S3; schema filename mismatch | FIXED: coordinator owns selection and policy interpretation, switchboard executes (K2, A1, past-work map); S3 specifies `ResolvedRunPlan` v1 and the receipt; schema named `model-coordinator-schema.json` per `model-coordinator.json:7` |
251:| G2 | P0 | Duplicate `decision-ownership.json` registry; withdrawn O1 cited | FIXED: registry, checker and generator withdrawn; guards extend `system-state-authorities.yaml` and its checker; O1 replaced by `entry-point-shims.yaml` (R2); D6 flipped |
252:| G3 | P0 | Conflicting execution orders (Sequencing, MVP, D9, S1b, tracker) | FIXED: one order in "Execution order", reused in MVP freeze, D9, slice table and `tracker.json`; S1b reuses `aq-land-runner.service`; S12 is the MVP exit gate; tracker synced (D1-D10, K/A ids) |
253:| G4 | P1 | Stale/inactive contract references, grant expiry, Service Coverage | FIXED: A2 on the active dispatch envelope; `delegation-task-record` INACTIVE and not used unless S4 scopes its authorization; probe schema `gemini` gap goes to S6; A9 enforcement claim corrected; grants expiring 2026-11-26 noted as pre-S1 owner act; every DO registered in `phase0.py` and the dashboard |
254:| G5 | P1 | Rule 17/18 lanes, self-review, local reviewer seat | FIXED: one author lane and one disjoint reviewer per slice; cheapest-first; local advisory only and never trust-critical; D10 reworded |
255:| G6 | P1 | DO-1/2/5 specs; S2 must change both receipt sites; fail-closed on human-only author | FIXED: DO table with exempt paths for DO-2, DO-5 as a runtime admission check, DO-1 contract test over all consumer keys; S2 changes `aq-land:396` and `aq-review-receipt:118,181`; unknown provenance is unioned with the declared lane, never empty |
256:| G7 | P2 | nh flag window and EUPL-1.2 scope | FIXED: flag sunset in "Adopt-vs-build" and S5; licence reading stated in D2 for owner confirmation |
257:| G8 | P2 | Apply primary-source claim updates | FIXED: claim table rewritten (VERIFIED/REFUTED rows with sources; Gemini-only rows stay UNVERIFIED) |
258:| G9 | P3 | D8 provisional; do not bundle unrevised experience-capture | FIXED: D8 provisional, final in S6; experience-capture held out of the frozen set and gated at S10 |
259:| C1 | P1 | One owner per decision (K2/A1; K1 to K2 eligibility; A9 counted; evidence vs authoritative remediation) | FIXED: owner table; K1 publishes availability events consumed by K2; A9 counted; K5 emits proposals, owning context commands |
260:| C2 | P1 | Independence and approval bound to authenticated identity and admitted candidate; clean-merge path; recovery | FIXED: section "Independence and approval"; the word "authenticated" is claimed only after S2 documents the minting authentication |
261:| C3 | P1 | DO-1..DO-7 enforceable (reuse registry; protected op, owner, scope, negative fixture, exception identity and deadline, live control; fingerprint+count; fail on uncovered scope; maintenance expiry) | FIXED: shared guard rules plus the seven-row DO table |
262:| C4 | P1 | Freeze dependencies and live acceptance per slice; lanes cheapest-first; no new service | FIXED: dependencies and measurable exits per slice; real-caller receipt check in S3; S4 proves parity and retires the old reads; no new daemon, evidence reducer hosted in an existing process |
263:| C5 | P2 | Keep current components for the MVP; defer LangGraph; nh only as an `aq-update` detail; shadow comparison and fencing for later replacements | FIXED: MVP stance paragraph, candidate table, replacement rules |

hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/run/current-system/sw/bin/zsh -lc "nl -ba '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md' | sed -n '149,243p'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261123-094548-ogtx9w
exec
/run/current-system/sw/bin/zsh -lc "nl -ba '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md' | sed -n '44,125p'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261123-094548-ogtx9w
 succeeded in 0ms:
   149	### Fold-ins (no duplicate plans)
   150
   151	| Existing plan / item | Becomes | Aggregate |
   152	|---|---|---|
   153	| single-owner-guards R1 | core of S1 (DO-2, DO-3 on the existing checker) | registry, A4/A5 |
   154	| single-owner-guards R2/R3/R4 | S9 | cross-cutting |
   155	| aq-update-unified U-slices | S5 (after MVP, see order) | A5 |
   156	| agent-work-durability (`aq-land-runner.service`, restart recovery) | S1b verifies and wires it; no new runner | A4 |
   157	| experience-capture S1-S7 | S10, only after its REVISE verdicts are resolved | A8 |
   158	| LANE-AVAILABILITY-NOT-PER-MODEL | S4 | A2 |
   159	| AUTHOR-LANE-TAG-NOT-COMMIT-AUTHOR | S2 | A3 |
   160	| LAND-RUNNER-NOT-DURABLE; DEPENDABOT-REBASE-NOOP-AFTER-FOREIGN-PUSH | S1b, S7 | A4 |
   161	| EMBEDDER-STICKY-DEVICE-LOST | S6 | A7 |
   162
   163	### Past-work mapping
   164
   165	| Existing component | Aggregate | Disposition |
   166	|---|---|---|
   167	| `config/model-coordinator.json`, coordinator route policy | A1 | keep (owner of selection and policy) |
   168	| switchboard | A1 | keep (execution of an accepted plan and its receipt; its own profile catalog is derived from or checked against the resolved plan) |
   169	| `aq-role-route`, `delegate-to-claude`, `aq-model-eval`, `gemini-model-guard.sh`, `brief_caps.py`, `sweep-lanes.py`, `model_tiering.py` | A1 consumers | consumer: stop hardcoding model keys, call the route-policy module |
   170	| `lane-eligibility-registry.json`, delegation registry, `delegate-*` | A2 | keep; wrapper cooldown files merge into the availability API |
   171	| `aq-review-receipt` | A3 | keep, extended per "Independence and approval" |
   172	| `aq-land` | A4 | keep (owner); the two ad-hoc runners retire to `aq-land-runner.service`; Dependabot/Gemini request landing or recreate via `aq-land` |
   173	| `aq-update` | A5 | keep; `aq-deploy-current` becomes its stage; `nrs`/`nrb`/`nrd`/`nrs-force`/`system-update-full.sh` retire to declared shims, archived (compressed) after parity |
   174	| AIDB, Qdrant, MemoryBroker/coordinator memory API | A6 | keep; the facade is the one write path |
   175	| health-spider verdict | A7 | keep; the four remediators merge into one (provisional choice, S6); others emit requests |
   176	| continuous_learning_daemon, PRSI | A8 | keep; others merge or become consumers in S10 |
   177	| loops | consumers | converge retry policy on A2 behind parity tests |
   178	| identity-kernel, leases, epochs, attention queue | A9 | keep |
   179
   180	### Future-work rule and cultivating external feedback (no new service)
   181	- One Markdown disposition per external review at `docs/architecture/external-reviews/YYYY-MM-DD-<slug>.md`, reached from `aq-collab-round`: reviewer wording and provenance, strongest version of the argument, evidence and what would change the conclusion, claim status, owner ACCEPT/REJECT/DEFER with a falsifiable re-evaluation trigger, dated follow-through link. Created with S1 (no docs-only PRs).
   182	- Accepted findings link to a ledger row; the cutover retires the writer, revokes its access and removes its dated allowance in the same change.
   183	- New PRDs carry a three-line header (checked by the existing PRD/tracker gate, new PRDs only): (1) bounded context K-n and single decision owner; (2) aggregate/store and versioned contract; (3) build-vs-adopt check (why no maintained nixpkgs/OSS component fits, or the bounded spike condition). It is added to `.agent/templates/PRD.md` (created by single-owner-guards R4).
   184	- If the Markdown plus round link proves insufficient, the gap is logged and this clause revisited, not pre-empted.
   185
   186	## Execution order (one order, used everywhere)
   187	Start after the PR queue clears (W2-W4), the W9 rebuild completes and lane grants are renewed (expire 2026-11-26); capture the post-rebuild boot id and live baseline first. Under the system-integrity-recovery feature freeze only integrity work proceeds:
   188
   189	S0 (freeze) -> S1 -> S2 -> S1b -> S4 -> S3 -> S12 (MVP exit audit)  =  MVP.
   190	Then, after the freeze exits: S5 -> S6 -> S7 -> S11 -> S8 -> S9 and S10 (S10 only after experience-capture's REVISE verdicts are resolved; S9 may run earlier as cheap guards-only work if the owner asks).
   191
   192	Reasoning: the incidents of 2026-11-19..22 are in review, landing, availability and routing, not deploy; aq-update-unified is already frozen, has its own order (`U0 -> U1 -> U3 -> U2 -> U4 -> U5 -> U6`, early U7 gate, U8 deferred) and is not needed by the MVP guards. Codex's note listed aq-update-unified second; this PRD deliberately places it after the MVP because of the feature freeze, and D9 asks the owner to confirm or reorder. S2 precedes S1b so the trust gate is live before the runner relies on it; S4 precedes S3 because K2 consumes K1's availability event.
   193
   194	## Slices (one author lane and one disjoint reviewer lane each, Rule 17/18; explicit model override on every dispatch)
   195
   196	Lane notes: author = cheapest measured eligible lane. Local Qwen takes bounded single-edit inventory and fixture work where measured capable and is NEVER trust-critical (`lane-eligibility-registry.json` grants it no reviewer eligibility; its catch-up input is advisory/architect, not a review verdict). Codex implements when capability requires. Reviewer lanes are claude or gemini for Codex-authored work and codex or gemini for claude-authored work; the same lane never authors and reviews one slice. Where the cheaper lane is unavailable, the substitution is recorded (Rule 18).
   197
   198	| Slice | Scope and dependency | Author / reviewer | Measurable exit and validation | Rule 15 activation row |
   199	|---|---|---|---|---|
   200	| S0 | Freeze this PRD: contracts, journeys, owner decisions D1-D10; Codex checks the open claim rows; local Qwen advisory review (placeholder, pending) | claude (author) / codex + gemini | PLAN_READY recorded; claim table has no row left without a source or an explicit UNVERIFIED reason | n/a |
   201	| S1 | Land single-owner-guards R1 on the existing checker; inventory existing writers; baseline (rule id, path, fingerprint, count); DO-2 and DO-3 live; fix the stale switchboard path in the ledger; verify backlog ids; create the external-review disposition; land the single-owner-guards and aq-update-unified PRD docs | local for bounded inventory and fixtures, codex for the checker / gemini | fixtures positive, negative, adversarial (renamed alias, copied occurrence, staged vs worktree, exempt paths); today's tree passes; a real offending staged commit fails naming the owner | in tier0.d and phase0, ON; dashboard shows guard state; revert-intervenable; tracker live |
   202	| S2 | DO-5: authors from all introduced commits, authenticated reviewer identity, candidate binding, grant consumption; change `aq-land:396` AND `aq-review-receipt:118,181`; depends on S1 | codex / gemini | negative suite (tag/author mismatch, human-only author, stale head after clean merge, unknown provenance, replayed grant, mid-operation failure); replay over the audited PR sample; schema-2 receipts still verify | live on the next real landing; refusal event in QA and dashboard; branch protection requires the receipt check |
   203	| S1b | Verify and wire `aq-land-runner.service` from agent-work-durability (no second runner unit) and the Dependabot "recreate" request path; retire the two ad-hoc runners; depends on S2 | codex / claude | kill the runner mid-landing and it resumes; one protected landing per reviewed revision; foreign push then a recreate request on a real Dependabot PR | unit enabled (owner rebuild act, exact commands given); landing record observable |
   204	| S4 | A2: availability keyed `(lane, model)` through an availability API; `aq-role-route` and `aq-land` use it; DO-4; if `delegation-task-record` is wanted, its M2B authorization and enum update are explicit scope here; depends on S1 | codex / gemini | one model down leaves its sibling up (replays the Gemini incident); probe-one-other-model rule enforced in code; parity shown and the old cooldown reads retired | live in `aq-role-route`; availability event visible in QA |
   205	| S3 | A1: `config/schemas/model-coordinator-schema.json`, `ResolvedRunPlan` v1 and execution receipt, route-policy module; migrate readers and the hardcoded dicts; DO-1; depends on S4 | codex (local for single-file call-site edits) / claude | a real caller goes through resolved routing and its execution receipt is verified BEFORE old readers are fenced; contract test over all consumer keys | coordinator/switchboard restart is an owner act (exact commands given) |
   206	| S12 | MVP exit audit (mvp-delivery-sop): independent code and runtime review on the exact subject, adversarial pass, re-run of the fact sheets | independent lanes, not the authors | frozen journeys J1-J5 pass on real dependencies | MVP declaration needs its own evidence and an owner grant |
   207	| S5 | aq-update-unified in its frozen order (U0 -> U1 -> U3 -> U2 -> U4 -> U5 -> U6, early U7, U8 deferred); nh behind a flag with the sunset in "Adopt-vs-build"; DO-3 allowances removed at U3/U4; after MVP | codex / gemini; owner acts for sudo and rebuild | that PRD's journeys; the nh flag either cut over or removed within its window | rebuild is an owner act; ledger rows observable |
   208	| S6 | A7: one remediator (provisional, chosen on measured EMBEDDER-STICKY-DEVICE-LOST behaviour), health sample/verdict schema, add `gemini` to the probe schema; DO-6 | codex (local for test scaffold) / claude | one injected failure gives one attempt and one verdict | service restart is an owner act |
   209	| S7 | A4: branch-mutation lock, Gemini and Dependabot paths through `aq-land`; DO-2 bypass removal | codex / gemini | concurrent-mutation test: second writer blocked; branch protection check | live with S1b |
   210	| S11 | A6: memory facade as the only write path; surface registry normative; DO-7 | codex / claude | every writer registered; direct writers only shrink | live on the write path |
   211	| S8 | Loop convergence: one retry budget (A2) across the six loop families, one family per slice, parity test before retiring any loop | local or codex per family / gemini | per-loop parity | per family |
   212	| S9 | single-owner-guards R2/R3/R4 (shim map, duplicate ratchet, zero-net canon, PRD template with the three-line header) and canon parity across the six targets (Rule 16) | codex / gemini | zero-net-lines test; a new PRD missing the header fails | template referenced from Rule 8's SSOT |
   213	| S10 | A8: experience-capture, ONLY after its two open REVISE verdicts are resolved and it is re-reviewed; lesson/proposal schema; loops stop writing lessons directly | per that PRD / independent | that PRD's journeys, real data | per that PRD |
   214
   215	## MVP freeze proposal
   216	MVP = S0, S1, S2, S1b, S4, S3, S12 in that order (the order above). Declared only when frozen journeys pass on real dependencies: J1 a staged non-owner write to another lane's PR branch fails naming `aq-land`; J2 a claude-authored commit under a "gemini" tag (and a human-only-author commit) cannot be reviewed by claude and is refused; J3 a down model does not take down its sibling; J4 a real model-coordinator edit reaches all consumers through the route-policy module and its receipt; J5 a killed landing run resumes. S5-S11 are follow-on slices, not part of the MVP claim.
   217
   218	## Risks
   219	- Big-bang migration: regression-only checks, dated exceptions, one aggregate per slice, parity before retirement.
   220	- Contract churn: ACTIVE schemas only, additive changes, versioned contracts, contract tests.
   221	- Registry drift: eliminated by not creating a second registry.
   222	- Check false positives: documented syntax, fixtures for comments and echo text, exempt-path list in DO-2.
   223	- Self-asserted identity: independence is not claimed "authenticated" until S2 documents what authenticates minting.
   224	- Lane eligibility grants expire 2026-11-26 (owner renewal before S1).
   225	- Unverified research: adoption stays a bounded spike with a sunset.
   226	- Local lane unavailable or untrusted for gates: recorded; Qwen input is advisory.
   227	- Feature freeze: only integrity slices run before the freeze exit.
   228
   229	## Rollback
   230	Each slice is one PR; revert it. Guards fail only on new regressions, so removing them restores today's behaviour. Moved readers and writers keep their old entry points as declared shims until parity is proven; nothing is deleted (Rule 12; compressed archives after parity). For any later replacement the incumbent writer is fenced before cutover and the reverse handoff is tested.
   231
   232	## Owner decisions (recommended default first; Gemini GO/NO-GO list merged, duplicates removed)
   233	1. Adopt this umbrella and the five-context map (K1-K5, aggregates A1-A9); fold the three PRDs in, with experience-capture held until revised. Default: GO.
   234	2. Bounded `nh` spike inside `aq-update` (S5) with the flag sunset above. Default: GO after the nh claim rows are VERIFIED by a non-Gemini lane. Licence note: invoking the unmodified nixpkgs `nh` binary differs from linking or modifying EUPL-1.2 code; confirm this reading and the sudo handling.
   235	3. LangGraph: DEFER unless a replay or interrupt gap is demonstrated; core only.
   236	4. OpenClaw, LiteLLM, devenv, deploy-rs, colmena: confirm KEEP-CUSTOM for the MVP; revisit deploy-rs vs colmena only for a real U8 remote requirement; re-run fact sheets at S12.
   237	5. Intake convention: disposition Markdown + `aq-collab-round` link + three-line PRD header, no new service. Default: GO.
   238	6. Registry home: extend `config/system-state-authorities.yaml` and its checker (default, changed from rev 2); no `decision-ownership.json`.
   239	7. Independence rule: authors from all introduced commits plus trailers plus declared lane (unknown = adjudicate or deny), authenticated reviewer identity bound to the admitted candidate, expiring replay-protected grant. Default: yes.
   240	8. Single remediator: PROVISIONAL default is the health-spider fix pipeline; the final pick is made in S6 from measured behaviour, not frozen here.
   241	9. Execution order: MVP (S0, S1, S2, S1b, S4, S3, S12) first under the feature freeze, S5 aq-update-unified after the freeze exit. Owner may instead pull S5 earlier (Codex's sequencing note); default as written.
   242	10. Orchestrator split and claim checks: claude drafts and routes, codex and gemini review, a non-Gemini lane verifies the Gemini-sourced claim rows; local Qwen advisory only. Default: as stated.
   243

 succeeded in 0ms:
    44	## Design
    45
    46	### Principle
    47	A context is a boundary of decision ownership, not a service. Cross-context interaction goes through a published, ACTIVE schema; a consumer never reads another context's private state (files, cooldown dirs, queues). Complexity lives in the aggregate; each piece stays simple (Rule 20b).
    48
    49	### One map: five contexts (K1-K5) over nine aggregates (A1-A9)
    50	The target map is the five contexts (derived from the kernel declaration and the ten ledger rows; Codex and Gemini converged on it, the census's 8-9 mirrored current tool boundaries). The census contexts are kept as aggregates, each nested in exactly one context. A9 (approval and authority) is COUNTED, not optional: operator grants need a mandatory owner.
    51
    52	| Context | Aggregates | Ledger rows | Single owner per decision |
    53	|---|---|---|---|
    54	| K1 Work orchestration | A2 dispatch, delegation, lane availability and eligibility; loops are callers | `planning-round`, `delegation-lifecycle`, `intent-resume`, `workflow-run-task` | coordinator (round store, task registry, intent interface, run store); `aq-event` append path; `RESUME.json`/`PULSE.log` are projections |
    55	| K2 Model execution | A1 routing | `routing-model-execution` | coordinator owns route SELECTION and POLICY INTERPRETATION and issues the resolved run plan; switchboard owns EXECUTION against an accepted plan and returns the execution receipt. Neither owns the other's half |
    56	| K3 Trust and integration | A3 review, A4 landing, A9 approval | `dashboard-operator` | operator grants: coordinator approval store is the sole writer; independence verdict: `aq-review-receipt`; protected-branch admission: `aq-land` |
    57	| K4 Host configuration and activation | A5 deploy | `configuration` | evaluated Nix options own configuration; `aq-update` owns the activation decision and ledger |
    58	| K5 Evidence, memory and learning | A6 memory, A7 observability and QA, A8 learning (separate aggregates, one owner each) | `qa-effectiveness`, `learning-eval`, `memory-rag` | evidence reducer; coordinator evaluation ledger; MemoryBroker (Qdrant is a derived index). Learning and evidence EMIT proposals and requests; the context that owns a decision issues the authoritative command |
    59
    60	How K1 feeds K2: K1 publishes a per-(lane, model) availability and eligibility event; K2 consumes it when it resolves a plan. K2 never reads wrapper cooldown files.
    61
    62	### Aggregates
    63
    64	| # | Aggregate | Single owner | Published ACTIVE contract | Notes on stale contracts (r1) |
    65	|---|---|---|---|---|
    66	| A1 | Routing | coordinator (selection, policy, resolved plan); switchboard executes | `config/model-coordinator.json` + NEW `config/schemas/model-coordinator-schema.json` (the filename already referenced at `model-coordinator.json:7`) + `ResolvedRunPlan` v1 (execution profile, authentication class, fallback policy) + execution receipt | S3 writes the schema and `ResolvedRunPlan`; credentials stay in the execution lane |
    67	| A2 | Dispatch, delegation, availability | delegation registry + `lane-eligibility-registry.json`; `delegate-*` are thin executors | `agent-dispatch-envelope.schema.json` (active, includes `gemini`) + availability event keyed `(lane, model)` | `delegation-task-record.schema.json` is INACTIVE (M2B not authorized, lane enum lists `antigravity`, omits `gemini`): NOT used as a contract unless S4 includes its authorization and enum update. All 27 grants in `lane-eligibility-registry.json` expire 2026-11-26: renewal is a pre-S1 owner act |
    68	| A3 | Review and trust | `aq-review-receipt` | review receipt schema-2 (exact head + tree, reviewer lane); v3 adds authenticated reviewer identity and candidate binding | existing schema-2 receipts stay verifiable (backward compatible) |
    69	| A4 | Integration / landing | `aq-land` | landing record + branch-mutation lock; the durable runner is `aq-land-runner.service` from agent-work-durability (no second runner) | |
    70	| A5 | Deploy | `aq-update` (`aq-deploy-current` becomes its stage) | aq-update ledger (aq-update-unified) | |
    71	| A6 | Memory | MemoryBroker; coordinator memory API is the facade | `config/agent-memory-surface-registry.json` (made normative) | |
    72	| A7 | Observability and QA | one health pipeline, one remediator (provisional, see D8) | `qa-provider-probe-contract.schema.json` + NEW health sample/verdict schema | the probe schema omits `gemini` (`:13`); S6 adds it |
    73	| A8 | Learning | continuous-learning + PRSI | `learning-candidate.schema.json` + lesson/proposal schema | depends on the experience-capture revision (S10) |
    74	| A9 | Approval and authority | coordinator approval store (operator grants); identity-kernel | approval envelope + `capability-lease.schema.json` | the lease schema is report-only: no evaluator or executor consumes it yet, so A9 enforcement is NOT claimed in MVP; grants are consumed by `aq-land` admission (S2) |
    75
    76	Loops (ralph-wiggum, `aq-loop`, `aq-agent-loop`, autonomous-improvement, `aq-collab-round`) are consumers of A2/A3/A4, not a context; their retry policies converge on A2's budget (S8).
    77
    78	### Single-owner enforcement: extend the existing registry, no second one
    79	Withdrawn from rev 2: `config/decision-ownership.json`, `check-decision-ownership.py` and the cross-check generator. Reason (Gemini P0-2, Codex P1-3): they would duplicate `config/system-state-authorities.yaml` (10 rows, ceiling 128) and contradict single-owner-guards, which forbids a new registry. The withdrawn O1 reference (capability-catalog `concern/role/shim_of`) is also dropped: entry-point shims live in `config/entry-point-shims.yaml` (single-owner-guards R2).
    80
    81	Mechanism (S1): `check-state-authorities.py --staged-regressions` (single-owner-guards R1 mode) is extended, with additive optional schema fields in `config/schemas/system-state-authorities.schema.json` (the same precedent as single-owner-guards Revision 3), by a per-row `guards[]` list: `{id, protected_operation, detection_scope, negative_fixture, approved_bypasses[{rule_id, path, operation_fingerprint, occurrence_count, deadline, reason}], live_control}`. A decision that has no state row gets a row (the ceiling allows it), not a new file. Each guard row references a stable decision id (`DO-n` below) so a PRD can cite it. Rules common to all guards:
    82	- Baseline bypasses are keyed by rule id, path, normalized operation fingerprint and occurrence count; a copied violation in the same file is a NEW occurrence and fails.
    83	- The baseline is read from `origin/main`, not the working copy; growth requires a recorded reason.
    84	- Incomplete scans and files outside `detection_scope` fail closed (uncovered enforcement scope fails).
    85	- Bypass deadlines are tracked: WARN in `--pre-commit`, HARD in scheduled `--maintenance` (Rule 19 time rule).
    86	- tier0 is paired with a runtime or branch control wherever an external actor can write (see `live_control`).
    87	- Dynamic command strings (`$cmd`, `eval`) are out of static scope and are covered by the `live_control`, never silently passed.
    88	- Service Coverage: every guard is registered in the existing QA `phase0.py` surface and shows on the dashboard; no new reporter.
    89	- Rollback is a PR revert (tier0 has no kill switch).
    90
    91	| Id | Protected operation | Owner | Detection scope | Negative test | Baseline and deadline (before freeze) | Live control |
    92	|---|---|---|---|---|---|---|
    93	| DO-1 | Reading `config/model-coordinator.json` or hardcoding model/lane keys that duplicate it | coordinator route-policy module (K2) | opens of that path and literal model-key dicts in `scripts/**`, `ai-stack/**`; contract test checks every consumer's model and lane keys against the config (this also catches the `model_tiering.py` and `aq-role-route` dicts) | new direct open fails; a dict key absent from the config fails | S3 inventory lists current opens (separated from references) and hardcoded dicts as bypasses; deadline = S3 exit | route-resolved event carries the plan id; caller receipt verified in S3 |
    94	| DO-2 | Merge to protected branches; update-branch, rebase or force-push of a branch the pusher does not own | `aq-land` (admission); authors keep their own topic branches | `git push` of non-owned branches, `git push` to protected refs, `gh pr merge`, `gh pr update-branch`, "@dependabot" rebase requests; EXEMPT: author topic-branch pushes and `aq-review-receipt`'s `review-receipts` orphan-branch push (`aq-review-receipt:262`) | a second writer to another lane's PR branch fails; an exempt push in a renamed alias is still classified by identity | current ad-hoc runners and Gemini/Dependabot paths as bypasses; deadline = S7 exit | GitHub branch protection (required receipt check) plus the `aq-land` branch-mutation lock |
    95	| DO-3 | `nixos-rebuild switch|boot|test|dry-build`, `home-manager switch`, `nix flake update` | `aq-update` | single-owner-guards R1 signatures (sudo, absolute path, continuation) | new alias or script invoking them fails | `nrs`, `nrb`, `nrd`, `nrs-force`, `hms`, `system-update-full.sh`, `aq-deploy-current` by exact identity; deadline = aq-update-unified U3/U4 (S5) | aq-update ledger rows |
    96	| DO-4 | Reading wrapper cooldown or availability files directly | A2 availability API | reads of the cooldown directory in `scripts/**`, `ai-stack/**` | direct read fails; contract test: one model down leaves its sibling up | current wrapper readers; deadline = S4 exit | availability event observable; probe-one-other-model rule enforced in `aq-role-route` |
    97	| DO-5 | Admitting a change without an independent, bound review | `aq-review-receipt` (verdict) + `aq-land` (admission) | RUNTIME admission check (fail-closed), plus tier0 fixtures for the check's logic; not a static grep | tag says gemini but claude wrote the commits; human-only author with no lane trailer; stale head after a clean merge; unknown provenance: all refused | none: new, fail-closed from day one; legacy schema-2 receipts remain verifiable | `aq-land` refusal event in QA and dashboard; branch protection requires the receipt check |
    98	| DO-6 | Executing a remediation action | the designated remediator (provisional, D8) | service restarts and fix-pipeline invocations outside it | a second component executing a remediation fails; one injected failure yields one attempt | four current remediators as bypasses; deadline = S6 exit | remediation request/attempt events |
    99	| DO-7 | Writing Qdrant/AIDB outside the memory facade | MemoryBroker facade (A6) | direct client constructors and HTTP writes | a new direct client fails | current direct writers counted; ratchet only shrinks; deadline = S11 exit | surface-registry check |
   100
   101	### Independence and approval (bound to identity and candidate)
   102	Git author metadata and the `Author-lane` tag are self-asserted, so they are never sufficient. The admission rule (S2, DO-5):
   103	1. **Author set** = union of the declared `Author-lane`, lanes named in `Co-Authored-By` trailers, and commit author identities across ALL commits introduced since the merge base. A commit whose provenance cannot be attributed to a lane (for example a human-only git author with no lane trailer) is treated as unknown: it is unioned with the declared lane, never counted as an empty set, and an unknown set needs adjudication or is denied.
   104	2. **Reviewer identity** is authenticated: the receipt is minted by `aq-review-receipt` under the reviewer lane's own session and bound to the exact head SHA and tree of the admitted candidate (S2 documents exactly what authenticates the minting step before the check is called enforced; until then the claim is "bound", not "authenticated").
   105	3. **Independence holds** only if the authenticated reviewer lane is not in the author set. A change to the candidate after review, including the clean-merge path that today accepts an earlier head, requires re-review unless a defined equivalence check (identical tree) covers the new candidate.
   106	4. **Approval** is a separately scoped, expiring operator grant consumed once with replay protection; if admission fails mid-operation the grant is not consumed until the admission commit succeeds (idempotency key), and the recovery path re-runs admission without a new grant.
   107	5. S2 changes BOTH `aq-land:396` and `aq-review-receipt:118,181`.
   108
   109	### Adopt-vs-build
   110
   111	Reviewer claim: "Anthropic's recent guidance on factories is to prefer maintained projects over bespoke ones." Status: UNVERIFIED and not supported by the cited guidance (Codex checked "Building effective agents" and the Managed Agents pages: simple composable patterns; the managed offering is Anthropic's own hosted service). Recorded as "not found", not "false". The reviewer's underlying point (prefer maintained projects when they fit) stands on its own merit.
   112
   113	Criteria for every candidate: (a) OAuth/session auth, no API keys; (b) local-first llama.cpp on the 4 GB iGPU (GPU layers <= 12); (c) Nix-declarative; (d) headless CLI; (e) maintenance and licence; (f) security posture scoped by package and version; (g) migration cost vs the component it replaces. Rule: REPLACE, NEVER RUN BOTH: a spike names the retired component, a parity test and a SUNSET; later replacement requires read-only shadow comparison, state reconciliation, fencing the incumbent writer before cutover and a proven reverse handoff; only one writer holds authority at a time.
   114
   115	MVP stance (Codex P2-5): keep current components. K1 and K5 on the existing coordinator and evidence/memory paths, K2 on coordinator plus switchboard, K3 on existing trust and admission paths, K4 on evaluated Nix and `aq-update`.
   116
   117	| Candidate | Verdict | Condition and sunset |
   118	|---|---|---|
   119	| nh (EUPL-1.2) | ADAPT/SPIKE, bounded | Only as the low-level build/diff/dry-activate/GC step INSIDE `aq-update`, behind a flag in S5. Flag window: at most one full update cycle after the first live `aq-update --deploy` using it; at the end either cut over (and remove the raw `nixos-rebuild`/`home-manager switch` calls from `aq-update`) or delete the flag and the spike. Must preserve the pinned closure, scope, single privilege prompt and pre/post checks. Licence scope: invoking the unmodified `nh` binary from nixpkgs is different from linking or modifying EUPL-1.2 code; stated in D2, owner confirms |
   120	| LangGraph | DEFER | Revisit only if live replay or interrupt tests of the coordinator run store show a gap; core only, one authoritative store; `langgraph-api` stays out (licence and advisories) |
   121	| OpenClaw | KEEP-CUSTOM | no demonstrated boundary or containment parity (AppArmor + bubblewrap, independent reviewer lanes) |
   122	| LiteLLM | KEEP-CUSTOM | adds a virtual key and Postgres; its supply-chain advisory (GHSA-92x9-889m-jgmw covers 1.107.0) is separate from the subscription-passthrough question |
   123	| deploy-rs, colmena | KEEP-CUSTOM | revisit only for a real remote-fleet requirement (U8) |
   124	| devenv | KEEP-CUSTOM | needs a concrete gap in the existing development environment |
   125

exec
/run/current-system/sw/bin/zsh -lc "nl -ba '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/codex.md' | sed -n '5,22p'
nl -ba '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md' | sed -n '55,95p'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261123-094548-ogtx9w
 succeeded in 0ms:
     5	## Claim verification
     6
     7	| Claim | Result and source |
     8	|---|---|
     9	| Five contexts cover the ten split-brain ledger rows. Existing contracts can be reused. | Verified at `origin/main` `c0eb8458`. All ten IDs appear in `config/system-state-authorities.yaml` and map once in the context table. The dispatch envelope, QA probe schema, memory registry, and state-authorities checker exist. No model-coordinator schema was found in `config/schemas`. Text references confirm multiple config consumers. Their direct-read inventory needs to distinguish opens from references. |
    10	| `aq-land` relies on a declared author lane. | Verified at `origin/main` `scripts/ai/aq-land:386–413`. Lane selection filters the supplied tag, and receipt validation currently accepts an earlier head after a clean main-only merge. Local is excluded for trust-critical work. The backlog incident counts and IDs remain unverified. |
    11	| Anthropic recommends the proposed third-party factory stack. | Unsupported by the cited guidance. Anthropic describes simple composable patterns and discusses frameworks for getting started. Its managed-agent offering is its own hosted service. [Building effective agents](https://www.anthropic.com/research/building-effective-agents) · [Managed Agents](https://www.anthropic.com/engineering/managed-agents) |
    12	| OpenClaw or LiteLLM cannot use Claude/Codex subscription workflows. | A blanket denial is refuted by upstream documentation. OpenClaw documents Claude CLI support and multiple authentication modes. LiteLLM documents Claude Code subscription support and Codex subscription support from 1.109.0. Eligibility under this harness's specific provider terms, headless config, and containment remains unverified. [OpenClaw OAuth](https://docs.openclaw.ai/oauth) · [OpenClaw Anthropic provider](https://docs.openclaw.ai/providers/anthropic) · [LiteLLM subscriptions](https://docs.litellm.ai/docs/subscriptions) · [LiteLLM Claude setup](https://docs.litellm.ai/docs/tutorials/claude_code_max_subscription) |
    13	| Reported security findings apply to every distribution of the candidate tools. | Scope by package and version. LiteLLM's PyPI advisory includes 1.107.0. OpenClaw CVE-2026-25253 and CVE-2026-62201 have public records. LangGraph's CVE-2026-55235 and CVE-2026-55236 identify `langgraph-api`. Evaluate checkpoint advisories separately if a checkpointer is selected. LangGraph core accepts ordinary Python nodes and has no intrinsic provider-key requirement. Exact candidate pins, Docker compromise details, and absence-of-CVE claims remain unverified here. [LiteLLM advisory](https://github.com/advisories/GHSA-92x9-889m-jgmw) · [OpenClaw NVD record](https://nvd.nist.gov/vuln/detail/CVE-2026-25253) · [CISA bulletin](https://content.govdelivery.com/accounts/USDHSCISA/bulletins/4214219) · [CVE-2026-55235](https://www.cve.org/CVERecord?id=CVE-2026-55235) · [CVE-2026-55236](https://www.cve.org/CVERecord?id=CVE-2026-55236) · [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) |
    14
    15	## Numbered findings
    16
    17	1. **P1 — Freeze one owner per decision.** Keep the five-context map. K2 assigns routing and the resolved plan to the coordinator, while A1 names the switchboard and JSON as owner. Give the coordinator route selection and policy interpretation, and give the switchboard execution within the accepted plan and its receipt. Specify how K1 provides per-model eligibility to K2. In K3, assign operator grants to a mandatory owner within the eight aggregates, or explicitly count A9. Keep K5 evidence and proposals separate from authoritative remediation commands issued by the affected context.
    18	2. **P1 — Bind independence and approval to the admitted candidate.** Git author metadata and a lane label are self-asserted. An exact-commit receipt proves independence only when an authenticated reviewer identity is checked against trusted author or mutator provenance covering all introduced changes. Unknown provenance requires adjudication or denial. Bind the receipt to the admitted candidate and re-review changes to it, including the current clean-merge path unless a defined equivalence check covers the new candidate. Consume a separately scoped, expiring grant with replay protection and define recovery when admission fails mid-operation.
    19	3. **P1 — Make DO-1–DO-7 enforceable before freezing them.** Reuse the state-authorities checker or validate a stable decision-ID cross-reference so the two registries cannot drift. For each check name the protected operation, owner, detection scope, negative fixture, exception identity and deadline, and live control. DO-1 fences reads and needs a contract test for the resolved decision. Give baseline bypasses a rule ID, path, operation fingerprint and occurrence count so copied violations in the same file fail. Fail on uncovered enforcement scope. Track exception expiry in scheduled maintenance. Pair tier0 with runtime or branch controls wherever external actors can write.
    20	4. **P1 — Freeze dependencies and live acceptance per slice.** Freeze contracts and journeys in S0, establish the existing-writer baseline and first wired checks in S1, and give S1b a named dependency and measurable exit. Make S2's trust gate live before any slice relies on it. In S3, send a real caller through resolved routing and verify its execution receipt before fencing old writers. Make S4 prove parity and retire the superseded authority. Where the supplied excerpt leaves the actual order or lane assignment unknown, record it before freezing. Use the cheapest measured eligible lane for each slice, starting with local for bounded inventory and fixtures and escalating to Codex when capability requires it. Assign binding review to an independent eligible lane and respect the current local restriction for trust-critical work. Require real end-to-end evidence for normal operation, retries, and denial, with live QA, dashboard state, operator intervention and PM tracking or a dated deferral. The visible design specifies no new service. Host the evidence reducer in an existing process and treat a new daemon or state store as a scope decision.
    21	5. **P2 — Keep current components for this MVP.** Keep K1 and K5 on the existing coordinator and evidence/memory paths, K2 on the coordinator and switchboard, K3 on existing trust and admission paths, and K4 on evaluated Nix and `aq-update`. Defer LangGraph core until replay requirements establish a gap, and consider `nh` only as a low-level `aq-update` implementation detail. OpenClaw and LiteLLM lack demonstrated boundary and containment parity for this MVP. Deploy-rs and Colmena need a fleet requirement, and devenv needs a concrete gap in the existing development environment. For any later replacement, permit read-only shadow comparison, reconcile state, fence the incumbent writer before cutover, and prove the reverse handoff for rollback. Only one writer may hold authority at a time.
    22
    55	## Numbered Findings
    56
    57	1. **[P0] Reconcile `K2` vs. `A1` routing owner and `ResolvedRunPlan` scope (`DESIGN.md:53,62,75,153-155,201`).**
    58	   - `K2` and owner-adjudicated [system-state-authorities.yaml:301](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/system-state-authorities.yaml#L301) give routing decisions + `ResolvedRunPlan` to `coordinator` and generation-only to `switchboard`, while `A1` and Past-work mapping still assign routing ownership to `switchboard` and demote `coordinator` to a consumer. `S3` also omits `ResolvedRunPlan` (contradicting `:62`) and uses `model-coordinator.schema.json` (dot) against [config/model-coordinator.json:7](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/model-coordinator.json#L7)'s `model-coordinator-schema.json` (hyphen).
    59	   - **Required fix:** Update `A1`, Past-work mapping, and `S3` so `coordinator` owns routing/`ResolvedRunPlan` and `switchboard` owns generation; either add `ResolvedRunPlan` to `S3` or explicitly defer it; align the schema filename with `model-coordinator.json:7`.
    60
    61	2. **[P0] Eliminate the duplicate `decision-ownership.json` registry and withdrawn `O1` citation (`DESIGN.md:87-95,198,233`).**
    62	   - Creating `config/decision-ownership.json`, `check-decision-ownership.py`, and a cross-check generator while leaving `DO-3` in `check-state-authorities.py` creates a second governance control plane and contradicts frozen [single-owner-guards-20261119/DESIGN.md:128,132,186](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/single-owner-guards/.agents/plans/single-owner-guards-20261119/DESIGN.md#L128-L186) (which explicitly withdrew `O1` and forbade a new registry).
    63	   - **Required fix:** Flip `D6`'s default to extend [system-state-authorities.yaml](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/system-state-authorities.yaml) (`OBJECT_CEILING = 128`) and its single `check-state-authorities.py --staged-regressions` checker (adding an optional rule/scope discriminator if needed for read/decision guards like `DO-1`/`DO-4`/`DO-6`). Replace the withdrawn `O1` reference with `config/entry-point-shims.yaml` (`R2`).
    64
    65	3. **[P0] Resolve conflicting execution orders across §Sequencing, §MVP freeze, `D9`, `S1b`, and `tracker.json` (`DESIGN.md:191,199,210,213,236`; `tracker.json:19-32`).**
    66	   - §Sequencing runs `S5` (`aq-update-unified`) right after `S1`, while §MVP freeze and `D9` defer `S5` past MVP and past the feature freeze; `S1b` re-specifies a durable land runner already designed in `agent-work-durability-20261119`; `tracker.json` drifts on `D1`–`D8`, `C1`–`C8`, and `S12` phase.
    67	   - **Required fix:** Unify on one explicit sequence (clearly stating whether `S5` is before or after `S1b`–`S4` under the feature freeze), scope `S1b` to verify/wire `agent-work-durability`'s `aq-land-runner.service` + Dependabot `@dependabot recreate` path, move `S12` into the MVP exit gate (or explicitly exclude it from MVP declaration per `mvp-delivery-sop`), and sync `tracker.json` (`D1`–`D10`, `K1`–`K5`/`A1`–`A8`).
    68
    69	4. **[P1] Fix dormant/stale contract references and Service Coverage / expiry risks (`DESIGN.md:76,81,83,202`).**
    70	   - `delegation-task-record.schema.json` is explicitly `INACTIVE`/unauthorized and omits `gemini`; `qa-provider-probe-contract.schema.json:13` omits `gemini`; `capability-lease.schema.json:5` is report-only; all 27 grants in [lane-eligibility-registry.json](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/lane-eligibility-registry.json) expire `2026-11-26`.
    71	   - **Required fix:** Base `A2` on active [agent-dispatch-envelope.schema.json](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/schemas/agent-dispatch-envelope.schema.json#L17) (which includes `gemini`) or explicitly gate M2B authorization + enum update in `S4`; add `gemini` to `qa-provider-probe-contract.schema.json` in `S6`; correct `A9`'s enforcement claim; note `lane-eligibility-registry.json` renewal before `2026-11-26`; and map `S1`–`S4` checks to existing `phase0.py` QA + dashboard surfaces (Service Coverage Contract).
    72
    73	5. **[P1] Fix Rule 17/18 lane assignment, self-review, and eligibility conflicts (`DESIGN.md:197-210,237`).**
    74	   - `S1` risks Claude self-review; `S2` uses Sonnet for tests alongside Codex (cost-order breach + taints both lanes as authors); `S8` skips Codex/local; `S9` assigns two authors and no reviewer; `S3`/`S5`–`S11` omit reviewers; `D10` assigns `local` a `reviewer` catch-up seat despite `local` lacking `reviewer` eligibility.
    75	   - **Required fix:** Assign one cheapest-eligible author lane per slice (Codex/local first, explicit rationale if Sonnet) plus an explicit disjoint reviewer lane; classify `local` catch-up as `architect`/advisory, not `reviewer`.
    76
    77	6. **[P1] Tighten `DO-1`, `DO-2`, `DO-5`, and `S2` commit-author derivation specs (`DESIGN.md:75-78,91-94,200`).**
    78	   - `DO-5` has no check definition (receipt-minting ownership is already in `single-owner-guards` `R1`; review independence is a runtime/CI admission check in `aq-review-receipt` + `aq-land`).
    79	   - `DO-2` must allow normal topic-branch pushes and `aq-review-receipt`'s `review-receipts` push.
    80	   - `S2` must update **both** `aq-land:396` and `aq-review-receipt:118,181`, preserve backward-compatible verification for existing schema-2 receipts, and fail closed when commits lack lane-identifiable trailers (e.g., git author = human owner `hyperd` -> union with declared `--author-lane`, never empty-set pass).
    81	   - `DO-1` alone will not stop hardcoded model dicts like [model_tiering.py:38-49](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/scripts/ai/lib/model_tiering.py#L38-L49) or [aq-role-route:84-105](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/scripts/ai/aq-role-route#L84-L105) — require the contract test to verify all consumer model/lane keys against `model-coordinator.json`.
    82
    83	7. **[P2] Bound the `nh` behind-a-flag window and clarify EUPL-1.2 scope (`DESIGN.md:107,203,229`).**
    84	   - Add an explicit sunset/removal criterion for the `nh` spike flag in `S5` (either cut over and retire raw `nixos-rebuild`/`home-manager switch` calls inside `aq-update` or remove the flag) to uphold "replace, never run both" and Rule 23. Note in `D2` that invoking an unmodified `nh` binary from nixpkgs differs legally from linking/modifying EUPL-1.2 code.
    85
    86	8. **[P2] Apply the primary-source claim-verification updates above (`DESIGN.md:18,31,115-130`).**
    87	   - Upgrade the `SPLIT_BRAIN` row to `VERIFIED`, refute the `model_tiering.py` read claim, fix the stale `switchboard.py` path, and keep all Gemini-originated external CVE/OAuth/version rows `UNVERIFIED` until Codex/Claude checks primary upstream sources.
    88
    89	9. **[P3] Keep `D8` provisional and do not bundle unrevised `experience-capture` as frozen in `S1` (`DESIGN.md:198,235`).**
    90	   - Mark `D8`'s default remediator provisional pending `S6` measurement. Since `experience-capture-20261119` carries two open `REVISE` verdicts ([COORDINATION.md:26](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/outputs/external-review-20261122/COORDINATION.md#L26)), either land it explicitly tagged `DRAFT (REVISE open)` in `S1` or defer landing its PRD until revised ahead of `S10`.
    91
    92	---
    93
    94	Reviewer: `Simurg@gemini/Gemini 4`
    95	Disposition: `REVISE`

hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/run/current-system/sw/bin/zsh -lc "rg -n 'withdraw|entry-point-shims|no new registry' '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/single-owner-guards/.agents/plans/single-owner-guards-20261119/DESIGN.md'
cd '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8' && rg -n 'capability-lease.schema.json' config scripts/ai ai-stack && rg -n '2026-11-26' config/lane-eligibility-registry.json | sed -n '1,3p'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261123-094548-ogtx9w
exec
/run/current-system/sw/bin/zsh -lc "nl -ba '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md' | sed -n '5,43p;194,207p'
nl -ba '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/tracker.json' | sed -n '1,17p;33,41p'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261123-094548-ogtx9w
 succeeded in 0ms:
     5	Review record: `.agents/plans/control-plane-consolidation-r1/` (`codex.md`, `gemini.md`, `README.md`). Every finding is mapped in section "Review r1 disposition".
     6	Origin: owner-trusted external review of 2026-11-22 (`.agents/delegation/outputs/external-review-20261122/INPUT.md`) plus the owner ask "how do we best incorporate this feedback into our designs, implementation, past and future work". Inputs: `CENSUS-summary.md`, `codex-critique.md`, `gemini-synthesis.md`, `adopt-vs-build-20261122-gemini.md`, `COORDINATION.md`.
     7	Umbrella over (no duplicate plans): single-owner-guards-20261119, aq-update-unified-20261119, agent-work-durability-20261119 (already designed; reused, not re-specified), and experience-capture-20261119 (NOT frozen: it carries two open REVISE verdicts and is not bundled as frozen; see S10). single-owner-guards and aq-update-unified live only in worktrees and are not on main; S1 lands them with the first code.
     8
     9	## Problem
    10
    11	The reviewer said the number of control planes is high and that overlapping responsibilities make it hard to say which component owns a decision. The census confirms it: about 30 components decide things, and nine decisions have more than one owner.
    12
    13	| # | Decision | Owners today (evidence) | Cost observed 2026-11-19..22 |
    14	|---|---|---|---|
    15	| 1 | Model routing | `config/model-coordinator.json` is opened by the coordinator, `aq-role-route`, `delegate-to-claude` (and referenced by `aq-model-eval`, `lib/gemini-model-guard.sh`, `lib/brief_caps.py`, `governance/sweep-lanes.py`; the S3 inventory separates opens from mere references). `lib/model_tiering.py` defines `MODEL_COORDINATOR` but does NOT read it: it hardcodes `_LANE_MODEL_KEYS` and `_CLAUDE_MODEL_FOR_COMPLEXITY` (`:28,38-49`), as does `aq-role-route:84-105`. The switchboard keeps its own profile catalog (`ai-stack/switchboard/switchboard.py:461`) | Parallel sources of model identity; a config edit has no single consumer to test |
    16	| 2 | Lane availability and eligibility | wrapper cooldown files, `lane-eligibility-registry.json`, `aq-role-route`, `aq-land` reviewer choice each decide separately | Backlog LANE-AVAILABILITY-NOT-PER-MODEL: a cooldown on one model marked the whole lane down |
    17	| 3 | PR branch mutation | `aq-land`, two ad-hoc land runners, Dependabot, Gemini all write PR branches | Five mutators. LAND-RUNNER-NOT-DURABLE; DEPENDABOT-REBASE-NOOP-AFTER-FOREIGN-PUSH (Dependabot refuses a rebase once anyone else pushed) |
    18	| 4 | Review independence | `aq-land:396-403` and `aq-review-receipt:118,181` compare the declared `Author-lane`; receipt validation also accepts an earlier head after a clean main-only merge (`aq-land:386-413`) | Backlog AUTHOR-LANE-TAG-NOT-COMMIT-AUTHOR: the tag can say "gemini" while Claude wrote the commits; related to the fabricated-review-claims audit (about 85 PRs, 48 self-acceptances) |
    19	| 5 | Health, QA and remediation | health-spider, health-monitor, `aq-qa`, coordinator `qa_check`, oncalld, `aq-alerts`, dashboard; four also remediate: auto-remediate, gap-auto-remediate, the health-spider fix pipeline, oncalld | Backlog EMBEDDER-STICKY-DEVICE-LOST: two remediators can act on one failure |
    20	| 6 | Loops | `aq-loop`, ralph-wiggum, `aq-agent-loop`, autonomous-improvement, PRSI, `aq-collab-round`: six queues and retry policies | Rule 6 retry budget enforced six ways |
    21	| 7 | Deploy | `aq-update`, `aq-deploy-current`, `nrs`/`nrb`/`nrd` (no guards), `system-update-full.sh`, `aq-update-tiers` | Nine entry points; a rebuild nearly ran on a 6-day-stale lock |
    22	| 8 | Memory | coordinator store/recall, `aq-memory`, AIDB, Qdrant, agent memory files | Writers without one API |
    23	| 9 | Learning | `continuous_learning_daemon`, meta-optimization, `aq-local-training-loop`, federated learning, lesson tools | No single lesson/proposal schema |
    24
    25	Root cause (Rule 19): ownership lives in prose and per-PRD lists. `config/system-state-authorities.yaml` already records one authority per state, but all ten rows are `SPLIT_BRAIN` with expired resolution deadlines (all dated 2026-10-09), and its checker does not yet fail on a NEW competing writer. The remedy (bounded contexts plus contracts) is right; the missing half is enforcement on the registry we already have.
    26
    27	Verified at drafting time (primary sources, see the claim table): the ten ledger rows; `aq-land:396`; the dispatch envelope, QA probe schema, memory registry and state-authorities checker exist. Not found: any file at the schema path `config/model-coordinator.json:7` points to (`./schemas/model-coordinator-schema.json`, a dangling reference); the backlog ids are not in the tree (S1 checks them against the live backlog).
    28
    29	## Goals
    30
    31	1. Five bounded contexts (K1-K5) over nine aggregates (A1-A9); each aggregate has one owner, owned decisions, a published contract that is actually active, consumers and an enforcement check with a negative test.
    32	2. Enforcement on the EXISTING registry (`config/system-state-authorities.yaml` and `scripts/governance/check-state-authorities.py`), no second registry.
    33	3. An adopt-vs-build decision per context with explicit criteria and "replace, never run both" (with a sunset for any spike).
    34	4. In-flight plans fold in as slices; no duplicate plans.
    35	5. Future PRDs carry a three-line header: bounded context + owner, contract, build-vs-adopt check.
    36
    37	## Non-goals
    38
    39	- A big-bang rewrite. Each context converges by slices behind its contract; today's tree must pass every new check on day one (regression-only enforcement, dated exceptions).
    40	- Adopting any external framework in the MVP. Current components are kept (D4).
    41	- New services, daemons or state stores. If an evidence reducer needs a host it lives in an existing process; a new daemon or store is a scope decision for the owner.
    42	- New canon instruction lines beyond single-owner-guards R4's zero-net budget; UI/UX styling (Rule 23 exemption).
    43
   194	## Slices (one author lane and one disjoint reviewer lane each, Rule 17/18; explicit model override on every dispatch)
   195
   196	Lane notes: author = cheapest measured eligible lane. Local Qwen takes bounded single-edit inventory and fixture work where measured capable and is NEVER trust-critical (`lane-eligibility-registry.json` grants it no reviewer eligibility; its catch-up input is advisory/architect, not a review verdict). Codex implements when capability requires. Reviewer lanes are claude or gemini for Codex-authored work and codex or gemini for claude-authored work; the same lane never authors and reviews one slice. Where the cheaper lane is unavailable, the substitution is recorded (Rule 18).
   197
   198	| Slice | Scope and dependency | Author / reviewer | Measurable exit and validation | Rule 15 activation row |
   199	|---|---|---|---|---|
   200	| S0 | Freeze this PRD: contracts, journeys, owner decisions D1-D10; Codex checks the open claim rows; local Qwen advisory review (placeholder, pending) | claude (author) / codex + gemini | PLAN_READY recorded; claim table has no row left without a source or an explicit UNVERIFIED reason | n/a |
   201	| S1 | Land single-owner-guards R1 on the existing checker; inventory existing writers; baseline (rule id, path, fingerprint, count); DO-2 and DO-3 live; fix the stale switchboard path in the ledger; verify backlog ids; create the external-review disposition; land the single-owner-guards and aq-update-unified PRD docs | local for bounded inventory and fixtures, codex for the checker / gemini | fixtures positive, negative, adversarial (renamed alias, copied occurrence, staged vs worktree, exempt paths); today's tree passes; a real offending staged commit fails naming the owner | in tier0.d and phase0, ON; dashboard shows guard state; revert-intervenable; tracker live |
   202	| S2 | DO-5: authors from all introduced commits, authenticated reviewer identity, candidate binding, grant consumption; change `aq-land:396` AND `aq-review-receipt:118,181`; depends on S1 | codex / gemini | negative suite (tag/author mismatch, human-only author, stale head after clean merge, unknown provenance, replayed grant, mid-operation failure); replay over the audited PR sample; schema-2 receipts still verify | live on the next real landing; refusal event in QA and dashboard; branch protection requires the receipt check |
   203	| S1b | Verify and wire `aq-land-runner.service` from agent-work-durability (no second runner unit) and the Dependabot "recreate" request path; retire the two ad-hoc runners; depends on S2 | codex / claude | kill the runner mid-landing and it resumes; one protected landing per reviewed revision; foreign push then a recreate request on a real Dependabot PR | unit enabled (owner rebuild act, exact commands given); landing record observable |
   204	| S4 | A2: availability keyed `(lane, model)` through an availability API; `aq-role-route` and `aq-land` use it; DO-4; if `delegation-task-record` is wanted, its M2B authorization and enum update are explicit scope here; depends on S1 | codex / gemini | one model down leaves its sibling up (replays the Gemini incident); probe-one-other-model rule enforced in code; parity shown and the old cooldown reads retired | live in `aq-role-route`; availability event visible in QA |
   205	| S3 | A1: `config/schemas/model-coordinator-schema.json`, `ResolvedRunPlan` v1 and execution receipt, route-policy module; migrate readers and the hardcoded dicts; DO-1; depends on S4 | codex (local for single-file call-site edits) / claude | a real caller goes through resolved routing and its execution receipt is verified BEFORE old readers are fenced; contract test over all consumer keys | coordinator/switchboard restart is an owner act (exact commands given) |
   206	| S12 | MVP exit audit (mvp-delivery-sop): independent code and runtime review on the exact subject, adversarial pass, re-run of the fact sheets | independent lanes, not the authors | frozen journeys J1-J5 pass on real dependencies | MVP declaration needs its own evidence and an owner grant |
   207	| S5 | aq-update-unified in its frozen order (U0 -> U1 -> U3 -> U2 -> U4 -> U5 -> U6, early U7, U8 deferred); nh behind a flag with the sunset in "Adopt-vs-build"; DO-3 allowances removed at U3/U4; after MVP | codex / gemini; owner acts for sudo and rebuild | that PRD's journeys; the nh flag either cut over or removed within its window | rebuild is an owner act; ledger rows observable |
     1	{
     2	  "plan": {
     3	    "id": "control-plane-consolidation-20261122",
     4	    "title": "Control-plane consolidation (bounded contexts, contracts, single-owner guards)",
     5	    "prd_ref": ".agents/plans/control-plane-consolidation-20261122/DESIGN.md",
     6	    "owner": "hyperd",
     7	    "goal": "One owner per decision, enforced on the existing system-state-authorities registry and checker; adopt-vs-build on explicit criteria with sunsets",
     8	    "success_criteria": [
     9	      "Each of the nine multi-owner decisions maps to one owner in one of five contexts (K1-K5) and nine aggregates (A1-A9)",
    10	      "A new non-owner mutation of an owned decision fails tier0 or its runtime control, with a negative test",
    11	      "No component is replaced without retiring the old one; every spike has a sunset"
    12	    ]
    13	  },
    14	  "phases": [
    15	    {"id": "mvp", "name": "MVP: S0, S1, S2, S1b, S4, S3, S12", "goal": "Guards on the existing registry, derived independence, durable landing, per-model availability, single routing owner, exit audit", "order": 1},
    16	    {"id": "followon", "name": "Follow-on (after the feature freeze exits)", "goal": "Deploy, health, branch lock, memory, loops, shims, learning", "order": 2}
    17	  ],
    33	  ],
    34	  "issues": [
    35	    {"title": "Gemini-sourced external claims (versions, nh/deploy-rs/colmena/devenv facts) still UNVERIFIED", "sev": "medium", "note": "A non-Gemini lane verifies before any adoption"},
    36	    {"title": "single-owner-guards and aq-update-unified PRDs are not on main", "sev": "medium", "note": "land with S1"},
    37	    {"title": "Lane eligibility grants expire 2026-11-26", "sev": "high", "note": "owner renewal before S1"},
    38	    {"title": "Local Qwen S0 review pending", "sev": "low", "note": "advisory only; mapped in the disposition section when it lands"}
    39	  ]
    40	}

exec
/run/current-system/sw/bin/zsh -lc "cd '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8' && nl -ba scripts/ai/aq-land | sed -n '374,426p' && rg -n 'merge |--match-head|receive|grant' scripts/ai/aq-land && nl -ba scripts/ai/aq-review-receipt | sed -n '108,123p;170,190p;252,267p'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261123-094548-ogtx9w
 succeeded in 0ms:
   374	            except self.mm.ManifestConflict as e:
   375	                self.gitrc("merge", "--abort")
   376	                raise Stop("merge", f"conflict merging origin/main in: {files or r.stderr.strip()[:120]}; not auto-resolvable ({e}); resolve by hand")
   377	            c = run(["git", "-C", self.W, "commit", "--no-edit", "-q"], check=False, stage="merge", timeout=900)
   378	            if c.returncode != 0:
   379	                msg = self.blocker("merge commit", c)
   380	                self.gitrc("merge", "--abort")
   381	                raise Stop("merge", msg)
   382	            say(f"resolved additive manifest conflicts in {' '.join(resolved)}; a hand-resolved merge needs a fresh review")
   383	        say(f"merged origin/main -> {self.head()[:9]}")
   384	        return True
   385
   386	    def review_valid(self, rec, head):
   387	        """A review counts for head only if it is that head, or head is a clean automatic merge of main on it."""
   388	        if not rec or not rec.get("head"):
   389	            return False
   390	        if rec["head"] == head:
   391	            return True
   392	        ok, _ = self.crd.merge_only_update(rec["head"], head, self.git("rev-parse", "refs/remotes/origin/main"))
   393	        return ok
   394
   395	    def lane_plan(self, diff_bytes):
   396	        author = (self.a.author_lane or "").strip().lower()
   397	        author = "local" if author.startswith("local") else author
   398	        order, skipped = [], []
   399	        for lane in [x for x in self.a.lanes.split(",") if x]:
   400	            if lane not in LANES:
   401	                raise Stop("review", f"unknown lane {lane!r}")
   402	            if lane == author:
   403	                skipped.append(f"{lane}: author's lane")
   404	            elif lane == "local" and self.trust_critical:
   405	                skipped.append("local: change touches gates/trunk/review authority; needs codex or gemini")
   406	            elif lane == "local" and diff_bytes > env_int("AQ_LAND_LOCAL_MAX_DIFF", 30000):
   407	                skipped.append(f"local: diff {diff_bytes} bytes over the small-diff limit")
   408	            else:
   409	                order.append(lane)
   410	        return order, skipped
   411
   412	    def prompt(self, lane, head, diff_file, diff_text):
   413	        crit = Path(self.a.criteria_file).read_text() if self.a.criteria_file else "Check correctness, tests, and security of the change."
   414	        p = [f"Independent review (you are not the author). Subject: branch {self.branch}, head {head}, base origin/main."]
   415	        if lane == "local":
   416	            p += ["Answer from the diff below alone.", "", crit, "", "```diff", diff_text, "```"]
   417	        else:
   418	            p += [f"Full net diff vs main: {diff_file}", f"Worktree: {self.W}", "",
   419	                  f"Read every repository file under the worktree path {self.W}. The main checkout (any repository path outside "
   420	                  ".agents/delegation/worktrees) is out of date for this change: findings based on files read there are wrong. "
   421	                  "Do not run test suites; the author and CI run them.", "", crit]
   422	        p += ["", "End your answer with exactly these two lines:", f"Reviewed-head-sha: {head}",
   423	              "Review-Disposition: <PASS|PASS_WITH_FOLLOWUPS|REQUEST_CHANGES>", "Use REQUEST_CHANGES only for a concrete defect you can name."]
   424	        return "\n".join(p) + "\n"
   425
   426	    def run_lane(self, lane, head, pfile, notes=None):
2:"""Land the current branch: gate, merge main, independent review, push, PR, receipt, checks, merge.
6:second PR, review or receipt. Never skips hooks, never force-pushes. A merge of main that conflicts only in the additive manifests
379:                msg = self.blocker("merge commit", c)
382:            say(f"resolved additive manifest conflicts in {' '.join(resolved)}; a hand-resolved merge needs a fresh review")
387:        """A review counts for head only if it is that head, or head is a clean automatic merge of main on it."""
552:            raise Stop("push", f"reviewed head {(rec or {}).get('head', 'none')[:12]} differs from head {head[:12]} and is not a clean merge of main")
671:                "the full guarantee needs required_status_checks.strict=true or a merge queue")
707:                self.save(expected_checks={"head": head, "names": owed})  # persisted before the update so an interrupted run cannot merge the new head on review-disposition alone
711:                        continue  # main advanced since the check above; judge again rather than merge on older-main CI
721:        self.gh("pr", "merge", str(n), "--squash", "--match-head-commit", head)
752:        (a clean merge of main onto the reviewed one) instead of merging main locally into a second merge commit."""
766:        The review stays bound exactly as for a local merge of main: valid only if the new head is a clean merge of main."""
790:            raise Stop("merge", f"updated head {new[:12]} is not a clean merge of main onto the reviewed head; it needs a fresh review (re-run aq-land)")
902:                    help="max gh pr update-branch rounds when main moves past the PR before merge (env AQ_LAND_MAX_UPDATES)")
   108	    return m[-1] if m else ""
   109
   110
   111	def cmd_mint(a) -> int:
   112	    root = Path(a.root).resolve()
   113	    reg = load_registry(Path(a.registry) if a.registry else DEFAULT_REGISTRY)
   114	    entry = reg.get(a.run_id)
   115	    errs, full, rel, text = _run_checks(entry, root)
   116	    if not re.fullmatch(r"[0-9a-f]{40}", a.head):
   117	        errs.append("--head must be 40 lowercase hex")
   118	    if entry and norm(entry.get("agent")) == norm(a.author_lane):
   119	        errs.append(f"reviewer lane {entry.get('agent')!r} equals author lane")
   120	    verdict = parse_verdict(text)
   121	    if full is not None and full.is_file():
   122	        if not text.strip():
   123	            errs.append("output is empty")
   170	def verify_receipt(path: Path, root: Path, registry: Path) -> list[str]:
   171	    try:
   172	        r = json.loads(path.read_text(encoding="utf-8"))
   173	    except (OSError, ValueError) as exc:
   174	        return [f"unreadable receipt: {exc.__class__.__name__}"]
   175	    if not isinstance(r, dict) or r.get("schema") not in (1, 2):
   176	        return ["not a schema 1 or 2 receipt"]
   177	    entry = load_registry(registry).get(r.get("run_id"))
   178	    errs, full, rel, text = _run_checks(entry, root)
   179	    if entry and norm(entry.get("agent")) != norm(r.get("reviewer_lane")):
   180	        errs.append("registry agent != receipt reviewer_lane")
   181	    if norm(r.get("reviewer_lane")) == norm(r.get("author_lane")):
   182	        errs.append("reviewer_lane == author_lane")
   183	    # Key absent only on old receipts; any present value (even "" or null) must match.
   184	    if entry and "reviewer_instance" in r and r["reviewer_instance"] not in (
   185	            reviewer_instance(entry, True), reviewer_instance(entry, False)):
   186	        errs.append("receipt reviewer_instance != label derived from the registry run")
   187	    if rel is not None and rel != r.get("output_file"):
   188	        errs.append("registry output_file != receipt output_file")
   189	    if full is not None and full.is_file():
   190	        if hashlib.sha256(full.read_bytes()).hexdigest() != r.get("output_sha256"):
   252	                        if existing.get("verdict") != "REQUEST_CHANGES":
   253	                            print(f"publish FAILED: {path} already holds a different {existing.get('verdict')} receipt (append-only)", file=sys.stderr)
   254	                            return 1
   255	                blob = _git(root, "hash-object", "-w", "--stdin", input=blob_text)
   256	                _git(root, "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=env)
   257	                tree = _git(root, "write-tree", env=env)
   258	                cmd = ["commit-tree", tree, "-m", f"receipt PR {r['pr']} {r['reviewed_head_sha'][:12]} {r['verdict']}"]
   259	                if parent:
   260	                    cmd += ["-p", parent]
   261	                commit = _git(root, *cmd, env=env)
   262	            _git(root, "push", "-q", a.remote, f"{commit}:{ref}", timeout=PUSH_TIMEOUT)
   263	            print(f"published {RECEIPT_BRANCH}:{path} ({commit[:12]})")
   264	            return 0
   265	        except subprocess.TimeoutExpired as exc:
   266	            what = " ".join(str(x) for x in exc.cmd[:3]) if isinstance(exc.cmd, (list, tuple)) else "git"
   267	            print(f"publish FAILED: git timed out after {int(exc.timeout)}s ({what}); not retrying because the push state is "

exec
/run/current-system/sw/bin/zsh -lc "cd '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8' && rg -n 'SPLIT_BRAIN|ADJUDICATED|2026-10-09|"'^[ ]+(id|object_id):'"' config/system-state-authorities.yaml && rg -n 'MODEL_COORDINATOR|"'^MODEL|claude|gemini'"' scripts/ai/lib/model_tiering.py && rg -n 'model-coordinator-schema|\"lane\"|INACTIVE|M2B|report-only|antigravity' config/model-coordinator.json config/schemas/{delegation-task-record,capability-lease,qa-provider-probe-contract,agent-dispatch-envelope}.schema.json && rg -n 'profile.*catalog|"'^.*PROFILES.*='"' ai-stack/switchboard/switchboard.py && git ls-files 'config/schemas/*model*coordinator*'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261123-094548-ogtx9w
 exited 2 in 0ms:
8:# current_condition is a truthful observation. SINGLE|SPLIT_BRAIN|UNKNOWN|UNOWNED are
9:# all valid discovery values; SPLIT_BRAIN/UNKNOWN/UNOWNED remain physical-convergence
61:    current_condition: SPLIT_BRAIN
62:    adjudication_status: ADJUDICATED
90:    resolution_deadline: "2026-10-09"
111:    current_condition: SPLIT_BRAIN
112:    adjudication_status: ADJUDICATED
140:    resolution_deadline: "2026-10-09"
161:    current_condition: SPLIT_BRAIN
162:    adjudication_status: ADJUDICATED
190:    resolution_deadline: "2026-10-09"
209:    current_condition: SPLIT_BRAIN
210:    adjudication_status: ADJUDICATED
236:    resolution_deadline: "2026-10-09"
255:    current_condition: SPLIT_BRAIN
256:    adjudication_status: ADJUDICATED
283:    resolution_deadline: "2026-10-09"
299:    current_condition: SPLIT_BRAIN
300:    adjudication_status: ADJUDICATED
327:    resolution_deadline: "2026-10-09"
343:    current_condition: SPLIT_BRAIN
344:    adjudication_status: ADJUDICATED
370:    resolution_deadline: "2026-10-09"
387:    current_condition: SPLIT_BRAIN
388:    adjudication_status: ADJUDICATED
414:    resolution_deadline: "2026-10-09"
430:    current_condition: SPLIT_BRAIN
431:    adjudication_status: ADJUDICATED
458:    resolution_deadline: "2026-10-09"
462:      - {name: "reasoning-profile legacy repo path", owner: "config/Nix owner", telemetry: "hit-count of legacy vs shared profile path resolution per cycle", deadline: "2026-10-09"}
463:      - {name: "route-alias duplicated Python defaults", owner: "config/Nix owner", telemetry: "count of alias resolutions served from Python default vs hot-reloaded JSON", deadline: "2026-10-09"}
464:    notes: "deployed chain is mostly SINGLE but the repo-wide condition is SPLIT_BRAIN; env contract governs names not values."
477:    current_condition: SPLIT_BRAIN
478:    adjudication_status: ADJUDICATED
505:    resolution_deadline: "2026-10-09"
28:MODEL_COORDINATOR = REPO_ROOT / "config" / "model-coordinator.json"
31:# implementer eligibility order ("local -> codex -> claude"). Both L1 and L2
34:_LADDER: Tuple[str, ...] = ("local", "codex", "claude")
42:# claude resolves to a different real key depending on complexity: L1
43:# (lightweight) -> claude-orchestrator, L2 (heavier reasoning) ->
44:# claude-reasoning. Both are real config/model-coordinator.json keys.
46:    "L1": "claude-orchestrator",
47:    "L2": "claude-reasoning",
49:_DEFAULT_CLAUDE_MODEL = "claude-reasoning"
117:    if lane == "claude":
125:    Walks the `local -> codex -> claude` ladder and returns the first lane
148:                    "(next cheapest healthy lane on the local -> codex -> claude ladder)"
rg: config/schemas/qa-provider-probe-contract.schema.json: No such file or directory (os error 2)
config/schemas/agent-dispatch-envelope.schema.json:17:    "lane": {"enum": ["local", "claude", "codex", "gemini"]},
config/schemas/agent-dispatch-envelope.schema.json:37:      "required": ["schema_version", "idempotency_key", "lane", "role", "access", "task_class", "model_tier", "profile", "execution_mode", "output_expectation", "timeout_seconds", "budget", "review_required", "input_ref"],
config/schemas/agent-dispatch-envelope.schema.json:41:        "lane": {"$ref": "#/$defs/lane"},
config/schemas/capability-lease.schema.json:4:  "title": "AQ CapabilityLease (Foundation C0 — report-only inert primitive)",
config/schemas/capability-lease.schema.json:5:  "description": "Validates a signed CapabilityLease document. NOTE on signing: the `signature` field is EXCLUDED from the signable digest — canonical_payload() in scripts/ai/lib/capability_lease.py serializes every other field (deterministic JSON, sorted keys, no whitespace, UTF-8) and HMAC-SHA256's that payload. `signature` itself is never part of what it signs. This slice is report-only: no evaluator/executor consumes this schema yet (C1+).",
config/schemas/delegation-task-record.schema.json:4:  "$comment": "Activation deferral 2026-07-15: M2A contract foundation only. Adoption (M2B wrapper integration) is separately unauthorized and remains INACTIVE. This schema is present as the closed input contract; no live wrapper may consume it until M2B is authorized.",
config/schemas/delegation-task-record.schema.json:12:    "lane": {
config/schemas/delegation-task-record.schema.json:13:      "enum": ["local", "claude", "codex", "antigravity"]
config/schemas/delegation-task-record.schema.json:58:        "lane",
config/schemas/delegation-task-record.schema.json:71:        "lane": {"$ref": "#/$defs/lane"},
config/model-coordinator.json:7:  "$schema": "./schemas/model-coordinator-schema.json",
config/model-coordinator.json:21:      "_comment": "Google Gemini direct (generativelanguage.googleapis.com/v1beta/openai) via the antigravity wrapper -> switchboard -> Gemini backend; NOT OpenRouter (unused). LATEST ids: gemini-3.8-flash (default GA flagship+balanced — most intelligent Flash, long-horizon SWE/agents), gemini-3.5-flash-lite (fast, ultra-efficient/cost-sensitive high-volume), gemini-3.1-pro-preview (deep — advanced reasoning, complex science/coding; PREVIEW ONLY, not GA, so it is the opt-in deep tier rather than the default flagship). gemini-3.5-flash is now legacy-baseline (see baseline_fallback). Baseline fallback ids: gemini-3.5-flash, gemini-3.5-flash-lite (legacy-baseline; 2.x line is limited-access per provider docs). EFFORT (OPTIONAL, remote-native): the *_thinking_level values below are Google's native reasoning-depth control (thinking_level preset minimal|low|medium|high, or thinking_config.thinking_budget int; Vertex thinkingConfig.thinkingBudget). They tune remote reasoning DEPTH only — they are NOT defensive throttles. The remote lane scales to native API ceilings (large context, high concurrency, fast gen); do NOT apply the local Qwen ceilings (enable_thinking=false / thinking_budget~200) here. /v1beta/openai does NOT support OpenAI reasoning_effort. Default lane = gemini-3.8-flash; complex/critical deep opt-in = gemini-3.1-pro-preview (preview). gemini-3.8-flash ships in THREE reasoning-effort levels (low|medium|high via thinking_level) — see `gemini_3_8_flash_efforts` below for per-level capabilities + best-uses (low=fast agentic/IDE loops, medium=balanced default, high=cheaper deep-reasoning pass below the 3.1-pro-preview architect tier).",
config/model-coordinator.json:227:              "https://github.com/google-antigravity/antigravity-cli/releases"
config/model-coordinator.json:241:              "https://github.com/google-antigravity/antigravity-cli/releases"

 succeeded in 37ms:
132:- **`config/system-capability-catalog.json` is the wrong registry.** It is a governance ledger of about 20 entries whose `owner` means a team or lane, and `aq-capability-stub` writes to `capability-gap-catalog.json`. The generated `capability-index.json`/`CAPABILITY-INDEX.md` excludes catalog entries and caps at 40 KB. O1 as written is withdrawn.
145:- `check-root-script-shim-only.sh`, `config/root-script-shim-allowlist.txt` and `config/legacy-root-script-aliases.txt` become one shim map, `config/entry-point-shims.yaml`. **Three files become one; the old two are archived with parity.**
165:- **No new rule or canon block.** Rule 20(b)'s "already-in-codebase" step is amended in place, at the same line count across all 6 canon targets: "look up the existing owner (capability index; `config/system-state-authorities.yaml`; `config/entry-point-shims.yaml`) and extend it or add a declared shim, never a second implementation or entry point".
186:`config/system-state-authorities.yaml` owns who may mutate system state. `config/entry-point-shims.yaml` owns which entry points forward to which. The duplicate baseline owns known duplicate debt. There are three concerns and three existing-or-merged files, with no new registry.
212:- Only `config/root-script-shim-allowlist.txt` (currently empty) merges into `config/entry-point-shims.yaml`.
config/schemas/capability-lease-shadow-record.schema.json:35:            {"$ref": "capability-lease.schema.json#/$defs/capability_lease"}
22:          "expires_at": "2026-11-26T00:00:00Z",
27:          "expires_at": "2026-11-26T00:00:00Z",
32:          "expires_at": "2026-11-26T00:00:00Z",

context compacted
hook: PreToolUse
hook: PreToolUse
web search:
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/run/current-system/sw/bin/zsh -lc "git ls-files '*probe*schema*' '*probe*catalog*' '*runner*DESIGN.md' '*review*receipt*' '*lane*avail*' '*switchboard.py' '*capability*lease*'; rg -n 'state:|status:|due:|review_by:|"'^  - id:|legacy-route'"' config/system-state-authorities.yaml | head -90; rg -n 'match-head-commit|strict|receipt|update-branch' scripts/ai/aq-land | tail -25" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8
 succeeded in 0ms:
.agent/reviews/receipts/pr633-f3fb7623807d.json
.agent/reviews/receipts/pr634-18e5671a5853.json
.agent/reviews/receipts/pr635-623db0e58211.json
.agent/reviews/receipts/pr635-c5dfeb34748b.json
.agent/reviews/receipts/pr636-6c746a5640aa.json
.agent/reviews/receipts/pr636-c12dc1986cc3.json
.agent/reviews/receipts/pr637-ad3f610799ba.json
.agent/reviews/receipts/pr638-e2ddd131fc69.json
.agent/reviews/receipts/pr639-4c1d593d9caa.json
.agent/reviews/receipts/pr640-65d2b9d7ff4e.json
.agent/reviews/receipts/pr641-6bace0c8231a.json
.agent/reviews/receipts/pr642-240234b4c9a3.json
.agent/reviews/receipts/pr642-d7808ccf87d7.json
.agent/reviews/receipts/pr643-1bb94649009d.json
.agent/reviews/receipts/pr643-e15da9140167.json
.agent/reviews/receipts/pr644-0ff6b05155d2.json
.agent/reviews/receipts/pr645-18240cc216f7.json
.agent/reviews/receipts/pr646-e2c7bd9d57dc.json
.agent/reviews/receipts/pr647-98cd7e9a9d9e.json
.agent/reviews/receipts/pr648-a381d87b75b6.json
.agent/reviews/receipts/pr649-0cf6e818d8a6.json
.agent/reviews/receipts/pr650-54789a42c19a.json
.agent/reviews/receipts/pr651-ef6c38932137.json
.agent/reviews/receipts/pr652-34ac3c01ff43.json
.agent/reviews/receipts/pr653-ce1960dcb33c.json
.agent/reviews/receipts/pr654-36190462ead6.json
.agent/reviews/receipts/pr655-62fda563ead6.json
.agent/reviews/receipts/pr656-ec7489d7584c.json
.agent/reviews/receipts/pr657-c5e9a786a71c.json
.agent/reviews/receipts/pr658-8b93b07a4db6.json
.agent/reviews/receipts/pr659-322e9af247b7.json
.agent/reviews/receipts/pr660-10e76d7d22af.json
.agent/reviews/receipts/pr661-b9ffd771cb04.json
.agent/reviews/receipts/pr662-79033f6ca451.json
.agent/reviews/receipts/pr663-e703ddb8d506.json
.agent/reviews/receipts/pr664-5c5c5055264a.json
.agent/reviews/receipts/pr665-c7ae80a3183b.json
.agent/reviews/receipts/pr666-6233d7ac9b69.json
.agent/reviews/receipts/pr666-71d5e032ac64.json
.agent/reviews/receipts/pr667-83c07bdff3ff.json
.agent/reviews/receipts/pr668-8e6e71b86258.json
.agent/reviews/receipts/pr669-cdafb7919622.json
.agent/reviews/receipts/pr670-bf79c3d41ad6.json
.agent/reviews/receipts/pr671-6e1092486954.json
.agent/reviews/receipts/pr672-0c6cb20ccb58.json
.agent/reviews/receipts/pr672-c94ab2426983.json
.agent/reviews/receipts/pr673-42de92c4fe02.json
.agent/reviews/receipts/pr674-3456de2f0fcd.json
.agent/reviews/receipts/pr675-a8f740a6ee3d.json
.agent/reviews/receipts/pr677-2130cc503ac3.json
.agent/reviews/receipts/pr678-acf187bc389c.json
.agent/reviews/receipts/pr679-4c4321b33114.json
.agent/reviews/receipts/pr680-385634eea1fb.json
.agent/reviews/receipts/pr681-de0c65c5b1f5.json
.agent/reviews/receipts/pr682-e27c37711a6f.json
.agent/reviews/receipts/pr683-7531ec085de3.json
.agent/reviews/receipts/pr684-5147fe1f3890.json
.agent/reviews/receipts/pr685-7a9884355926.json
.agent/reviews/receipts/pr686-d576780dec11.json
.agent/reviews/receipts/pr687-ef733688b3c2.json
.agent/reviews/receipts/pr688-5dd153c6934c.json
.agent/reviews/receipts/pr689-d6875899fd26.json
.agent/reviews/receipts/pr690-2778c581384b.json
.agent/reviews/receipts/pr690-4be05335295b.json
.agent/reviews/receipts/pr690-aafb1a48f498.json
.agent/reviews/receipts/pr691-9bfe24fc1e61.json
.agent/reviews/receipts/pr692-fe02b1551292.json
.agent/reviews/receipts/pr693-cf507a21fa97.json
.agent/reviews/receipts/pr694-513bc088f148.json
.agent/reviews/receipts/pr695-a54199b21889.json
.agent/reviews/receipts/pr695-bcdcb69041ec.json
.agent/reviews/receipts/pr696-9ae4e6a07bc2.json
.agent/reviews/receipts/pr697-6fe5cccb8901.json
.agent/reviews/receipts/pr697-c9103ae0e555.json
.agent/reviews/receipts/pr698-17a2b0a674de.json
.agent/reviews/receipts/pr698-2624332903a7.json
.agent/reviews/receipts/pr699-e1e0a5e9a711.json
.agent/reviews/receipts/pr700-7c74337dd0e9.json
.agent/reviews/receipts/pr701-9a5bd3009d7e.json
.agent/reviews/receipts/pr702-caf69704b9cc.json
.agent/reviews/receipts/pr703-ca6dfd21c0af.json
.agent/reviews/receipts/pr704-0e784cdda2c3.json
.agent/reviews/receipts/pr704-303ef0715495.json
.agent/reviews/receipts/pr705-d40b9d17e4a0.json
.agent/reviews/receipts/pr705-f742141d7196.json
.agent/reviews/receipts/pr706-1a4caa2be149.json
.agent/reviews/receipts/pr708-12c4a42ab840.json
ai-stack/switchboard/capability_lease_gate.py
ai-stack/switchboard/switchboard.py
config/capability-lease-epoch
config/qa-provider-probe-contract.schema.json
config/schemas/capability-lease-gate-decision.schema.json
config/schemas/capability-lease-shadow-record.schema.json
config/schemas/capability-lease.schema.json
config/schemas/review-round-receipt.schema.json
docs/harness-first/evidence/2026-11-04-capability-lease-golden-expiry.md
docs/harness-first/evidence/2026-11-06-capability-lease-timebomb.md
docs/harness-first/evidence/2026-11-06-review-receipts-off-branch.md
scripts/ai/aq-review-receipt
scripts/ai/lib/capability_lease.py
scripts/ai/lib/capability_lease_issuance.py
scripts/testing/fixtures/capability-lease-golden.json
scripts/testing/test-aq-review-receipt.py
scripts/testing/test-capability-lease-gate.py
scripts/testing/test-capability-lease-issuance.py
scripts/testing/test-capability-lease.py
49:  - id: planning-round
62:    adjudication_status: ADJUDICATED
98:  - id: delegation-lifecycle
112:    adjudication_status: ADJUDICATED
148:  - id: intent-resume
162:    adjudication_status: ADJUDICATED
196:  - id: workflow-run-task
210:    adjudication_status: ADJUDICATED
244:  - id: qa-effectiveness
256:    adjudication_status: ADJUDICATED
289:  - id: routing-model-execution
300:    adjudication_status: ADJUDICATED
333:  - id: learning-eval
344:    adjudication_status: ADJUDICATED
376:  - id: memory-rag
388:    adjudication_status: ADJUDICATED
420:  - id: configuration
431:    adjudication_status: ADJUDICATED
466:  - id: dashboard-operator
478:    adjudication_status: ADJUDICATED
621:            raise Stop("receipt", f"mint failed: {(r.stderr or r.stdout).strip()[:200]}")
624:            raise Stop("receipt", f"receipt reviewer_lane {lane!r} != Reviewed-by {rec['reviewer']!r} in the PR body")
625:        r = run([self.receipt_tool, "publish", str(f)], cwd=self.W, check=False, stage="receipt", timeout=1800)
627:            raise Stop("receipt", f"publish failed: {(r.stderr or r.stdout).strip()[:200]}")
628:        self.save(receipt=key)
629:        say(f"receipt published for PR #{n}")
640:        self.strict = bool(d.get("strict"))
667:        self.strict = None
669:        if not self.strict:
670:            say("WARN main protection is not strict (strict=false or unreadable): main can still advance between the final freshness check and the merge; "
671:                "the full guarantee needs required_status_checks.strict=true or a merge queue")
700:                    st = "pending"  # reads live PR state and the receipt branch, so a re-run after publish can pass
721:        self.gh("pr", "merge", str(n), "--squash", "--match-head-commit", head)
730:        """One line per merge: what main-freshness cost, for comparing against strict branch protection. Never fails a landing."""
737:                   "updates": fresh["updates"], "extra_ci_wait_s": round(time.time() - fresh["t0"], 1) if fresh["t0"] else 0, "merged": merged, "strict": getattr(self, "strict", None)}
777:        self.gh("pr", "update-branch", str(n))
784:                raise Stop("merge", f"PR #{n} head did not change after update-branch; re-run aq-land to resume")
788:            raise Stop("merge", f"origin/{branch} is not the PR head {new[:12]} after update-branch")
801:                    and self.cp.get("receipt") == f"{pr['number']}:{rec['head']}" and not self.git("diff", "--cached", "--name-only"))
829:        self.stage_receipt(n, rec)  # a body edit triggers review-disposition, which needs the receipt already published
841:            say(f"resuming PR #{pr['number']}: pushed, reviewed and receipted")
851:        """Append the outcome receipt; a failure here warns and never fails the landing."""
855:            from outcome_receipt import record_landing
862:            print(f"aq-land: WARN outcome receipt not written: {e.__class__.__name__}: {str(e)[:120]}", file=sys.stderr)
902:                    help="max gh pr update-branch rounds when main moves past the PR before merge (env AQ_LAND_MAX_UPDATES)")

web search: CVE-2026-55235 CVE-2026-55236 squid OpenClaw CISA LiteLLM CVE-2026-62201
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/run/current-system/sw/bin/zsh -lc "nl -ba DESIGN.md | sed -n '51,110p;128,150p;229,251p'; nl -ba tracker.json | sed -n '12,35p'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122
 succeeded in 0ms:
    51
    52	| Context | Aggregates | Ledger rows | Single owner per decision |
    53	|---|---|---|---|
    54	| K1 Work orchestration | A2 dispatch, delegation, lane availability and eligibility; loops are callers | `planning-round`, `delegation-lifecycle`, `intent-resume`, `workflow-run-task` | coordinator (round store, task registry, intent interface, run store); `aq-event` append path; `RESUME.json`/`PULSE.log` are projections |
    55	| K2 Model execution | A1 routing | `routing-model-execution` | coordinator owns route SELECTION and POLICY INTERPRETATION and issues the resolved run plan; switchboard owns EXECUTION against an accepted plan and returns the execution receipt. Neither owns the other's half |
    56	| K3 Trust and integration | A3 review, A4 landing, A9 approval | `dashboard-operator` | operator grants: coordinator approval store is the sole writer; independence verdict: `aq-review-receipt`; protected-branch admission: `aq-land` |
    57	| K4 Host configuration and activation | A5 deploy | `configuration` | evaluated Nix options own configuration; `aq-update` owns the activation decision and ledger |
    58	| K5 Evidence, memory and learning | A6 memory, A7 observability and QA, A8 learning (separate aggregates, one owner each) | `qa-effectiveness`, `learning-eval`, `memory-rag` | evidence reducer; coordinator evaluation ledger; MemoryBroker (Qdrant is a derived index). Learning and evidence EMIT proposals and requests; the context that owns a decision issues the authoritative command |
    59
    60	How K1 feeds K2: K1 publishes a per-(lane, model) availability and eligibility event; K2 consumes it when it resolves a plan. K2 never reads wrapper cooldown files.
    61
    62	### Aggregates
    63
    64	| # | Aggregate | Single owner | Published ACTIVE contract | Notes on stale contracts (r1) |
    65	|---|---|---|---|---|
    66	| A1 | Routing | coordinator (selection, policy, resolved plan); switchboard executes | `config/model-coordinator.json` + NEW `config/schemas/model-coordinator-schema.json` (the filename already referenced at `model-coordinator.json:7`) + `ResolvedRunPlan` v1 (execution profile, authentication class, fallback policy) + execution receipt | S3 writes the schema and `ResolvedRunPlan`; credentials stay in the execution lane |
    67	| A2 | Dispatch, delegation, availability | delegation registry + `lane-eligibility-registry.json`; `delegate-*` are thin executors | `agent-dispatch-envelope.schema.json` (active, includes `gemini`) + availability event keyed `(lane, model)` | `delegation-task-record.schema.json` is INACTIVE (M2B not authorized, lane enum lists `antigravity`, omits `gemini`): NOT used as a contract unless S4 includes its authorization and enum update. All 27 grants in `lane-eligibility-registry.json` expire 2026-11-26: renewal is a pre-S1 owner act |
    68	| A3 | Review and trust | `aq-review-receipt` | review receipt schema-2 (exact head + tree, reviewer lane); v3 adds authenticated reviewer identity and candidate binding | existing schema-2 receipts stay verifiable (backward compatible) |
    69	| A4 | Integration / landing | `aq-land` | landing record + branch-mutation lock; the durable runner is `aq-land-runner.service` from agent-work-durability (no second runner) | |
    70	| A5 | Deploy | `aq-update` (`aq-deploy-current` becomes its stage) | aq-update ledger (aq-update-unified) | |
    71	| A6 | Memory | MemoryBroker; coordinator memory API is the facade | `config/agent-memory-surface-registry.json` (made normative) | |
    72	| A7 | Observability and QA | one health pipeline, one remediator (provisional, see D8) | `qa-provider-probe-contract.schema.json` + NEW health sample/verdict schema | the probe schema omits `gemini` (`:13`); S6 adds it |
    73	| A8 | Learning | continuous-learning + PRSI | `learning-candidate.schema.json` + lesson/proposal schema | depends on the experience-capture revision (S10) |
    74	| A9 | Approval and authority | coordinator approval store (operator grants); identity-kernel | approval envelope + `capability-lease.schema.json` | the lease schema is report-only: no evaluator or executor consumes it yet, so A9 enforcement is NOT claimed in MVP; grants are consumed by `aq-land` admission (S2) |
    75
    76	Loops (ralph-wiggum, `aq-loop`, `aq-agent-loop`, autonomous-improvement, `aq-collab-round`) are consumers of A2/A3/A4, not a context; their retry policies converge on A2's budget (S8).
    77
    78	### Single-owner enforcement: extend the existing registry, no second one
    79	Withdrawn from rev 2: `config/decision-ownership.json`, `check-decision-ownership.py` and the cross-check generator. Reason (Gemini P0-2, Codex P1-3): they would duplicate `config/system-state-authorities.yaml` (10 rows, ceiling 128) and contradict single-owner-guards, which forbids a new registry. The withdrawn O1 reference (capability-catalog `concern/role/shim_of`) is also dropped: entry-point shims live in `config/entry-point-shims.yaml` (single-owner-guards R2).
    80
    81	Mechanism (S1): `check-state-authorities.py --staged-regressions` (single-owner-guards R1 mode) is extended, with additive optional schema fields in `config/schemas/system-state-authorities.schema.json` (the same precedent as single-owner-guards Revision 3), by a per-row `guards[]` list: `{id, protected_operation, detection_scope, negative_fixture, approved_bypasses[{rule_id, path, operation_fingerprint, occurrence_count, deadline, reason}], live_control}`. A decision that has no state row gets a row (the ceiling allows it), not a new file. Each guard row references a stable decision id (`DO-n` below) so a PRD can cite it. Rules common to all guards:
    82	- Baseline bypasses are keyed by rule id, path, normalized operation fingerprint and occurrence count; a copied violation in the same file is a NEW occurrence and fails.
    83	- The baseline is read from `origin/main`, not the working copy; growth requires a recorded reason.
    84	- Incomplete scans and files outside `detection_scope` fail closed (uncovered enforcement scope fails).
    85	- Bypass deadlines are tracked: WARN in `--pre-commit`, HARD in scheduled `--maintenance` (Rule 19 time rule).
    86	- tier0 is paired with a runtime or branch control wherever an external actor can write (see `live_control`).
    87	- Dynamic command strings (`$cmd`, `eval`) are out of static scope and are covered by the `live_control`, never silently passed.
    88	- Service Coverage: every guard is registered in the existing QA `phase0.py` surface and shows on the dashboard; no new reporter.
    89	- Rollback is a PR revert (tier0 has no kill switch).
    90
    91	| Id | Protected operation | Owner | Detection scope | Negative test | Baseline and deadline (before freeze) | Live control |
    92	|---|---|---|---|---|---|---|
    93	| DO-1 | Reading `config/model-coordinator.json` or hardcoding model/lane keys that duplicate it | coordinator route-policy module (K2) | opens of that path and literal model-key dicts in `scripts/**`, `ai-stack/**`; contract test checks every consumer's model and lane keys against the config (this also catches the `model_tiering.py` and `aq-role-route` dicts) | new direct open fails; a dict key absent from the config fails | S3 inventory lists current opens (separated from references) and hardcoded dicts as bypasses; deadline = S3 exit | route-resolved event carries the plan id; caller receipt verified in S3 |
    94	| DO-2 | Merge to protected branches; update-branch, rebase or force-push of a branch the pusher does not own | `aq-land` (admission); authors keep their own topic branches | `git push` of non-owned branches, `git push` to protected refs, `gh pr merge`, `gh pr update-branch`, "@dependabot" rebase requests; EXEMPT: author topic-branch pushes and `aq-review-receipt`'s `review-receipts` orphan-branch push (`aq-review-receipt:262`) | a second writer to another lane's PR branch fails; an exempt push in a renamed alias is still classified by identity | current ad-hoc runners and Gemini/Dependabot paths as bypasses; deadline = S7 exit | GitHub branch protection (required receipt check) plus the `aq-land` branch-mutation lock |
    95	| DO-3 | `nixos-rebuild switch|boot|test|dry-build`, `home-manager switch`, `nix flake update` | `aq-update` | single-owner-guards R1 signatures (sudo, absolute path, continuation) | new alias or script invoking them fails | `nrs`, `nrb`, `nrd`, `nrs-force`, `hms`, `system-update-full.sh`, `aq-deploy-current` by exact identity; deadline = aq-update-unified U3/U4 (S5) | aq-update ledger rows |
    96	| DO-4 | Reading wrapper cooldown or availability files directly | A2 availability API | reads of the cooldown directory in `scripts/**`, `ai-stack/**` | direct read fails; contract test: one model down leaves its sibling up | current wrapper readers; deadline = S4 exit | availability event observable; probe-one-other-model rule enforced in `aq-role-route` |
    97	| DO-5 | Admitting a change without an independent, bound review | `aq-review-receipt` (verdict) + `aq-land` (admission) | RUNTIME admission check (fail-closed), plus tier0 fixtures for the check's logic; not a static grep | tag says gemini but claude wrote the commits; human-only author with no lane trailer; stale head after a clean merge; unknown provenance: all refused | none: new, fail-closed from day one; legacy schema-2 receipts remain verifiable | `aq-land` refusal event in QA and dashboard; branch protection requires the receipt check |
    98	| DO-6 | Executing a remediation action | the designated remediator (provisional, D8) | service restarts and fix-pipeline invocations outside it | a second component executing a remediation fails; one injected failure yields one attempt | four current remediators as bypasses; deadline = S6 exit | remediation request/attempt events |
    99	| DO-7 | Writing Qdrant/AIDB outside the memory facade | MemoryBroker facade (A6) | direct client constructors and HTTP writes | a new direct client fails | current direct writers counted; ratchet only shrinks; deadline = S11 exit | surface-registry check |
   100
   101	### Independence and approval (bound to identity and candidate)
   102	Git author metadata and the `Author-lane` tag are self-asserted, so they are never sufficient. The admission rule (S2, DO-5):
   103	1. **Author set** = union of the declared `Author-lane`, lanes named in `Co-Authored-By` trailers, and commit author identities across ALL commits introduced since the merge base. A commit whose provenance cannot be attributed to a lane (for example a human-only git author with no lane trailer) is treated as unknown: it is unioned with the declared lane, never counted as an empty set, and an unknown set needs adjudication or is denied.
   104	2. **Reviewer identity** is authenticated: the receipt is minted by `aq-review-receipt` under the reviewer lane's own session and bound to the exact head SHA and tree of the admitted candidate (S2 documents exactly what authenticates the minting step before the check is called enforced; until then the claim is "bound", not "authenticated").
   105	3. **Independence holds** only if the authenticated reviewer lane is not in the author set. A change to the candidate after review, including the clean-merge path that today accepts an earlier head, requires re-review unless a defined equivalence check (identical tree) covers the new candidate.
   106	4. **Approval** is a separately scoped, expiring operator grant consumed once with replay protection; if admission fails mid-operation the grant is not consumed until the admission commit succeeds (idempotency key), and the recovery path re-runs admission without a new grant.
   107	5. S2 changes BOTH `aq-land:396` and `aq-review-receipt:118,181`.
   108
   109	### Adopt-vs-build
   110
   128
   129	| Claim | Status | Source |
   130	|---|---|---|
   131	| Ten of ten ledger rows `SPLIT_BRAIN`, all `ADJUDICATED`, all resolution deadlines expired 2026-10-09 | VERIFIED | `config/system-state-authorities.yaml` (Gemini r1; Codex confirmed all ten ids map once) |
   132	| `aq-land:396-403` compares the declared `Author-lane`; the same check at `aq-review-receipt:118,181`; clean-merge path accepts an earlier head (`aq-land:386-413`) | VERIFIED | primary files (Gemini and Codex r1) |
   133	| `lib/model_tiering.py` reads `config/model-coordinator.json` | REFUTED | `model_tiering.py:28,38-49` defines the constant unused and hardcodes model keys (Gemini r1) |
   134	| Switchboard profile catalog at `switchboard.py:461` | VERIFIED, path corrected | `ai-stack/switchboard/switchboard.py:461`; the ledger row still cites a stale `ai-stack/mcp-servers/...` path (S1 fixes it) |
   135	| No model-coordinator schema exists | VERIFIED, with naming catch | `model-coordinator.json:7` references `./schemas/model-coordinator-schema.json` (hyphen), which does not exist |
   136	| Capability catalog `concern/role/shim_of` (O1) is the entry-point registry | REFUTED | single-owner-guards withdrew O1; R2 uses `config/entry-point-shims.yaml` |
   137	| `delegation-task-record.schema.json` is an active contract | REFUTED | schema marks itself INACTIVE (M2B not authorized); enum omits `gemini` |
   138	| `capability-lease.schema.json` is enforced piecemeal | REFUTED (overstated) | report-only; no evaluator consumes it |
   139	| `qa-provider-probe-contract.schema.json` covers all lanes | REFUTED | `:13` omits `gemini` |
   140	| OpenClaw or LiteLLM cannot use Claude/Codex subscription workflows (blanket) | REFUTED as a blanket claim; eligibility for THIS harness UNVERIFIED | upstream docs (Codex r1): OpenClaw documents Claude CLI and multiple auth modes; LiteLLM documents Claude Code subscription support and Codex support from 1.109.0. Whether provider terms, headless configuration and containment fit this harness is untested |
   141	| Anthropic blocks consumer Claude OAuth in OpenClaw | UNVERIFIED, contested | Gemini says banned; no primary Anthropic terms source cited yet |
   142	| LiteLLM compromised release | VERIFIED for 1.107.0 on PyPI (advisory record); Docker details UNVERIFIED | GHSA-92x9-889m-jgmw (Codex r1) |
   143	| OpenClaw CVE-2026-25253 and CVE-2026-62201 | VERIFIED as public records; exact candidate pins UNVERIFIED | NVD and CISA bulletin (Codex r1) |
   144	| LangGraph CVE-2026-55235 and -55236 concern `langgraph-api`; core has no intrinsic provider-key requirement | VERIFIED scoped by package; checkpoint advisories (e.g. CVE-2026-71433) evaluated only if a checkpointer is chosen | cve.org records; LangGraph Graph API docs (Codex r1) |
   145	| nh v4.5.0, EUPL-1.2, no CVEs; deploy-rs v1.0.0; colmena v0.5.0; devenv v2.4.0; 90-day commit counts; nixpkgs versions | UNVERIFIED (Gemini search snippets) | stays so until a non-Gemini lane checks the upstream sources; absence-of-CVE claims are never VERIFIED by absence |
   146	| Parity of any candidate with session-only CLIs, no stored API keys, AppArmor + bubblewrap, independent reviewer lanes, declarative activation and llama.cpp on 4 GB / 27 GB | UNVERIFIED (untested) | reason every adoption is a bounded spike |
   147	| Backlog incident ids (five) | UNVERIFIED | not in the tree; S1 checks the live backlog |
   148
   149	### Fold-ins (no duplicate plans)
   150
   229	## Rollback
   230	Each slice is one PR; revert it. Guards fail only on new regressions, so removing them restores today's behaviour. Moved readers and writers keep their old entry points as declared shims until parity is proven; nothing is deleted (Rule 12; compressed archives after parity). For any later replacement the incumbent writer is fenced before cutover and the reverse handoff is tested.
   231
   232	## Owner decisions (recommended default first; Gemini GO/NO-GO list merged, duplicates removed)
   233	1. Adopt this umbrella and the five-context map (K1-K5, aggregates A1-A9); fold the three PRDs in, with experience-capture held until revised. Default: GO.
   234	2. Bounded `nh` spike inside `aq-update` (S5) with the flag sunset above. Default: GO after the nh claim rows are VERIFIED by a non-Gemini lane. Licence note: invoking the unmodified nixpkgs `nh` binary differs from linking or modifying EUPL-1.2 code; confirm this reading and the sudo handling.
   235	3. LangGraph: DEFER unless a replay or interrupt gap is demonstrated; core only.
   236	4. OpenClaw, LiteLLM, devenv, deploy-rs, colmena: confirm KEEP-CUSTOM for the MVP; revisit deploy-rs vs colmena only for a real U8 remote requirement; re-run fact sheets at S12.
   237	5. Intake convention: disposition Markdown + `aq-collab-round` link + three-line PRD header, no new service. Default: GO.
   238	6. Registry home: extend `config/system-state-authorities.yaml` and its checker (default, changed from rev 2); no `decision-ownership.json`.
   239	7. Independence rule: authors from all introduced commits plus trailers plus declared lane (unknown = adjudicate or deny), authenticated reviewer identity bound to the admitted candidate, expiring replay-protected grant. Default: yes.
   240	8. Single remediator: PROVISIONAL default is the health-spider fix pipeline; the final pick is made in S6 from measured behaviour, not frozen here.
   241	9. Execution order: MVP (S0, S1, S2, S1b, S4, S3, S12) first under the feature freeze, S5 aq-update-unified after the freeze exit. Owner may instead pull S5 earlier (Codex's sequencing note); default as written.
   242	10. Orchestrator split and claim checks: claude drafts and routes, codex and gemini review, a non-Gemini lane verifies the Gemini-sourced claim rows; local Qwen advisory only. Default: as stated.
   243
   244	## Review r1 disposition
   245
   246	Review r1: Codex REVISE (5 findings, numbered C1-C5; claim table C-claims) and Gemini REVISE (9 findings, numbered G1-G9). Local Qwen review: PENDING (placeholder; its findings, when they land, are mapped here before freeze).
   247
   248	| Id | Sev | Finding | Disposition and change |
   249	|---|---|---|---|
   250	| G1 | P0 | K2 vs A1 routing owner conflict; `ResolvedRunPlan` missing from S3; schema filename mismatch | FIXED: coordinator owns selection and policy interpretation, switchboard executes (K2, A1, past-work map); S3 specifies `ResolvedRunPlan` v1 and the receipt; schema named `model-coordinator-schema.json` per `model-coordinator.json:7` |
   251	| G2 | P0 | Duplicate `decision-ownership.json` registry; withdrawn O1 cited | FIXED: registry, checker and generator withdrawn; guards extend `system-state-authorities.yaml` and its checker; O1 replaced by `entry-point-shims.yaml` (R2); D6 flipped |
    12	    ]
    13	  },
    14	  "phases": [
    15	    {"id": "mvp", "name": "MVP: S0, S1, S2, S1b, S4, S3, S12", "goal": "Guards on the existing registry, derived independence, durable landing, per-model availability, single routing owner, exit audit", "order": 1},
    16	    {"id": "followon", "name": "Follow-on (after the feature freeze exits)", "goal": "Deploy, health, branch lock, memory, loops, shims, learning", "order": 2}
    17	  ],
    18	  "items": [
    19	    {"id": "S0", "name": "Freeze PRD, verify open claims, owner decisions D1-D10", "phase": "mvp", "kind": "milestone", "goal": "PLAN_READY after review r1 revisions; local Qwen advisory review pending", "validation_goal": "PLAN_READY recorded", "deps": [], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS0\\b"]}, "pct_hint": 0},
    20	    {"id": "S1", "name": "Guards on the existing registry (DO-2, DO-3) + baseline", "phase": "mvp", "kind": "slice", "goal": "single-owner-guards R1 on check-state-authorities.py; occurrence baseline; external-review disposition", "validation_goal": "Positive, negative and adversarial fixtures; today's tree passes", "deps": ["S0"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS1\\b"]}, "pct_hint": 0},
    21	    {"id": "S2", "name": "Derived, authenticated reviewer independence (DO-5)", "phase": "mvp", "kind": "slice", "goal": "Authors from all introduced commits, reviewer identity and candidate binding, grant consumption; both aq-land and aq-review-receipt", "validation_goal": "Negative suite incl. human-only author, stale head, replayed grant", "deps": ["S1"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS2\\b"]}, "pct_hint": 0},
    22	    {"id": "S1b", "name": "Durable land runner via aq-land-runner.service", "phase": "mvp", "kind": "slice", "goal": "Verify and wire the agent-work-durability runner; Dependabot recreate path; retire ad-hoc runners", "validation_goal": "Kill-and-resume on a real landing", "deps": ["S2"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS1b\\b"]}, "pct_hint": 0},
    23	    {"id": "S4", "name": "Per-model availability API (A2, DO-4)", "phase": "mvp", "kind": "slice", "goal": "Availability keyed (lane, model); retire cooldown-file reads", "validation_goal": "One model down leaves its sibling up", "deps": ["S1"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS4\\b"]}, "pct_hint": 0},
    24	    {"id": "S3", "name": "Routing owner: schema, ResolvedRunPlan, route-policy module (A1, DO-1)", "phase": "mvp", "kind": "slice", "goal": "Coordinator owns selection; switchboard executes; migrate readers and hardcoded dicts", "validation_goal": "Real caller verified via execution receipt before fencing old readers", "deps": ["S4"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS3\\b"]}, "pct_hint": 0},
    25	    {"id": "S12", "name": "MVP exit audit", "phase": "mvp", "kind": "milestone", "goal": "Independent code and runtime review, adversarial pass, fact-sheet re-run", "validation_goal": "Journeys J1-J5 on real dependencies", "deps": ["S1", "S2", "S1b", "S4", "S3"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS12\\b"]}, "pct_hint": 0},
    26	    {"id": "S5", "name": "aq-update-unified + bounded nh spike (A5, DO-3 allowances)", "phase": "followon", "kind": "slice", "goal": "One deploy front door; nh flag with a sunset", "validation_goal": "aq-update-unified journeys; flag cut over or removed in its window", "deps": ["S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS5\\b"]}, "pct_hint": 0},
    27	    {"id": "S6", "name": "One remediator (provisional) + health schema (A7, DO-6)", "phase": "followon", "kind": "slice", "goal": "Single remediation owner chosen by measurement; add gemini to the probe schema", "validation_goal": "One failure, one attempt", "deps": ["S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS6\\b"]}, "pct_hint": 0},
    28	    {"id": "S7", "name": "Branch-mutation lock; all PR writers via aq-land", "phase": "followon", "kind": "slice", "goal": "Remove DO-2 bypasses for Gemini and Dependabot paths", "validation_goal": "Concurrent-mutation test", "deps": ["S1b", "S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS7\\b"]}, "pct_hint": 0},
    29	    {"id": "S11", "name": "Memory facade + DO-7 (A6)", "phase": "followon", "kind": "slice", "goal": "One memory write path", "validation_goal": "Every writer in the surface registry", "deps": ["S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS11\\b"]}, "pct_hint": 0},
    30	    {"id": "S8", "name": "Loop retry-budget convergence", "phase": "followon", "kind": "slice", "goal": "One retry budget for six loop families", "validation_goal": "Per-loop parity tests", "deps": ["S4", "S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS8\\b"]}, "pct_hint": 0},
    31	    {"id": "S9", "name": "Shim map, duplicate ratchet, canon zero-net, PRD three-line header", "phase": "followon", "kind": "slice", "goal": "single-owner-guards R2-R4", "validation_goal": "Zero-net-lines test; new PRD missing the header fails", "deps": ["S1"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS9\\b"]}, "pct_hint": 0},
    32	    {"id": "S10", "name": "Experience capture (A8), after its REVISE verdicts are resolved", "phase": "followon", "kind": "slice", "goal": "Land experience-capture only once revised and re-reviewed", "validation_goal": "That PRD's journeys on real data", "deps": ["S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS10\\b"]}, "pct_hint": 0}
    33	  ],
    34	  "issues": [
    35	    {"title": "Gemini-sourced external claims (versions, nh/deploy-rs/colmena/devenv facts) still UNVERIFIED", "sev": "medium", "note": "A non-Gemini lane verifies before any adoption"},

exec
/run/current-system/sw/bin/zsh -lc "git ls-files | rg 'probe.*(schema|catalog)|(runner.*DESIGN|switchboard\\.py"'$)|''^'"\\.github/workflows/.*review'; rg -n 'capability_lease(_issuance)? import|capability-lease.schema' scripts config -g '"'!**/fixtures/**'"' | head -32; git rev-parse --short=9 HEAD" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8
 succeeded in 0ms:
.github/workflows/review-disposition.yml
ai-stack/switchboard/switchboard.py
config/qa-provider-probe-contract.schema.json
config/schemas/capability-lease-shadow-record.schema.json:35:            {"$ref": "capability-lease.schema.json#/$defs/capability_lease"}
scripts/ai/aq-capability-shadow:33:from capability_lease_issuance import (  # noqa: E402
scripts/ai/aq-capability-shadow:38:from capability_lease import DEV_KEY_BANNER  # noqa: E402
scripts/ai/aq-lease:26:from capability_lease import (  # noqa: E402
scripts/testing/test-capability-lease-issuance.py:35:LEASE_SCHEMA_PATH = REPO_ROOT / "config" / "schemas" / "capability-lease.schema.json"
scripts/testing/test-capability-lease.py:31:SCHEMA_PATH = REPO_ROOT / "config" / "schemas" / "capability-lease.schema.json"
676d8b301

exec
/run/current-system/sw/bin/zsh -lc "rg -n '"'^'"\\s*(\\|\\s*[CG][1-9]\\b|[0-9]+\\.\\s|#{1,4}\\s)' '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/codex.md' '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md' | cut -c 1-340" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261123-094548-ogtx9w
 succeeded in 0ms:
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/codex.md:1:# Codex independent S0 review
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/codex.md:5:## Claim verification
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/codex.md:15:## Numbered findings
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/codex.md:17:1. **P1 — Freeze one owner per decision.** Keep the five-context map. K2 assigns routing and the resolved plan to the coordinator, while A1 names the switchboard and JSON as owner. Give the coordinator route selection and policy interpre
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/codex.md:18:2. **P1 — Bind independence and approval to the admitted candidate.** Git author metadata and a lane label are self-asserted. An exact-commit receipt proves independence only when an authenticated reviewer identity is checked against tru
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/codex.md:19:3. **P1 — Make DO-1–DO-7 enforceable before freezing them.** Reuse the state-authorities checker or validate a stable decision-ID cross-reference so the two registries cannot drift. For each check name the protected operation, owner, det
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/codex.md:20:4. **P1 — Freeze dependencies and live acceptance per slice.** Freeze contracts and journeys in S0, establish the existing-writer baseline and first wired checks in S1, and give S1b a named dependency and measurable exit. Make S2's trust
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/codex.md:21:5. **P2 — Keep current components for this MVP.** Keep K1 and K5 on the existing coordinator and evidence/memory paths, K2 on the coordinator and switchboard, K3 on existing trust and admission paths, and K4 on evaluated Nix and `aq-upda
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:1:# gemini — round contribution (recorded from headless dispatch)
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:11:## Assessment by Review Dimension
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:13:1. **5-Context Map (`K1`–`K5`) & Aggregate Mapping (`A1`–`A8`):**
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:17:2. **Single-Owner Registry (`config/decision-ownership.json`) & `DO-1`..`DO-7`:**
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:21:3. **Slice Order, MVP Freeze (`S0`–`S4` + `S1b`), & `tracker.json`:**
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:24:4. **Lane Assignments (Rule 17 & Rule 18):**
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:27:5. **Claim-Verification Table Audit (Primary-Source Updates):**
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:42:6. **Adopt-vs-Build Verdicts & "Replace, Never Run Both":**
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:46:7. **Activation / Dormancy Risk (Rules 15 & 23):**
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:49:8. **Does It Add Any New Service?**
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:55:## Numbered Findings
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:57:1. **[P0] Reconcile `K2` vs. `A1` routing owner and `ResolvedRunPlan` scope (`DESIGN.md:53,62,75,153-155,201`).**
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:61:2. **[P0] Eliminate the duplicate `decision-ownership.json` registry and withdrawn `O1` citation (`DESIGN.md:87-95,198,233`).**
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:65:3. **[P0] Resolve conflicting execution orders across §Sequencing, §MVP freeze, `D9`, `S1b`, and `tracker.json` (`DESIGN.md:191,199,210,213,236`; `tracker.json:19-32`).**
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:69:4. **[P1] Fix dormant/stale contract references and Service Coverage / expiry risks (`DESIGN.md:76,81,83,202`).**
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:73:5. **[P1] Fix Rule 17/18 lane assignment, self-review, and eligibility conflicts (`DESIGN.md:197-210,237`).**
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:77:6. **[P1] Tighten `DO-1`, `DO-2`, `DO-5`, and `S2` commit-author derivation specs (`DESIGN.md:75-78,91-94,200`).**
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:83:7. **[P2] Bound the `nh` behind-a-flag window and clarify EUPL-1.2 scope (`DESIGN.md:107,203,229`).**
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:86:8. **[P2] Apply the primary-source claim-verification updates above (`DESIGN.md:18,31,115-130`).**
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:89:9. **[P3] Keep `D8` provisional and do not bundle unrevised `experience-capture` as frozen in `S1` (`DESIGN.md:198,235`).**

context compacted
codex
The revision clarifies ownership and slice scope. I’m checking whether the landing, recovery, and writer-control requirements are precise enough to freeze as acceptance criteria.
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/run/current-system/sw/bin/zsh -lc "nl -ba '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md' | sed -n '194,222p;250,266p'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8
exec
/run/current-system/sw/bin/zsh -lc "nl -ba '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/codex.md' | sed -n '15,27p'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8
exec
/run/current-system/sw/bin/zsh -lc "nl -ba '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md' | sed -n '52,96p'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8
 succeeded in 0ms:
   194	## Slices (one author lane and one disjoint reviewer lane each, Rule 17/18; explicit model override on every dispatch)
   195
   196	Lane notes: author = cheapest measured eligible lane. Local Qwen takes bounded single-edit inventory and fixture work where measured capable and is NEVER trust-critical (`lane-eligibility-registry.json` grants it no reviewer eligibility; its catch-up input is advisory/architect, not a review verdict). Codex implements when capability requires. Reviewer lanes are claude or gemini for Codex-authored work and codex or gemini for claude-authored work; the same lane never authors and reviews one slice. Where the cheaper lane is unavailable, the substitution is recorded (Rule 18).
   197
   198	| Slice | Scope and dependency | Author / reviewer | Measurable exit and validation | Rule 15 activation row |
   199	|---|---|---|---|---|
   200	| S0 | Freeze this PRD: contracts, journeys, owner decisions D1-D10; Codex checks the open claim rows; local Qwen advisory review (placeholder, pending) | claude (author) / codex + gemini | PLAN_READY recorded; claim table has no row left without a source or an explicit UNVERIFIED reason | n/a |
   201	| S1 | Land single-owner-guards R1 on the existing checker; inventory existing writers; baseline (rule id, path, fingerprint, count); DO-2 and DO-3 live; fix the stale switchboard path in the ledger; verify backlog ids; create the external-review disposition; land the single-owner-guards and aq-update-unified PRD docs | local for bounded inventory and fixtures, codex for the checker / gemini | fixtures positive, negative, adversarial (renamed alias, copied occurrence, staged vs worktree, exempt paths); today's tree passes; a real offending staged commit fails naming the owner | in tier0.d and phase0, ON; dashboard shows guard state; revert-intervenable; tracker live |
   202	| S2 | DO-5: authors from all introduced commits, authenticated reviewer identity, candidate binding, grant consumption; change `aq-land:396` AND `aq-review-receipt:118,181`; depends on S1 | codex / gemini | negative suite (tag/author mismatch, human-only author, stale head after clean merge, unknown provenance, replayed grant, mid-operation failure); replay over the audited PR sample; schema-2 receipts still verify | live on the next real landing; refusal event in QA and dashboard; branch protection requires the receipt check |
   203	| S1b | Verify and wire `aq-land-runner.service` from agent-work-durability (no second runner unit) and the Dependabot "recreate" request path; retire the two ad-hoc runners; depends on S2 | codex / claude | kill the runner mid-landing and it resumes; one protected landing per reviewed revision; foreign push then a recreate request on a real Dependabot PR | unit enabled (owner rebuild act, exact commands given); landing record observable |
   204	| S4 | A2: availability keyed `(lane, model)` through an availability API; `aq-role-route` and `aq-land` use it; DO-4; if `delegation-task-record` is wanted, its M2B authorization and enum update are explicit scope here; depends on S1 | codex / gemini | one model down leaves its sibling up (replays the Gemini incident); probe-one-other-model rule enforced in code; parity shown and the old cooldown reads retired | live in `aq-role-route`; availability event visible in QA |
   205	| S3 | A1: `config/schemas/model-coordinator-schema.json`, `ResolvedRunPlan` v1 and execution receipt, route-policy module; migrate readers and the hardcoded dicts; DO-1; depends on S4 | codex (local for single-file call-site edits) / claude | a real caller goes through resolved routing and its execution receipt is verified BEFORE old readers are fenced; contract test over all consumer keys | coordinator/switchboard restart is an owner act (exact commands given) |
   206	| S12 | MVP exit audit (mvp-delivery-sop): independent code and runtime review on the exact subject, adversarial pass, re-run of the fact sheets | independent lanes, not the authors | frozen journeys J1-J5 pass on real dependencies | MVP declaration needs its own evidence and an owner grant |
   207	| S5 | aq-update-unified in its frozen order (U0 -> U1 -> U3 -> U2 -> U4 -> U5 -> U6, early U7, U8 deferred); nh behind a flag with the sunset in "Adopt-vs-build"; DO-3 allowances removed at U3/U4; after MVP | codex / gemini; owner acts for sudo and rebuild | that PRD's journeys; the nh flag either cut over or removed within its window | rebuild is an owner act; ledger rows observable |
   208	| S6 | A7: one remediator (provisional, chosen on measured EMBEDDER-STICKY-DEVICE-LOST behaviour), health sample/verdict schema, add `gemini` to the probe schema; DO-6 | codex (local for test scaffold) / claude | one injected failure gives one attempt and one verdict | service restart is an owner act |
   209	| S7 | A4: branch-mutation lock, Gemini and Dependabot paths through `aq-land`; DO-2 bypass removal | codex / gemini | concurrent-mutation test: second writer blocked; branch protection check | live with S1b |
   210	| S11 | A6: memory facade as the only write path; surface registry normative; DO-7 | codex / claude | every writer registered; direct writers only shrink | live on the write path |
   211	| S8 | Loop convergence: one retry budget (A2) across the six loop families, one family per slice, parity test before retiring any loop | local or codex per family / gemini | per-loop parity | per family |
   212	| S9 | single-owner-guards R2/R3/R4 (shim map, duplicate ratchet, zero-net canon, PRD template with the three-line header) and canon parity across the six targets (Rule 16) | codex / gemini | zero-net-lines test; a new PRD missing the header fails | template referenced from Rule 8's SSOT |
   213	| S10 | A8: experience-capture, ONLY after its two open REVISE verdicts are resolved and it is re-reviewed; lesson/proposal schema; loops stop writing lessons directly | per that PRD / independent | that PRD's journeys, real data | per that PRD |
   214
   215	## MVP freeze proposal
   216	MVP = S0, S1, S2, S1b, S4, S3, S12 in that order (the order above). Declared only when frozen journeys pass on real dependencies: J1 a staged non-owner write to another lane's PR branch fails naming `aq-land`; J2 a claude-authored commit under a "gemini" tag (and a human-only-author commit) cannot be reviewed by claude and is refused; J3 a down model does not take down its sibling; J4 a real model-coordinator edit reaches all consumers through the route-policy module and its receipt; J5 a killed landing run resumes. S5-S11 are follow-on slices, not part of the MVP claim.
   217
   218	## Risks
   219	- Big-bang migration: regression-only checks, dated exceptions, one aggregate per slice, parity before retirement.
   220	- Contract churn: ACTIVE schemas only, additive changes, versioned contracts, contract tests.
   221	- Registry drift: eliminated by not creating a second registry.
   222	- Check false positives: documented syntax, fixtures for comments and echo text, exempt-path list in DO-2.
   250	| G1 | P0 | K2 vs A1 routing owner conflict; `ResolvedRunPlan` missing from S3; schema filename mismatch | FIXED: coordinator owns selection and policy interpretation, switchboard executes (K2, A1, past-work map); S3 specifies `ResolvedRunPlan` v1 and the receipt; schema named `model-coordinator-schema.json` per `model-coordinator.json:7` |
   251	| G2 | P0 | Duplicate `decision-ownership.json` registry; withdrawn O1 cited | FIXED: registry, checker and generator withdrawn; guards extend `system-state-authorities.yaml` and its checker; O1 replaced by `entry-point-shims.yaml` (R2); D6 flipped |
   252	| G3 | P0 | Conflicting execution orders (Sequencing, MVP, D9, S1b, tracker) | FIXED: one order in "Execution order", reused in MVP freeze, D9, slice table and `tracker.json`; S1b reuses `aq-land-runner.service`; S12 is the MVP exit gate; tracker synced (D1-D10, K/A ids) |
   253	| G4 | P1 | Stale/inactive contract references, grant expiry, Service Coverage | FIXED: A2 on the active dispatch envelope; `delegation-task-record` INACTIVE and not used unless S4 scopes its authorization; probe schema `gemini` gap goes to S6; A9 enforcement claim corrected; grants expiring 2026-11-26 noted as pre-S1 owner act; every DO registered in `phase0.py` and the dashboard |
   254	| G5 | P1 | Rule 17/18 lanes, self-review, local reviewer seat | FIXED: one author lane and one disjoint reviewer per slice; cheapest-first; local advisory only and never trust-critical; D10 reworded |
   255	| G6 | P1 | DO-1/2/5 specs; S2 must change both receipt sites; fail-closed on human-only author | FIXED: DO table with exempt paths for DO-2, DO-5 as a runtime admission check, DO-1 contract test over all consumer keys; S2 changes `aq-land:396` and `aq-review-receipt:118,181`; unknown provenance is unioned with the declared lane, never empty |
   256	| G7 | P2 | nh flag window and EUPL-1.2 scope | FIXED: flag sunset in "Adopt-vs-build" and S5; licence reading stated in D2 for owner confirmation |
   257	| G8 | P2 | Apply primary-source claim updates | FIXED: claim table rewritten (VERIFIED/REFUTED rows with sources; Gemini-only rows stay UNVERIFIED) |
   258	| G9 | P3 | D8 provisional; do not bundle unrevised experience-capture | FIXED: D8 provisional, final in S6; experience-capture held out of the frozen set and gated at S10 |
   259	| C1 | P1 | One owner per decision (K2/A1; K1 to K2 eligibility; A9 counted; evidence vs authoritative remediation) | FIXED: owner table; K1 publishes availability events consumed by K2; A9 counted; K5 emits proposals, owning context commands |
   260	| C2 | P1 | Independence and approval bound to authenticated identity and admitted candidate; clean-merge path; recovery | FIXED: section "Independence and approval"; the word "authenticated" is claimed only after S2 documents the minting authentication |
   261	| C3 | P1 | DO-1..DO-7 enforceable (reuse registry; protected op, owner, scope, negative fixture, exception identity and deadline, live control; fingerprint+count; fail on uncovered scope; maintenance expiry) | FIXED: shared guard rules plus the seven-row DO table |
   262	| C4 | P1 | Freeze dependencies and live acceptance per slice; lanes cheapest-first; no new service | FIXED: dependencies and measurable exits per slice; real-caller receipt check in S3; S4 proves parity and retires the old reads; no new daemon, evidence reducer hosted in an existing process |
   263	| C5 | P2 | Keep current components for the MVP; defer LangGraph; nh only as an `aq-update` detail; shadow comparison and fencing for later replacements | FIXED: MVP stance paragraph, candidate table, replacement rules |
   264	| C-claims | n/a | Codex claim-verification results (five contexts verified; Anthropic claim unsupported; blanket OAuth denial refuted; CVEs scoped by package) | APPLIED to the claim table |
   265	| Gemini scope note | info | the review prompt truncated at A2 (lines 65-247 read directly) | NOTED: no change |

 succeeded in 0ms:
    15	## Numbered findings
    16
    17	1. **P1 — Freeze one owner per decision.** Keep the five-context map. K2 assigns routing and the resolved plan to the coordinator, while A1 names the switchboard and JSON as owner. Give the coordinator route selection and policy interpretation, and give the switchboard execution within the accepted plan and its receipt. Specify how K1 provides per-model eligibility to K2. In K3, assign operator grants to a mandatory owner within the eight aggregates, or explicitly count A9. Keep K5 evidence and proposals separate from authoritative remediation commands issued by the affected context.
    18	2. **P1 — Bind independence and approval to the admitted candidate.** Git author metadata and a lane label are self-asserted. An exact-commit receipt proves independence only when an authenticated reviewer identity is checked against trusted author or mutator provenance covering all introduced changes. Unknown provenance requires adjudication or denial. Bind the receipt to the admitted candidate and re-review changes to it, including the current clean-merge path unless a defined equivalence check covers the new candidate. Consume a separately scoped, expiring grant with replay protection and define recovery when admission fails mid-operation.
    19	3. **P1 — Make DO-1–DO-7 enforceable before freezing them.** Reuse the state-authorities checker or validate a stable decision-ID cross-reference so the two registries cannot drift. For each check name the protected operation, owner, detection scope, negative fixture, exception identity and deadline, and live control. DO-1 fences reads and needs a contract test for the resolved decision. Give baseline bypasses a rule ID, path, operation fingerprint and occurrence count so copied violations in the same file fail. Fail on uncovered enforcement scope. Track exception expiry in scheduled maintenance. Pair tier0 with runtime or branch controls wherever external actors can write.
    20	4. **P1 — Freeze dependencies and live acceptance per slice.** Freeze contracts and journeys in S0, establish the existing-writer baseline and first wired checks in S1, and give S1b a named dependency and measurable exit. Make S2's trust gate live before any slice relies on it. In S3, send a real caller through resolved routing and verify its execution receipt before fencing old writers. Make S4 prove parity and retire the superseded authority. Where the supplied excerpt leaves the actual order or lane assignment unknown, record it before freezing. Use the cheapest measured eligible lane for each slice, starting with local for bounded inventory and fixtures and escalating to Codex when capability requires it. Assign binding review to an independent eligible lane and respect the current local restriction for trust-critical work. Require real end-to-end evidence for normal operation, retries, and denial, with live QA, dashboard state, operator intervention and PM tracking or a dated deferral. The visible design specifies no new service. Host the evidence reducer in an existing process and treat a new daemon or state store as a scope decision.
    21	5. **P2 — Keep current components for this MVP.** Keep K1 and K5 on the existing coordinator and evidence/memory paths, K2 on the coordinator and switchboard, K3 on existing trust and admission paths, and K4 on evaluated Nix and `aq-update`. Defer LangGraph core until replay requirements establish a gap, and consider `nh` only as a low-level `aq-update` implementation detail. OpenClaw and LiteLLM lack demonstrated boundary and containment parity for this MVP. Deploy-rs and Colmena need a fleet requirement, and devenv needs a concrete gap in the existing development environment. For any later replacement, permit read-only shadow comparison, reconcile state, fence the incumbent writer before cutover, and prove the reverse handoff for rollback. Only one writer may hold authority at a time.
    22
    23	Disposition: REVISE

 succeeded in 0ms:
    52
    53	---
    54
    55	## Numbered Findings
    56
    57	1. **[P0] Reconcile `K2` vs. `A1` routing owner and `ResolvedRunPlan` scope (`DESIGN.md:53,62,75,153-155,201`).**
    58	   - `K2` and owner-adjudicated [system-state-authorities.yaml:301](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/system-state-authorities.yaml#L301) give routing decisions + `ResolvedRunPlan` to `coordinator` and generation-only to `switchboard`, while `A1` and Past-work mapping still assign routing ownership to `switchboard` and demote `coordinator` to a consumer. `S3` also omits `ResolvedRunPlan` (contradicting `:62`) and uses `model-coordinator.schema.json` (dot) against [config/model-coordinator.json:7](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/model-coordinator.json#L7)'s `model-coordinator-schema.json` (hyphen).
    59	   - **Required fix:** Update `A1`, Past-work mapping, and `S3` so `coordinator` owns routing/`ResolvedRunPlan` and `switchboard` owns generation; either add `ResolvedRunPlan` to `S3` or explicitly defer it; align the schema filename with `model-coordinator.json:7`.
    60
    61	2. **[P0] Eliminate the duplicate `decision-ownership.json` registry and withdrawn `O1` citation (`DESIGN.md:87-95,198,233`).**
    62	   - Creating `config/decision-ownership.json`, `check-decision-ownership.py`, and a cross-check generator while leaving `DO-3` in `check-state-authorities.py` creates a second governance control plane and contradicts frozen [single-owner-guards-20261119/DESIGN.md:128,132,186](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/single-owner-guards/.agents/plans/single-owner-guards-20261119/DESIGN.md#L128-L186) (which explicitly withdrew `O1` and forbade a new registry).
    63	   - **Required fix:** Flip `D6`'s default to extend [system-state-authorities.yaml](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/system-state-authorities.yaml) (`OBJECT_CEILING = 128`) and its single `check-state-authorities.py --staged-regressions` checker (adding an optional rule/scope discriminator if needed for read/decision guards like `DO-1`/`DO-4`/`DO-6`). Replace the withdrawn `O1` reference with `config/entry-point-shims.yaml` (`R2`).
    64
    65	3. **[P0] Resolve conflicting execution orders across §Sequencing, §MVP freeze, `D9`, `S1b`, and `tracker.json` (`DESIGN.md:191,199,210,213,236`; `tracker.json:19-32`).**
    66	   - §Sequencing runs `S5` (`aq-update-unified`) right after `S1`, while §MVP freeze and `D9` defer `S5` past MVP and past the feature freeze; `S1b` re-specifies a durable land runner already designed in `agent-work-durability-20261119`; `tracker.json` drifts on `D1`–`D8`, `C1`–`C8`, and `S12` phase.
    67	   - **Required fix:** Unify on one explicit sequence (clearly stating whether `S5` is before or after `S1b`–`S4` under the feature freeze), scope `S1b` to verify/wire `agent-work-durability`'s `aq-land-runner.service` + Dependabot `@dependabot recreate` path, move `S12` into the MVP exit gate (or explicitly exclude it from MVP declaration per `mvp-delivery-sop`), and sync `tracker.json` (`D1`–`D10`, `K1`–`K5`/`A1`–`A8`).
    68
    69	4. **[P1] Fix dormant/stale contract references and Service Coverage / expiry risks (`DESIGN.md:76,81,83,202`).**
    70	   - `delegation-task-record.schema.json` is explicitly `INACTIVE`/unauthorized and omits `gemini`; `qa-provider-probe-contract.schema.json:13` omits `gemini`; `capability-lease.schema.json:5` is report-only; all 27 grants in [lane-eligibility-registry.json](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/lane-eligibility-registry.json) expire `2026-11-26`.
    71	   - **Required fix:** Base `A2` on active [agent-dispatch-envelope.schema.json](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/schemas/agent-dispatch-envelope.schema.json#L17) (which includes `gemini`) or explicitly gate M2B authorization + enum update in `S4`; add `gemini` to `qa-provider-probe-contract.schema.json` in `S6`; correct `A9`'s enforcement claim; note `lane-eligibility-registry.json` renewal before `2026-11-26`; and map `S1`–`S4` checks to existing `phase0.py` QA + dashboard surfaces (Service Coverage Contract).
    72
    73	5. **[P1] Fix Rule 17/18 lane assignment, self-review, and eligibility conflicts (`DESIGN.md:197-210,237`).**
    74	   - `S1` risks Claude self-review; `S2` uses Sonnet for tests alongside Codex (cost-order breach + taints both lanes as authors); `S8` skips Codex/local; `S9` assigns two authors and no reviewer; `S3`/`S5`–`S11` omit reviewers; `D10` assigns `local` a `reviewer` catch-up seat despite `local` lacking `reviewer` eligibility.
    75	   - **Required fix:** Assign one cheapest-eligible author lane per slice (Codex/local first, explicit rationale if Sonnet) plus an explicit disjoint reviewer lane; classify `local` catch-up as `architect`/advisory, not `reviewer`.
    76
    77	6. **[P1] Tighten `DO-1`, `DO-2`, `DO-5`, and `S2` commit-author derivation specs (`DESIGN.md:75-78,91-94,200`).**
    78	   - `DO-5` has no check definition (receipt-minting ownership is already in `single-owner-guards` `R1`; review independence is a runtime/CI admission check in `aq-review-receipt` + `aq-land`).
    79	   - `DO-2` must allow normal topic-branch pushes and `aq-review-receipt`'s `review-receipts` push.
    80	   - `S2` must update **both** `aq-land:396` and `aq-review-receipt:118,181`, preserve backward-compatible verification for existing schema-2 receipts, and fail closed when commits lack lane-identifiable trailers (e.g., git author = human owner `hyperd` -> union with declared `--author-lane`, never empty-set pass).
    81	   - `DO-1` alone will not stop hardcoded model dicts like [model_tiering.py:38-49](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/scripts/ai/lib/model_tiering.py#L38-L49) or [aq-role-route:84-105](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/scripts/ai/aq-role-route#L84-L105) — require the contract test to verify all consumer model/lane keys against `model-coordinator.json`.
    82
    83	7. **[P2] Bound the `nh` behind-a-flag window and clarify EUPL-1.2 scope (`DESIGN.md:107,203,229`).**
    84	   - Add an explicit sunset/removal criterion for the `nh` spike flag in `S5` (either cut over and retire raw `nixos-rebuild`/`home-manager switch` calls inside `aq-update` or remove the flag) to uphold "replace, never run both" and Rule 23. Note in `D2` that invoking an unmodified `nh` binary from nixpkgs differs legally from linking/modifying EUPL-1.2 code.
    85
    86	8. **[P2] Apply the primary-source claim-verification updates above (`DESIGN.md:18,31,115-130`).**
    87	   - Upgrade the `SPLIT_BRAIN` row to `VERIFIED`, refute the `model_tiering.py` read claim, fix the stale `switchboard.py` path, and keep all Gemini-originated external CVE/OAuth/version rows `UNVERIFIED` until Codex/Claude checks primary upstream sources.
    88
    89	9. **[P3] Keep `D8` provisional and do not bundle unrevised `experience-capture` as frozen in `S1` (`DESIGN.md:198,235`).**
    90	   - Mark `D8`'s default remediator provisional pending `S6` measurement. Since `experience-capture-20261119` carries two open `REVISE` verdicts ([COORDINATION.md:26](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/outputs/external-review-20261122/COORDINATION.md#L26)), either land it explicitly tagged `DRAFT (REVISE open)` in `S1` or defer landing its PRD until revised ahead of `S10`.
    91
    92	---
    93
    94	Reviewer: `Simurg@gemini/Gemini 4`
    95	Disposition: `REVISE`

exec
/run/current-system/sw/bin/zsh -lc "/nix/store/h8vcimxg336f76b8wi1gbdk0sriiqbk9-lean-ctx-3.12.6/bin/lean-ctx -c 'rg -n '\\''def |report|enforc|verify|diagnostic'\\'' scripts/ai/aq-lease scripts/ai/aq-capability-shadow | head -55'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8
exec
/run/current-system/sw/bin/zsh -lc "/nix/store/h8vcimxg336f76b8wi1gbdk0sriiqbk9-lean-ctx-3.12.6/bin/lean-ctx -c 'rg -n '\\''aq-lease.*(gate|verify|check)|AQ_.*LEASE'\\'' .github/workflows nix/modules scripts/ai | head -24'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8
 succeeded in 494ms:
scripts/ai/aq-capability-shadow:44:def _load_registry(path: Path) -> dict[str, Any]:
scripts/ai/aq-capability-shadow:52:def _candidate_by_id(registry: dict[str, Any], candidate_id: str) -> dict[str, Any]:
scripts/ai/aq-capability-shadow:59:def _normalize_audit_reports(data: Any) -> list[dict[str, Any]]:
scripts/ai/aq-capability-shadow:61:    (`{"version":..,"reports":[...]}`), a single report dict, or a bare
scripts/ai/aq-capability-shadow:62:    list of report dicts."""
scripts/ai/aq-capability-shadow:63:    if isinstance(data, dict) and isinstance(data.get("reports"), list):
scripts/ai/aq-capability-shadow:64:        return data["reports"]
scripts/ai/aq-capability-shadow:69:    raise ValueError("--audit-json did not contain a recognizable audit report shape")
scripts/ai/aq-capability-shadow:72:def _audit_via_subprocess(registry_path: Path, candidate_id: str) -> dict[str, Any]:
scripts/ai/aq-capability-shadow:93:    reports = _normalize_audit_reports(payload)
scripts/ai/aq-capability-shadow:94:    if not reports:
scripts/ai/aq-capability-shadow:95:        raise RuntimeError(f"aq-capability-intake returned no report for {candidate_id}")
scripts/ai/aq-capability-shadow:96:    return reports[0]
scripts/ai/aq-capability-shadow:99:def _collect_pairs(args: argparse.Namespace) -> list[tuple[dict[str, Any], dict[str, Any]]]:
scripts/ai/aq-capability-shadow:106:        reports = _normalize_audit_reports(data)
scripts/ai/aq-capability-shadow:108:            reports = [r for r in reports if r.get("id") == args.candidate]
scripts/ai/aq-capability-shadow:109:            if not reports:
scripts/ai/aq-capability-shadow:112:        for report in reports:
scripts/ai/aq-capability-shadow:113:            candidate_id = report.get("id")
scripts/ai/aq-capability-shadow:115:            pairs.append((report, candidate))
scripts/ai/aq-capability-shadow:131:def cmd_run(args: argparse.Namespace) -> int:
scripts/ai/aq-capability-shadow:161:    # Always exit 0 — this is a SHADOW observer, never an enforcement gate.
scripts/ai/aq-capability-shadow:166:def cmd_report(args: argparse.Namespace) -> int:
scripts/ai/aq-capability-shadow:225:def build_parser() -> argparse.ArgumentParser:
scripts/ai/aq-capability-shadow:229:    run_parser = sub.add_parser("run", help="Produce shadow issuance records (report-only)")
scripts/ai/aq-capability-shadow:243:    report_parser = sub.add_parser("report", help="Summarize the shadow log (pure read)")
scripts/ai/aq-capability-shadow:244:    report_parser.add_argument(
scripts/ai/aq-capability-shadow:247:    report_parser.add_argument("--json", action="store_true", help="Emit JSON")
scripts/ai/aq-capability-shadow:248:    report_parser.set_defaults(func=cmd_report)
scripts/ai/aq-capability-shadow:253:def main(argv: list[str] | None = None) -> int:
scripts/ai/aq-lease:2:"""aq-lease — CapabilityLease CLI (Foundation C0, report-only, zero enforcement).
scripts/ai/aq-lease:4:Subcommands: new, verify, inspect, attenuate. Read-only w.r.t. the system —
scripts/ai/aq-lease:33:    verify as lease_verify,
scripts/ai/aq-lease:37:def _read_spec(path: str) -> dict[str, Any]:
scripts/ai/aq-lease:43:def _load_lease(path: str) -> dict[str, Any]:
scripts/ai/aq-lease:47:def _resolve_key(explicit_path: str | None) -> tuple[bytes, bool]:
scripts/ai/aq-lease:56:def _maybe_banner(is_dev: bool) -> None:
scripts/ai/aq-lease:61:def _emit(obj: Any, as_json: bool, out: str | None) -> None:
scripts/ai/aq-lease:73:def cmd_new(args: argparse.Namespace) -> int:
scripts/ai/aq-lease:86:def cmd_verify(args: argparse.Namespace) -> int:
scripts/ai/aq-lease:90:    verdict = lease_verify(data, key, current_epoch=args.current_epoch)
scripts/ai/aq-lease:98:def cmd_inspect(args: argparse.Namespace) -> int:
scripts/ai/aq-lease:100:    report = {
scripts/ai/aq-lease:113:        report["epoch_stale_vs_current"] = epoch_stale(data, args.current_epoch)
scripts/ai/aq-lease:115:        print(json.dumps(report, indent=2, sort_keys=True))
scripts/ai/aq-lease:117:        for k, v in report.items():
scripts/ai/aq-lease:122:def cmd_attenuate(args: argparse.Namespace) -> int:
scripts/ai/aq-lease:136:def build_parser() -> argparse.ArgumentParser:
scripts/ai/aq-lease:139:        description="CapabilityLease CLI (report-only, C0 — no enforcement).",
scripts/ai/aq-lease:150:    p_verify = sub.add_parser("verify", help="typed verdict for a lease file")
scripts/ai/aq-lease:151:    p_verify.add_argument("lease_file")
scripts/ai/aq-lease:152:    p_verify.add_argument("--key", help="path to signing key file")
scripts/ai/aq-lease:153:    p_verify.add_argument("--current-epoch", type=int, default=None)
scripts/ai/aq-lease:154:    p_verify.add_argument("--json", action="store_true")
scripts/ai/aq-lease:155:    p_verify.set_defaults(func=cmd_verify)

 succeeded in 503ms:
scripts/ai/lib/lease_signing_authority.py:47:DEFAULT_MANIFEST_PATH = os.environ.get("AQ_LEASE_SIGNING_MANIFEST_PATH", "").strip() or os.path.join(
scripts/ai/lib/lease_signing_authority.py:51:SIGNER_KEY_PATH_ENV = "AQ_LEASE_SIGNING_KEY_PATH"
scripts/ai/lib/lease_signing_authority.py:52:SIGNER_KEY_ID_ENV = "AQ_LEASE_SIGNING_KEY_ID"
scripts/ai/lib/lease_signing_authority.py:282:    _client_group = os.environ.get("AQ_LEASE_SIGNING_CLIENT_GROUP", "").strip()
scripts/ai/lib/lease_signing_authority.py:318:        _sp = os.environ.get("AQ_LEASE_SIGNING_SOCKET_PATH", "").strip()
scripts/ai/lib/scheduler_context_transport.py:260:    lease_keys_path = os.environ.get("AQ_SCHEDULER_CONTEXT_LEASE_KEYS_PATH", "").strip()
scripts/ai/lib/capability_lease.py:15:extracted OAuth credential). Resolved from `AQ_LEASE_SIGNING_KEY` (a path)
scripts/ai/lib/capability_lease.py:59:ENV_KEY_PATH: str = "AQ_LEASE_SIGNING_KEY"
scripts/ai/lib/capability_lease.py:199:    Order: `AQ_LEASE_SIGNING_KEY` env (path to a key file) → documented
nix/modules/services/switchboard.nix:468:          "AQ_LEASE_SIGNING_SOCKET_PATH=${cfg.aiStack.leaseSigningAuthority.socketPath}"
nix/modules/services/lease-signing-authority.nix:108:          "AQ_LEASE_SIGNING_SOCKET_PATH=${cfg.socketPath}"
nix/modules/services/lease-signing-authority.nix:109:          "AQ_LEASE_SIGNING_CLIENT_GROUP=aq-lease-signing-clients"
nix/modules/services/lease-signing-authority.nix:110:          "AQ_LEASE_SIGNING_KEY_PATH=${cfg.keyPath}"
nix/modules/services/lease-signing-authority.nix:111:          "AQ_LEASE_SIGNING_KEY_ID=${cfg.keyId}"
nix/modules/services/lease-signing-authority.nix:112:          "AQ_LEASE_SIGNING_MANIFEST_PATH=${repoPath}/config/first-party-tools.json"
nix/modules/services/c2-scheduler-context-issuer.nix:154:          "AQ_SCHEDULER_CONTEXT_LEASE_KEYS_PATH=${cfg.leaseKeysPath}"

hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
web search:
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/run/current-system/sw/bin/zsh -lc "nl -ba '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/tracker.json' | sed -n '18,34p'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8
exec
/run/current-system/sw/bin/zsh -lc "nl -ba '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md' | sed -n '75,109p;129,150p;181,193p'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8
 succeeded in 0ms:
    18	  "items": [
    19	    {"id": "S0", "name": "Freeze PRD, verify open claims, owner decisions D1-D10", "phase": "mvp", "kind": "milestone", "goal": "PLAN_READY after review r1 revisions; local Qwen advisory review pending", "validation_goal": "PLAN_READY recorded", "deps": [], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS0\\b"]}, "pct_hint": 0},
    20	    {"id": "S1", "name": "Guards on the existing registry (DO-2, DO-3) + baseline", "phase": "mvp", "kind": "slice", "goal": "single-owner-guards R1 on check-state-authorities.py; occurrence baseline; external-review disposition", "validation_goal": "Positive, negative and adversarial fixtures; today's tree passes", "deps": ["S0"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS1\\b"]}, "pct_hint": 0},
    21	    {"id": "S2", "name": "Derived, authenticated reviewer independence (DO-5)", "phase": "mvp", "kind": "slice", "goal": "Authors from all introduced commits, reviewer identity and candidate binding, grant consumption; both aq-land and aq-review-receipt", "validation_goal": "Negative suite incl. human-only author, stale head, replayed grant", "deps": ["S1"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS2\\b"]}, "pct_hint": 0},
    22	    {"id": "S1b", "name": "Durable land runner via aq-land-runner.service", "phase": "mvp", "kind": "slice", "goal": "Verify and wire the agent-work-durability runner; Dependabot recreate path; retire ad-hoc runners", "validation_goal": "Kill-and-resume on a real landing", "deps": ["S2"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS1b\\b"]}, "pct_hint": 0},
    23	    {"id": "S4", "name": "Per-model availability API (A2, DO-4)", "phase": "mvp", "kind": "slice", "goal": "Availability keyed (lane, model); retire cooldown-file reads", "validation_goal": "One model down leaves its sibling up", "deps": ["S1"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS4\\b"]}, "pct_hint": 0},
    24	    {"id": "S3", "name": "Routing owner: schema, ResolvedRunPlan, route-policy module (A1, DO-1)", "phase": "mvp", "kind": "slice", "goal": "Coordinator owns selection; switchboard executes; migrate readers and hardcoded dicts", "validation_goal": "Real caller verified via execution receipt before fencing old readers", "deps": ["S4"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS3\\b"]}, "pct_hint": 0},
    25	    {"id": "S12", "name": "MVP exit audit", "phase": "mvp", "kind": "milestone", "goal": "Independent code and runtime review, adversarial pass, fact-sheet re-run", "validation_goal": "Journeys J1-J5 on real dependencies", "deps": ["S1", "S2", "S1b", "S4", "S3"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS12\\b"]}, "pct_hint": 0},
    26	    {"id": "S5", "name": "aq-update-unified + bounded nh spike (A5, DO-3 allowances)", "phase": "followon", "kind": "slice", "goal": "One deploy front door; nh flag with a sunset", "validation_goal": "aq-update-unified journeys; flag cut over or removed in its window", "deps": ["S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS5\\b"]}, "pct_hint": 0},
    27	    {"id": "S6", "name": "One remediator (provisional) + health schema (A7, DO-6)", "phase": "followon", "kind": "slice", "goal": "Single remediation owner chosen by measurement; add gemini to the probe schema", "validation_goal": "One failure, one attempt", "deps": ["S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS6\\b"]}, "pct_hint": 0},
    28	    {"id": "S7", "name": "Branch-mutation lock; all PR writers via aq-land", "phase": "followon", "kind": "slice", "goal": "Remove DO-2 bypasses for Gemini and Dependabot paths", "validation_goal": "Concurrent-mutation test", "deps": ["S1b", "S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS7\\b"]}, "pct_hint": 0},
    29	    {"id": "S11", "name": "Memory facade + DO-7 (A6)", "phase": "followon", "kind": "slice", "goal": "One memory write path", "validation_goal": "Every writer in the surface registry", "deps": ["S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS11\\b"]}, "pct_hint": 0},
    30	    {"id": "S8", "name": "Loop retry-budget convergence", "phase": "followon", "kind": "slice", "goal": "One retry budget for six loop families", "validation_goal": "Per-loop parity tests", "deps": ["S4", "S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS8\\b"]}, "pct_hint": 0},
    31	    {"id": "S9", "name": "Shim map, duplicate ratchet, canon zero-net, PRD three-line header", "phase": "followon", "kind": "slice", "goal": "single-owner-guards R2-R4", "validation_goal": "Zero-net-lines test; new PRD missing the header fails", "deps": ["S1"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS9\\b"]}, "pct_hint": 0},
    32	    {"id": "S10", "name": "Experience capture (A8), after its REVISE verdicts are resolved", "phase": "followon", "kind": "slice", "goal": "Land experience-capture only once revised and re-reviewed", "validation_goal": "That PRD's journeys on real data", "deps": ["S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS10\\b"]}, "pct_hint": 0}
    33	  ],
    34	  "issues": [

 succeeded in 0ms:
    75
    76	Loops (ralph-wiggum, `aq-loop`, `aq-agent-loop`, autonomous-improvement, `aq-collab-round`) are consumers of A2/A3/A4, not a context; their retry policies converge on A2's budget (S8).
    77
    78	### Single-owner enforcement: extend the existing registry, no second one
    79	Withdrawn from rev 2: `config/decision-ownership.json`, `check-decision-ownership.py` and the cross-check generator. Reason (Gemini P0-2, Codex P1-3): they would duplicate `config/system-state-authorities.yaml` (10 rows, ceiling 128) and contradict single-owner-guards, which forbids a new registry. The withdrawn O1 reference (capability-catalog `concern/role/shim_of`) is also dropped: entry-point shims live in `config/entry-point-shims.yaml` (single-owner-guards R2).
    80
    81	Mechanism (S1): `check-state-authorities.py --staged-regressions` (single-owner-guards R1 mode) is extended, with additive optional schema fields in `config/schemas/system-state-authorities.schema.json` (the same precedent as single-owner-guards Revision 3), by a per-row `guards[]` list: `{id, protected_operation, detection_scope, negative_fixture, approved_bypasses[{rule_id, path, operation_fingerprint, occurrence_count, deadline, reason}], live_control}`. A decision that has no state row gets a row (the ceiling allows it), not a new file. Each guard row references a stable decision id (`DO-n` below) so a PRD can cite it. Rules common to all guards:
    82	- Baseline bypasses are keyed by rule id, path, normalized operation fingerprint and occurrence count; a copied violation in the same file is a NEW occurrence and fails.
    83	- The baseline is read from `origin/main`, not the working copy; growth requires a recorded reason.
    84	- Incomplete scans and files outside `detection_scope` fail closed (uncovered enforcement scope fails).
    85	- Bypass deadlines are tracked: WARN in `--pre-commit`, HARD in scheduled `--maintenance` (Rule 19 time rule).
    86	- tier0 is paired with a runtime or branch control wherever an external actor can write (see `live_control`).
    87	- Dynamic command strings (`$cmd`, `eval`) are out of static scope and are covered by the `live_control`, never silently passed.
    88	- Service Coverage: every guard is registered in the existing QA `phase0.py` surface and shows on the dashboard; no new reporter.
    89	- Rollback is a PR revert (tier0 has no kill switch).
    90
    91	| Id | Protected operation | Owner | Detection scope | Negative test | Baseline and deadline (before freeze) | Live control |
    92	|---|---|---|---|---|---|---|
    93	| DO-1 | Reading `config/model-coordinator.json` or hardcoding model/lane keys that duplicate it | coordinator route-policy module (K2) | opens of that path and literal model-key dicts in `scripts/**`, `ai-stack/**`; contract test checks every consumer's model and lane keys against the config (this also catches the `model_tiering.py` and `aq-role-route` dicts) | new direct open fails; a dict key absent from the config fails | S3 inventory lists current opens (separated from references) and hardcoded dicts as bypasses; deadline = S3 exit | route-resolved event carries the plan id; caller receipt verified in S3 |
    94	| DO-2 | Merge to protected branches; update-branch, rebase or force-push of a branch the pusher does not own | `aq-land` (admission); authors keep their own topic branches | `git push` of non-owned branches, `git push` to protected refs, `gh pr merge`, `gh pr update-branch`, "@dependabot" rebase requests; EXEMPT: author topic-branch pushes and `aq-review-receipt`'s `review-receipts` orphan-branch push (`aq-review-receipt:262`) | a second writer to another lane's PR branch fails; an exempt push in a renamed alias is still classified by identity | current ad-hoc runners and Gemini/Dependabot paths as bypasses; deadline = S7 exit | GitHub branch protection (required receipt check) plus the `aq-land` branch-mutation lock |
    95	| DO-3 | `nixos-rebuild switch|boot|test|dry-build`, `home-manager switch`, `nix flake update` | `aq-update` | single-owner-guards R1 signatures (sudo, absolute path, continuation) | new alias or script invoking them fails | `nrs`, `nrb`, `nrd`, `nrs-force`, `hms`, `system-update-full.sh`, `aq-deploy-current` by exact identity; deadline = aq-update-unified U3/U4 (S5) | aq-update ledger rows |
    96	| DO-4 | Reading wrapper cooldown or availability files directly | A2 availability API | reads of the cooldown directory in `scripts/**`, `ai-stack/**` | direct read fails; contract test: one model down leaves its sibling up | current wrapper readers; deadline = S4 exit | availability event observable; probe-one-other-model rule enforced in `aq-role-route` |
    97	| DO-5 | Admitting a change without an independent, bound review | `aq-review-receipt` (verdict) + `aq-land` (admission) | RUNTIME admission check (fail-closed), plus tier0 fixtures for the check's logic; not a static grep | tag says gemini but claude wrote the commits; human-only author with no lane trailer; stale head after a clean merge; unknown provenance: all refused | none: new, fail-closed from day one; legacy schema-2 receipts remain verifiable | `aq-land` refusal event in QA and dashboard; branch protection requires the receipt check |
    98	| DO-6 | Executing a remediation action | the designated remediator (provisional, D8) | service restarts and fix-pipeline invocations outside it | a second component executing a remediation fails; one injected failure yields one attempt | four current remediators as bypasses; deadline = S6 exit | remediation request/attempt events |
    99	| DO-7 | Writing Qdrant/AIDB outside the memory facade | MemoryBroker facade (A6) | direct client constructors and HTTP writes | a new direct client fails | current direct writers counted; ratchet only shrinks; deadline = S11 exit | surface-registry check |
   100
   101	### Independence and approval (bound to identity and candidate)
   102	Git author metadata and the `Author-lane` tag are self-asserted, so they are never sufficient. The admission rule (S2, DO-5):
   103	1. **Author set** = union of the declared `Author-lane`, lanes named in `Co-Authored-By` trailers, and commit author identities across ALL commits introduced since the merge base. A commit whose provenance cannot be attributed to a lane (for example a human-only git author with no lane trailer) is treated as unknown: it is unioned with the declared lane, never counted as an empty set, and an unknown set needs adjudication or is denied.
   104	2. **Reviewer identity** is authenticated: the receipt is minted by `aq-review-receipt` under the reviewer lane's own session and bound to the exact head SHA and tree of the admitted candidate (S2 documents exactly what authenticates the minting step before the check is called enforced; until then the claim is "bound", not "authenticated").
   105	3. **Independence holds** only if the authenticated reviewer lane is not in the author set. A change to the candidate after review, including the clean-merge path that today accepts an earlier head, requires re-review unless a defined equivalence check (identical tree) covers the new candidate.
   106	4. **Approval** is a separately scoped, expiring operator grant consumed once with replay protection; if admission fails mid-operation the grant is not consumed until the admission commit succeeds (idempotency key), and the recovery path re-runs admission without a new grant.
   107	5. S2 changes BOTH `aq-land:396` and `aq-review-receipt:118,181`.
   108
   109	### Adopt-vs-build
   129	| Claim | Status | Source |
   130	|---|---|---|
   131	| Ten of ten ledger rows `SPLIT_BRAIN`, all `ADJUDICATED`, all resolution deadlines expired 2026-10-09 | VERIFIED | `config/system-state-authorities.yaml` (Gemini r1; Codex confirmed all ten ids map once) |
   132	| `aq-land:396-403` compares the declared `Author-lane`; the same check at `aq-review-receipt:118,181`; clean-merge path accepts an earlier head (`aq-land:386-413`) | VERIFIED | primary files (Gemini and Codex r1) |
   133	| `lib/model_tiering.py` reads `config/model-coordinator.json` | REFUTED | `model_tiering.py:28,38-49` defines the constant unused and hardcodes model keys (Gemini r1) |
   134	| Switchboard profile catalog at `switchboard.py:461` | VERIFIED, path corrected | `ai-stack/switchboard/switchboard.py:461`; the ledger row still cites a stale `ai-stack/mcp-servers/...` path (S1 fixes it) |
   135	| No model-coordinator schema exists | VERIFIED, with naming catch | `model-coordinator.json:7` references `./schemas/model-coordinator-schema.json` (hyphen), which does not exist |
   136	| Capability catalog `concern/role/shim_of` (O1) is the entry-point registry | REFUTED | single-owner-guards withdrew O1; R2 uses `config/entry-point-shims.yaml` |
   137	| `delegation-task-record.schema.json` is an active contract | REFUTED | schema marks itself INACTIVE (M2B not authorized); enum omits `gemini` |
   138	| `capability-lease.schema.json` is enforced piecemeal | REFUTED (overstated) | report-only; no evaluator consumes it |
   139	| `qa-provider-probe-contract.schema.json` covers all lanes | REFUTED | `:13` omits `gemini` |
   140	| OpenClaw or LiteLLM cannot use Claude/Codex subscription workflows (blanket) | REFUTED as a blanket claim; eligibility for THIS harness UNVERIFIED | upstream docs (Codex r1): OpenClaw documents Claude CLI and multiple auth modes; LiteLLM documents Claude Code subscription support and Codex support from 1.109.0. Whether provider terms, headless configuration and containment fit this harness is untested |
   141	| Anthropic blocks consumer Claude OAuth in OpenClaw | UNVERIFIED, contested | Gemini says banned; no primary Anthropic terms source cited yet |
   142	| LiteLLM compromised release | VERIFIED for 1.107.0 on PyPI (advisory record); Docker details UNVERIFIED | GHSA-92x9-889m-jgmw (Codex r1) |
   143	| OpenClaw CVE-2026-25253 and CVE-2026-62201 | VERIFIED as public records; exact candidate pins UNVERIFIED | NVD and CISA bulletin (Codex r1) |
   144	| LangGraph CVE-2026-55235 and -55236 concern `langgraph-api`; core has no intrinsic provider-key requirement | VERIFIED scoped by package; checkpoint advisories (e.g. CVE-2026-71433) evaluated only if a checkpointer is chosen | cve.org records; LangGraph Graph API docs (Codex r1) |
   145	| nh v4.5.0, EUPL-1.2, no CVEs; deploy-rs v1.0.0; colmena v0.5.0; devenv v2.4.0; 90-day commit counts; nixpkgs versions | UNVERIFIED (Gemini search snippets) | stays so until a non-Gemini lane checks the upstream sources; absence-of-CVE claims are never VERIFIED by absence |
   146	| Parity of any candidate with session-only CLIs, no stored API keys, AppArmor + bubblewrap, independent reviewer lanes, declarative activation and llama.cpp on 4 GB / 27 GB | UNVERIFIED (untested) | reason every adoption is a bounded spike |
   147	| Backlog incident ids (five) | UNVERIFIED | not in the tree; S1 checks the live backlog |
   148
   149	### Fold-ins (no duplicate plans)
   150
   181	- One Markdown disposition per external review at `docs/architecture/external-reviews/YYYY-MM-DD-<slug>.md`, reached from `aq-collab-round`: reviewer wording and provenance, strongest version of the argument, evidence and what would change the conclusion, claim status, owner ACCEPT/REJECT/DEFER with a falsifiable re-evaluation trigger, dated follow-through link. Created with S1 (no docs-only PRs).
   182	- Accepted findings link to a ledger row; the cutover retires the writer, revokes its access and removes its dated allowance in the same change.
   183	- New PRDs carry a three-line header (checked by the existing PRD/tracker gate, new PRDs only): (1) bounded context K-n and single decision owner; (2) aggregate/store and versioned contract; (3) build-vs-adopt check (why no maintained nixpkgs/OSS component fits, or the bounded spike condition). It is added to `.agent/templates/PRD.md` (created by single-owner-guards R4).
   184	- If the Markdown plus round link proves insufficient, the gap is logged and this clause revisited, not pre-empted.
   185
   186	## Execution order (one order, used everywhere)
   187	Start after the PR queue clears (W2-W4), the W9 rebuild completes and lane grants are renewed (expire 2026-11-26); capture the post-rebuild boot id and live baseline first. Under the system-integrity-recovery feature freeze only integrity work proceeds:
   188
   189	S0 (freeze) -> S1 -> S2 -> S1b -> S4 -> S3 -> S12 (MVP exit audit)  =  MVP.
   190	Then, after the freeze exits: S5 -> S6 -> S7 -> S11 -> S8 -> S9 and S10 (S10 only after experience-capture's REVISE verdicts are resolved; S9 may run earlier as cheap guards-only work if the owner asks).
   191
   192	Reasoning: the incidents of 2026-11-19..22 are in review, landing, availability and routing, not deploy; aq-update-unified is already frozen, has its own order (`U0 -> U1 -> U3 -> U2 -> U4 -> U5 -> U6`, early U7 gate, U8 deferred) and is not needed by the MVP guards. Codex's note listed aq-update-unified second; this PRD deliberately places it after the MVP because of the feature freeze, and D9 asks the owner to confirm or reorder. S2 precedes S1b so the trust gate is live before the runner relies on it; S4 precedes S3 because K2 consumes K1's availability event.
   193

exec
/run/current-system/sw/bin/zsh -lc "rg -n 'expires' config/lane-eligibility-registry.json | awk '{n++; dates["'$2]++} END {print n; for (d in dates) print d,dates[d]}'"'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8
 succeeded in 0ms:
25
"expires_at": 25

exec
/run/current-system/sw/bin/zsh -lc "/nix/store/h8vcimxg336f76b8wi1gbdk0sriiqbk9-lean-ctx-3.12.6/bin/lean-ctx -c 'rg -n '\\''lease.*(valid|require|verify)|lease_signing_authority'\\'' ai-stack/switchboard/switchboard.py scripts/ai/lib/scheduler_context_transport.py | head -28'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8
 succeeded in 473ms:
scripts/ai/lib/scheduler_context_transport.py:2:C2-SCI subslice B1 (self-contained, INERT; mirrors `lease_signing_authority.serve()`).
scripts/ai/lib/scheduler_context_transport.py:15:`AQ_SCHEDULER_CONTEXT_*` env vars the Nix unit sets (mirrors `lease_signing_authority.py`'s
scripts/ai/lib/scheduler_context_transport.py:29:# Bounds — mirrors lease_signing_authority.serve()'s frame/timeout discipline.
scripts/ai/lib/scheduler_context_transport.py:110:# crashes the loop (matches `lease_signing_authority.serve()`).
scripts/ai/lib/scheduler_context_transport.py:208:    """Mirrors `lease_signing_authority._read_private_key` exactly (hex or raw 32 bytes).

web search: CVE-2026-25253 OpenClaw GitHub security advisory ...
context compacted
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/run/current-system/sw/bin/zsh -lc "rg -n 'capability_lease|capability-lease.schema' scripts/ai/aq-lease scripts/ai/aq-capability-shadow nix/modules/services/switchboard.nix; sed -n '128,147p;198,216p' .agents/plans/control-plane-consolidation-20261122/DESIGN.md; nl -ba .agents/plans/control-plane-consolidation-20261122/tracker.json | sed -n '17,34p' " in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8
 succeeded in 0ms:
nix/modules/services/switchboard.nix:479:          # defaults OFF (byte-parity with pre-mechtest). See capability_lease_gate.py
scripts/ai/aq-capability-shadow:33:from capability_lease_issuance import (  # noqa: E402
scripts/ai/aq-capability-shadow:38:from capability_lease import DEV_KEY_BANNER  # noqa: E402
scripts/ai/aq-lease:26:from capability_lease import (  # noqa: E402

| Claim | Status | Source |
|---|---|---|
| Ten of ten ledger rows `SPLIT_BRAIN`, all `ADJUDICATED`, all resolution deadlines expired 2026-10-09 | VERIFIED | `config/system-state-authorities.yaml` (Gemini r1; Codex confirmed all ten ids map once) |
| `aq-land:396-403` compares the declared `Author-lane`; the same check at `aq-review-receipt:118,181`; clean-merge path accepts an earlier head (`aq-land:386-413`) | VERIFIED | primary files (Gemini and Codex r1) |
| `lib/model_tiering.py` reads `config/model-coordinator.json` | REFUTED | `model_tiering.py:28,38-49` defines the constant unused and hardcodes model keys (Gemini r1) |
| Switchboard profile catalog at `switchboard.py:461` | VERIFIED, path corrected | `ai-stack/switchboard/switchboard.py:461`; the ledger row still cites a stale `ai-stack/mcp-servers/...` path (S1 fixes it) |
| No model-coordinator schema exists | VERIFIED, with naming catch | `model-coordinator.json:7` references `./schemas/model-coordinator-schema.json` (hyphen), which does not exist |
| Capability catalog `concern/role/shim_of` (O1) is the entry-point registry | REFUTED | single-owner-guards withdrew O1; R2 uses `config/entry-point-shims.yaml` |
| `delegation-task-record.schema.json` is an active contract | REFUTED | schema marks itself INACTIVE (M2B not authorized); enum omits `gemini` |
| `capability-lease.schema.json` is enforced piecemeal | REFUTED (overstated) | report-only; no evaluator consumes it |
| `qa-provider-probe-contract.schema.json` covers all lanes | REFUTED | `:13` omits `gemini` |
| OpenClaw or LiteLLM cannot use Claude/Codex subscription workflows (blanket) | REFUTED as a blanket claim; eligibility for THIS harness UNVERIFIED | upstream docs (Codex r1): OpenClaw documents Claude CLI and multiple auth modes; LiteLLM documents Claude Code subscription support and Codex support from 1.109.0. Whether provider terms, headless configuration and containment fit this harness is untested |
| Anthropic blocks consumer Claude OAuth in OpenClaw | UNVERIFIED, contested | Gemini says banned; no primary Anthropic terms source cited yet |
| LiteLLM compromised release | VERIFIED for 1.107.0 on PyPI (advisory record); Docker details UNVERIFIED | GHSA-92x9-889m-jgmw (Codex r1) |
| OpenClaw CVE-2026-25253 and CVE-2026-62201 | VERIFIED as public records; exact candidate pins UNVERIFIED | NVD and CISA bulletin (Codex r1) |
| LangGraph CVE-2026-55235 and -55236 concern `langgraph-api`; core has no intrinsic provider-key requirement | VERIFIED scoped by package; checkpoint advisories (e.g. CVE-2026-71433) evaluated only if a checkpointer is chosen | cve.org records; LangGraph Graph API docs (Codex r1) |
| nh v4.5.0, EUPL-1.2, no CVEs; deploy-rs v1.0.0; colmena v0.5.0; devenv v2.4.0; 90-day commit counts; nixpkgs versions | UNVERIFIED (Gemini search snippets) | stays so until a non-Gemini lane checks the upstream sources; absence-of-CVE claims are never VERIFIED by absence |
| Parity of any candidate with session-only CLIs, no stored API keys, AppArmor + bubblewrap, independent reviewer lanes, declarative activation and llama.cpp on 4 GB / 27 GB | UNVERIFIED (untested) | reason every adoption is a bounded spike |
| Backlog incident ids (five) | UNVERIFIED | not in the tree; S1 checks the live backlog |
| Slice | Scope and dependency | Author / reviewer | Measurable exit and validation | Rule 15 activation row |
|---|---|---|---|---|
| S0 | Freeze this PRD: contracts, journeys, owner decisions D1-D10; Codex checks the open claim rows; local Qwen advisory review (placeholder, pending) | claude (author) / codex + gemini | PLAN_READY recorded; claim table has no row left without a source or an explicit UNVERIFIED reason | n/a |
| S1 | Land single-owner-guards R1 on the existing checker; inventory existing writers; baseline (rule id, path, fingerprint, count); DO-2 and DO-3 live; fix the stale switchboard path in the ledger; verify backlog ids; create the external-review disposition; land the single-owner-guards and aq-update-unified PRD docs | local for bounded inventory and fixtures, codex for the checker / gemini | fixtures positive, negative, adversarial (renamed alias, copied occurrence, staged vs worktree, exempt paths); today's tree passes; a real offending staged commit fails naming the owner | in tier0.d and phase0, ON; dashboard shows guard state; revert-intervenable; tracker live |
| S2 | DO-5: authors from all introduced commits, authenticated reviewer identity, candidate binding, grant consumption; change `aq-land:396` AND `aq-review-receipt:118,181`; depends on S1 | codex / gemini | negative suite (tag/author mismatch, human-only author, stale head after clean merge, unknown provenance, replayed grant, mid-operation failure); replay over the audited PR sample; schema-2 receipts still verify | live on the next real landing; refusal event in QA and dashboard; branch protection requires the receipt check |
| S1b | Verify and wire `aq-land-runner.service` from agent-work-durability (no second runner unit) and the Dependabot "recreate" request path; retire the two ad-hoc runners; depends on S2 | codex / claude | kill the runner mid-landing and it resumes; one protected landing per reviewed revision; foreign push then a recreate request on a real Dependabot PR | unit enabled (owner rebuild act, exact commands given); landing record observable |
| S4 | A2: availability keyed `(lane, model)` through an availability API; `aq-role-route` and `aq-land` use it; DO-4; if `delegation-task-record` is wanted, its M2B authorization and enum update are explicit scope here; depends on S1 | codex / gemini | one model down leaves its sibling up (replays the Gemini incident); probe-one-other-model rule enforced in code; parity shown and the old cooldown reads retired | live in `aq-role-route`; availability event visible in QA |
| S3 | A1: `config/schemas/model-coordinator-schema.json`, `ResolvedRunPlan` v1 and execution receipt, route-policy module; migrate readers and the hardcoded dicts; DO-1; depends on S4 | codex (local for single-file call-site edits) / claude | a real caller goes through resolved routing and its execution receipt is verified BEFORE old readers are fenced; contract test over all consumer keys | coordinator/switchboard restart is an owner act (exact commands given) |
| S12 | MVP exit audit (mvp-delivery-sop): independent code and runtime review on the exact subject, adversarial pass, re-run of the fact sheets | independent lanes, not the authors | frozen journeys J1-J5 pass on real dependencies | MVP declaration needs its own evidence and an owner grant |
| S5 | aq-update-unified in its frozen order (U0 -> U1 -> U3 -> U2 -> U4 -> U5 -> U6, early U7, U8 deferred); nh behind a flag with the sunset in "Adopt-vs-build"; DO-3 allowances removed at U3/U4; after MVP | codex / gemini; owner acts for sudo and rebuild | that PRD's journeys; the nh flag either cut over or removed within its window | rebuild is an owner act; ledger rows observable |
| S6 | A7: one remediator (provisional, chosen on measured EMBEDDER-STICKY-DEVICE-LOST behaviour), health sample/verdict schema, add `gemini` to the probe schema; DO-6 | codex (local for test scaffold) / claude | one injected failure gives one attempt and one verdict | service restart is an owner act |
| S7 | A4: branch-mutation lock, Gemini and Dependabot paths through `aq-land`; DO-2 bypass removal | codex / gemini | concurrent-mutation test: second writer blocked; branch protection check | live with S1b |
| S11 | A6: memory facade as the only write path; surface registry normative; DO-7 | codex / claude | every writer registered; direct writers only shrink | live on the write path |
| S8 | Loop convergence: one retry budget (A2) across the six loop families, one family per slice, parity test before retiring any loop | local or codex per family / gemini | per-loop parity | per family |
| S9 | single-owner-guards R2/R3/R4 (shim map, duplicate ratchet, zero-net canon, PRD template with the three-line header) and canon parity across the six targets (Rule 16) | codex / gemini | zero-net-lines test; a new PRD missing the header fails | template referenced from Rule 8's SSOT |
| S10 | A8: experience-capture, ONLY after its two open REVISE verdicts are resolved and it is re-reviewed; lesson/proposal schema; loops stop writing lessons directly | per that PRD / independent | that PRD's journeys, real data | per that PRD |

## MVP freeze proposal
MVP = S0, S1, S2, S1b, S4, S3, S12 in that order (the order above). Declared only when frozen journeys pass on real dependencies: J1 a staged non-owner write to another lane's PR branch fails naming `aq-land`; J2 a claude-authored commit under a "gemini" tag (and a human-only-author commit) cannot be reviewed by claude and is refused; J3 a down model does not take down its sibling; J4 a real model-coordinator edit reaches all consumers through the route-policy module and its receipt; J5 a killed landing run resumes. S5-S11 are follow-on slices, not part of the MVP claim.
    17	  ],
    18	  "items": [
    19	    {"id": "S0", "name": "Freeze PRD, verify open claims, owner decisions D1-D10", "phase": "mvp", "kind": "milestone", "goal": "PLAN_READY after review r1 revisions; local Qwen advisory review pending", "validation_goal": "PLAN_READY recorded", "deps": [], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS0\\b"]}, "pct_hint": 0},
    20	    {"id": "S1", "name": "Guards on the existing registry (DO-2, DO-3) + baseline", "phase": "mvp", "kind": "slice", "goal": "single-owner-guards R1 on check-state-authorities.py; occurrence baseline; external-review disposition", "validation_goal": "Positive, negative and adversarial fixtures; today's tree passes", "deps": ["S0"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS1\\b"]}, "pct_hint": 0},
    21	    {"id": "S2", "name": "Derived, authenticated reviewer independence (DO-5)", "phase": "mvp", "kind": "slice", "goal": "Authors from all introduced commits, reviewer identity and candidate binding, grant consumption; both aq-land and aq-review-receipt", "validation_goal": "Negative suite incl. human-only author, stale head, replayed grant", "deps": ["S1"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS2\\b"]}, "pct_hint": 0},
    22	    {"id": "S1b", "name": "Durable land runner via aq-land-runner.service", "phase": "mvp", "kind": "slice", "goal": "Verify and wire the agent-work-durability runner; Dependabot recreate path; retire ad-hoc runners", "validation_goal": "Kill-and-resume on a real landing", "deps": ["S2"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS1b\\b"]}, "pct_hint": 0},
    23	    {"id": "S4", "name": "Per-model availability API (A2, DO-4)", "phase": "mvp", "kind": "slice", "goal": "Availability keyed (lane, model); retire cooldown-file reads", "validation_goal": "One model down leaves its sibling up", "deps": ["S1"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS4\\b"]}, "pct_hint": 0},
    24	    {"id": "S3", "name": "Routing owner: schema, ResolvedRunPlan, route-policy module (A1, DO-1)", "phase": "mvp", "kind": "slice", "goal": "Coordinator owns selection; switchboard executes; migrate readers and hardcoded dicts", "validation_goal": "Real caller verified via execution receipt before fencing old readers", "deps": ["S4"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS3\\b"]}, "pct_hint": 0},
    25	    {"id": "S12", "name": "MVP exit audit", "phase": "mvp", "kind": "milestone", "goal": "Independent code and runtime review, adversarial pass, fact-sheet re-run", "validation_goal": "Journeys J1-J5 on real dependencies", "deps": ["S1", "S2", "S1b", "S4", "S3"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS12\\b"]}, "pct_hint": 0},
    26	    {"id": "S5", "name": "aq-update-unified + bounded nh spike (A5, DO-3 allowances)", "phase": "followon", "kind": "slice", "goal": "One deploy front door; nh flag with a sunset", "validation_goal": "aq-update-unified journeys; flag cut over or removed in its window", "deps": ["S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS5\\b"]}, "pct_hint": 0},
    27	    {"id": "S6", "name": "One remediator (provisional) + health schema (A7, DO-6)", "phase": "followon", "kind": "slice", "goal": "Single remediation owner chosen by measurement; add gemini to the probe schema", "validation_goal": "One failure, one attempt", "deps": ["S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS6\\b"]}, "pct_hint": 0},
    28	    {"id": "S7", "name": "Branch-mutation lock; all PR writers via aq-land", "phase": "followon", "kind": "slice", "goal": "Remove DO-2 bypasses for Gemini and Dependabot paths", "validation_goal": "Concurrent-mutation test", "deps": ["S1b", "S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS7\\b"]}, "pct_hint": 0},
    29	    {"id": "S11", "name": "Memory facade + DO-7 (A6)", "phase": "followon", "kind": "slice", "goal": "One memory write path", "validation_goal": "Every writer in the surface registry", "deps": ["S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS11\\b"]}, "pct_hint": 0},
    30	    {"id": "S8", "name": "Loop retry-budget convergence", "phase": "followon", "kind": "slice", "goal": "One retry budget for six loop families", "validation_goal": "Per-loop parity tests", "deps": ["S4", "S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS8\\b"]}, "pct_hint": 0},
    31	    {"id": "S9", "name": "Shim map, duplicate ratchet, canon zero-net, PRD three-line header", "phase": "followon", "kind": "slice", "goal": "single-owner-guards R2-R4", "validation_goal": "Zero-net-lines test; new PRD missing the header fails", "deps": ["S1"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS9\\b"]}, "pct_hint": 0},
    32	    {"id": "S10", "name": "Experience capture (A8), after its REVISE verdicts are resolved", "phase": "followon", "kind": "slice", "goal": "Land experience-capture only once revised and re-reviewed", "validation_goal": "That PRD's journeys on real data", "deps": ["S12"], "detection": {"commit_match": ["\\(control-plane\\): .*\\bS10\\b"]}, "pct_hint": 0}
    33	  ],
    34	  "issues": [

hook: PreToolUse
hook: PreToolUse
web search:
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/run/current-system/sw/bin/zsh -lc "rg -n 'capability_lease_gate|capability-lease.schema' ai-stack/switchboard scripts/ai config/schemas/capability-lease.schema.json -g '*.py' -g 'aq-lease' -g '*.json' | head -30; nl -ba .agents/plans/control-plane-consolidation-20261122/DESIGN.md | sed -n '91,108p;233,248p'; rg -l '\"expires\"' config | rg 'grant' " in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8
 exited 1 in 0ms:
ai-stack/switchboard/execution_cell_adapter.py:51:`_admit_tool_call`'s lazy import of `capability_lease_gate`), so flag-OFF
ai-stack/switchboard/execution_cell_adapter.py:63:  - `ai-stack/switchboard/capability_lease_gate.py` (C2) —
ai-stack/switchboard/execution_cell_adapter.py:94:import capability_lease_gate as clg  # noqa: E402 — resolve_current_epoch (frozen dependency)
ai-stack/switchboard/capability_lease_gate.py:95:                agent="capability_lease_gate",
ai-stack/switchboard/execution_cell_runner.py:28:  - `ai-stack/switchboard/capability_lease_gate.py` — `resolve_current_epoch`,
ai-stack/switchboard/execution_cell_runner.py:80:import capability_lease_gate as clg  # noqa: E402
ai-stack/switchboard/switchboard.py:1256:        import capability_lease_gate as _clg  # guarded lazy import
scripts/ai/lib/dispatch.py:1610:    `capability_lease_gate.py::_load_lease_signer_keys_json`'s local
scripts/ai/lib/execution_grant.py:32:Epoch source: R1 freezes `capability_lease_gate.resolve_current_epoch`
scripts/ai/lib/execution_grant.py:33:(`ai-stack/switchboard/capability_lease_gate.py:172`) reading
scripts/ai/lib/execution_grant.py:443:    `capability_lease_gate.resolve_current_epoch` /
scripts/ai/lib/scheduler_context_issuer.py:7:`capability_lease_gate.py` (outbound client) and `dispatch.py` (authenticated ingress).
scripts/ai/lib/lease_signing_authority.py:12:`capability_lease_gate.issue_first_party_leases()` semantics exactly, plus authority-clock
scripts/ai/lib/lease_signing_authority.py:38:# Must match capability_lease_gate.py's first-party constants EXACTLY (parity is
scripts/ai/lib/lease_signing_authority.py:44:# it does not import the heavy capability_lease_gate module, keeping the confined-service bundle
scripts/ai/lib/lease_signing_authority.py:114:    `capability_lease_gate.issue_first_party_leases()` PLUS the two required signed
scripts/ai/lib/span_taxonomy.py:155:    validator in this harness (e.g. `capability_lease_gate.enforce`)."""
scripts/ai/lib/revocation_epoch.py:28:    `capability_lease_gate.resolve_current_epoch`, which does fall back
    91	| Id | Protected operation | Owner | Detection scope | Negative test | Baseline and deadline (before freeze) | Live control |
    92	|---|---|---|---|---|---|---|
    93	| DO-1 | Reading `config/model-coordinator.json` or hardcoding model/lane keys that duplicate it | coordinator route-policy module (K2) | opens of that path and literal model-key dicts in `scripts/**`, `ai-stack/**`; contract test checks every consumer's model and lane keys against the config (this also catches the `model_tiering.py` and `aq-role-route` dicts) | new direct open fails; a dict key absent from the config fails | S3 inventory lists current opens (separated from references) and hardcoded dicts as bypasses; deadline = S3 exit | route-resolved event carries the plan id; caller receipt verified in S3 |
    94	| DO-2 | Merge to protected branches; update-branch, rebase or force-push of a branch the pusher does not own | `aq-land` (admission); authors keep their own topic branches | `git push` of non-owned branches, `git push` to protected refs, `gh pr merge`, `gh pr update-branch`, "@dependabot" rebase requests; EXEMPT: author topic-branch pushes and `aq-review-receipt`'s `review-receipts` orphan-branch push (`aq-review-receipt:262`) | a second writer to another lane's PR branch fails; an exempt push in a renamed alias is still classified by identity | current ad-hoc runners and Gemini/Dependabot paths as bypasses; deadline = S7 exit | GitHub branch protection (required receipt check) plus the `aq-land` branch-mutation lock |
    95	| DO-3 | `nixos-rebuild switch|boot|test|dry-build`, `home-manager switch`, `nix flake update` | `aq-update` | single-owner-guards R1 signatures (sudo, absolute path, continuation) | new alias or script invoking them fails | `nrs`, `nrb`, `nrd`, `nrs-force`, `hms`, `system-update-full.sh`, `aq-deploy-current` by exact identity; deadline = aq-update-unified U3/U4 (S5) | aq-update ledger rows |
    96	| DO-4 | Reading wrapper cooldown or availability files directly | A2 availability API | reads of the cooldown directory in `scripts/**`, `ai-stack/**` | direct read fails; contract test: one model down leaves its sibling up | current wrapper readers; deadline = S4 exit | availability event observable; probe-one-other-model rule enforced in `aq-role-route` |
    97	| DO-5 | Admitting a change without an independent, bound review | `aq-review-receipt` (verdict) + `aq-land` (admission) | RUNTIME admission check (fail-closed), plus tier0 fixtures for the check's logic; not a static grep | tag says gemini but claude wrote the commits; human-only author with no lane trailer; stale head after a clean merge; unknown provenance: all refused | none: new, fail-closed from day one; legacy schema-2 receipts remain verifiable | `aq-land` refusal event in QA and dashboard; branch protection requires the receipt check |
    98	| DO-6 | Executing a remediation action | the designated remediator (provisional, D8) | service restarts and fix-pipeline invocations outside it | a second component executing a remediation fails; one injected failure yields one attempt | four current remediators as bypasses; deadline = S6 exit | remediation request/attempt events |
    99	| DO-7 | Writing Qdrant/AIDB outside the memory facade | MemoryBroker facade (A6) | direct client constructors and HTTP writes | a new direct client fails | current direct writers counted; ratchet only shrinks; deadline = S11 exit | surface-registry check |
   100
   101	### Independence and approval (bound to identity and candidate)
   102	Git author metadata and the `Author-lane` tag are self-asserted, so they are never sufficient. The admission rule (S2, DO-5):
   103	1. **Author set** = union of the declared `Author-lane`, lanes named in `Co-Authored-By` trailers, and commit author identities across ALL commits introduced since the merge base. A commit whose provenance cannot be attributed to a lane (for example a human-only git author with no lane trailer) is treated as unknown: it is unioned with the declared lane, never counted as an empty set, and an unknown set needs adjudication or is denied.
   104	2. **Reviewer identity** is authenticated: the receipt is minted by `aq-review-receipt` under the reviewer lane's own session and bound to the exact head SHA and tree of the admitted candidate (S2 documents exactly what authenticates the minting step before the check is called enforced; until then the claim is "bound", not "authenticated").
   105	3. **Independence holds** only if the authenticated reviewer lane is not in the author set. A change to the candidate after review, including the clean-merge path that today accepts an earlier head, requires re-review unless a defined equivalence check (identical tree) covers the new candidate.
   106	4. **Approval** is a separately scoped, expiring operator grant consumed once with replay protection; if admission fails mid-operation the grant is not consumed until the admission commit succeeds (idempotency key), and the recovery path re-runs admission without a new grant.
   107	5. S2 changes BOTH `aq-land:396` and `aq-review-receipt:118,181`.
   108
   233	1. Adopt this umbrella and the five-context map (K1-K5, aggregates A1-A9); fold the three PRDs in, with experience-capture held until revised. Default: GO.
   234	2. Bounded `nh` spike inside `aq-update` (S5) with the flag sunset above. Default: GO after the nh claim rows are VERIFIED by a non-Gemini lane. Licence note: invoking the unmodified nixpkgs `nh` binary differs from linking or modifying EUPL-1.2 code; confirm this reading and the sudo handling.
   235	3. LangGraph: DEFER unless a replay or interrupt gap is demonstrated; core only.
   236	4. OpenClaw, LiteLLM, devenv, deploy-rs, colmena: confirm KEEP-CUSTOM for the MVP; revisit deploy-rs vs colmena only for a real U8 remote requirement; re-run fact sheets at S12.
   237	5. Intake convention: disposition Markdown + `aq-collab-round` link + three-line PRD header, no new service. Default: GO.
   238	6. Registry home: extend `config/system-state-authorities.yaml` and its checker (default, changed from rev 2); no `decision-ownership.json`.
   239	7. Independence rule: authors from all introduced commits plus trailers plus declared lane (unknown = adjudicate or deny), authenticated reviewer identity bound to the admitted candidate, expiring replay-protected grant. Default: yes.
   240	8. Single remediator: PROVISIONAL default is the health-spider fix pipeline; the final pick is made in S6 from measured behaviour, not frozen here.
   241	9. Execution order: MVP (S0, S1, S2, S1b, S4, S3, S12) first under the feature freeze, S5 aq-update-unified after the freeze exit. Owner may instead pull S5 earlier (Codex's sequencing note); default as written.
   242	10. Orchestrator split and claim checks: claude drafts and routes, codex and gemini review, a non-Gemini lane verifies the Gemini-sourced claim rows; local Qwen advisory only. Default: as stated.
   243
   244	## Review r1 disposition
   245
   246	Review r1: Codex REVISE (5 findings, numbered C1-C5; claim table C-claims) and Gemini REVISE (9 findings, numbered G1-G9). Local Qwen review: PENDING (placeholder; its findings, when they land, are mapped here before freeze).
   247
   248	| Id | Sev | Finding | Disposition and change |

web search: https://www.cve.org/CVERecord?id=CVE-2026-55235
hook: PreToolUse
hook: PreToolUse
web search:
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/run/current-system/sw/bin/zsh -lc "nl -ba .agents/plans/control-plane-consolidation-20261122/DESIGN.md | sed -n '248,266p'; rg -n 'from capability_lease|check_schema|schema|def enforce' ai-stack/switchboard/capability_lease_gate.py scripts/ai/lib/capability_lease.py config/schemas/capability-lease.schema.json; rg -n '"'^###? .*([CG][1-9]|Finding)'"' '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1' -g '*.md'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8
 succeeded in 0ms:
   248	| Id | Sev | Finding | Disposition and change |
   249	|---|---|---|---|
   250	| G1 | P0 | K2 vs A1 routing owner conflict; `ResolvedRunPlan` missing from S3; schema filename mismatch | FIXED: coordinator owns selection and policy interpretation, switchboard executes (K2, A1, past-work map); S3 specifies `ResolvedRunPlan` v1 and the receipt; schema named `model-coordinator-schema.json` per `model-coordinator.json:7` |
   251	| G2 | P0 | Duplicate `decision-ownership.json` registry; withdrawn O1 cited | FIXED: registry, checker and generator withdrawn; guards extend `system-state-authorities.yaml` and its checker; O1 replaced by `entry-point-shims.yaml` (R2); D6 flipped |
   252	| G3 | P0 | Conflicting execution orders (Sequencing, MVP, D9, S1b, tracker) | FIXED: one order in "Execution order", reused in MVP freeze, D9, slice table and `tracker.json`; S1b reuses `aq-land-runner.service`; S12 is the MVP exit gate; tracker synced (D1-D10, K/A ids) |
   253	| G4 | P1 | Stale/inactive contract references, grant expiry, Service Coverage | FIXED: A2 on the active dispatch envelope; `delegation-task-record` INACTIVE and not used unless S4 scopes its authorization; probe schema `gemini` gap goes to S6; A9 enforcement claim corrected; grants expiring 2026-11-26 noted as pre-S1 owner act; every DO registered in `phase0.py` and the dashboard |
   254	| G5 | P1 | Rule 17/18 lanes, self-review, local reviewer seat | FIXED: one author lane and one disjoint reviewer per slice; cheapest-first; local advisory only and never trust-critical; D10 reworded |
   255	| G6 | P1 | DO-1/2/5 specs; S2 must change both receipt sites; fail-closed on human-only author | FIXED: DO table with exempt paths for DO-2, DO-5 as a runtime admission check, DO-1 contract test over all consumer keys; S2 changes `aq-land:396` and `aq-review-receipt:118,181`; unknown provenance is unioned with the declared lane, never empty |
   256	| G7 | P2 | nh flag window and EUPL-1.2 scope | FIXED: flag sunset in "Adopt-vs-build" and S5; licence reading stated in D2 for owner confirmation |
   257	| G8 | P2 | Apply primary-source claim updates | FIXED: claim table rewritten (VERIFIED/REFUTED rows with sources; Gemini-only rows stay UNVERIFIED) |
   258	| G9 | P3 | D8 provisional; do not bundle unrevised experience-capture | FIXED: D8 provisional, final in S6; experience-capture held out of the frozen set and gated at S10 |
   259	| C1 | P1 | One owner per decision (K2/A1; K1 to K2 eligibility; A9 counted; evidence vs authoritative remediation) | FIXED: owner table; K1 publishes availability events consumed by K2; A9 counted; K5 emits proposals, owning context commands |
   260	| C2 | P1 | Independence and approval bound to authenticated identity and admitted candidate; clean-merge path; recovery | FIXED: section "Independence and approval"; the word "authenticated" is claimed only after S2 documents the minting authentication |
   261	| C3 | P1 | DO-1..DO-7 enforceable (reuse registry; protected op, owner, scope, negative fixture, exception identity and deadline, live control; fingerprint+count; fail on uncovered scope; maintenance expiry) | FIXED: shared guard rules plus the seven-row DO table |
   262	| C4 | P1 | Freeze dependencies and live acceptance per slice; lanes cheapest-first; no new service | FIXED: dependencies and measurable exits per slice; real-caller receipt check in S3; S4 proves parity and retires the old reads; no new daemon, evidence reducer hosted in an existing process |
   263	| C5 | P2 | Keep current components for the MVP; defer LangGraph; nh only as an `aq-update` detail; shadow comparison and fencing for later replacements | FIXED: MVP stance paragraph, candidate table, replacement rules |
   264	| C-claims | n/a | Codex claim-verification results (five contexts verified; Anthropic claim unsupported; blanket OAuth denial refuted; CVEs scoped by package) | APPLIED to the claim table |
   265	| Gemini scope note | info | the review prompt truncated at A2 (lines 65-247 read directly) | NOTED: no change |
config/schemas/capability-lease.schema.json:2:  "$schema": "https://json-schema.org/draft/2020-12/schema",
config/schemas/capability-lease.schema.json:5:  "description": "Validates a signed CapabilityLease document. NOTE on signing: the `signature` field is EXCLUDED from the signable digest — canonical_payload() in scripts/ai/lib/capability_lease.py serializes every other field (deterministic JSON, sorted keys, no whitespace, UTF-8) and HMAC-SHA256's that payload. `signature` itself is never part of what it signs. This slice is report-only: no evaluator/executor consumes this schema yet (C1+).",
config/schemas/capability-lease.schema.json:71:        "input_schema",
config/schemas/capability-lease.schema.json:72:        "output_schema",
config/schemas/capability-lease.schema.json:93:        "input_schema": {
config/schemas/capability-lease.schema.json:98:        "output_schema": {
scripts/ai/lib/capability_lease.py:88:    "input_schema",
scripts/ai/lib/capability_lease.py:89:    "output_schema",
scripts/ai/lib/capability_lease.py:129:    """Consensus CapabilityLease schema (F3, DESIGN-PACKET §2)."""
scripts/ai/lib/capability_lease.py:139:    input_schema: dict[str, Any]
scripts/ai/lib/capability_lease.py:140:    output_schema: dict[str, Any]
scripts/ai/lib/capability_lease.py:582:        input_schema=delta.get("input_schema", parent_data["input_schema"]),
scripts/ai/lib/capability_lease.py:583:        output_schema=delta.get("output_schema", parent_data["output_schema"]),
ai-stack/switchboard/capability_lease_gate.py:288:    """Load + schema-validate the first-party manifest. None on ANY failure
ai-stack/switchboard/capability_lease_gate.py:456:            "input_schema": {},
ai-stack/switchboard/capability_lease_gate.py:457:            "output_schema": {},
ai-stack/switchboard/capability_lease_gate.py:698:def enforce(
/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:55:## Numbered Findings

web search: https://raw.githubusercontent.com/CVEProject/cvelistV5/main/cves/2026/55xxx/CVE-2026-55235.json
hook: PreToolUse
hook: PreToolUse
web search:
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/run/current-system/sw/bin/zsh -lc "nl -ba ai-stack/switchboard/capability_lease_gate.py | sed -n '63,80p;690,741p'; nl -ba ai-stack/switchboard/switchboard.py | sed -n '1250,1307p'; nl -ba '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md' | sed -n '55,72p'; nl -ba '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/codex.md' | sed -n '1,25p'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8
 succeeded in 0ms:
    63	import json
    64	import os
    65	import sys
    66	from datetime import datetime, timedelta, timezone
    67	from pathlib import Path
    68	from typing import Any, Optional
    69
    70	_HERE = os.path.dirname(os.path.abspath(__file__))
    71	_LIB = os.path.abspath(os.path.join(_HERE, "..", "..", "scripts", "ai", "lib"))
    72	if _LIB not in sys.path:
    73	    sys.path.insert(0, _LIB)
    74
    75	import capability_lease as cl  # noqa: E402
    76
    77	# --------------------------------------------------------------------------
    78	# C5 (non-enforcement observability) — additive, flag-gated `lease` span
    79	# shadow-emit. See `.agents/plans/aqos-foundation-c/C5-DESIGN-AND-AUTHORIZATION.md`.
    80	# Guarded by `CAPABILITY_SPAN_TRUTH` (default OFF): while OFF, `_emit_lease_spans_shadow`
   690	    return cl.verify(lease, hmac_key, current_epoch=current_epoch)
   691
   692
   693	# --------------------------------------------------------------------------
   694	# The gate
   695	# --------------------------------------------------------------------------
   696
   697
   698	def enforce(
   699	    tool_names: set,
   700	    request_ctx: Optional[dict] = None,
   701	    epoch_source: Any = None,
   702	    key_resolver: Any = None,
   703	) -> tuple[set, list]:
   704	    """Decide which of `tool_names` are admitted for execution this call.
   705
   706	    `request_ctx` (optional dict):
   707	      - `candidate_leases`: list of raw signed CapabilityLease dicts
   708	        (external capabilities, C1 shape) relevant to this request.
   709	      - `zero_trust_behavior`: "none" | "strip" — the resolved, task-scoped
   710	        request directive (upstream-resolved; this gate treats it as
   711	        authoritative input, it does not compute it). This is the
   712	        INHERITED contribution only: the effective per-tool posture is
   713	        this value OR'd with the admitting lease's own signed
   714	        `zero_trust_behavior` (monotonic — a caller can never weaken a
   715	        signed "strip" by passing "none"/`False`/omitting this key).
   716	      - `bundle_tools`: optional iterable of the live first-party tool
   717	        names (e.g. the switchboard's own `_TOOL_LEASE_PRIORITY` keys) used
   718	        for the codex-2 manifest<->bundle equality check. If omitted, the
   719	        equality check is skipped (manifest trusted as-is) — callers that
   720	        care about drift detection MUST pass it.
   721
   722	    Returns `(admitted: set[str], decisions: list[dict])`. NEVER raises —
   723	    any internal exception is caught and turned into a total deny for
   724	    every requested tool (S-c fail-closed wrapper).
   725	    """
   726	    try:
   727	        names = {str(t) for t in (tool_names or set())}
   728
   729	        resolver = key_resolver if key_resolver is not None else cl.resolve_key
   730	        try:
   731	            key, is_dev = resolver()
   732	        except Exception:
   733	            key, is_dev = cl.DEV_SIGNING_KEY, True
   734
   735	        if is_dev:
   736	            return _degrade(names, "dev-key-authority-unavailable")
   737
   738	        current_epoch = resolve_current_epoch(epoch_source)
   739	        if current_epoch is None:
   740	            return _degrade(names, "epoch-source-unresolvable")
   741
  1250	        _emit_tool_span_shadow(tool_name, True, None)
  1251	        return True, None
  1252	    try:
  1253	        _gate_dir = os.path.dirname(os.path.abspath(__file__))
  1254	        if _gate_dir not in sys.path:
  1255	            sys.path.insert(0, _gate_dir)
  1256	        import capability_lease_gate as _clg  # guarded lazy import
  1257	        admitted, decisions = _clg.enforce(
  1258	            {tool_name},
  1259	            _capability_lease_request_ctx(),
  1260	            None,
  1261	            None,
  1262	        )
  1263	        decision = next((d for d in decisions if d.get("tool") == tool_name), None)
  1264	        _emit_lease_decision_audit(decision)
  1265	        result = tool_name in admitted
  1266	        _emit_tool_span_shadow(tool_name, result, decision)
  1267	        return result, decision
  1268	    except Exception as exc:
  1269	        decision = _lease_gate_exception_decision(tool_name, exc)
  1270	        _emit_lease_decision_audit(decision)
  1271	        _emit_tool_span_shadow(tool_name, False, decision)
  1272	        return False, decision
  1273
  1274
  1275	async def _shadow_submit_cell_adapter(tool_name: str, arguments: dict) -> None:
  1276	    """Foundation C3b R5 (owner-activated, event ffd469a6) — guarded,
  1277	    default-OFF SHADOW attach point. Called only AFTER a tool call has
  1278	    already been admitted by `_admit_tool_call` (C2) AND has already
  1279	    produced its own real result via the normal in-process
  1280	    `registry.execute_tool_call` path (unchanged). This function's ONLY
  1281	    job is to additionally exercise the guarded mint -> sign -> UDS-submit
  1282	    -> typed-result -> receipt-projection execution-cell-adapter pipeline
  1283	    (`execution_cell_adapter.py`) for a cell-required effect, for
  1284	    validation/observability. It NEVER alters, gates, delays, retries, or
  1285	    reports back into `tool_result_text` / the message the model already
  1286	    sees — that stays exactly as it always was. Making the adapter/runner's
  1287	    typed result authoritative for real effects (routing real traffic
  1288	    through the R3 confinement cell) is a SEPARATE, later, owner-activated
  1289	    R6 canary — never this slice; see
  1290	    C3B-R5-DESIGN-AND-AUTHORIZATION.md §1/§2.
  1291
  1292	    Flag OFF (default, `CAPABILITY_CELL_ADAPTER`): returns immediately,
  1293	    before importing `execution_cell_adapter` or touching `asyncio.to_thread`
  1294	    — byte-for-byte identical to pre-R5 (the module is never imported).
  1295	    NEVER raises into the tool-calling loop (best-effort, exception-
  1296	    shielded), matching every other flag-gated shadow call site in this
  1297	    file (`_emit_tool_span_shadow`, `_emit_lease_decision_audit`)."""
  1298	    if not CAPABILITY_CELL_ADAPTER:
  1299	        return
  1300	    try:
  1301	        _gate_dir = os.path.dirname(os.path.abspath(__file__))
  1302	        if _gate_dir not in sys.path:
  1303	            sys.path.insert(0, _gate_dir)
  1304	        import execution_cell_adapter as _eca  # guarded lazy import
  1305	        await asyncio.to_thread(_eca.submit_to_cell_default, tool_name, arguments)
  1306	    except Exception:  # noqa: BLE001 — shadow path must never break the tool-calling loop
  1307	        pass
    55	## Numbered Findings
    56
    57	1. **[P0] Reconcile `K2` vs. `A1` routing owner and `ResolvedRunPlan` scope (`DESIGN.md:53,62,75,153-155,201`).**
    58	   - `K2` and owner-adjudicated [system-state-authorities.yaml:301](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/system-state-authorities.yaml#L301) give routing decisions + `ResolvedRunPlan` to `coordinator` and generation-only to `switchboard`, while `A1` and Past-work mapping still assign routing ownership to `switchboard` and demote `coordinator` to a consumer. `S3` also omits `ResolvedRunPlan` (contradicting `:62`) and uses `model-coordinator.schema.json` (dot) against [config/model-coordinator.json:7](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/model-coordinator.json#L7)'s `model-coordinator-schema.json` (hyphen).
    59	   - **Required fix:** Update `A1`, Past-work mapping, and `S3` so `coordinator` owns routing/`ResolvedRunPlan` and `switchboard` owns generation; either add `ResolvedRunPlan` to `S3` or explicitly defer it; align the schema filename with `model-coordinator.json:7`.
    60
    61	2. **[P0] Eliminate the duplicate `decision-ownership.json` registry and withdrawn `O1` citation (`DESIGN.md:87-95,198,233`).**
    62	   - Creating `config/decision-ownership.json`, `check-decision-ownership.py`, and a cross-check generator while leaving `DO-3` in `check-state-authorities.py` creates a second governance control plane and contradicts frozen [single-owner-guards-20261119/DESIGN.md:128,132,186](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/single-owner-guards/.agents/plans/single-owner-guards-20261119/DESIGN.md#L128-L186) (which explicitly withdrew `O1` and forbade a new registry).
    63	   - **Required fix:** Flip `D6`'s default to extend [system-state-authorities.yaml](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/system-state-authorities.yaml) (`OBJECT_CEILING = 128`) and its single `check-state-authorities.py --staged-regressions` checker (adding an optional rule/scope discriminator if needed for read/decision guards like `DO-1`/`DO-4`/`DO-6`). Replace the withdrawn `O1` reference with `config/entry-point-shims.yaml` (`R2`).
    64
    65	3. **[P0] Resolve conflicting execution orders across §Sequencing, §MVP freeze, `D9`, `S1b`, and `tracker.json` (`DESIGN.md:191,199,210,213,236`; `tracker.json:19-32`).**
    66	   - §Sequencing runs `S5` (`aq-update-unified`) right after `S1`, while §MVP freeze and `D9` defer `S5` past MVP and past the feature freeze; `S1b` re-specifies a durable land runner already designed in `agent-work-durability-20261119`; `tracker.json` drifts on `D1`–`D8`, `C1`–`C8`, and `S12` phase.
    67	   - **Required fix:** Unify on one explicit sequence (clearly stating whether `S5` is before or after `S1b`–`S4` under the feature freeze), scope `S1b` to verify/wire `agent-work-durability`'s `aq-land-runner.service` + Dependabot `@dependabot recreate` path, move `S12` into the MVP exit gate (or explicitly exclude it from MVP declaration per `mvp-delivery-sop`), and sync `tracker.json` (`D1`–`D10`, `K1`–`K5`/`A1`–`A8`).
    68
    69	4. **[P1] Fix dormant/stale contract references and Service Coverage / expiry risks (`DESIGN.md:76,81,83,202`).**
    70	   - `delegation-task-record.schema.json` is explicitly `INACTIVE`/unauthorized and omits `gemini`; `qa-provider-probe-contract.schema.json:13` omits `gemini`; `capability-lease.schema.json:5` is report-only; all 27 grants in [lane-eligibility-registry.json](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/lane-eligibility-registry.json) expire `2026-11-26`.
    71	   - **Required fix:** Base `A2` on active [agent-dispatch-envelope.schema.json](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/config/schemas/agent-dispatch-envelope.schema.json#L17) (which includes `gemini`) or explicitly gate M2B authorization + enum update in `S4`; add `gemini` to `qa-provider-probe-contract.schema.json` in `S6`; correct `A9`'s enforcement claim; note `lane-eligibility-registry.json` renewal before `2026-11-26`; and map `S1`–`S4` checks to existing `phase0.py` QA + dashboard surfaces (Service Coverage Contract).
    72
     1	# Codex independent S0 review
     2
     3	Subject `1d259d809` (Claude Sonnet architect). Reviewed the supplied excerpt and the five named synthesis inputs. The excerpt ends during A2. The full DO-2–DO-7 definitions, S0–S4/S1b schedule, lane assignments, and claim table are outside the supplied text. The findings below distinguish verified claims from proposed freeze criteria.
     4
     5	## Claim verification
     6
     7	| Claim | Result and source |
     8	|---|---|
     9	| Five contexts cover the ten split-brain ledger rows. Existing contracts can be reused. | Verified at `origin/main` `c0eb8458`. All ten IDs appear in `config/system-state-authorities.yaml` and map once in the context table. The dispatch envelope, QA probe schema, memory registry, and state-authorities checker exist. No model-coordinator schema was found in `config/schemas`. Text references confirm multiple config consumers. Their direct-read inventory needs to distinguish opens from references. |
    10	| `aq-land` relies on a declared author lane. | Verified at `origin/main` `scripts/ai/aq-land:386–413`. Lane selection filters the supplied tag, and receipt validation currently accepts an earlier head after a clean main-only merge. Local is excluded for trust-critical work. The backlog incident counts and IDs remain unverified. |
    11	| Anthropic recommends the proposed third-party factory stack. | Unsupported by the cited guidance. Anthropic describes simple composable patterns and discusses frameworks for getting started. Its managed-agent offering is its own hosted service. [Building effective agents](https://www.anthropic.com/research/building-effective-agents) · [Managed Agents](https://www.anthropic.com/engineering/managed-agents) |
    12	| OpenClaw or LiteLLM cannot use Claude/Codex subscription workflows. | A blanket denial is refuted by upstream documentation. OpenClaw documents Claude CLI support and multiple authentication modes. LiteLLM documents Claude Code subscription support and Codex subscription support from 1.109.0. Eligibility under this harness's specific provider terms, headless config, and containment remains unverified. [OpenClaw OAuth](https://docs.openclaw.ai/oauth) · [OpenClaw Anthropic provider](https://docs.openclaw.ai/providers/anthropic) · [LiteLLM subscriptions](https://docs.litellm.ai/docs/subscriptions) · [LiteLLM Claude setup](https://docs.litellm.ai/docs/tutorials/claude_code_max_subscription) |
    13	| Reported security findings apply to every distribution of the candidate tools. | Scope by package and version. LiteLLM's PyPI advisory includes 1.107.0. OpenClaw CVE-2026-25253 and CVE-2026-62201 have public records. LangGraph's CVE-2026-55235 and CVE-2026-55236 identify `langgraph-api`. Evaluate checkpoint advisories separately if a checkpointer is selected. LangGraph core accepts ordinary Python nodes and has no intrinsic provider-key requirement. Exact candidate pins, Docker compromise details, and absence-of-CVE claims remain unverified here. [LiteLLM advisory](https://github.com/advisories/GHSA-92x9-889m-jgmw) · [OpenClaw NVD record](https://nvd.nist.gov/vuln/detail/CVE-2026-25253) · [CISA bulletin](https://content.govdelivery.com/accounts/USDHSCISA/bulletins/4214219) · [CVE-2026-55235](https://www.cve.org/CVERecord?id=CVE-2026-55235) · [CVE-2026-55236](https://www.cve.org/CVERecord?id=CVE-2026-55236) · [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) |
    14
    15	## Numbered findings
    16
    17	1. **P1 — Freeze one owner per decision.** Keep the five-context map. K2 assigns routing and the resolved plan to the coordinator, while A1 names the switchboard and JSON as owner. Give the coordinator route selection and policy interpretation, and give the switchboard execution within the accepted plan and its receipt. Specify how K1 provides per-model eligibility to K2. In K3, assign operator grants to a mandatory owner within the eight aggregates, or explicitly count A9. Keep K5 evidence and proposals separate from authoritative remediation commands issued by the affected context.
    18	2. **P1 — Bind independence and approval to the admitted candidate.** Git author metadata and a lane label are self-asserted. An exact-commit receipt proves independence only when an authenticated reviewer identity is checked against trusted author or mutator provenance covering all introduced changes. Unknown provenance requires adjudication or denial. Bind the receipt to the admitted candidate and re-review changes to it, including the current clean-merge path unless a defined equivalence check covers the new candidate. Consume a separately scoped, expiring grant with replay protection and define recovery when admission fails mid-operation.
    19	3. **P1 — Make DO-1–DO-7 enforceable before freezing them.** Reuse the state-authorities checker or validate a stable decision-ID cross-reference so the two registries cannot drift. For each check name the protected operation, owner, detection scope, negative fixture, exception identity and deadline, and live control. DO-1 fences reads and needs a contract test for the resolved decision. Give baseline bypasses a rule ID, path, operation fingerprint and occurrence count so copied violations in the same file fail. Fail on uncovered enforcement scope. Track exception expiry in scheduled maintenance. Pair tier0 with runtime or branch controls wherever external actors can write.
    20	4. **P1 — Freeze dependencies and live acceptance per slice.** Freeze contracts and journeys in S0, establish the existing-writer baseline and first wired checks in S1, and give S1b a named dependency and measurable exit. Make S2's trust gate live before any slice relies on it. In S3, send a real caller through resolved routing and verify its execution receipt before fencing old writers. Make S4 prove parity and retire the superseded authority. Where the supplied excerpt leaves the actual order or lane assignment unknown, record it before freezing. Use the cheapest measured eligible lane for each slice, starting with local for bounded inventory and fixtures and escalating to Codex when capability requires it. Assign binding review to an independent eligible lane and respect the current local restriction for trust-critical work. Require real end-to-end evidence for normal operation, retries, and denial, with live QA, dashboard state, operator intervention and PM tracking or a dated deferral. The visible design specifies no new service. Host the evidence reducer in an existing process and treat a new daemon or state store as a scope decision.
    21	5. **P2 — Keep current components for this MVP.** Keep K1 and K5 on the existing coordinator and evidence/memory paths, K2 on the coordinator and switchboard, K3 on existing trust and admission paths, and K4 on evaluated Nix and `aq-update`. Defer LangGraph core until replay requirements establish a gap, and consider `nh` only as a low-level `aq-update` implementation detail. OpenClaw and LiteLLM lack demonstrated boundary and containment parity for this MVP. Deploy-rs and Colmena need a fleet requirement, and devenv needs a concrete gap in the existing development environment. For any later replacement, permit read-only shadow comparison, reconcile state, fence the incumbent writer before cutover, and prove the reverse handoff for rollback. Only one writer may hold authority at a time.
    22
    23	Disposition: REVISE

web search: 'langgraph-api'
context compacted
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/run/current-system/sw/bin/zsh -lc "nl -ba .agents/plans/control-plane-consolidation-20261122/DESIGN.md | sed -n '131,148p;200,206p;215,217p'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8
 succeeded in 0ms:
   131	| Ten of ten ledger rows `SPLIT_BRAIN`, all `ADJUDICATED`, all resolution deadlines expired 2026-10-09 | VERIFIED | `config/system-state-authorities.yaml` (Gemini r1; Codex confirmed all ten ids map once) |
   132	| `aq-land:396-403` compares the declared `Author-lane`; the same check at `aq-review-receipt:118,181`; clean-merge path accepts an earlier head (`aq-land:386-413`) | VERIFIED | primary files (Gemini and Codex r1) |
   133	| `lib/model_tiering.py` reads `config/model-coordinator.json` | REFUTED | `model_tiering.py:28,38-49` defines the constant unused and hardcodes model keys (Gemini r1) |
   134	| Switchboard profile catalog at `switchboard.py:461` | VERIFIED, path corrected | `ai-stack/switchboard/switchboard.py:461`; the ledger row still cites a stale `ai-stack/mcp-servers/...` path (S1 fixes it) |
   135	| No model-coordinator schema exists | VERIFIED, with naming catch | `model-coordinator.json:7` references `./schemas/model-coordinator-schema.json` (hyphen), which does not exist |
   136	| Capability catalog `concern/role/shim_of` (O1) is the entry-point registry | REFUTED | single-owner-guards withdrew O1; R2 uses `config/entry-point-shims.yaml` |
   137	| `delegation-task-record.schema.json` is an active contract | REFUTED | schema marks itself INACTIVE (M2B not authorized); enum omits `gemini` |
   138	| `capability-lease.schema.json` is enforced piecemeal | REFUTED (overstated) | report-only; no evaluator consumes it |
   139	| `qa-provider-probe-contract.schema.json` covers all lanes | REFUTED | `:13` omits `gemini` |
   140	| OpenClaw or LiteLLM cannot use Claude/Codex subscription workflows (blanket) | REFUTED as a blanket claim; eligibility for THIS harness UNVERIFIED | upstream docs (Codex r1): OpenClaw documents Claude CLI and multiple auth modes; LiteLLM documents Claude Code subscription support and Codex support from 1.109.0. Whether provider terms, headless configuration and containment fit this harness is untested |
   141	| Anthropic blocks consumer Claude OAuth in OpenClaw | UNVERIFIED, contested | Gemini says banned; no primary Anthropic terms source cited yet |
   142	| LiteLLM compromised release | VERIFIED for 1.107.0 on PyPI (advisory record); Docker details UNVERIFIED | GHSA-92x9-889m-jgmw (Codex r1) |
   143	| OpenClaw CVE-2026-25253 and CVE-2026-62201 | VERIFIED as public records; exact candidate pins UNVERIFIED | NVD and CISA bulletin (Codex r1) |
   144	| LangGraph CVE-2026-55235 and -55236 concern `langgraph-api`; core has no intrinsic provider-key requirement | VERIFIED scoped by package; checkpoint advisories (e.g. CVE-2026-71433) evaluated only if a checkpointer is chosen | cve.org records; LangGraph Graph API docs (Codex r1) |
   145	| nh v4.5.0, EUPL-1.2, no CVEs; deploy-rs v1.0.0; colmena v0.5.0; devenv v2.4.0; 90-day commit counts; nixpkgs versions | UNVERIFIED (Gemini search snippets) | stays so until a non-Gemini lane checks the upstream sources; absence-of-CVE claims are never VERIFIED by absence |
   146	| Parity of any candidate with session-only CLIs, no stored API keys, AppArmor + bubblewrap, independent reviewer lanes, declarative activation and llama.cpp on 4 GB / 27 GB | UNVERIFIED (untested) | reason every adoption is a bounded spike |
   147	| Backlog incident ids (five) | UNVERIFIED | not in the tree; S1 checks the live backlog |
   148
   200	| S0 | Freeze this PRD: contracts, journeys, owner decisions D1-D10; Codex checks the open claim rows; local Qwen advisory review (placeholder, pending) | claude (author) / codex + gemini | PLAN_READY recorded; claim table has no row left without a source or an explicit UNVERIFIED reason | n/a |
   201	| S1 | Land single-owner-guards R1 on the existing checker; inventory existing writers; baseline (rule id, path, fingerprint, count); DO-2 and DO-3 live; fix the stale switchboard path in the ledger; verify backlog ids; create the external-review disposition; land the single-owner-guards and aq-update-unified PRD docs | local for bounded inventory and fixtures, codex for the checker / gemini | fixtures positive, negative, adversarial (renamed alias, copied occurrence, staged vs worktree, exempt paths); today's tree passes; a real offending staged commit fails naming the owner | in tier0.d and phase0, ON; dashboard shows guard state; revert-intervenable; tracker live |
   202	| S2 | DO-5: authors from all introduced commits, authenticated reviewer identity, candidate binding, grant consumption; change `aq-land:396` AND `aq-review-receipt:118,181`; depends on S1 | codex / gemini | negative suite (tag/author mismatch, human-only author, stale head after clean merge, unknown provenance, replayed grant, mid-operation failure); replay over the audited PR sample; schema-2 receipts still verify | live on the next real landing; refusal event in QA and dashboard; branch protection requires the receipt check |
   203	| S1b | Verify and wire `aq-land-runner.service` from agent-work-durability (no second runner unit) and the Dependabot "recreate" request path; retire the two ad-hoc runners; depends on S2 | codex / claude | kill the runner mid-landing and it resumes; one protected landing per reviewed revision; foreign push then a recreate request on a real Dependabot PR | unit enabled (owner rebuild act, exact commands given); landing record observable |
   204	| S4 | A2: availability keyed `(lane, model)` through an availability API; `aq-role-route` and `aq-land` use it; DO-4; if `delegation-task-record` is wanted, its M2B authorization and enum update are explicit scope here; depends on S1 | codex / gemini | one model down leaves its sibling up (replays the Gemini incident); probe-one-other-model rule enforced in code; parity shown and the old cooldown reads retired | live in `aq-role-route`; availability event visible in QA |
   205	| S3 | A1: `config/schemas/model-coordinator-schema.json`, `ResolvedRunPlan` v1 and execution receipt, route-policy module; migrate readers and the hardcoded dicts; DO-1; depends on S4 | codex (local for single-file call-site edits) / claude | a real caller goes through resolved routing and its execution receipt is verified BEFORE old readers are fenced; contract test over all consumer keys | coordinator/switchboard restart is an owner act (exact commands given) |
   206	| S12 | MVP exit audit (mvp-delivery-sop): independent code and runtime review on the exact subject, adversarial pass, re-run of the fact sheets | independent lanes, not the authors | frozen journeys J1-J5 pass on real dependencies | MVP declaration needs its own evidence and an owner grant |
   215	## MVP freeze proposal
   216	MVP = S0, S1, S2, S1b, S4, S3, S12 in that order (the order above). Declared only when frozen journeys pass on real dependencies: J1 a staged non-owner write to another lane's PR branch fails naming `aq-land`; J2 a claude-authored commit under a "gemini" tag (and a human-only-author commit) cannot be reviewed by claude and is refused; J3 a down model does not take down its sibling; J4 a real model-coordinator edit reaches all consumers through the route-policy module and its receipt; J5 a killed landing run resumes. S5-S11 are follow-on slices, not part of the MVP claim.
   217

exec
/run/current-system/sw/bin/zsh -lc "nl -ba ai-stack/switchboard/switchboard.py | sed -n '1230,1274p'
nl -ba nix/modules/services/switchboard.nix | sed -n '455,484p'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8
 succeeded in 0ms:
  1230	                "reason": (decision or {}).get("reason") or ("static-membership" if admitted else "not-in-allowed-names"),
  1231	                "lease_id": (decision or {}).get("lease_id"),
  1232	            },
  1233	        )
  1234	    except Exception:  # noqa: BLE001 — telemetry must never affect admission
  1235	        pass
  1236
  1237
  1238	def _admit_tool_call(tool_name: str, allowed_names: set[str]) -> tuple[bool, Optional[dict]]:
  1239	    """Per-call tool admission at the executor chokepoint (C2 design §"The
  1240	    gate"). Flag OFF: byte-for-byte identical to pre-C2 — membership in
  1241	    `allowed_names` is the sole admission criterion, the gate is never
  1242	    imported or called, and nothing is emitted. Flag ON: additionally
  1243	    requires the capability-lease gate to admit the tool; any gate failure
  1244	    (import error, exception, denial) drops the tool — deny-closed, never
  1245	    fail-open — and every flag-ON decision is emitted for audit (finding 3)."""
  1246	    if tool_name not in allowed_names:
  1247	        _emit_tool_span_shadow(tool_name, False, None)
  1248	        return False, None
  1249	    if not CAPABILITY_LEASE_ENFORCEMENT:
  1250	        _emit_tool_span_shadow(tool_name, True, None)
  1251	        return True, None
  1252	    try:
  1253	        _gate_dir = os.path.dirname(os.path.abspath(__file__))
  1254	        if _gate_dir not in sys.path:
  1255	            sys.path.insert(0, _gate_dir)
  1256	        import capability_lease_gate as _clg  # guarded lazy import
  1257	        admitted, decisions = _clg.enforce(
  1258	            {tool_name},
  1259	            _capability_lease_request_ctx(),
  1260	            None,
  1261	            None,
  1262	        )
  1263	        decision = next((d for d in decisions if d.get("tool") == tool_name), None)
  1264	        _emit_lease_decision_audit(decision)
  1265	        result = tool_name in admitted
  1266	        _emit_tool_span_shadow(tool_name, result, decision)
  1267	        return result, decision
  1268	    except Exception as exc:
  1269	        decision = _lease_gate_exception_decision(tool_name, exc)
  1270	        _emit_lease_decision_audit(decision)
  1271	        _emit_tool_span_shadow(tool_name, False, decision)
  1272	        return False, decision
  1273
  1274
   455	          # adapter still runs AFTER the tool's real in-process execution, deny-closed,
   456	          # NEVER altering/gating/delaying the real result. This rebuild is the R7
   457	          # acceptance activation. REVERT: set to "0" + rebuild.
   458	          "CAPABILITY_CELL_ADAPTER=1"
   459	          # Foundation C — ALA Phase 2 FLIP (2026-08-07). Routes first-party lease ISSUANCE through the
   460	          # confined aq-lease-signing-authority (Ed25519) instead of in-process HMAC, and enforce() now
   461	          # verifies those Ed25519 leases via verify_authoritative + layered expiry/epoch. Pre-flip gates
   462	          # all GREEN: enforce-verify built + independently code-reviewed (a4c496ec), N3 full-enforce()-path
   463	          # dry-run 25/25 admit (codex-3 projection equality holds → no outage), N4 epoch parity confirmed.
   464	          # The private key stays 0400 in the confined authority; the switchboard (owner uid) never holds
   465	          # it (verify != forge). N5: the HMAC secret aq-lease-signing-key MUST stay provisioned (the is_dev
   466	          # degrade would read-only-outage all tools). REVERT: remove both lines + rebuild → byte-parity HMAC.
   467	          "CAPABILITY_ASYMMETRIC_LEASE=1"
   468	          "AQ_LEASE_SIGNING_SOCKET_PATH=${cfg.aiStack.leaseSigningAuthority.socketPath}"
   469	          # C2-SCI activation (2026-08-15): the switchboard gate mints a signed scheduler-lease-context
   470	          # via the confined issuer's UDS. primaryUser reaches the 0660 socket through the
   471	          # aq-c2-scheduler-context-clients group (wired by the issuer module on enable). REVERT: remove
   472	          # both lines + set c2SchedulerContextIssuer.enable=false → default-OFF byte-parity.
   473	          "CAPABILITY_SCHEDULER_CONTEXT_ISSUER=1"
   474	          "AQ_SCHEDULER_CONTEXT_SOCKET_PATH=${cfg.aiStack.c2SchedulerContextIssuer.socketPath}"
   475	          # C6 activation (2026-08-15) REVERTED (2026-09-24, independent-review Finding 6): the
   476	          # mechanism-test owner key was still `active` with this gate ON, so a surviving copy of
   477	          # that throwaway key could sign a fleet-wide epoch bump and deny scheduled work. Removed
   478	          # both lines per this note's own documented revert → CAPABILITY_SCHEDULER_LEASE_GATE
   479	          # defaults OFF (byte-parity with pre-mechtest). See capability_lease_gate.py
   480	          # resolve_current_epoch(): without this env var the gate never reaches the revocation
   481	          # authority. Re-activation requires a fresh owner-authorized cycle with a real owner key.
   482	          "PORT=${toString swb.port}"
   483	          "HOST=127.0.0.1"
   484	          "LLAMA_CPP_URL=${llamaUrl}"

hook: PreToolUse
hook: PreToolUse
hook: PreToolUse Completed
hook: PreToolUse Completed
exec
/run/current-system/sw/bin/zsh -lc "rg -n 'CAPABILITY_LEASE_ENFORCEMENT' nix/modules/services/switchboard.nix ai-stack/switchboard/switchboard.py
nl -ba .agents/plans/control-plane-consolidation-20261122/DESIGN.md | sed -n '81,109p;250,265p'" in /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8
 succeeded in 0ms:
ai-stack/switchboard/switchboard.py:659:CAPABILITY_LEASE_ENFORCEMENT = os.environ.get("CAPABILITY_LEASE_ENFORCEMENT", "0").strip().lower() not in ("0", "false", "no", "")
ai-stack/switchboard/switchboard.py:666:# DISTINCT from CAPABILITY_LEASE_ENFORCEMENT (C2, admission) and from the R3
ai-stack/switchboard/switchboard.py:1193:    this from inside the CAPABILITY_LEASE_ENFORCEMENT-ON branch — never
ai-stack/switchboard/switchboard.py:1249:    if not CAPABILITY_LEASE_ENFORCEMENT:
nix/modules/services/switchboard.nix:442:          "CAPABILITY_LEASE_ENFORCEMENT=1"
    81	Mechanism (S1): `check-state-authorities.py --staged-regressions` (single-owner-guards R1 mode) is extended, with additive optional schema fields in `config/schemas/system-state-authorities.schema.json` (the same precedent as single-owner-guards Revision 3), by a per-row `guards[]` list: `{id, protected_operation, detection_scope, negative_fixture, approved_bypasses[{rule_id, path, operation_fingerprint, occurrence_count, deadline, reason}], live_control}`. A decision that has no state row gets a row (the ceiling allows it), not a new file. Each guard row references a stable decision id (`DO-n` below) so a PRD can cite it. Rules common to all guards:
    82	- Baseline bypasses are keyed by rule id, path, normalized operation fingerprint and occurrence count; a copied violation in the same file is a NEW occurrence and fails.
    83	- The baseline is read from `origin/main`, not the working copy; growth requires a recorded reason.
    84	- Incomplete scans and files outside `detection_scope` fail closed (uncovered enforcement scope fails).
    85	- Bypass deadlines are tracked: WARN in `--pre-commit`, HARD in scheduled `--maintenance` (Rule 19 time rule).
    86	- tier0 is paired with a runtime or branch control wherever an external actor can write (see `live_control`).
    87	- Dynamic command strings (`$cmd`, `eval`) are out of static scope and are covered by the `live_control`, never silently passed.
    88	- Service Coverage: every guard is registered in the existing QA `phase0.py` surface and shows on the dashboard; no new reporter.
    89	- Rollback is a PR revert (tier0 has no kill switch).
    90
    91	| Id | Protected operation | Owner | Detection scope | Negative test | Baseline and deadline (before freeze) | Live control |
    92	|---|---|---|---|---|---|---|
    93	| DO-1 | Reading `config/model-coordinator.json` or hardcoding model/lane keys that duplicate it | coordinator route-policy module (K2) | opens of that path and literal model-key dicts in `scripts/**`, `ai-stack/**`; contract test checks every consumer's model and lane keys against the config (this also catches the `model_tiering.py` and `aq-role-route` dicts) | new direct open fails; a dict key absent from the config fails | S3 inventory lists current opens (separated from references) and hardcoded dicts as bypasses; deadline = S3 exit | route-resolved event carries the plan id; caller receipt verified in S3 |
    94	| DO-2 | Merge to protected branches; update-branch, rebase or force-push of a branch the pusher does not own | `aq-land` (admission); authors keep their own topic branches | `git push` of non-owned branches, `git push` to protected refs, `gh pr merge`, `gh pr update-branch`, "@dependabot" rebase requests; EXEMPT: author topic-branch pushes and `aq-review-receipt`'s `review-receipts` orphan-branch push (`aq-review-receipt:262`) | a second writer to another lane's PR branch fails; an exempt push in a renamed alias is still classified by identity | current ad-hoc runners and Gemini/Dependabot paths as bypasses; deadline = S7 exit | GitHub branch protection (required receipt check) plus the `aq-land` branch-mutation lock |
    95	| DO-3 | `nixos-rebuild switch|boot|test|dry-build`, `home-manager switch`, `nix flake update` | `aq-update` | single-owner-guards R1 signatures (sudo, absolute path, continuation) | new alias or script invoking them fails | `nrs`, `nrb`, `nrd`, `nrs-force`, `hms`, `system-update-full.sh`, `aq-deploy-current` by exact identity; deadline = aq-update-unified U3/U4 (S5) | aq-update ledger rows |
    96	| DO-4 | Reading wrapper cooldown or availability files directly | A2 availability API | reads of the cooldown directory in `scripts/**`, `ai-stack/**` | direct read fails; contract test: one model down leaves its sibling up | current wrapper readers; deadline = S4 exit | availability event observable; probe-one-other-model rule enforced in `aq-role-route` |
    97	| DO-5 | Admitting a change without an independent, bound review | `aq-review-receipt` (verdict) + `aq-land` (admission) | RUNTIME admission check (fail-closed), plus tier0 fixtures for the check's logic; not a static grep | tag says gemini but claude wrote the commits; human-only author with no lane trailer; stale head after a clean merge; unknown provenance: all refused | none: new, fail-closed from day one; legacy schema-2 receipts remain verifiable | `aq-land` refusal event in QA and dashboard; branch protection requires the receipt check |
    98	| DO-6 | Executing a remediation action | the designated remediator (provisional, D8) | service restarts and fix-pipeline invocations outside it | a second component executing a remediation fails; one injected failure yields one attempt | four current remediators as bypasses; deadline = S6 exit | remediation request/attempt events |
    99	| DO-7 | Writing Qdrant/AIDB outside the memory facade | MemoryBroker facade (A6) | direct client constructors and HTTP writes | a new direct client fails | current direct writers counted; ratchet only shrinks; deadline = S11 exit | surface-registry check |
   100
   101	### Independence and approval (bound to identity and candidate)
   102	Git author metadata and the `Author-lane` tag are self-asserted, so they are never sufficient. The admission rule (S2, DO-5):
   103	1. **Author set** = union of the declared `Author-lane`, lanes named in `Co-Authored-By` trailers, and commit author identities across ALL commits introduced since the merge base. A commit whose provenance cannot be attributed to a lane (for example a human-only git author with no lane trailer) is treated as unknown: it is unioned with the declared lane, never counted as an empty set, and an unknown set needs adjudication or is denied.
   104	2. **Reviewer identity** is authenticated: the receipt is minted by `aq-review-receipt` under the reviewer lane's own session and bound to the exact head SHA and tree of the admitted candidate (S2 documents exactly what authenticates the minting step before the check is called enforced; until then the claim is "bound", not "authenticated").
   105	3. **Independence holds** only if the authenticated reviewer lane is not in the author set. A change to the candidate after review, including the clean-merge path that today accepts an earlier head, requires re-review unless a defined equivalence check (identical tree) covers the new candidate.
   106	4. **Approval** is a separately scoped, expiring operator grant consumed once with replay protection; if admission fails mid-operation the grant is not consumed until the admission commit succeeds (idempotency key), and the recovery path re-runs admission without a new grant.
   107	5. S2 changes BOTH `aq-land:396` and `aq-review-receipt:118,181`.
   108
   109	### Adopt-vs-build
   250	| G1 | P0 | K2 vs A1 routing owner conflict; `ResolvedRunPlan` missing from S3; schema filename mismatch | FIXED: coordinator owns selection and policy interpretation, switchboard executes (K2, A1, past-work map); S3 specifies `ResolvedRunPlan` v1 and the receipt; schema named `model-coordinator-schema.json` per `model-coordinator.json:7` |
   251	| G2 | P0 | Duplicate `decision-ownership.json` registry; withdrawn O1 cited | FIXED: registry, checker and generator withdrawn; guards extend `system-state-authorities.yaml` and its checker; O1 replaced by `entry-point-shims.yaml` (R2); D6 flipped |
   252	| G3 | P0 | Conflicting execution orders (Sequencing, MVP, D9, S1b, tracker) | FIXED: one order in "Execution order", reused in MVP freeze, D9, slice table and `tracker.json`; S1b reuses `aq-land-runner.service`; S12 is the MVP exit gate; tracker synced (D1-D10, K/A ids) |
   253	| G4 | P1 | Stale/inactive contract references, grant expiry, Service Coverage | FIXED: A2 on the active dispatch envelope; `delegation-task-record` INACTIVE and not used unless S4 scopes its authorization; probe schema `gemini` gap goes to S6; A9 enforcement claim corrected; grants expiring 2026-11-26 noted as pre-S1 owner act; every DO registered in `phase0.py` and the dashboard |
   254	| G5 | P1 | Rule 17/18 lanes, self-review, local reviewer seat | FIXED: one author lane and one disjoint reviewer per slice; cheapest-first; local advisory only and never trust-critical; D10 reworded |
   255	| G6 | P1 | DO-1/2/5 specs; S2 must change both receipt sites; fail-closed on human-only author | FIXED: DO table with exempt paths for DO-2, DO-5 as a runtime admission check, DO-1 contract test over all consumer keys; S2 changes `aq-land:396` and `aq-review-receipt:118,181`; unknown provenance is unioned with the declared lane, never empty |
   256	| G7 | P2 | nh flag window and EUPL-1.2 scope | FIXED: flag sunset in "Adopt-vs-build" and S5; licence reading stated in D2 for owner confirmation |
   257	| G8 | P2 | Apply primary-source claim updates | FIXED: claim table rewritten (VERIFIED/REFUTED rows with sources; Gemini-only rows stay UNVERIFIED) |
   258	| G9 | P3 | D8 provisional; do not bundle unrevised experience-capture | FIXED: D8 provisional, final in S6; experience-capture held out of the frozen set and gated at S10 |
   259	| C1 | P1 | One owner per decision (K2/A1; K1 to K2 eligibility; A9 counted; evidence vs authoritative remediation) | FIXED: owner table; K1 publishes availability events consumed by K2; A9 counted; K5 emits proposals, owning context commands |
   260	| C2 | P1 | Independence and approval bound to authenticated identity and admitted candidate; clean-merge path; recovery | FIXED: section "Independence and approval"; the word "authenticated" is claimed only after S2 documents the minting authentication |
   261	| C3 | P1 | DO-1..DO-7 enforceable (reuse registry; protected op, owner, scope, negative fixture, exception identity and deadline, live control; fingerprint+count; fail on uncovered scope; maintenance expiry) | FIXED: shared guard rules plus the seven-row DO table |
   262	| C4 | P1 | Freeze dependencies and live acceptance per slice; lanes cheapest-first; no new service | FIXED: dependencies and measurable exits per slice; real-caller receipt check in S3; S4 proves parity and retires the old reads; no new daemon, evidence reducer hosted in an existing process |
   263	| C5 | P2 | Keep current components for the MVP; defer LangGraph; nh only as an `aq-update` detail; shadow comparison and fencing for later replacements | FIXED: MVP stance paragraph, candidate table, replacement rules |
   264	| C-claims | n/a | Codex claim-verification results (five contexts verified; Anthropic claim unsupported; blanket OAuth denial refuted; CVEs scoped by package) | APPLIED to the claim table |
   265	| Gemini scope note | info | the review prompt truncated at A2 (lines 65-247 read directly) | NOTED: no change |

codex
Revision 3 needs another revision before the MVP can freeze. I found three P1 blockers in the revised landing and writer-control contracts and no new P0. I verified the review subject at `676d8b301` on `feat/control-plane-consolidation-prd`. This was a read-only source review. Live activation and landing behavior remain unverified.

I compared the disposition table at `DESIGN.md:250–263` with both round-one reviews and the proposed slice exits. [DESIGN.md](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:250) · [tracker.json](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/tracker.json:19) · [Codex round one](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/codex.md:17) · [Gemini round one](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:57)

## Round-one dispositions

| ID | Result | Evidence and remaining work |
|---|---|---|
| G1 | FIXED | The coordinator owns selection and policy interpretation, and switchboard executes. S3 names `ResolvedRunPlan` v1, the execution receipt, and the hyphenated schema path. `DESIGN.md:54–66,167–169,205` |
| G2 | FIXED | The design extends the existing state-authority registry and checker. R2’s entry-point shim registry replaces the withdrawn O1 catalog proposal. `DESIGN.md:78–89,153–154,238` |
| G3 | PARTIAL | The prose aligns runner reuse, the S12 exit audit, and the placement of S5 after the MVP. The dependency graph still permits S4 and S3 before S2 and S1b because S4 depends only on S1. If the serial order is binding, make S4 depend on S1b in both files. Otherwise record the allowed parallel order in both. `DESIGN.md:186–192,203–206,215–216,241`; `tracker.json:19–26` |
| G4 | PARTIAL | A2 uses the active envelope, the inactive task schema is conditional, the Gemini probe gap has an S6 owner, and grant renewal is identified. S1b, S4, and S3 still need explicit integration QA, dashboard, and intervention criteria where applicable. The lease wording also needs the correction below. `DESIGN.md:67–74,88,187,201–205` |
| G5 | PARTIAL | The local reviewer is advisory, reviewer lanes are listed separately, and economical routing is explicit. S1, S3, and S6 each still assign work to multiple lanes under a one-author-lane rule. Name one accountable author and preserve actual contributor provenance, excluding contributors from binding review of their work. `DESIGN.md:194–205,208–213,242` |
| G6 | PARTIAL | DO-2 lists exemptions. DO-5 covers all introduced commits, unknown attribution, and both receipt sites. DO-1’s key-membership test still permits a copied valid key with a conflicting routing value. Test the resolved decision and close the admission and live-control gaps below. `DESIGN.md:93–97,103–107,202` |
| G7 | FIXED | The `nh` flag expires after one `aq-update` cycle, with removal or retirement specified. D2 distinguishes invoking the packaged CLI from linking or modifying it and leaves the license decision for owner confirmation. `DESIGN.md:119,207,234` |
| G8 | PARTIAL | The claim table applies most source corrections and marks unsupported rows explicitly. The capability-lease row still overstates its refutation. `DESIGN.md:131–147,201` |
| G9 | FIXED | D8 remains provisional until the S6 measurement, and experience capture stays outside the frozen set with its own S10 gate. `DESIGN.md:157,213,240` |
| C1 | FIXED | K1 publishes eligibility consumed by K2, routing policy and execution have distinct owners, A9 is counted, and K5 owns context commands and emits proposals. `DESIGN.md:54–74,167–169,205` |
| C2 | PARTIAL | Both receipt sites are in scope and the proposed contract names authenticated identity and candidate binding. It leaves the trust source and identical-tree exception unresolved, and it permits recovery without a defined approval reservation. See P1 findings 1 and 2. `DESIGN.md:101–107,202–203` |
| C3 | PARTIAL | The existing registry now carries the guard scope, negative fixtures, fingerprint and count, exception deadlines, and maintenance expiry behavior. Several live-control entries supply evidence without an enforcement boundary. See P1 finding 3. `DESIGN.md:81–99,201–210` |
| C4 | PARTIAL | S2 precedes runner activation, S4 has parity and retirement criteria, S3 has a real-caller receipt check, and the reducer can use an existing process. The dependency mismatch and incomplete live acceptance still leave the freeze ambiguous. `DESIGN.md:60,187–206,215–216`; `tracker.json:20–25` |
| C5 | FIXED | The MVP uses the current components. LangGraph is deferred, `nh` stays inside `aq-update`, and later replacements have bounded comparison, fencing, and rollback criteria. `DESIGN.md:113–124,229–230,234–236` |

## Three P1 freeze blockers

1. **The binding review can outlive the candidate it reviewed.** The exact-head requirement allows an identical-tree exception. The same tree can have different introduced commits, provenance, or a different base. The author-set rule still derives identity from self-asserted metadata, and the reviewer’s “own session” leaves the trusted issuer and authentication check for S2 to define. The current earlier-head acceptance path makes these acceptance criteria material. [Admission contract](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:101) · [Current landing check](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/scripts/ai/aq-land:386) · [Current receipt check](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/scripts/ai/aq-review-receipt:111)

   **Required for freeze.** Specify the trusted receipt issuer, authenticated reviewer principal, and trusted author and mutator provenance for the introduced changes. Treat Git metadata as additional exclusions and deny unknown or conflicting attribution pending authenticated adjudication for that candidate. Bind the receipt to repository, PR, target ref, base SHA, head SHA, tree SHA, reviewer, and policy version. Require fresh review for any candidate change during the MVP, including identical-tree changes. Have branch protection and the runner apply the same receipt criteria, and enforce the reviewed head and base at the authoritative mutation boundary. Preserve schema-2 historical verification while requiring the new binding for admission. Add denial tests for same-tree base or history changes, spoofed or unknown attribution, cross-PR replay, and legacy receipts.

2. **Landing recovery can reuse approval without a defined authorization state.** The grant is consumed after admission commits, while recovery reruns admission without a new grant. This leaves two workers free to see the same unconsumed grant. It also leaves unspecified what happens when a worker crashes after the remote mutation, or when the grant expires or is revoked before a retry. The J5 criterion only requires the killed run to resume. [Grant lifecycle](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:106) · [S2 and S1b acceptance](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:202) · [J5](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:216)

   **Required for freeze.** Atomically and durably reserve the single-use grant at the grant authority before mutation. Bind the reservation to an immutable operation ID, actor, action, repository, PR, target, base, head, and tree. Recovery must resume that operation and reconcile the authoritative remote state. If the mutation already happened, finalize the reservation idempotently, including after expiry or revocation. If the mutation is confirmed absent, recheck current grant validity, candidate identity, and protection before retrying. Require a fresh grant if it expired, was revoked, or the candidate changed, and fresh review for a changed candidate. If the outcome is indeterminate, hold further mutation. Test racing workers, crashes before mutation and after remote success, expiry or revocation, and candidate changes. Verify one protected landing in the remote record.

3. **The proposed writer controls cannot support the S1 live claim.** DO-2 combines a staged scanner, a receipt requirement for protected merges, and a lock that coordinates callers using `aq-land`. This leaves external writes to another lane’s PR branch outside the stated control and places lock consolidation after the MVP. DO-3’s ledger rows record use of `aq-update` but cannot deny a direct privileged invocation. J1 exercises only the staged scanner. The same distinction applies to DO-1’s route event and to the follow-on DO-6 and DO-7 evidence surfaces. [Guard rules and control table](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:81) · [Slice exits](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:201) · [J1](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:216)

   **Required for freeze.** Give each guard claimed live an authoritative denying mechanism or a dated, tracked deferral with a correspondingly narrower claim. For DO-2, specify server-side rules or scoped write permissions that deny external non-owner mutations, preserve author topic-branch and receipt-writer access, and reserve protected operations for the authorized path. For DO-3, specify the privileged entry boundary and how it authorizes exact exceptions with fingerprints and deadlines. If S1 delivers only staged detection for either guard, record that limit in S1, J1, and the tracker, and assign runtime enforcement to a dated slice. Test allowed operations and denied attempts outside the runner and staged scanner for each live guard. For DO-1, exercise resolved decisions against the policy. Label DO-6 and DO-7 events and inventory checks as evidence until their follow-on slices define denial.

## Claim-table audit

| Design row | Primary-source result |
|---|---|
| `:131` | Confirmed all ten rows are `SPLIT_BRAIN` and `ADJUDICATED`, with the elapsed 2026-10-09 deadline. `config/system-state-authorities.yaml:49,98,148,196,244,289,333,376,420,466` |
| `:132` | Confirmed declared-lane comparisons and earlier-head acceptance. `scripts/ai/aq-land:386–413`; `scripts/ai/aq-review-receipt:118,181` |
| `:133` | Refutation confirmed. `MODEL_COORDINATOR_CONFIG` is declared while model tiers come from literal mappings. `scripts/ai/lib/model_tiering.py:28,38–49` |
| `:134` | Confirmed the corrected switchboard source and the stale ledger reference. `ai-stack/switchboard/switchboard.py:461`; `config/system-state-authorities.yaml:289–330` |
| `:135` | Confirmed the exact schema path referenced at `config/model-coordinator.json:7` is absent at this head. Scope the row to that referenced file. |
| `:136` | Refutation confirmed. O1 was withdrawn and R2 uses `config/entry-point-shims.yaml`. `.agents/plans/single-owner-guards-20261119/DESIGN.md:132,145,186` |
| `:137` | Refutation confirmed. The task-record schema declares itself inactive, omits `gemini`, and is distinct from the active envelope. `config/schemas/delegation-task-record.schema.json:4,13`; `config/schemas/agent-dispatch-envelope.schema.json:17` |
| `:138` | **Correct this row and the corresponding lease language at `DESIGN.md:74`.** The JSON schema labels itself report-only. Switchboard has a per-tool lease admission evaluator that can deny calls, and the Nix service declaration sets `CAPABILITY_LEASE_ENFORCEMENT=1`. State the schema’s scope, the implemented per-tool boundary, and the separate question of live deployment. `config/schemas/capability-lease.schema.json:5`; `ai-stack/switchboard/capability_lease_gate.py:698–724`; `ai-stack/switchboard/switchboard.py:1238–1272`; `nix/modules/services/switchboard.nix:442` |
| `:139` | Refutation confirmed. The probe schema’s lane enum omits `gemini`. `config/qa-provider-probe-contract.schema.json:13` |
| `:140` | The blanket denial is refuted. OpenClaw documents Claude CLI authentication, and LiteLLM documents Claude Code subscription and Codex subscription support, including Codex from 1.109.0. Harness compatibility and provider terms remain open. [OpenClaw Anthropic provider docs](https://docs.openclaw.ai/providers/anthropic) · [LiteLLM subscription docs](https://docs.litellm.ai/docs/subscriptions) |
| `:142` | Confirmed PyPI 1.107.0 is affected. Docker applicability remains unverified. [LiteLLM advisory](https://github.com/advisories/GHSA-92x9-889m-jgmw) |
| `:143` | Confirmed both public records. Applicability to a particular OpenClaw candidate remains unverified. [CVE-2026-25253](https://raw.githubusercontent.com/CVEProject/cvelistV5/main/cves/2026/25xxx/CVE-2026-25253.json) · [CVE-2026-62201](https://github.com/openclaw/openclaw/security/advisories/GHSA-mgvr-6gvw-3rgr) |
| `:144` | Confirmed the two records apply to `langgraph-api`. The Graph API documents ordinary callable nodes and optional persistence, supporting the narrower claim that core graph execution has no intrinsic provider-key requirement. A specific deployment or checkpointer needs its own verification. [CVE-2026-55235](https://raw.githubusercontent.com/CVEProject/cvelistV5/main/cves/2026/55xxx/CVE-2026-55235.json) · [CVE-2026-55236](https://raw.githubusercontent.com/CVEProject/cvelistV5/main/cves/2026/55xxx/CVE-2026-55236.json) · [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) |

Rows `:141,145–147` retain their unverified status. The distinction between source declarations and deployed behavior also applies to the lease correction.

## MVP freeze readiness

Hold S0 until the revised design and tracker agree on the dependency graph and incorporate all three P1 contracts. S1 needs an explicit boundary for every guard it claims live. S2 and S1b need a shared candidate, authorization, and recovery contract. S4 and S3 need named live integration and intervention criteria, including S4’s parity and retirement checks and S3’s real routing receipt. S12 should audit the exact integrated subject on real dependencies, with successful, refused, and recovered operations in the evidence. The current J1–J5 wording cannot establish all of those outcomes. [Slice exits](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:200) · [MVP journeys](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:215)

Disposition: REVISE
Reviewer: Simurg@codex/GPT-6
tokens used
124,519
Revision 3 needs another revision before the MVP can freeze. I found three P1 blockers in the revised landing and writer-control contracts and no new P0. I verified the review subject at `676d8b301` on `feat/control-plane-consolidation-prd`. This was a read-only source review. Live activation and landing behavior remain unverified.

I compared the disposition table at `DESIGN.md:250–263` with both round-one reviews and the proposed slice exits. [DESIGN.md](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:250) · [tracker.json](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/tracker.json:19) · [Codex round one](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/codex.md:17) · [Gemini round one](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/control-plane-consolidation-r1/gemini.md:57)

## Round-one dispositions

| ID | Result | Evidence and remaining work |
|---|---|---|
| G1 | FIXED | The coordinator owns selection and policy interpretation, and switchboard executes. S3 names `ResolvedRunPlan` v1, the execution receipt, and the hyphenated schema path. `DESIGN.md:54–66,167–169,205` |
| G2 | FIXED | The design extends the existing state-authority registry and checker. R2’s entry-point shim registry replaces the withdrawn O1 catalog proposal. `DESIGN.md:78–89,153–154,238` |
| G3 | PARTIAL | The prose aligns runner reuse, the S12 exit audit, and the placement of S5 after the MVP. The dependency graph still permits S4 and S3 before S2 and S1b because S4 depends only on S1. If the serial order is binding, make S4 depend on S1b in both files. Otherwise record the allowed parallel order in both. `DESIGN.md:186–192,203–206,215–216,241`; `tracker.json:19–26` |
| G4 | PARTIAL | A2 uses the active envelope, the inactive task schema is conditional, the Gemini probe gap has an S6 owner, and grant renewal is identified. S1b, S4, and S3 still need explicit integration QA, dashboard, and intervention criteria where applicable. The lease wording also needs the correction below. `DESIGN.md:67–74,88,187,201–205` |
| G5 | PARTIAL | The local reviewer is advisory, reviewer lanes are listed separately, and economical routing is explicit. S1, S3, and S6 each still assign work to multiple lanes under a one-author-lane rule. Name one accountable author and preserve actual contributor provenance, excluding contributors from binding review of their work. `DESIGN.md:194–205,208–213,242` |
| G6 | PARTIAL | DO-2 lists exemptions. DO-5 covers all introduced commits, unknown attribution, and both receipt sites. DO-1’s key-membership test still permits a copied valid key with a conflicting routing value. Test the resolved decision and close the admission and live-control gaps below. `DESIGN.md:93–97,103–107,202` |
| G7 | FIXED | The `nh` flag expires after one `aq-update` cycle, with removal or retirement specified. D2 distinguishes invoking the packaged CLI from linking or modifying it and leaves the license decision for owner confirmation. `DESIGN.md:119,207,234` |
| G8 | PARTIAL | The claim table applies most source corrections and marks unsupported rows explicitly. The capability-lease row still overstates its refutation. `DESIGN.md:131–147,201` |
| G9 | FIXED | D8 remains provisional until the S6 measurement, and experience capture stays outside the frozen set with its own S10 gate. `DESIGN.md:157,213,240` |
| C1 | FIXED | K1 publishes eligibility consumed by K2, routing policy and execution have distinct owners, A9 is counted, and K5 owns context commands and emits proposals. `DESIGN.md:54–74,167–169,205` |
| C2 | PARTIAL | Both receipt sites are in scope and the proposed contract names authenticated identity and candidate binding. It leaves the trust source and identical-tree exception unresolved, and it permits recovery without a defined approval reservation. See P1 findings 1 and 2. `DESIGN.md:101–107,202–203` |
| C3 | PARTIAL | The existing registry now carries the guard scope, negative fixtures, fingerprint and count, exception deadlines, and maintenance expiry behavior. Several live-control entries supply evidence without an enforcement boundary. See P1 finding 3. `DESIGN.md:81–99,201–210` |
| C4 | PARTIAL | S2 precedes runner activation, S4 has parity and retirement criteria, S3 has a real-caller receipt check, and the reducer can use an existing process. The dependency mismatch and incomplete live acceptance still leave the freeze ambiguous. `DESIGN.md:60,187–206,215–216`; `tracker.json:20–25` |
| C5 | FIXED | The MVP uses the current components. LangGraph is deferred, `nh` stays inside `aq-update`, and later replacements have bounded comparison, fencing, and rollback criteria. `DESIGN.md:113–124,229–230,234–236` |

## Three P1 freeze blockers

1. **The binding review can outlive the candidate it reviewed.** The exact-head requirement allows an identical-tree exception. The same tree can have different introduced commits, provenance, or a different base. The author-set rule still derives identity from self-asserted metadata, and the reviewer’s “own session” leaves the trusted issuer and authentication check for S2 to define. The current earlier-head acceptance path makes these acceptance criteria material. [Admission contract](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:101) · [Current landing check](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/scripts/ai/aq-land:386) · [Current receipt check](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/scripts/ai/aq-review-receipt:111)

   **Required for freeze.** Specify the trusted receipt issuer, authenticated reviewer principal, and trusted author and mutator provenance for the introduced changes. Treat Git metadata as additional exclusions and deny unknown or conflicting attribution pending authenticated adjudication for that candidate. Bind the receipt to repository, PR, target ref, base SHA, head SHA, tree SHA, reviewer, and policy version. Require fresh review for any candidate change during the MVP, including identical-tree changes. Have branch protection and the runner apply the same receipt criteria, and enforce the reviewed head and base at the authoritative mutation boundary. Preserve schema-2 historical verification while requiring the new binding for admission. Add denial tests for same-tree base or history changes, spoofed or unknown attribution, cross-PR replay, and legacy receipts.

2. **Landing recovery can reuse approval without a defined authorization state.** The grant is consumed after admission commits, while recovery reruns admission without a new grant. This leaves two workers free to see the same unconsumed grant. It also leaves unspecified what happens when a worker crashes after the remote mutation, or when the grant expires or is revoked before a retry. The J5 criterion only requires the killed run to resume. [Grant lifecycle](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:106) · [S2 and S1b acceptance](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:202) · [J5](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:216)

   **Required for freeze.** Atomically and durably reserve the single-use grant at the grant authority before mutation. Bind the reservation to an immutable operation ID, actor, action, repository, PR, target, base, head, and tree. Recovery must resume that operation and reconcile the authoritative remote state. If the mutation already happened, finalize the reservation idempotently, including after expiry or revocation. If the mutation is confirmed absent, recheck current grant validity, candidate identity, and protection before retrying. Require a fresh grant if it expired, was revoked, or the candidate changed, and fresh review for a changed candidate. If the outcome is indeterminate, hold further mutation. Test racing workers, crashes before mutation and after remote success, expiry or revocation, and candidate changes. Verify one protected landing in the remote record.

3. **The proposed writer controls cannot support the S1 live claim.** DO-2 combines a staged scanner, a receipt requirement for protected merges, and a lock that coordinates callers using `aq-land`. This leaves external writes to another lane’s PR branch outside the stated control and places lock consolidation after the MVP. DO-3’s ledger rows record use of `aq-update` but cannot deny a direct privileged invocation. J1 exercises only the staged scanner. The same distinction applies to DO-1’s route event and to the follow-on DO-6 and DO-7 evidence surfaces. [Guard rules and control table](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:81) · [Slice exits](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:201) · [J1](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:216)

   **Required for freeze.** Give each guard claimed live an authoritative denying mechanism or a dated, tracked deferral with a correspondingly narrower claim. For DO-2, specify server-side rules or scoped write permissions that deny external non-owner mutations, preserve author topic-branch and receipt-writer access, and reserve protected operations for the authorized path. For DO-3, specify the privileged entry boundary and how it authorizes exact exceptions with fingerprints and deadlines. If S1 delivers only staged detection for either guard, record that limit in S1, J1, and the tracker, and assign runtime enforcement to a dated slice. Test allowed operations and denied attempts outside the runner and staged scanner for each live guard. For DO-1, exercise resolved decisions against the policy. Label DO-6 and DO-7 events and inventory checks as evidence until their follow-on slices define denial.

## Claim-table audit

| Design row | Primary-source result |
|---|---|
| `:131` | Confirmed all ten rows are `SPLIT_BRAIN` and `ADJUDICATED`, with the elapsed 2026-10-09 deadline. `config/system-state-authorities.yaml:49,98,148,196,244,289,333,376,420,466` |
| `:132` | Confirmed declared-lane comparisons and earlier-head acceptance. `scripts/ai/aq-land:386–413`; `scripts/ai/aq-review-receipt:118,181` |
| `:133` | Refutation confirmed. `MODEL_COORDINATOR_CONFIG` is declared while model tiers come from literal mappings. `scripts/ai/lib/model_tiering.py:28,38–49` |
| `:134` | Confirmed the corrected switchboard source and the stale ledger reference. `ai-stack/switchboard/switchboard.py:461`; `config/system-state-authorities.yaml:289–330` |
| `:135` | Confirmed the exact schema path referenced at `config/model-coordinator.json:7` is absent at this head. Scope the row to that referenced file. |
| `:136` | Refutation confirmed. O1 was withdrawn and R2 uses `config/entry-point-shims.yaml`. `.agents/plans/single-owner-guards-20261119/DESIGN.md:132,145,186` |
| `:137` | Refutation confirmed. The task-record schema declares itself inactive, omits `gemini`, and is distinct from the active envelope. `config/schemas/delegation-task-record.schema.json:4,13`; `config/schemas/agent-dispatch-envelope.schema.json:17` |
| `:138` | **Correct this row and the corresponding lease language at `DESIGN.md:74`.** The JSON schema labels itself report-only. Switchboard has a per-tool lease admission evaluator that can deny calls, and the Nix service declaration sets `CAPABILITY_LEASE_ENFORCEMENT=1`. State the schema’s scope, the implemented per-tool boundary, and the separate question of live deployment. `config/schemas/capability-lease.schema.json:5`; `ai-stack/switchboard/capability_lease_gate.py:698–724`; `ai-stack/switchboard/switchboard.py:1238–1272`; `nix/modules/services/switchboard.nix:442` |
| `:139` | Refutation confirmed. The probe schema’s lane enum omits `gemini`. `config/qa-provider-probe-contract.schema.json:13` |
| `:140` | The blanket denial is refuted. OpenClaw documents Claude CLI authentication, and LiteLLM documents Claude Code subscription and Codex subscription support, including Codex from 1.109.0. Harness compatibility and provider terms remain open. [OpenClaw Anthropic provider docs](https://docs.openclaw.ai/providers/anthropic) · [LiteLLM subscription docs](https://docs.litellm.ai/docs/subscriptions) |
| `:142` | Confirmed PyPI 1.107.0 is affected. Docker applicability remains unverified. [LiteLLM advisory](https://github.com/advisories/GHSA-92x9-889m-jgmw) |
| `:143` | Confirmed both public records. Applicability to a particular OpenClaw candidate remains unverified. [CVE-2026-25253](https://raw.githubusercontent.com/CVEProject/cvelistV5/main/cves/2026/25xxx/CVE-2026-25253.json) · [CVE-2026-62201](https://github.com/openclaw/openclaw/security/advisories/GHSA-mgvr-6gvw-3rgr) |
| `:144` | Confirmed the two records apply to `langgraph-api`. The Graph API documents ordinary callable nodes and optional persistence, supporting the narrower claim that core graph execution has no intrinsic provider-key requirement. A specific deployment or checkpointer needs its own verification. [CVE-2026-55235](https://raw.githubusercontent.com/CVEProject/cvelistV5/main/cves/2026/55xxx/CVE-2026-55235.json) · [CVE-2026-55236](https://raw.githubusercontent.com/CVEProject/cvelistV5/main/cves/2026/55xxx/CVE-2026-55236.json) · [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) |

Rows `:141,145–147` retain their unverified status. The distinction between source declarations and deployed behavior also applies to the lease correction.

## MVP freeze readiness

Hold S0 until the revised design and tracker agree on the dependency graph and incorporate all three P1 contracts. S1 needs an explicit boundary for every guard it claims live. S2 and S1b need a shared candidate, authorization, and recovery contract. S4 and S3 need named live integration and intervention criteria, including S4’s parity and retirement checks and S3’s real routing receipt. S12 should audit the exact integrated subject on real dependencies, with successful, refused, and recovered operations in the evidence. The current J1–J5 wording cannot establish all of those outcomes. [Slice exits](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:200) · [MVP journeys](/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.claude/worktrees/agent-ab5b97e0a0cbd2ec8/.agents/plans/control-plane-consolidation-20261122/DESIGN.md:215)

Disposition: REVISE
Reviewer: Simurg@codex/GPT-6
