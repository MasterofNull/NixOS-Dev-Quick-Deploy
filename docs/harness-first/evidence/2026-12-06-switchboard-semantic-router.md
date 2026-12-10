# Switchboard semantic router rebase

## Objective

Replay Slice B (`39851564f`) on top of PR #961 (`c4256b33b`) and preserve fail-open OpenTelemetry spans, L0 policy routing, L1 centroid routing, the L2 SMALL_RESIDENT shadow tie-breaker, and the `/health` tier counters and latency totals. Register the standalone semantic routing suite in CI and refresh the L2b source pin.

## Workflow/Session IDs

- Integration target is Round 1, PR #963.
- Headless delegate session `codex-20261206-171111-ef2qbu`, branch `delegate/codex-20261206-171111-ef2qbu`.

## Delegation Decision

The orchestrator assigned one isolated rebase slice. The delegate resolved the conflicts and ran the specified local checks. The orchestrator owns Tier 0, independent review, and integration.

## Commands Executed

- `git cherry-pick 39851564f`
- `git cherry-pick afbda35df`
- `python3 scripts/testing/test-switchboard-semantic-routing.py`
- `python3 scripts/testing/test-switchboard-tracing.py`
- `python3 scripts/testing/test-local-inference-l2b.py`
- `basedpyright scripts/testing/test-switchboard-semantic-routing.py`
- `ruff check scripts/testing/test-switchboard-semantic-routing.py`
- `python3 -m py_compile ai-stack/switchboard/switchboard.py scripts/testing/test-switchboard-semantic-routing.py`
- `bash -n scripts/testing/check-harness-first-pr-evidence-gate.sh`
- `bash scripts/testing/check-harness-first-pr-evidence-gate.sh`
- `git diff --cached --check`

## Validation Evidence

### Baseline on `origin/main`

The updated suite exited 1 against `origin/main` (`c4256b33b`). The fail-fast run stopped in setup because the baseline predates `_ROUTE_EXEMPLARS`. The command loads the baseline Switchboard source in a temporary directory.

```bash
baseline_dir="$(mktemp -d)" &&
git archive origin/main ai-stack/switchboard/switchboard.py | tar -x -C "$baseline_dir" &&
mkdir -p "$baseline_dir/scripts/testing" &&
cp scripts/testing/test-switchboard-semantic-routing.py "$baseline_dir/scripts/testing/" &&
PYTHONPATH="$PWD/ai-stack/mcp-servers:$PWD/scripts/ai/lib" \
  python3 "$baseline_dir/scripts/testing/test-switchboard-semantic-routing.py" -f
```

```text
E
======================================================================
ERROR: test_centroid_selection_and_model_keyed_cache (__main__.SemanticRoutingTests.test_centroid_selection_and_model_keyed_cache)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/nix/store/h8n7idyny8wkqxgvfiliyhnh67cjspjb-python3-3.13.18-env/lib/python3.13/asyncio/runners.py", line 119, in run
    return self._loop.run_until_complete(task)
           ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^
  File "/nix/store/h8n7idyny8wkqxgvfiliyhnh67cjspjb-python3-3.13.18-env/lib/python3.13/asyncio/base_events.py", line 726, in run_until_complete
    return future.result()
           ~~~~~~~~~~~~~^^
  File "/tmp/tmp.TEOllLxj3t/scripts/testing/test-switchboard-semantic-routing.py", line 53, in asyncSetUp
    self.stack.enter_context(patch.multiple(
    ~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^
        swb,
        ^^^^
    ...<27 lines>...
        },
        ^^
    ))
    ^^
  File "/nix/store/h8n7idyny8wkqxgvfiliyhnh67cjspjb-python3-3.13.18-env/lib/python3.13/contextlib.py", line 530, in enter_context
    result = _enter(cm)
  File "/nix/store/h8n7idyny8wkqxgvfiliyhnh67cjspjb-python3-3.13.18-env/lib/python3.13/unittest/mock.py", line 1623, in __enter__
    arg = self._exit_stack.enter_context(patching)
  File "/nix/store/h8n7idyny8wkqxgvfiliyhnh67cjspjb-python3-3.13.18-env/lib/python3.13/contextlib.py", line 530, in enter_context
    result = _enter(cm)
  File "/nix/store/h8n7idyny8wkqxgvfiliyhnh67cjspjb-python3-3.13.18-env/lib/python3.13/unittest/mock.py", line 1503, in __enter__
    original, local = self.get_original()
                      ~~~~~~~~~~~~~~~~~^^
  File "/nix/store/h8n7idyny8wkqxgvfiliyhnh67cjspjb-python3-3.13.18-env/lib/python3.13/unittest/mock.py", line 1473, in get_original
    raise AttributeError(
        "%s does not have the attribute %r" % (target, name)
    )
AttributeError: <module '_switchboard_semantic_routing_test' from '/tmp/tmp.TEOllLxj3t/ai-stack/switchboard/switchboard.py'> does not have the attribute '_ROUTE_EXEMPLARS'

----------------------------------------------------------------------
Ran 1 test in 0.006s

FAILED (errors=1)
```

