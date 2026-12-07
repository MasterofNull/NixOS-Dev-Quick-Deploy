# Clean checkout by design (2026-12-03)

## Objective
Owner directive 2026-12-03: no build-up of uncommitted changes (690 dirty paths) in the live main checkout.
Every dirt source gets a commit path, an ignore rule, or a visible alert. Generated-file ignore rules ship in the
separate state-sync PR (chore/local-state-sync-20261203) and are not duplicated here.

## Workflow/Session IDs
Simurg@claude/sonnet-5.5, orchestrate-20261203 slice clean-checkout; branch feat/clean-checkout-by-design.

## Delegation Decision
Implementer + designer slice dispatched by the orchestrator to a Sonnet lane (Rule 17). No cheaper lane: the slice
spans Nix, a git-state tool and a health check and needed repo-wide design judgement.

## Commands Executed
- python3 scripts/testing/test-aq-ledger-sync.py
- python3 scripts/testing/test-checkout-dirt-alert.py
- bash scripts/testing/test-ctx-freshness-single-flight.sh
- bash scripts/testing/test-aq-ctx-freshness.sh
- python3 scripts/testing/test-ai-stack-health-monitor.py; python3 scripts/testing/test-health-monitor-stale-checkout.py

## Validation Evidence

- The ledger test passed against temporary Git repositories. It verifies that the live checkout's HEAD, index bytes and ledger contents survive a simulated landing, that an actual squash merge can be recognized, that an interrupted run can recognize an exact merged PR, and that concurrent runs share one lock. Divergent whole-document changes and unsafe paths are refused. A failed gate retains the prepared worktree for recovery.
- The dirty-checkout alert test passed for ignored and ledger-only changes, tracked and untracked dirt, elapsed time, reset, and rename paths.
- The ledger suite also ran against the previous script. It reproduced missed squash recovery, a partial commit on JSON divergence, acceptance of an upstream symlink, loss of the prepared worktree on gate failure, and a competing writer proceeding.
- The context-freshness test passed for locked debounce updates, cross-worktree single-flight and niceness. The health monitor now accounts for both paths in a rename when deciding whether it is ledger-only.
- The sync keeps append-only text and JSONL changes through a three-way union. It copies whole-document ledgers verbatim when upstream still matches their base. A conflict stops the batch and alerts without modifying ledger content or the live checkout's index.

## Activation

The timer is declared in the AI stack and enabled by default by the AI dev profile. The journal and attention alert expose results. Set `mySystem.deployment.ledgerSync.enable = false` or revert the change to disable the scheduled path. An interactive run respects `AQ_LEDGER_SYNC=0`.

Deferred 2026-12-04 until an owner rebuild and real timer run. Verify the timer, authenticated landing, alert delivery and runtime observability on the rebuilt host. The temporary repository tests use a stub for the remote landing and do not attest live activation.

## Rollback Plan

Disable the timer with `mySystem.deployment.ledgerSync.enable = false` and rebuild from the reviewed configuration. If a code rollback is needed, revert the full clean-checkout change set so the previous unsafe sync implementation does not become active. Keep the live checkout and retained worktrees until their ledger changes have been reconciled.

## Recovery

The live checkout retains the source ledger edits. The sync may retire its own worktree after verifying an exact merged PR or that main already contains its committed changes. For a failed gate or an unresolved PR, inspect the retained worktree and the journal before rerunning. Divergence on a whole-document ledger requires operator reconciliation before the batch can land.

A retained batch that still needs operator action exits unsuccessfully and reports its worktree path. When a ledger has staged and unstaged changes, the sync requires identical content or a complete append to a staged append-only ledger. Other differences leave both copies intact and stop the batch. The ledger fixture exercises both outcomes and checks the exit status after a failed landing.

## Residual Risk

The owner rebuild, scheduled execution, GitHub landing with real credentials, and alert delivery are still pending. Failed or divergent batches require an operator to reconcile the retained copies.

## Hint Feedback

Include a scratch-repository squash merge and a failed landing that retains the prepared worktree when validating ledger recovery.

### Review Follow-up
- Updated `aq-ledger-sync.service` to use system `cliPython` (`/run/current-system/sw/bin/python3`), grant `ReadWritePaths` to `${dataDir}/hybrid/telemetry`, and mark `~/.codex` optional (`-` prefix) to avoid `226/NAMESPACE` on fresh hosts.
