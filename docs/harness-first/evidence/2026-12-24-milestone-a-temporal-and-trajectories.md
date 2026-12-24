# Harness-First Evidence: Milestone A — Live Temporal Durable Agent Runner + Attribution-Gated Trajectory Collector

## Objective
Implement Milestone A:
1. A live Temporal durable agent runner (`scripts/ai/lib/temporal_runner.py` + `scripts/ai/aq-temporal-run`) wired to `ai-temporal.service` (`TEMPORAL_ADDRESS` / `nix/modules/services/temporal.nix` port SSOT) supporting `temporalio` SDK and packaged `temporal` CLI backends with an honest, explicit `durable_step_journal_fallback` when Temporal is offline.
2. An attribution-gated verified trajectory collector (`f3-s5-trajectory-collector`: `scripts/ai/lib/trajectory_collector.py` + `scripts/ai/aq-trajectory-collect`) that passes every review receipt and OTel GenAI spool candidate through `evaluate_learning_sink_gate()`, rejects poisoned/revoked/unverified/non-agent/self-reviewed trajectories, scrubs secrets, and exports `0600` OpenAI/ShareGPT JSONL on a weekly idle-priority systemd timer (`ai-trajectory-collect.timer`).

## Workflow/Session IDs
- Branch: `feat/milestone-a-temporal-and-trajectories`
- Author lane: `gemini`
- Independent reviewer lane: `claude`

## Delegation Decision
- Implemented in isolated worktree `/tmp/wt-milestone-a-temporal-trajectories` branched from `origin/main`; independently reviewed by Claude (`delegate-to-claude --role review --model-tier balanced`) per Rules 17/18.

## Commands Executed
- `python3 scripts/ai/aq-research --mode prior-art --live "Temporal durable AI agent workflow execution trajectory distillation GEPA DSPy ShareGPT"`
- `python3 scripts/testing/test-temporal-and-trajectories.py -v`
- `python3 scripts/ai/aq-temporal-run status --json`
- `python3 scripts/ai/aq-trajectory-collect --dry-run --json`
- `python3 -m py_compile scripts/ai/lib/temporal_runner.py scripts/ai/aq-temporal-run scripts/ai/lib/trajectory_collector.py scripts/ai/aq-trajectory-collect scripts/testing/test-temporal-and-trajectories.py`
- `nix fmt -- --fail-on-change`
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`
- `bash scripts/governance/tier0.d/check-consumer-sync.sh`
- `bash scripts/governance/tier0.d/check-activation-manifest.sh`
- `bash scripts/governance/tier0.d/check-suspend-resume-contract.sh`
- `bash scripts/testing/check-harness-first-static-gates.sh`
- `python3 scripts/governance/check-python-types.py --staged`
- `nix eval --impure --expr 'let f = builtins.getFlake (toString ./.); in f.nixosConfigurations.hyperd-ai-dev.config.systemd.timers.ai-trajectory-collect.timerConfig'`

## Validation Evidence
- `test-temporal-and-trajectories.py`: 8/8 OK — verifies Temporal address SSOT resolution, honest `durable_step_journal_fallback` + `--fail-closed` error behavior, idempotent `execute_durable_step`, CLI `status`/`submit`/`list`/`reconcile`, live `temporal_cli` RPC path, anti-poisoning rejection of poisoned/revoked/unverified/self-reviewed/infrastructure_error/infeasible/cancelled candidates, secret scrubbing + `0600` ShareGPT JSONL export, and Nix idle timer + packaging contracts.
- Live `aq-temporal-run status --json`: connected to live `ai-temporal.service` (`127.0.0.1:7233`, `backend: "temporal_cli"`, `namespace_registered: true`).
- Live `aq-trajectory-collect --dry-run --json`: scanned real `refs/remotes/origin/review-receipts` receipts & revocations cleanly.
- All static gates (`nix fmt -- --fail-on-change`, `check-ci-test-coverage.sh`, `check-consumer-sync.sh`, `check-activation-manifest.sh`, `check-suspend-resume-contract.sh`, `check-harness-first-static-gates.sh`, `py_compile`, `nix eval`) PASS.

## Rollback Plan
- `git revert` of the squash commit removes `scripts/ai/lib/temporal_runner.py`, `scripts/ai/aq-temporal-run`, `scripts/ai/lib/trajectory_collector.py`, `scripts/ai/aq-trajectory-collect`, `scripts/testing/test-temporal-and-trajectories.py`, and restores `nix/modules/core/ouros-branding.nix`, `nix/modules/roles/ai-stack.nix`, `config/activation-manifest.json`, `config/suspend-resume-workloads.json`, and `config/ci-checks.json`.

## Residual Risk
- Low: `ai-trajectory-collect.timer` activates on the next `nixos-rebuild switch`; until then `aq-trajectory-collect` and `aq-temporal-run` run directly from the repo. `temporalio` Python SDK is optional and auto-selected when packaged; live `ai-temporal.service` works immediately via the packaged `temporal` CLI backend.

## Hint Feedback
- `evaluate_learning_sink_gate()` from `telemetry/otel_genai.py` integrated cleanly via standard `sys.path` import without dynamic `spec_from_file_location`.
