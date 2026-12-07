# CodeQL command arguments, skill imports and temporary files

## Objective

Address command-line injection alerts #3291, #3290 and #3289, SSRF alert #3147, and insecure temporary-file alerts #3194–#3198.

| Alert | Changed path | Behavior |
| --- | --- | --- |
| #3291 | `dashboard/backend/api/services/service_manager.py` | Validate actions and exact monitored unit names before the sudo probe or any service command. Preserve existing sudo argument layout. |
| #3290 | `dashboard/backend/api/routes/security.py` | Validate audit actions and arguments at the subprocess boundary and resolve the tracked audit helper. |
| #3289 | `ai-stack/mcp-servers/hybrid-coordinator/extensions/mcp_handlers.py` | Validate scanner URLs and bounds and pass the URL as an operand after `--`. |
| #3147 | `ai-stack/mcp-servers/aidb/server.py` | Require an approved host and a public DNS result, connect to the validated address with the original HTTP host and TLS name, and disable redirects and environment proxies. |
| #3194 | `scripts/ai/aq-agent-loop` | Use a private temporary directory for fallback state paths. |
| #3195 | `scripts/ai/aq-provision-signer-key` | Use an atomically created temporary file in the self-test and check mode `0600`. |
| #3196–#3198 | `scripts/testing/test-write-region.py` | Use three distinct paths inside one private temporary directory. |

## Workflow/Session IDs

Headless worktree and durable findings ID `codex-20261206-234224-c91pcj`. The initial merge reported that the branch was up to date with the local `origin/main` ref.

## Delegation Decision

One bounded implementation slice in the assigned worktree. The orchestrator owns independent review, the Tier 0 gate, the commit, and integration.

## Commands Executed

```bash
git merge --no-edit origin/main
python3 lib/cross-cutting/security/audit-logger.py --help
python3 -m pytest -q ai-stack/mcp-servers/hybrid-coordinator/tests/test_mcp_handlers_dispatch.py scripts/testing/test-codeql-input-validation.py

python3 scripts/testing/test-service-manager-sudo-commands.py
python3 scripts/testing/test-write-region.py
python3 scripts/ai/aq-provision-signer-key --self-test
python3 scripts/testing/test-activation-signer.py
PYTHONPATH="/nix/store/0na91klch2a5f174lxl6xljac9a2h3vs-python3.13-fido2-2.1.1/lib/python3.13/site-packages${PYTHONPATH:+:$PYTHONPATH}" python3 scripts/testing/test-approval-signer.py
python3 scripts/testing/test-agent-loop-bounds.py
python3 scripts/testing/test-agent-loop-event-streaming.py
python3 scripts/testing/test-agent-loop-first-token-budget.py
python3 scripts/testing/test-agent-loop-result-quality.py
python3 scripts/testing/test-agent-loop-task-id-collision.py
python3 scripts/testing/test-aidb-last-accessed-sql.py
python3 scripts/testing/test-aidb-library-catalog-sync-fetch.py
python3 scripts/testing/test-aidb-vector-sync.py
python3 scripts/testing/test-security-center-phase0.py
python3 scripts/testing/test-security-center-ui.py
python3 scripts/testing/test-dashboard-security-scan-automation.py

python3 -m py_compile \
  ai-stack/mcp-servers/aidb/server.py \
  ai-stack/mcp-servers/hybrid-coordinator/extensions/mcp_handlers.py \
  ai-stack/mcp-servers/hybrid-coordinator/tests/test_mcp_handlers_dispatch.py \
  dashboard/backend/api/routes/security.py dashboard/backend/api/services/service_manager.py \
  scripts/ai/aq-agent-loop scripts/ai/aq-provision-signer-key \
  scripts/testing/test-write-region.py scripts/testing/test-service-manager-sudo-commands.py \
  scripts/testing/test-codeql-input-validation.py
ruff check --output-format json \
  ai-stack/mcp-servers/aidb/server.py \
  ai-stack/mcp-servers/hybrid-coordinator/extensions/mcp_handlers.py \
  ai-stack/mcp-servers/hybrid-coordinator/tests/test_mcp_handlers_dispatch.py \
  dashboard/backend/api/routes/security.py dashboard/backend/api/services/service_manager.py \
  scripts/ai/aq-agent-loop scripts/ai/aq-provision-signer-key \
  scripts/testing/test-write-region.py scripts/testing/test-service-manager-sudo-commands.py \
  scripts/testing/test-codeql-input-validation.py
git diff --check
```

## Validation Evidence

- Focused pytest run passed 67 tests. Coverage includes rejected command arguments before process launch, scanner argv for valid input, rejection of unapproved and unsafe destinations, mixed public and private DNS results, pinned HTTPS requests, and refusal to follow redirects.
- All 16 standalone runners above exited successfully. Write-region passed 62 checks, activation signer passed 29, and approval signer passed 20. The service manager suite verified the exact single and batch sudo argv and five rejected inputs. Signer provisioning verified key generation and replacement/rotation. The five agent-loop, three AIDB, and three dashboard runners also passed.
- A combined pytest run with older standalone scripts hit two collection errors because the coordinator test installs a `shared` stub that those scripts cannot import as a package. The affected scripts passed in separate interpreters. The pinned Nix `fido2` dependency resolved the approval signer's initial import error.
- All ten Python files compiled and `git diff --check` passed. Ruff exited 1 with 56 diagnostics. Comparing filenames, rule codes, messages, and occurrence counts with the unmodified baseline yielded the same diagnostics.

## Rollback Plan

If integration must be rolled back, revert the reviewed slice as a unit so the implementation and its tests stay aligned. Coordinate with the operator to restrict access to the affected entry points before restoring the previous validation behavior.

## Residual Risk

Skill import now requires an explicit `AIDB_OUTBOUND_ALLOWLIST` host and public DNS answers. HTTP requires the existing `AIDB_ALLOW_PLAINTEXT_HTTP` opt-in. The pinned request uses the first vetted address, so a failed connection does not fall back to other DNS answers. Tests exercise the HTTP request with mocked DNS and transport. Live integration and CodeQL alert status await the orchestrator's gates and a GitHub rescan.

## Hint Feedback

`aq-hints` surfaced the project guidance for scoped, approved skill imports. Keep the standalone Python harness tests in separate interpreters from the coordinator dispatch suite when running both together.
