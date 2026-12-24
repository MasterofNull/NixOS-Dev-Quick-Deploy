---
name: slice-authoring
description: "Write a bounded delegation brief: objective, scope boundary, acceptance criteria, checks/caps block, findings ledger. Use before dispatching any sub-agent or writing a slice prompt."
---

# Slice Authoring Skill
## Tags
slice, delegation, context, prompt, handoff, acceptance-criteria, scope, sub-agent, implementer, token_budget, check_command, turn_cap
## When to Use
Writing a delegation prompt for Gemini/Codex/Local; structuring a sub-agent task; defining
acceptance criteria; determining what context to include vs exclude; assigning a role to a delegatee.

---

## 1. Minimal Viable Slice Context

A well-formed slice prompt contains exactly this — no more, no less:

```yaml
slice_objective: <1-2 sentences — what to build, not how>
role: implementer  # or reviewer, architect
phase: Phase 86

# Frontier Parity (W4-S2): Mandatory execution controls & checks-over-plans
check_command: python3 scripts/testing/test-feature.py
token_budget: 15000
turn_cap: 8

# Active Wiring Contract (Rule 23 — anti-shelfware; no caller = rejected at design gate)
wiring_contract:
  producer: <service, script, module, or package being added>
  active_callers:
    - <exact existing file/daemon/hotkey/workflow that invokes it in the hot path>
  integrates_with: <existing path it routes through or replaces>
  live_traffic_proof: <non-/health metric, NATS counter delta, log event, or rendered PNG>

relevant_files:
  - scripts/ai/lib/attention_queue.py   # paths only — agent reads them
  - dashboard/backend/api/routes/aistack.py

acceptance_criteria:
  - GET /api/aistack/alerts/status returns 200 with {"queue_depth": N, "pending": [...]}
  - the check_command exits 0 after the change
  - No new AppArmor denials in journalctl -u apparmor.service

constraints:
  - Port from options.nix only — never hardcode 8889
  - NoNewPrivileges=true on this service — use ix not Ux for AppArmor subprocess rules
  - Async handlers only — no blocking I/O in FastAPI routes

reference_skills:
  - testing-patterns   # for http_get tuple, QA check authoring
  - coordinator-api    # if touching coordinator routes

resume_checkpoint: .agent/collaboration/RESUME.json
ledger_path: .agents/delegation/ledger/<dispatch-id>.jsonl
findings_path: .agents/delegation/findings/<dispatch-id>.jsonl
```

---

## 2. Mandatory Verification & Cap Fields (W4-S2)

Every slice brief MUST declare:
1. `check_command`: A single runnable verification command that asserts end-state correctness without relying on unvalidated plans.
2. `token_budget`: The upper ceiling of tokens allocated for this slice to prevent runaway context.
3. `turn_cap`: The maximum allowed agent conversation turns before halting and reporting back to the orchestrator.
4. `wiring_contract` (`producer`, `active_callers`, `integrates_with`, `live_traffic_proof`): Every new service, script, daemon, or package MUST name at least one live caller in the active stream and a non-`/health` traffic proof (enforced mechanically by `scripts/governance/tier0.d/check-active-wiring.sh`).

A slice brief missing any of these fields is invalid and will be rejected by `test-slice-authoring-lint.py` / design gate.

---

## 3. What to Include vs Exclude

This section owns context slicing for sub-agents; `context-efficiency` and `multi-agent-collab` link here.

| Include | Exclude |
|---------|---------|
| File paths (not content) | Full HANDOFF.md (link to it) |
| Acceptance criteria as explicit conditions | Previous agent outputs |
| 1-2 constraints most likely to bite | Full AGENTS.md |
| Skill names (not skill content) | Unrelated file contents |
| RESUME.json path for recovery | Full session history |
| Known gotchas specific to this slice | General system orientation |

**Why**: A sub-agent receiving 6000 tokens of context will spend its budget parsing noise.
A sub-agent receiving 500 tokens of signal will deliver better output.

---

## 4. Acceptance Criteria Format

Good acceptance criteria are binary — pass or fail, no ambiguity:

```
# GOOD:
- GET /api/route returns 200 with field "status" == "ok"
- The slice's check command exits 0 (name it exactly)
- File X contains pattern Y (verifiable with grep_search)
- No Python syntax errors (py_compile passes)

# BAD:
- "The code should work correctly"
- "The dashboard looks good"
- "Performance is acceptable"
- "Handle edge cases"
```

