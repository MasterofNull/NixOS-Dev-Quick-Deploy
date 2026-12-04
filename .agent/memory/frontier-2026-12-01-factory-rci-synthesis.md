---
topic: frontier-2026-12-01-factory-rci-synthesis
date: 2026-12-01
author: Simurg@gemini/antigravity#8def0e59
full_report: .agent/research/2026-12-01-frontier-ingestion-synthesis.md
---

# Memory Topic: Verification-First Software Factories & Recursive Collective Intelligence (2026-12-01)

High-signal engineering rules distilled from 5 ingested sources (Anthropic Rust API migration, arXiv:2611.32606v1 RCI, Boris Cherny `XFYUKBPfUMw`, Cole Medin `I2uKGtp57r8`, IndyDevDan `qZ2tkItN5Us`):

1. **Verification > Generation (Anthropic):** When porting code + tests together, agents silently weaken assertions (`>100` weakened assertions in a 98%-passing suite that only matched 25% of live traffic). Always gate co-edited code+tests against assertion-weakening and verify behavior against an independent oracle (live shadow traffic or frozen reference).
2. **Nondeterminism-Safe Privacy-Preserving Shadowing (Anthropic):** Run LLM inference once, replay model output to candidate, compare deterministic pre/post stages via `{step, piece, first_diff_byte, old_len, new_len}` fingerprints — never log raw user text. Group by fingerprint and assign 1 worker per unique bug class.
3. **3-Output Memory Loop (Anthropic + Cole Medin):** Every human/review correction becomes three artifacts: (1) a concise rule in `CLAUDE.md`/`canon/`, (2) a repo-wide search for the same mistake, and (3) a permanent test/lint/dual-change merge check.
4. **Equal-Budget Ladder & Split-Fact Forwarding (arXiv:2611.32606v1):**
   - Multi-agent debate/blackboard under shared info stays `<=` compute-matched majority vote (`Vote@n_B`). Only a stronger reviewer selecting among outputs beats the vote on shared info.
   - Multi-agent collaboration beats `Pass@n_B` (Level 3, `+31–33 pp` at 27B) **only when decisive facts are split and forwarded verbatim without persuasive commentary**.
   - Encoding hub/relay roles directly in prompts reaches Level 3 at `<50%` token cost vs emergent self-organization.
   - Gated RSI requires paired statistical gain (`d >= 1.645 SE`) on **fresh, never-reused confirmation slices**, reporting **token cost beside accuracy** to catch cheaper-behavior gaming.
   - Use Shapley credit (split shared findings, penalize false claims at author) to prevent duplicate-claim spam.
5. **CLI-First, Worktrees, & Human ON the Loop (Boris Cherny + Cole Medin + IndyDevDan):**
   - Keep root `CLAUDE.md` short; place subsystem guidance in nested directory files.
   - Treat headless agents as composable Unix utilities (`stdin -> JSON stdout`) isolated in git worktrees.
   - Move from In-Loop (1x, synchronous prompting) -> Near-Loop (10x, Software Factory + Attention Queue) -> Out-Loop (100x, Living Software with Agents Watching Agents observability).
   - Protect the 5 durable moats: Data, Taste, Agentics, Brand, Server-Side Capabilities.
