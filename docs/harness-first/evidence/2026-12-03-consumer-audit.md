# Consumer audit, 2026-12-03

Owner rule (2026-12-03): a tool, integration or feature with no live consumer is not finished (Rule 15 activation DoD, Rule 23 no decorative code). Each capability in `config/activation-manifest.json` was traced to a production caller, unit, timer or route. `test-only` and read-only health summaries do not count. The manifest now carries `consumers` per entry and the checker prints the unfinished count.

| Capability | Production consumer (file:line) | Verdict |
|---|---|---|
| aq-oncalld daemon | nix/modules/services/oncalld.nix (unit); nix/hosts/hyperd/default.nix:52 (enable) | CONSUMED (repairs gated off, owner decision 2026-11-27) |
| operator steering queue (local lane) | ai-stack/local-agents/agent_executor.py:2752-2775 (poll); dashboard aistack.py:3320 (route) | CONSUMED, local lane only |
| cross-lane steering (non-local lanes, HTTP 422) | none: non-local CLIs read no control queue; aistack.py:3415, 6655 answer 422 | NO-CONSUMER (wire) |
| durable runtime / DurableEffectStore / aq-durable | route POST /durable/reconcile (aistack.py:9747, instantiates DurableEffectStore at :9759); dashboard health read aistack.py:7621; nothing in an agent loop creates intents | PARTIAL: reconcile route consumes the store; intent creation not wired (wire) |
| activation signing provisioning | nix/modules/services/activation-signing.nix (unit); aq-pm-tracker:126 reads signers | PARTIAL: signers.json empty, nothing verifies until owner pins key |
| aq-activation-sign signer | none: owner-run CLI; aq-pm-tracker only verifies the chain it writes (not a consumer of the signer) | NO-CONSUMER until the owner pins the key (wire) |
| aq-land | scripts/maintenance/aq-update:80 | CONSUMED |
| RSI convene | scripts/automation/prsi-orchestrator.py:1741; unit ai-prsi-rsi-dispatch ai-stack.nix:2605-2656 | CONSUMED (runs after rebuild, existing deferral) |
| aq-baseline | none: read-only readers only (harness_qa/phases/phase0.py:1751, aq-report:6633, aistack.py:7063) are health summaries, not consumers; no scheduled producer | NO-CONSUMER (wire): snapshots taken by hand |
| bash tool policy hook | .claude/settings.json:115 | CONSUMED |
| aq-ledger | scripts/ai/delegate-to-codex:60 (and gemini/local/claude delegates) | CONSUMED |
| aq-greenlight | .githooks/pre-commit:305 | CONSUMED |
| aq-main-sync | nix/modules/roles/ai-stack.nix:2215 (service), :2243 (timer); enabled by ai-dev.nix:32 | CONSUMED |
| aq-archive (S8) | none: tier0 check-archive-size.sh:37 only names it in an error message; no timer | NO-CONSUMER (wire) |
| workflowDeviationBroker / aq-workflow-deviation | services/default.nix imports the default-off module; scripts/ai/aq-workflow-deviation implements the socket client; static_rules.py:480 offers the operator a hint | NO-CONSUMER (wire); no enable or automated client invocation found in the scanned paths |
| llama router (nix/modules/services/llama-router.nix) | the module defines the unit and port; services/default.nix does not import it | NO-CONSUMER (archive); no enable or client reference found in the scanned paths |
| aqDecide.train.timer | none: option at options.nix:1862 has no unit; ai-dev.nix:41 states "no consumer" | NO-CONSUMER (wire); added to manifest |
| aqDecide integrations (taskProfile etc.) | in progress, wired in another slice | IN PROGRESS, not recorded here |

Items in `.agent/ACTIVATION-AUDIT.md` (86 KB, historical per-slice attestations) were not individually re-traced; the manifest is the gated inventory. Capabilities there that are not in the manifest remain unaudited and should be added to the manifest as they are found.

The broker and router evidence comes from this tracked-source search:

```sh
git grep -n -I -E 'llamaRouter|workflowDeviationBroker|llama-router|workflow-deviation-broker|(^|[^0-9])8088([^0-9]|$)|aq-workflow-deviation' -- nix scripts ai-stack dashboard config
```

