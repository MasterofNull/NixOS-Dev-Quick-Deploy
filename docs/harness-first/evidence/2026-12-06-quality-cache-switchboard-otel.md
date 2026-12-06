# Restore hybrid-coordinator quality cache writes and trace ai-switchboard routing

## Objective

Base commit `1996318db53d29e6b38a9938ebdd8dc0d123571d` (origin/main). Fix the 0%-hit / 0-write `quality_cache_stats` bug in `hybrid-coordinator`, wire fail-open OpenTelemetry span emission into `ai-switchboard`, and declare the OTLP SDK packages and collector endpoint in `nix/modules/services/switchboard.nix`.

## Workflow/Session IDs

Worktree `.agents/delegation/worktrees/codex-20261206-082814-0vcr4q`, branch `delegate/codex-20261206-082814-0vcr4q` (Codex task `codex-20261206-082814-0vcr4q`, commit `d7d33f68e`).

## Delegation Decision

Bounded implementer slice dispatched to Codex (`gpt-6.2-sol`) under Gemini 4 Neon orchestrator (Rule 17/18; Claude session closed until Dec 9 12:59am). Independent review performed by Gemini via `aq-land`.

## Commands Executed

Pre-fix live probes on running host:

```sh
curl -s http://127.0.0.1:8003/status | jq '.quality_cache_stats'
curl -s http://127.0.0.1:3200/api/search/tag/service.name/values
```

Post-fix validation in worktree:

```sh
nix-instantiate --parse nix/modules/services/switchboard.nix >/dev/null
python3 -m py_compile ai-stack/mcp-servers/hybrid-coordinator/http_server_impl.py \
  ai-stack/mcp-servers/hybrid-coordinator/extensions/quality_cache.py \
  ai-stack/mcp-servers/hybrid-coordinator/tests/test_query_quality_cache.py \
  ai-stack/switchboard/switchboard.py scripts/testing/test-switchboard-tracing.py
python3 -m pytest -q -W error::RuntimeWarning -W ignore::DeprecationWarning \
  ai-stack/mcp-servers/hybrid-coordinator/tests/test_query_quality_cache.py \
  ai-stack/mcp-servers/hybrid-coordinator/tests/test_http_query_runtime_optimization.py \
  scripts/testing/test-switchboard-tracing.py \
  scripts/testing/test-switchboard-local-runtime-health.py
```

## Validation Evidence

Pre-fix live `:8003/status`:

```json
{"total_queries": 1016, "cache_hits": 0, "cache_misses": 1016, "cache_writes": 0, "hit_rate": 0.0, "cache_size": 0, "cache_max_size": 1000, "active": true}
```

Pre-fix live Tempo `:3200`:

```json
{"tagValues": ["aidb", "hybrid-coordinator"]}
```

Post-fix unit tests:

```text
..................                                                       [100%]
18 passed in 2.40s
```

## Rollback Plan

- Purely additive OTLP instrumentation (fail-open when collector or SDK unavailable) and bounded quality-score derivation for valid non-empty responses (errors/empty/truncated responses remain rejected).
- Rollback: `git revert` this commit and redeploy `nixos-rebuild switch`.

## Residual Risk

- Post-rebuild live check required to confirm `quality_cache_stats.cache_writes > 0` and `"ai-switchboard"` in Tempo `service.name` tags.

## Hint Feedback

- No hint updates required; live `:8003/status` and Tempo `:3200` checks surfaced both defects directly.
