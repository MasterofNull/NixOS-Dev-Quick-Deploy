# Harness-First Evidence: RSI Self-Healing Knowledge Enrichment

## Objective
Wire existing knowledge and safety sources directly into the autonomous RSI self-healing pipeline with zero bespoke engines (pure wiring of existing tools):
1. Add strictly token-bounded, fail-open `build_remediation_context(issue_summary, files=None, max_tokens=1600)` and DropSpec-safe `format_remediation_context_md(ctx)` in `scripts/ai/lib/causal_context.py`, fusing:
   - Unified Causal Context Packet (`build_causal_context_packet`: Beads + bi-temporal `MemoryBroker` `:8003` + live Tempo traces `:3200` + `config/ci-checks.json` owning tests)
   - CVE & Advisory Posture (`config/advisory-origins.json` + local CycloneDX 1.5 VEX / `config/advisory-catalog-seeds.json`)
   - Anti-Pattern Guards (`config/semgrep/aq-os-taint.yaml` keyword-matched active rule IDs & messages)
   - Local Prior-Art & Frontier Index (`.agent/memory/research-*.md` + `.agents/plans/frontier-evidence-intake/sources.yaml`, fast offline)
2. Wire active callers (Rule 23):
   - `scripts/ai/aq-alert-to-drop`: enrich every Tier-1 self-healing drop prompt with bounded, `DropSpec.from_file`-safe remediation context and `remediation_context_available` / `remediation_sources` metadata.
   - `scripts/ai/aq-rsi`: add `aq-rsi enrich <incident-id> [--max-tokens N] [--json]` and wire remediation context summary into `aq-rsi report`.
   - `scripts/ai/aq-health-spider`: attach `remediation_context_available: true` and `remediation_sources` to pushed alerts/NATS events and pass `AQ_REMEDIATION_CONTEXT_AVAILABLE=1` when triggering `aq-alert-to-drop --once`.
3. Add comprehensive unit/integration tests in `scripts/testing/test-rsi-knowledge-enrichment.py` and register in `config/ci-checks.json`.

## Workflow/Session IDs
- Branch: `feat/rsi-self-healing-knowledge-enrichment`
- Worktree: `/tmp/wt-rsi-knowledge-enrichment` (branched from `origin/main` `b79d744ca`)
- Author lane: `gemini` (Prototype-First SOP: local commit pending owner live validation & PR)

## Delegation Decision
- Implemented in isolated worktree `/tmp/wt-rsi-knowledge-enrichment` branched from `origin/main` per Owner Prototype-First SOP (no push/PR yet; main checkout untouched).

## Commands Executed
- `python3 scripts/testing/test-rsi-knowledge-enrichment.py -v`
- `python3 scripts/testing/test-alert-to-drop.py -v`
- `python3 scripts/testing/test-causal-context-packet.py -v`
- `python3 scripts/testing/test-aq-rsi.py -v`
- `nix fmt -- --fail-on-change`
- `python3 scripts/governance/check-python-types.py --staged`
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`
- `bash scripts/governance/tier0.d/check-consumer-sync.sh`
- `bash scripts/testing/check-harness-first-pr-evidence-gate.sh`
- `nix eval --raw "path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath"`

## Validation Evidence
- `test-rsi-knowledge-enrichment.py`: PASS — verifies all 4+ sources fused under strict token budget (1600 and tight 140 cap), offline fail-open behavior, `DropSpec.from_file` safety on enriched drops, `aq-rsi enrich` / `report` CLI, and `aq-health-spider` pass-through.
- `test-alert-to-drop.py`: PASS — zero regressions on tier classification, dedup cooldown, dry-run, and `DropSpec.from_file` validation.
- `test-causal-context-packet.py`: PASS — zero regressions on causal context packet v2, bi-temporal filtering, budget enforcement, and FastAPI observability route.
- `test-aq-rsi.py`: PASS — zero regressions on `aq-rsi` report/status/pending/approve flows.
- Static & Nix gates (`nix fmt -- --fail-on-change`, `check-python-types.py --staged`, `check-ci-test-coverage.sh`, `check-consumer-sync.sh`, `check-harness-first-pr-evidence-gate.sh`, `nix eval`): PASS.

## Rollback Plan
- `git revert` of the local commit cleanly restores `scripts/ai/lib/causal_context.py`, `scripts/ai/aq-alert-to-drop`, `scripts/ai/aq-rsi`, `scripts/ai/aq-health-spider`, `config/ci-checks.json`, and removes `scripts/testing/test-rsi-knowledge-enrichment.py` and this evidence doc.

## Residual Risk
- Low: local VEX/CVE summary reads local JSON catalogs (`config/advisory-origins.json`, `config/advisory-catalog-seeds.json`, and optional CycloneDX VEX files) offline to guarantee `<500ms` non-blocking latency; live `osv-scanner`/`vulnix` scans remain explicitly gated behind `aq-advisory-sync --run-live`.

## Hint Feedback
- `DropSpec._INJECTION_PATTERNS` rejects `; \w` (such as `; do` or `; log`), backticks, `$(`, `&&`, and `||`; `_sanitize_drop_safe()` in `format_remediation_context_md()` neutralizes these deterministically so enriched drops always pass `DropSpec.from_file`.
