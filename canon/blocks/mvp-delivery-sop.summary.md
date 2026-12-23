## Design, Build, and MVP Audit (owner directive 2026-09-27)

- Independent expert teams review PRD/plan. Freeze MVP scope, contracts, owners, acceptance tests and rollback limits as PLAN_READY[_WITH_FOLLOWUPS]. Reuse approved plans. Record unavailable lanes and never fake consensus.
- Use bounded slices and cheapest correct implementers. Skip per-slice expert rounds. Keep atomic commits, evidence, gates and activation boundaries. Reopen only for material scope changes or critical correctness/data-loss/authority/security defects. Alternate first-pass reviewer models independently of authors (ping-pong allowed).
- Declare MVP only after frozen E2E journeys pass with real dependencies and reproducible evidence. Syntax, staging and simulation fall short. Record limitations and report progress accurately.
- Release acceptance requires full MVP audit on one exact subject (independent code/runtime review, adversarial, UX, performance, observability, consensus). Security/containment activation requires separate evidence and owner decision.
- Full text: `canon/blocks/mvp-delivery-sop.md`
