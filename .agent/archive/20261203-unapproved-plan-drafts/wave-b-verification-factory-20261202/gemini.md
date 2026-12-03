# gemini — round contribution (recorded from headless dispatch)

_From dispatch `gemini-20261202-124306-7m1s39` (delegate-to-gemini, plan mode)._

CONCERNS

1. **Scope, Security & Parity Defects:**
   - **Punitive Contradiction & Schema Drift:** Wave B bans punitive scoring, yet [DESIGN.md](file:///home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/plans/upstream-contributions-20261201/DESIGN.md#L21-L32) §3 assigns `-0.3/-1.0/-2.0` penalties and uses `commit_cherry_picked` vs. F2's `cherry_picked`. Convert negatives to `0.0` + hard preflight blocks and unify outcome keys.
   - **Prompt Injection (U1):** Auto-parsing untrusted upstream `CONTRIBUTING.md`/templates to decide `ai_policy` is an OWASP indirect-injection risk. Require human-verified entries in `config/upstream-allowlist.json` (fail-closed on unknown/stale repos).
   - **Gamability & Bypass (F1/F2):** F2's `+0.3` bug-surfacing bonus must require independent confirmation (Rule 23). F1 only scans `scripts/testing/test-*.py` (misses `pytest`/Rust tests) and should surface `# assertion-change:` tags to reviewers rather than silently passing.
   - **Packaging & Baseline (F3):** Add Nix derivation packaging (Language-by-Role requires packaged binary) and a bounded/offline baseline so the already-timing-out Python script does not block shadow parity.

2. **Avoid Bespoke Code:**
   - **F1:** Use `semgrep`/`ruff` for skip/weak-assert rules; limit custom `ast` strictly to staged assertion-count diffs.
   - **U2:** Wrap `gh pr view --json` instead of a custom GitHub client.

3. **Freeze Readiness:**
   - Not `PLAN_READY` as written. Fix the 4 items above, then freeze F1–F4 + U1–U3 as `PLAN_READY`.
