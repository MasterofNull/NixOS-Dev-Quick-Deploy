## Objective

Build the COSMIC ISO and publish it with a checksum and manifest on version tags or explicit manual releases.

## Workflow/Session IDs

ouros-public-launch-v01 L1, codex-20261225-211129-wj22r1. Local validation only.

## Delegation Decision

The assigned worker implemented the workflow and CI test. Integration review belongs to the orchestrator.

## Commands Executed

```sh
python3 scripts/testing/test-release-iso-workflow.py
python3 -m py_compile scripts/testing/test-release-iso-workflow.py
ruff check scripts/testing/test-release-iso-workflow.py
basedpyright scripts/testing/test-release-iso-workflow.py
```

## Validation Evidence

```text
PASS: ISO workflow and flake package
```

Compilation exited zero. Ruff passed. Basedpyright reported zero errors, warnings and notes.

## Rollback Plan

Revert the L1 changes together. Restore any replaced release assets from verified backups.

## Residual Risk

The hosted build and release remain untested. GitHub limits individual release assets to under 2 GiB. The checksum provides integrity only. Dry runs share the release job's write permission.

## Hint Feedback

The Nix build workflow supplied checkout and installer pins. It lacks an artifact upload step, so L1 uses the upload-artifact v4.6.2 pin independently.