For Gemini in `plan`/`auto_edit` (no shell; capability matrix in `task-eligibility`): use file-verifiable criteria only:
```
- acceptance_criteria:
  - The file scripts/ai/aq-alerts contains a function named format_alert_line
  - The file imports attention_queue from scripts/ai/lib/attention_queue.py
  - No obvious syntax errors visible in the Python code
```

---

## 5. Role Assignment in Delegation Prompt

```bash
# In delegate-to-gemini (reviewer role forces --mode plan):
scripts/ai/delegate-to-gemini --role implementer --prompt-file .agents/delegation/outputs/<id>.prompt.txt

# In delegate-to-local:
scripts/ai/delegate-to-local --mode agent --role implementer --prompt-file .agents/delegation/outputs/<id>.prompt.txt

# In Codex:
scripts/ai/delegate-to-codex --role implement --prompt-file .agents/delegation/outputs/<id>.prompt.txt
# (include "Your role: implementer" in the prompt text)

# Per-wrapper --role values: see the role-contracts skill. Always pass an explicit model (Rule 17).
```

Role assignment in the prompt also sets the context tone:
- `implementer`: tell it exactly what to build, where, and what done looks like
- `reviewer`: give it the implementation + acceptance criteria; ask for explicit verdict
- `architect`: give it the problem space; ask for design + risk analysis

---

## 6. Slice Boundaries (Scope Control)

Before writing the slice prompt, declare the scope boundary explicitly:

```
scope_boundary:
  in_scope:
    - dashboard/backend/api/routes/aistack.py  (add 1 route)
    - scripts/testing/harness_qa/phases/phase86.py  (add check)
  out_of_scope:
    - Any changes to ai-stack/ services
    - NixOS module changes
    - Other dashboard routes
```

This prevents the implementer from "helpful" scope creep that breaks other things.

Owned paths (enforced): write the `in_scope` globs, one per line, to `.agents/delegation/owned/<branch-slug>.txt` (or pass `aq-land --owned FILE`); `aq-land` stops in preflight, before any review, if the branch changes a file outside them.

---

## 7. Token Budget by Agent

Per-lane budgets live in `config/model-coordinator.json` (lane context sizes) and
`config/brief-caps-tiers.json` (tier caps; see section 9). Local output is also bounded by
`_LOCAL_MAX_TOKENS_HARD_CEILING` (`ai-stack/mcp-servers/hybrid-coordinator/extensions/ai_coordinator.py:430`).
Rules of thumb: Gemini prompts stay small (large prompts hit routing 429; split a slice that exceeds
about 1500 tokens of prompt plus context); Codex takes large prompts via `--prompt-file`; local direct
mode has no tool access and works best under about 512 prompt tokens.

---

## 8. VERDICT Request (for Reviewer Slices)

When assigning reviewer role, always request an explicit verdict at the end:

```
After reviewing, output your final verdict as the LAST LINE in this exact format:
VERDICT: PASS|PASS_WITH_FOLLOWUPS|REQUEST_CHANGES — <one-line reason>

REQUEST_CHANGES only for real defects, failing checks or false evidence (see `reviewer-gate`).
If REQUEST_CHANGES: list specific changes needed with file:line references.
```

The orchestrator maps review input to `ACCEPTED`, `IMPLEMENTED_FOLLOWUP_REQUIRED`,
`ACTIVATION_BLOCKED`, or `REJECTED`; findings create a distinct next-slice descriptor, never an
automatic same-slice re-delegation. Planning freezes as `PLAN_READY`,
`PLAN_READY_WITH_FOLLOWUPS`, `PLAN_BLOCKED`, or `PLAN_REJECTED`.

Terminal disposition SSOT: planning `PLAN_READY`, `PLAN_READY_WITH_FOLLOWUPS`, `PLAN_BLOCKED`, `PLAN_REJECTED`; implementation `ACCEPTED`, `IMPLEMENTED_FOLLOWUP_REQUIRED`, `ACTIVATION_BLOCKED`, `REJECTED`. Frozen criteria are stable except critical defects. Safe inert-at-rest bytes may commit with `ACTIVATION_BLOCKED` but cannot activate; unsafe-at-rest bytes are `REJECTED`.

---