### Low-score tie regression before the review fix

On the Slice B v2 cherry-pick (`3ea24b236`), the focused test exited 1. Live mode called L2 and selected its answer. Shadow mode scheduled an L2 task.

```bash
python3 scripts/testing/test-switchboard-semantic-routing.py SemanticRoutingTests.test_low_score_near_tie_uses_rules_without_calling_l2
```

```text
FF[switchboard] route shadow l1=local-fast rules=local l2=local-fast provider=local

======================================================================
FAIL: test_low_score_near_tie_uses_rules_without_calling_l2 (__main__.SemanticRoutingTests.test_low_score_near_tie_uses_rules_without_calling_l2) (shadow=False)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261206-173654-fzfwny/scripts/testing/test-switchboard-semantic-routing.py", line 141, in test_low_score_near_tie_uses_rules_without_calling_l2
    self.assertEqual(await self.route(), ("local", "rules_fallback", None))
    ~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
AssertionError: Tuples differ: ('local', 'semantic_l2', 'local-fast') != ('local', 'rules_fallback', None)

First differing element 1:
'semantic_l2'
'rules_fallback'

- ('local', 'semantic_l2', 'local-fast')
+ ('local', 'rules_fallback', None)

======================================================================
FAIL: test_low_score_near_tie_uses_rules_without_calling_l2 (__main__.SemanticRoutingTests.test_low_score_near_tie_uses_rules_without_calling_l2) (shadow=True)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261206-173654-fzfwny/scripts/testing/test-switchboard-semantic-routing.py", line 142, in test_low_score_near_tie_uses_rules_without_calling_l2
    self.assertIsNone(swb._route_shadow_task)
    ~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^
AssertionError: <Task pending name='Task-3' coro=<_shadow_route_tie() running at /home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261206-173654-fzfwny/ai-stack/switchboard/switchboard.py:992> created at /nix/store/h8n7idyny8wkqxgvfiliyhnh67cjspjb-python3-3.13.18-env/lib/python3.13/asyncio/tasks.py:419> is not None

----------------------------------------------------------------------
Ran 1 test in 0.010s

FAILED (failures=2)
```

### Passing local suites

The semantic suite verifies that a low-score near-tie uses `rules_fallback` without an L2 request in live or shadow mode.

```bash
python3 scripts/testing/test-switchboard-semantic-routing.py
```

```text
......[switchboard] route shadow l1=local-fast rules=local l2=remote-complex/reasoning provider=remote
..
----------------------------------------------------------------------
Ran 8 tests in 0.063s

OK
```

The tracing suite also passed with Python's default warning filters. The capture below suppresses FastAPI deprecation warnings.

```bash
PYTHONWARNINGS=ignore::DeprecationWarning python3 scripts/testing/test-switchboard-tracing.py
```

```text
[switchboard] tracing unavailable: ImportError
[switchboard] route target=local reason=routing_mode intent=None path=models profile=default stream=False req_id=1796607575062040029
.[switchboard] route target=local reason=routing_mode intent=None path=models profile=default stream=False req_id=1796607575076208375
.[switchboard] route target=local reason=routing_mode intent=None path=models profile=default stream=False req_id=1796607575089013407
.[switchboard] route target=local reason=routing_mode intent=None path=models profile=default stream=False req_id=1796607575102512179
.[switchboard] route target=local reason=routing_mode intent=None path=models profile=default stream=False req_id=1796607575115900322
.
----------------------------------------------------------------------
Ran 5 tests in 0.386s

OK
```

```bash
python3 scripts/testing/test-local-inference-l2b.py
```

```text
PASS: 16 local-inference L2B checks
```

- Basedpyright reported 0 errors, warnings, or notes. Ruff, Python compilation, and shell syntax passed.

## Rollback Plan

If the slice causes a regression after integration, revert its commit and run the tracing suite on the result. Reverting this slice restores the routing policy and fixture from its PR #961 parent while retaining the parent’s tracing implementation.

## Residual Risk

The local suites mock semantic services and span failures. Live inference latency, behavior of the running `/health` endpoint under traffic, and delivery to the configured telemetry collector require runtime validation during integration.

## Hint Feedback

The cherry-pick markers located the proxy and shutdown overlaps. The standalone tests and type checker exposed a module resolution mismatch in the semantic suite. Loading switchboard by source path, as the tracing suite does, resolved it. This slice used no harness hints.
