## Recursive Self-Improvement (RSI) Closed-Loop SOP (Canonical — all agents)

- Each slice: Detect/Measure → Diagnose/Register → Seed/Dogfood → Synthesize Guards → Reuse. Record all findings and instrument gaps.
- Use the tier0 wrapper without nesting `aq-gate-checkout`.
- Log all errors/friction/limits, fixed or deferred, in `.agent/memory/issues-backlog.md` ([STATUS] SCOPE — desc — root cause; Severity; Action; File ~line); log mitigations in `.agent/WORKAROUND-REGISTER.md`.
- Seed MemoryBroker (`POST :8003/api/memory/facts`) + AIDB `error-solutions`/`best-practices`/`skills-patterns` (`scripts/data/seed-rag-knowledge.py`); write `.agent/memory/<topic>.md`. Add a regression test or tier0.d check.
- For owner acts (sudo/rebuild/systemctl, irreversible/outward-facing), ask a plain numbered CLI question with a recommended default and await the reply. No self-approval or inbox/queue/approval command.
- Closeout: root cause, backlog/register, facts+RAG, guard, evidence in `HANDOFF.md` + `PULSE.log`.
- Full text: `canon/blocks/recursive-self-improvement-sop.md`
