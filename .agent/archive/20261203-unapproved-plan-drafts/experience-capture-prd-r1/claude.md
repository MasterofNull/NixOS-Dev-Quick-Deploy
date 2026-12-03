# Claude perspective: Simurg@claude/opus-5.5 (orchestrator)

Subject: .agents/plans/experience-capture-20261119/DESIGN.md (feat/experience-capture-prd e3df9f64a). Author: Claude Sonnet (architect sub-agent). The reviewer here is a different Claude model, so this is a perspective only; Codex, Gemini and local carry the independent verdicts.

I read sections D1-D10 in full.

Strengths: it extends agent-run-events rather than adding a store; it uses one join key (dispatch_id = run_id); it hashes plus redacts prompts with a fail-closed scan; it keeps the learning-attribution gate; the constants live in config; routing stays advisory; it never explores on gates; it includes a setting_change ledger; and its Goodhart limits are explicit.

Findings:
1. **P1, D6 and Acceptance: the review role has no defined outcome score.** The score s is defined only for landings (merged, rework, revert), but the MVP proof is "the same reviewer role across two models". The PRD needs a reviewer score. Proposal: s=1 for a REQUEST_CHANGES whose cited finding is fixed in a later commit, or for a PASS on a PR that has no revert or confirmed defect within 30 days. s=0 for a PASS followed by a confirmed defect or revert traced to the reviewed diff, or for a REQUEST_CHANGES finding later judged invalid by an independent lane. Anything else is unknown and not scored. Without this the headline comparison cannot be computed.
2. **P1, D6 routing rank: version recency can outrank evidence.** With rank = S*m_v, a new version sitting at its prior (about 0.7*1.0) beats a proven older version (0.9*0.6=0.54). That conflicts with "engineering first, not luck". Rank by the lower confidence bound (for example S - z*sd with shrinkage), or apply m_v only to cells at medium confidence or above. Until then, prior-driven cells are exploration candidates under D10, not rank winners.
3. **P2, D6 vs D10: the cell keys differ.** Scoring and promotion use (model_id, model_version, role); exploration and experiments use (model x role x task_type). Use the same key everywhere, with task_type added to the card cell (or explicitly rolled up), so a promoted setting applies to the cell the experiment measured.
4. **P2, D5: the post-merge CI "single record, no polling" has no trigger.** Name it, for example the daily rollup job checking merge-commit CI, or the existing main-CI watcher.
5. **P2, owner directive: the per-agent (Simurg instance) dimension is deferred to n>=10 cards.** Keep it in the key, as the PRD does, but say how instance-level divergence is surfaced before n>=10 (an alert, not a score).
6. **P3, D3: unredacted-hash comparison is fine** (a full SHA-256 is not a practical secret oracle). Note it in Residual Risk.
7. **P3, D10: 12 outcomes per arm is low statistical power at current volume** (about tens of outcomes per month). Acceptable while human approval stays in the loop; state the expected time to the first decision.

Disposition: PLAN_READY_WITH_FOLLOWUPS (after fixing 1 and 2). Recommend REVISE on those two before freeze.