## 9. Checks and Caps Blocks (frontier items yt-checks-over-plans-goal, lanes-token-caps-in-brief; owner-approved 2026-11-18)

Every brief carries a `checks:` block (done is test-proven) and a `caps:` block (per-task token and turn ceiling):

```yaml
checks:
  command: python3 scripts/testing/test-feature.py   # deterministic; exit code decides
  end_state: exit 0 and the last line is OK          # what a pass looks like
caps:
  tier: medium              # small | medium | large
  input_tokens: 12000       # optional override of the tier default
  output_tokens: 4000       # optional override
  max_turns: 8              # optional override
  stop_condition: stop and report to the orchestrator when any cap is hit
```

Defaults below ship in `config/brief-caps-tiers.json` (override the file with `AQ_BRIEF_TIERS_FILE`). When the lane context size is known (`AQ_BRIEF_LANE_CTX`, or `AQ_BRIEF_LANE_MODEL` naming a `config/model-coordinator.json` model), tier caps are clamped to 50% (input) and 25% (output) of it; explicit values in the brief are kept and flagged.

| Tier | input_tokens | output_tokens | default max_turns |
|------|-------------|---------------|-------------------|
| small | 2000 | 500 | 4 |
| medium (default) | 12000 | 4000 | 8 |
| large | 24000 | 8000 | 12 |

The flat fields `check_command`, `token_budget`, `turn_cap` (section 2) remain accepted as aliases.

Enforcement schedule: a missing `checks.command` was a WARN until the 2026-12-02 checkpoint and is a FAIL since that date (`AQ_BRIEF_CHECKS_FAIL_FROM=YYYY-MM-DD|never` overrides it). A bad tier or non-positive cap is always a FAIL. Parser and validator: `scripts/ai/lib/brief_caps.py` (`validate FILE`), tests `scripts/testing/test-brief-caps.py`.

What is enforced vs measured: `delegate-to-local --prompt-file BRIEF` passes `caps.output_tokens` as `--max-tokens` when `--max-tokens` is not given (enforced). Input tokens, turns and the other lanes (codex, gemini, claude) are measured only: actuals go to `<delegation-dir>/brief-caps.jsonl` and `aq-scoreboard` prints over-cap and unknown counts. The savings claim from the source (lanes) is unvalidated until that log has data.

---

## 10. Durable Findings Checkpoints (S2, facts-only)

Every dispatched worker appends verified facts as it works to `findings_path` via `scripts/ai/aq-ledger finding` (the delegation wrappers wire `ledger_path` and `findings_path` automatically):

```bash
scripts/ai/aq-ledger finding --id <dispatch-id> --kind <root_cause|fix|test|fact> \
  --fact "<verified fact>" [--evidence-ref <path:line>] [--command "<cmd>"] \
  [--outcome <pass|fail>] [--commit-sha <sha>]
```

- **Append as you go**: record each finding immediately after verification — do not wait until task end.
- **Facts-only, verbatim forwarding**: record only verified facts (root cause found, fix made with commit SHA, tests run with exact pass/fail line, or verified file/behavior facts). Do not write speculative commentary, plans, or unverified claims.
- **Never mutate the ledger**: subagents append only to `findings_path`; the delegation wrapper owns `ledger_path`.
- **On crash or re-dispatch**: `aq-ledger resume-brief <dispatch-id>` renders every recorded finding verbatim and instructs the resuming worker to verify those facts instead of re-deriving them from scratch.

---

## 11. Convergence, Termination-Lag, and Owned-Scope Gates

1. **Convergence Check (no sibling duplicates)**: Whenever the target domain already exists (`domain_exists: true`), the slice MUST declare `convergence_action: extends | replaces` and a non-empty `target_artifact` (enforced by `config/policies/ouros-wiring.rego`). Do not create sibling duplicate scripts, shadow registries, or parallel CLIs when an existing artifact can be extended or replaced.
2. **Termination-Lag Early-Stop Rule**: Once all deterministic acceptance checks (`check_command` / `checks.command`) pass, stop immediately and report exact changes and test outputs. Do not perform extra speculative refactors, opportunistic cleanups, or unrequested side-quests after green.
3. **Owned-Scope Boundary**: Every delegation brief MUST list the exact owned files. Subagents MUST NOT edit, format, or create files outside their declared owned list (also enforced by `aq-land --owned`).
