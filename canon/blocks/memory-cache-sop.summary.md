## Local Agentic Memory, Cache & Token Efficiency SOP (Canonical — all agents)

- Use local memory, cache and compaction first. Silent memory failures, ineffective compaction, ignored caches and uncontrolled tokens block delivery. Verify implementation and activation before claiming enforcement.
- Prep with `aq-resume`, `aq-session-start --task`, `aq-hints` and lean-ctx signatures/ranges. Avoid full history/files. Query AIDB `error-solutions` before debugging. Cap tool output at 3,000 chars and lead prompts with instructions.
- Seed AIDB and MemoryBroker, write `.agent/memory/<topic>.md`, update RESUME.json and PULSE.log. Use provider compaction or fresh-session handoff. Never archive/delete transcripts to fake compaction. Drop stale dumps/finished turns. Keep objective, acceptance, uncommitted files, live errors and memory pointers.
- Measure input tokens including cached. Budget: min(50k, 80% of window). Checkpoint and compact/handoff over budget. Report unknown usage. Compact at >2.5 MB, >25 turns or >50k tokens. Run `aq-session-compact --verify-usage` per provider adapter (exit 0 requires measured decrease).
- Delegate only objective, paths, acceptance and constraints. Use lean tools and live `aq-tool`. No history/transcripts or polling loops. Start panes in standby and shut down only their workspace. Enable stack-specific plugins per project (`aq-payload-audit` flags unused).
- Full text: `canon/blocks/memory-cache-sop.md`
