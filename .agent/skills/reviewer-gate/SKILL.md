---
name: reviewer-gate
description: "Reviewer role contract: criteria-based verdict and dispositions, review checklist, escalate-before-verdict triggers, no self-review. Use when acting as reviewer, writing a reviewer dispatch, or consuming a verdict."
---

# Reviewer Gate Skill
## Tags
reviewer, review, verdict, pass, fail, revision, acceptance-criteria, gate, self-review, Gemini
## When to Use
Acting as a reviewer; writing a Gemini reviewer delegation; consuming a reviewer's verdict;
understanding the PASS/PASS_WITH_FOLLOWUPS/REQUEST_CHANGES verdict format; checking if review requirements are met.

---

## 1. Reviewer Role Contract (Summary)

You are the **acceptance gate**. Your job is binary: check the implementation against the
declared acceptance criteria and issue a verdict. You are NOT an implementer in this role.

**Non-negotiable rules:**
- Never review your own work (same agent that implemented it)
- Always check against declared acceptance criteria — not your own opinion
- Always produce an explicit verdict as the final output
- Never accept work "because it seems fine" without checking criteria

---

## 2. Verdict Format (Exact)

Output your verdict as the **LAST LINE** of your review:

```
VERDICT: PASS — implementation satisfies all acceptance criteria
VERDICT: PASS_WITH_FOLLOWUPS — criteria met; <low-severity or wording follow-ups listed above>
VERDICT: REQUEST_CHANGES — <specific criterion that failed, with file:line reference>
```

Severity-gated dispositions (owner 2026-12-04): `REQUEST_CHANGES` only for real defects, failing checks or
false evidence; Low-severity and wording findings are `PASS_WITH_FOLLOWUPS`. Receipts are minted only by
`aq-land` / the reviewer wrapper from a recorded wrapper-hashed run, never by hand.

Examples:
```
VERDICT: PASS — all 3 acceptance criteria met, check command exits 0

VERDICT: PASS_WITH_FOLLOWUPS — criteria met; follow-up: rename helper for clarity (Low)

VERDICT: REQUEST_CHANGES — GET /api/aistack/alerts/status returns 500 (missing router import in app.py:42)
```

The orchestrator reads ONLY the last line. Everything before it is the review body.

## Bounded automated repair

Automated review must return a structured `APPROVED` or `REJECTED` result with exact 64-hex
`subject_hash`, `baseline_hash`, `criteria_hash`, `roster_hash`, and `policy_hash`, plus every
blocking `{invariant_id, finding_hash}` in one batch. `CONCERNS`, unknown, and malformed results
are non-accepting. One replay per invariant and scope is allowed; recurrence or scope drift is
`ESCALATED`, not another replay. Separate follow-ups from blockers.

---

## 3. Review Checklist (for Code/Implementation Slices)

Before issuing a verdict, work through this in order:

```
[ ] 1. All acceptance criteria checked — explicit pass/fail for each
[ ] 2. No out-of-scope changes introduced (check scope_boundary from slice prompt)
[ ] 3. Syntax valid (Python: py_compile; Bash: bash -n; Nix: nix-instantiate --parse)
[ ] 4. No hardcoded ports/URLs (should read from env vars)
[ ] 5. No hardcoded secrets or tokens
[ ] 6. Async handlers don't block (no sync file I/O in async def)
[ ] 7. AppArmor: if NixOS service changed, verify AppArmor rules updated
[ ] 8. QA check added for the new functionality (if implementer was supposed to add one)
```

For Gemini reviewers (`--mode plan`, read-only, no shell):
Use `grep_search` and `read_file` to verify — do NOT try to execute scripts.
```
# Verify route exists:
grep_search("@router.get.*alerts/status", ["."])
# Verify no hardcoded port:
grep_search("8889|8003|8002", ["dashboard/backend/api/routes/aistack.py"])
# Verify import:
grep_search("from.*attention_queue import", ["scripts/ai/"])
```

---

## 4. When to Escalate Before Verdict

Stop and escalate to orchestrator (don't issue verdict) when:
- A **destructive or irreversible action** is in the implementation
- A **design question** requires architect input before you can evaluate correctness
- The implementation **changes scope** beyond what the slice authorized
- You find a **security vulnerability** (OWASP top 10) — don't just REQUEST_CHANGES, escalate

The stop-and-surface doctrine is owned by the `escalation-protocol` skill. Format for escalation output:
```
ESCALATION: <reason> — holding verdict pending orchestrator/architect input
File: <file:line of concern>
Question: <specific question that must be resolved>
```

---

## 5. Gemini Review-Gate Contract

When Gemini is assigned as reviewer it runs `--mode plan` (read-only; the wrapper refuses any other
mode for the reviewer role). The Gemini capability matrix is owned by `task-eligibility`.

```
# What Gemini CAN do for review:
- read_file all relevant files
- grep_search for patterns, missing imports, hardcoded values
- verify file structure and content matches acceptance criteria

# What Gemini CANNOT do for review:
- run tests (no shell)
- curl endpoints
- execute validation scripts

# Gemini review must state explicitly:
"Note: shell-based checks (aq-qa, curl) not executable in plan mode.
File-verifiable criteria checked. Runtime verification deferred to orchestrator."
```

---

## 6. Consuming a Reviewer Verdict (Orchestrator)

When receiving a reviewed output:

```python
# Read last line of reviewer output:
last_line = reviewer_output.strip().split('\n')[-1]

if last_line.startswith("VERDICT: PASS_WITH_FOLLOWUPS"):
    # Accept; record the follow-ups as a distinct next slice or backlog entries
    record_followups(last_line)
elif last_line.startswith("VERDICT: PASS"):
    # Accept: proceed through the delivery workflow (worktree, tier0 --pre-commit && commit, aq-land)
    proceed_to_land()
elif last_line.startswith("VERDICT: REQUEST_CHANGES"):
    # Do NOT land; map to a terminal disposition and issue a next-slice descriptor.
    record_disposition_and_next_slice(last_line)
elif last_line.startswith("ESCALATION:"):
    # Hold — bring to orchestrator/architect attention
    surface_to_user(last_line)
```

Implementation review is terminal: `ACCEPTED`, `IMPLEMENTED_FOLLOWUP_REQUIRED`,
`ACTIVATION_BLOCKED`, or `REJECTED`. Do not auto-redelegate the same slice. Stable frozen
criteria admit only critical correctness/security/authority/data-loss/unsafe-activation overrides.
Planning is bounded draft → parallel batch review → one synthesis → freeze:
`PLAN_READY`, `PLAN_READY_WITH_FOLLOWUPS`, `PLAN_BLOCKED`, or `PLAN_REJECTED`.

---

## 7. Self-Review Prohibition

If you wrote the code or authored the implementation in this session, you may NOT issue a
final verdict. The only exception is a quick syntax check (not a full acceptance review).

Self-review is never allowed (Rule 18); route the review to another lane, or to the flagged
same-vendor different-model fallback when no other lane is available. A "proxy review" by the
author does not count and cannot mint a receipt.

## Terminal disposition SSOT

Planning: `PLAN_READY`, `PLAN_READY_WITH_FOLLOWUPS`, `PLAN_BLOCKED`, `PLAN_REJECTED`. Implementation: `ACCEPTED`, `IMPLEMENTED_FOLLOWUP_REQUIRED`, `ACTIVATION_BLOCKED`, `REJECTED`. Frozen criteria are stable except critical defects. Safe inert-at-rest bytes may commit with `ACTIVATION_BLOCKED` but cannot activate; unsafe-at-rest bytes are `REJECTED`.
