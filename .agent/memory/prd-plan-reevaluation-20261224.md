# PRD & Plan Re-Evaluation, 2026-12-24

Scope: `.agent/PROJECT-*-PRD.md` (105 files at start; 96 after). Status was not hand-typed into any tracker (Rule 20). No file deleted (Rule 12).

## Disposition table

| Disposition | PRD | Basis |
|---|---|---|
| RETIRED-ARCHIVED | ANTIGRAVITY-AUDIT-20261011 | Antigravity IDE lane retired; point-in-time audit, on main |
| RETIRED-ARCHIVED | ANTIGRAVITY-REVIEW-FIXES | Same; 2026-10-03 fixes merged |
| RETIRED-ARCHIVED | AQ-WORKSPACE-AGY-NATIVE-CLI | Google lane retired / headless CLI; ACTIVATION-AUDIT already cites archived path |
| RETIRED-ARCHIVED | DEPLOY-VALIDATION | 3-line point-in-time plan, merged |
| RETIRED-ARCHIVED | DP4-GUIDANCE-STATUS | Hotfix, evidence file 2026-10-14 on main |
| RETIRED-ARCHIVED | GEMINI-CODEX-CLEARANCE | One-off audit 2026-10-14 |
| RETIRED-ARCHIVED | BACKLOG-RECONCILIATION-20261115 | Preservation slice, done |
| RETIRED-ARCHIVED | RSI-TAKEOVER-20261002 | Takeover slice, plan dir tracker holds status |
| RETIRED-ARCHIVED | MAINTENANCE-CI-REPAIR | sweep-lanes fix; plan dir tracker holds status |
| REVISED | AGENTIC-WORKSPACE | Re-eval section added; delivered, HUD companion |
| REVISED | SOTA-DASHBOARD-COCKPIT | Re-eval section; new data sources, re-verify counts live |
| REVISED | ARCHITECTURE-CONSOLIDATION | Re-eval section on the pointer; rev 5 not equal to accepted |
| REVISED | SOTA-CODE-SCANNING | Re-eval section; CodeQL first-party fixes done |
| COMPLETED (candidate, not moved) | LOCAL-TOOL-ARGUMENT-GRAMMAR, LOCAL-VERIFIED-EDIT-COMPLETION | "IMPLEMENTED_PENDING_LIVE_DOGFOOD"; archive after dogfood |
| COMPLETED (candidate) | BEHAVIORAL-VERIFY-SHELL-QUOTING, LOCAL-AGENT-FAILURE-OBSERVABILITY | "ACCEPTED_PENDING_COMMIT" since Aug; confirm commit then archive |
| DEFERRED | Remaining PRDs (~87 not otherwise listed) (draft/active/design-only, incl. AQOS, LOCAL-INFERENCE-CONTRACT, VERIFIED-FACTORY, CHECK-KERNEL, QA-PROVIDER-PROBE) | Not verified obsolete; many dated Jul-Sep with no 2026-12 revision. Need owner/tracker-projected status before any move |

## Notes
- Referenced-by checks: only `ai-stack/agent-memory/MEMORY.md` (plain-text mention of the AUDIT PRD), evidence docs and plan trackers reference archived names, all plain text; no markdown links broken. Those references (not owned here) will point at the old path and should be updated in a follow-up.
- Not claimed: the CodeQL "100% first-party" and Wave 0-4 delivery statements come from the task brief, not independently re-verified in this pass.
