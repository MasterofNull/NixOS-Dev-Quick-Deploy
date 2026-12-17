# aq-land: RSI emitter import + preflight main-merge sync (2026-12-16)

## Objective

Fix two aq-land defects found while landing #953/#984/RSI on 2026-12-16:

1. `from lib.rsi_auto_emit import ...` failed: `scripts/ai/lib` was only added to
   `sys.path` lazily inside other methods, so the RSI failure emitter (#990) never
   loaded on the paths that needed it. Silent loss of auto-RSI incidents.
2. Preflight STOPped when the remote branch was ahead only by GitHub
   "Update branch" merges of `origin/main`, forcing a manual sync each retry.

## Workflow/Session IDs

- Delegation: `codex-20261216-153008-odqgbs`, branch `delegate/codex-20261216-153008-odqgbs`
- Brief: `.agents/delegation/outputs/aq-land-rsi-preflight-brief.md`

## Delegation Decision

Implementer: Codex (cheapest correct lane, Rule 17). Reviewer: Claude opus via
`aq-land --lanes opus` (other vendor than the author, ping-pong rule). Orchestrator
(Claude opus) added only this evidence doc.

## Commands Executed

```
python3 scripts/testing/test-aq-land.py
python3 -m py_compile scripts/ai/aq-land
scripts/governance/tier0-validation-gate.sh --pre-commit
```

## Validation Evidence

- `test-aq-land.py`: `Ran 211 tests in 235.662s — OK` (orchestrator re-run).
- New tests cover: module-level lib path import, auto-sync when every remote-only
  commit is a merge whose non-first parents are ancestors of `origin/main`, STOP
  when any remote-only commit is non-merge or the tree is dirty, merge abort on conflict.
- Preflight only auto-merges with a clean tracked tree and no in-progress merge;
  on conflict it runs `git merge --abort` and STOPs as before (fail-closed).

## Rollback Plan

Revert the squash merge commit of this PR; aq-land returns to lazy imports and
manual remote sync (prior behavior, no data migration).

## Residual Risk

- `scripts/ai/lib/trace` shadows stdlib `trace` now that `scripts/ai/lib` is
  `sys.path[0]` module-wide (previously the same after the first lazy insert).
  aq-land does not import stdlib `trace`; logged as a follow-up.
- aq-land can exit 0 after a preflight STOP; tracked separately in the backlog.

## Hint Feedback

No hint gap; root cause found by reading the aq-land traceback directly.