No match occurred in Nix host or profile files. The router name appeared in its own module. The other Nix matches for `8088` configured CrowdSec's local API. The broker matches covered its module and import, its transport and operator client, the coordinator hint, tests and capability metadata. This audit covers the tracked paths and literal references in the command.

## Guard

`scripts/governance/check-activation-manifest.py`, per entry:
- `consumers` list required; each `{path, kind[, ref]}` must have kind in caller|unit|timer|route|test-only, `path` must be an existing file, and the file's code (full-line `#`/`//` comments and standalone shell `echo`/`printf` messages ignored)
  must name the entrypoint basename/stem or the explicit `ref` token (route path, unit name, option), otherwise FAIL. A path alone no longer counts.
- `unfinished_reason` must be a non-blank string when present (JSON null, numbers and blanks FAIL).
- No production consumer (test-only does not count) requires `unfinished_reason`, `owner_next_step` (wire|archive) and `review_by` (FAIL otherwise); a past `review_by` is WARN only (Rule 19).
- Prints `unfinished (no production consumer): N` and names each, so the gap stays visible.
- `--staged` reads the manifest and all checked sources from the Git index. Enable-on-merge checks complete Nix option paths with a literal `true` and checks every declaration on a changed line. Conditional truth and merge precedence require Nix evaluation.

Review round 1 (codex REQUEST_CHANGES) results: the stricter reference check failed 9 manifest entries on first run; each was traced and either given the real reference token
(oncalld `aiOncalld`, steering `control_channel`, signing `aq-activation-keygen` / `/etc/aq-activation`, RSI convene `RSI_CONVENE`, workflow-deviation test `workflow_deviation`)
or reclassified (signer and aq-baseline lose their non-consumer "callers"; durable runtime gains its `/durable/reconcile` route consumer with the missing intent creation kept in `unfinished_reason`).

Current output: 17 entries, 7 unfinished, 0 fail, 0 warn.

## Test evidence

```
$ python3 scripts/testing/test-activation-manifest.py
Ran 43 tests
OK
$ python3 scripts/governance/check-activation-manifest.py --staged
[activation-manifest] unfinished (no production consumer): 7
[activation-manifest] 17 entries, 0 fail, 0 warn
```

The same suite against the exact reviewed checker, with `$S` set to a fresh scratch directory:

```
$ mkdir -p "$S/scripts/testing" "$S/scripts/governance/lib"
$ cp scripts/testing/test-activation-manifest.py "$S/scripts/testing/"
$ cp scripts/governance/lib/clean_git_env.py "$S/scripts/governance/lib/"
$ git show a4284fb36e5f48a384cf4529261fc034abcc2d0c:scripts/governance/check-activation-manifest.py > "$S/scripts/governance/check-activation-manifest.py"
$ python3 "$S/scripts/testing/test-activation-manifest.py"
Ran 43 tests
FAILED (failures=9)
```

`config/ci-checks.json` already registers `activation-manifest-tests` with the checker, manifest and test paths, so no new registration is needed.

## Objective

Record which activation-manifest capabilities have a production consumer and make `check-activation-manifest.py` require a consumer or a dated unfinished reason.

## Workflow/Session IDs

Worktree `consumer-guard-20261203`, 2026-12-03. No harness run-start workflow ID was recorded for this slice.

## Delegation Decision

Bounded slice delegated by the orchestrator; independent review and landing go through `aq-land`.

## Commands Executed

The command blocks under 'Test evidence' and the tracked-source search for the broker and router.

## Validation Evidence

43 tests passed with the revised checker. Nine assertions failed against the exact reviewed checker across staged content, shell diagnostics, enable detection, same-line declarations and explicit null reasons. The staged manifest check reported 17 entries, 7 unfinished, 0 failures and 0 warnings.

## Rollback Plan

Revert the commit; the manifest loses the `consumers` fields and the checker rule.

## Residual Risk

7 capabilities still have no production consumer and are named in the audit table. `.agent/ACTIVATION-AUDIT.md` entries outside the manifest were not re-traced.

## Hint Feedback

None.
