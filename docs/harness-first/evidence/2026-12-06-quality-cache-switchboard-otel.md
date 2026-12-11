# Restore hybrid-coordinator quality cache writes and trace ai-switchboard routing

## Objective

Base commit `6ab2cd484` (origin/main, including PR #957). Fix the 0%-hit / 0-write `quality_cache_stats` bug in `hybrid-coordinator`, wire fail-open OpenTelemetry span emission into `ai-switchboard`, and declare the OTLP SDK packages and collector endpoint in `nix/modules/services/switchboard.nix`. The review fixes also preserve retrieval-only results, enforce query eligibility on writes, and make the tracing tests directly executable.

## Workflow/Session IDs

Worktree `.agents/delegation/worktrees/codex-20261206-095921-cu75qg`, branch `delegate/codex-20261206-095921-cu75qg`, Codex task `codex-20261206-095921-cu75qg`. Pre-fix HEAD was `a45194889d178361679d791fd0cf9376a9971c03` after cherry-picking Slice A3 (`d6f241c2e`) onto the updated base. Post-fix validation ran against the four files in the review-fix commit containing this record.

## Delegation Decision

Bounded implementer slice dispatched to Codex (`gpt-6.2-sol`) under Gemini 4 Neon orchestrator (Rule 17/18; Claude session closed until Dec 9 12:59am). Independent review performed by Gemini via `aq-land`.

## Commands Executed

Pre-fix live probes on running host:

```sh
curl -s http://127.0.0.1:8003/status | jq '.quality_cache_stats'
curl -s http://127.0.0.1:3200/api/search/tag/service.name/values
```

Original Slice A3 validation in its implementation worktree:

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

Review regression reproduction at the pre-fix HEAD, with only the new cache tests applied:

```sh
python3 -m pytest -q --tb=short ai-stack/mcp-servers/hybrid-coordinator/tests/test_query_quality_cache.py
output=$(python3 scripts/testing/test-switchboard-tracing.py 2>&1)
tracing_exit=$?
printf 'Script exit: %s\n' "$tracing_exit"
printf 'Script output: %s\n' "${output:-<empty>}"
if ! printf '%s\n' "$output" | rg -q '^Ran 5 tests'; then
    printf 'FAIL: direct invocation did not report 5 executed tests\n'
    exit 1
fi
exit "$tracing_exit"
```

Review-fix validation:

```sh
python3 scripts/testing/test-switchboard-tracing.py
python3 scripts/testing/test-local-inference-l2b.py
python3 -m pytest -q ai-stack/mcp-servers/hybrid-coordinator/tests/test_query_quality_cache.py \
  scripts/testing/test-switchboard-tracing.py \
  scripts/testing/test-switchboard-local-runtime-health.py
bash scripts/testing/check-harness-first-pr-evidence-gate.sh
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

Original Slice A3 unit tests:

```text
..................                                                       [100%]
18 passed in 2.40s
```

Pre-fix review failures (pytest exit 1, output excerpts):

```text
E     {'cache_misses': 1} != {'cache_misses': 0}
E     {'total_queries': 1} != {'total_queries': 0}
E   AssertionError: assert {'cache_metad...e an answer.'} == {'results': {...ore': 0.91}]}}
E   assert 1 == 0
FAILED ai-stack/mcp-servers/hybrid-coordinator/tests/test_query_quality_cache.py::test_retrieval_only_bypasses_response_cache[empty]
FAILED ai-stack/mcp-servers/hybrid-coordinator/tests/test_query_quality_cache.py::test_retrieval_only_bypasses_response_cache[populated]
FAILED ai-stack/mcp-servers/hybrid-coordinator/tests/test_query_quality_cache.py::test_short_query_does_not_enter_response_cache
3 failed, 9 passed in 1.11s
```

The pre-fix tracing invocation returned success without running any test. The test-count check exited 1:

```text
Script exit: 0
Script output: <empty>
FAIL: direct invocation did not report 5 executed tests
```

Review-fix validation output excerpts (exit 0 for each command):

```text
Ran 5 tests in 0.456s

OK
PASS: 16 local-inference L2B checks
18 passed, 24 warnings in 1.59s
```

The pytest warnings came from existing FastAPI `on_event` handlers. A separate run of the standalone entrypoint with one forced assertion failure executed five tests and exited 1.

## Rollback Plan

- Purely additive OTLP instrumentation (fail-open when collector or SDK unavailable) and bounded quality-score derivation for valid non-empty responses (errors/empty/truncated responses remain rejected).
- Rollback: `git revert` this commit and redeploy `nixos-rebuild switch`.

## Residual Risk

- Post-rebuild live check required to confirm `quality_cache_stats.cache_writes > 0` and `"ai-switchboard"` in Tempo `service.name` tags.

## Hint Feedback

- No hint updates required; live `:8003/status` and Tempo `:3200` checks surfaced both defects directly.
