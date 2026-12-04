# Clear main-red contracts boundary violations and classify the rsi intake plan

## Objective

Base commit `b8478826c500d7c3f6256151071ca1cd739d36ae` (origin/main). Make the contracts-boundaries tier0 check and the plans-index manifest test pass for changes touching `scripts/ai/lib/pgroup.sh` and `scripts/ai/lib/gemini-quota-fallback.sh`, and classify `.agents/plans/rsi-landing-failure-intake`.

## Workflow/Session IDs

Worktree `.agents/delegation/worktrees/contracts-main-red-v2`, branch `fix/contracts-main-red-v2`. No coordinator workflow id was opened for this slice.

## Delegation Decision

Implementer slice (Sonnet 5.5) under orchestrator dispatch; review is an independent lane.

## Commands Executed

Pre-fix, on the unmodified origin/main tree:

```sh
bash scripts/governance/tier0.d/check-contracts.sh
python3 scripts/testing/test-plans-index.py
```

Pre-fix with the two library files staged (whitespace touch so the boundaries guard scans them):

```sh
echo "" >> scripts/ai/lib/pgroup.sh; echo "" >> scripts/ai/lib/gemini-quota-fallback.sh
git add scripts/ai/lib/*.sh
CONTRACTS_BASE_REF=origin/main bash scripts/governance/tier0.d/check-contracts.sh --pre-commit
```

Post-fix:

```sh
CONTRACTS_BASE_REF=origin/main bash scripts/governance/tier0.d/check-contracts.sh
CONTRACTS_BASE_REF=origin/main bash scripts/governance/tier0.d/check-contracts.sh --pre-commit
python3 scripts/testing/test-plans-index.py
bash -n scripts/ai/lib/gemini-quota-fallback.sh && bash -n scripts/ai/lib/pgroup.sh
```

## Validation Evidence

Pre-fix plans-index (exit 1):

```text
AssertionError: False is not true : rsi-landing-failure-intake: missing .plan-classification.json
Ran 31 tests in 2.011s
FAILED (failures=1)
```

Pre-fix boundaries (exit non-zero) once the files are scanned:

```text
[tier0.d/check-contracts] FAIL: boundaries: scripts/ai/lib/gemini-quota-fallback.sh:10: dynamic: dynamic construct source of computed path $; owner: UNASSIGNED (must name: annotate with `# contract: <id>` naming the enforcing contract); baseline allows 1, found 2
[tier0.d/check-contracts] FAIL: boundaries: scripts/ai/lib/gemini-quota-fallback.sh:15: dynamic: dynamic construct source of computed path $; owner: UNASSIGNED (must name: annotate with `# contract: <id>` naming the enforcing contract); baseline allows 1, found 2
[tier0.d/check-contracts] FAIL: boundaries: scripts/ai/lib/pgroup.sh:67: dynamic: dynamic construct eval; owner: UNASSIGNED (must name: annotate with `# contract: <id>` naming the enforcing contract)
```

Post-fix (both the plain and `--pre-commit` runs print the same):

```text
[tier0.d/check-contracts] PASS: contracts (29 decisions, 2 endpoints, 9 tools, 351 exceptions; base ratchet applied)
[tier0.d/check-contracts] PASS: boundaries (2 files scanned, 1 calls within the dated baseline, 0 new violations)
```

Post-fix plans-index: `Ran 31 tests in 2.655s` / `OK`. `bash -n` on both files: exit 0.

Why D29: no existing decision in `config/system-state-authorities.yaml` (D01-D28) governs process-group ownership, trap restore, or the process-group helper used by delegation wrappers. D29 is added with scope limited to wrappers that use `scripts/ai/lib/pgroup.sh`; `delegate-to-local` launches its own group with `setsid` and is outside it. The `source` of pgroup.sh (gemini-quota-fallback.sh:15) and the `eval "$_saved_traps"` (pgroup.sh:67) are annotated `# contract: D29`.

Why the model-guard source has no annotation: `gemini-quota-fallback.sh:10` sources `gemini-model-guard.sh` and stays on the existing baseline row for this file (kind dynamic, count 1, unchanged). No registered decision governs local fallback-model resolution, and annotating it D01 would claim coordinator admission that does not happen there. The authority is unregistered; a follow-up should register it (backlog GEMINI-FALLBACK-AUTHORITY-UNREGISTERED).

The plan classification file is copied verbatim and declares `durable_plan` with route `tracker.json`.

## Rollback Plan

Revert the commit: removes D29, the two annotations and the classification file; restores the prior red state.

## Residual Risk

The model-guard `source` remains a baseline exception (expiry 2027-03-31) until its authority is registered. D29 has `tag: NEW`, slice S1b, and no `writers` list.

## Hint Feedback

No aq-hints query was used for this slice.

## ShellCheck follow-up (PR #956)

CI ShellCheck linted the whole changed file and failed on pre-existing SC2034 warnings in `scripts/ai/lib/pgroup.sh`: unused loop variables at lines 87 and 112 and their `local` declarations at lines 86 and 99. They are renamed to `_` and dropped from `local`. No behavior change.

```
$ shellcheck -S warning -x scripts/ai/lib/pgroup.sh && echo "shellcheck: no warnings"
shellcheck: no warnings
$ python3 scripts/testing/test-delegation-wrapper-root-fixes.py
OK
```
