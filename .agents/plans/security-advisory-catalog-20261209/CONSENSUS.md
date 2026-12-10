# Consensus record: security advisory catalog PRD (2026-12-09)

Status: **PLAN_READY** (rev3 plus owner decisions of 2026-12-09). M1 and M2 are resolved:
- **M1 (owner):** use the recommendation. The catalog records and the `AQ-YYYY-NNNN` sequence live in the existing AIDB Postgres, in one transaction, with JSON exports to git for evidence. No new database.
- **M2 (owner):** there is no hard feature freeze. The governing criterion is system features and the ROI of tokens spent on system improvement. Slice 3 stays a lean visibility-only read path on the existing `/durable/sweeper` route, with no new GUI.

| Round | Role | Lane / model | Artifact | Verdict |
|---|---|---|---|---|
| rev1 | security architect | Codex (codex exec) | PRD-rev1.md (recovered from codex-architect.log after a sandbox write failure) | author |
| rev1 | independent reviewer | Claude Sonnet 5.5 subagent | REVIEW-rev1-claude-sonnet.md | PASS_WITH_FOLLOWUPS |
| rev2 | security architect | Codex | PRD-rev2.md | author |
| rev2 | independent reviewer | local Qwen3.6-35B (llama.cpp, 688 s) | REVIEW-rev2-local-qwen.md | PASS_WITH_FOLLOWUPS (concern 5 a false positive) |
| rev3 | security architect | Codex | PRD-rev3.md (owner decision REV3-REQUIREMENTS-owner-20261209.md) | author |
| rev3 | independent reviewer | Claude Sonnet 5.5 subagent | REVIEW-rev3-claude-sonnet.md | PASS_WITH_FOLLOWUPS, FREEZE: PLAN_READY_WITH_FOLLOWUPS |

**Unavailable lane:**
- Gemini was the planned reviewer. It returned 429 RESOURCE_EXHAUSTED ("Individual quota reached", resets ~102h from 2026-12-09 01:50 PST).
- First attempt: `aq-delegate gemini` failed with `unexpected argument`, a wrapper defect fixed in the tool-parity worktree.
- Queue a Gemini catch-up review of rev3 when quota returns (Rule 18, advisory).

**Open before slice 1:**
- **M1 (Medium):** name the physical store and the AQ id counter's transaction scope. Orchestrator recommendation: reuse the existing AIDB Postgres (kernel-CVE tables already there), with records and the sequence in one transaction and JSON exports for git evidence. No new database.
- **M2 (Medium):** the slice-3 dashboard conflicts with the 2026-11-27 "core MVP before GUI" direction. Recommendation: a visibility-only read path on the existing `/durable/sweeper` route, with no new UI. The owner must confirm that the 2026-10-27 feature freeze is lifted for this work.

**Lows to fold into slice briefs:**
- exploit-db/epss vocabulary does not imply an enabled adapter; fail closed.
- slice 2 explicitly removes `except: pass` at aq-radar-ingest:214-215.
- cite tier0 by symbol, not line.
- pin seed evidence (tool-eval reports) by committed snapshot + digest.
