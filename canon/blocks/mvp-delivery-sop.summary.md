## Design, Build, and MVP Audit (owner directive 2026-09-27)

- Design/freeze: independent expert teams for PRD/plan; freeze MVP scope, contracts, owners, acceptance tests, rollback limits as PLAN_READY[_WITH_FOLLOWUPS]; reuse approved plans; record unavailable lanes, never fake consensus.
- Build: bounded slices, cheapest correct implementers; no per-slice expert round; keep atomic commits, evidence, gates, activation boundaries; reopen only for material scope change or critical correctness/data-loss/authority/security defects; first-pass review alternates models (reviewer != turn author, ping-pong ok).
- Declare MVP only when frozen E2E journeys pass with real dependencies and reproducible evidence; syntax/staged/simulated success is not readiness; record limitations; never inflate progress.
- At the MVP boundary restore full audit (independent code+runtime review, adversarial, UX, perf, observability, consensus) on one exact subject; only that supports release acceptance; security/containment activation needs own evidence + owner decision.
- Full text: `canon/blocks/mvp-delivery-sop.md`
