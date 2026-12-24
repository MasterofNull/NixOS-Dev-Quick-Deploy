# Evidence: Observability & Alerting Spine Wave

## Objective

Implement the owner-approved **Observability & Alerting Spine Wave** using upstream primitives (Prometheus alerting rules, NATS CloudEvents 1.0, Semgrep, and `journalctl`) with zero bespoke alerting engines:
1. Declarative Prometheus alerting rules (`config/prometheus/ouros-alerts.yml`) wired into `nix/modules/services/monitoring.nix` (`services.prometheus.ruleFiles`).
2. Unified fail-open NATS alert spine (`ouros.events.alert.<severity>`) in `scripts/ai/lib/nats_events.py` and `scripts/ai/aq-health-spider`.
3. 3-pass consecutive healthy check auto-resolve reconciler (`reconcile_resolved_alerts`) in `scripts/ai/aq-health-spider` + optional `note` support in `scripts/ai/lib/attention_queue.py`, refusing to auto-resolve security, active-defense, canary, aq-confine, AppArmor, `[GATE]`, or `rebuild_required` alerts.
4. Semgrep rule `aq-os-python-silent-200-catchall` in `config/semgrep/aq-os-taint.yaml` scoped to `dashboard/backend/api/routes/**` and `ai-stack/mcp-servers/hybrid-coordinator/**`.
5. Bounded fail-open system-journal error/critical HUD collector (`_collect_system_journal_notifications`) in `scripts/system/ouros-quickshell-telemetry`.
6. Unit test suite `scripts/testing/test-observability-alert-spine.py` registered in `config/ci-checks.json` (`tests-misc-n-r`).

## Workflow/Session IDs

- **Branch:** `feat/observability-alerting-spine`
- **PR:** `#1030`
- **Author lane:** `gemini`
- **Independent reviewer runs (Claude):** `claude-20261224-111115-4zchnb`, `claude-20261224-111756-y4dbes`, `claude-20261224-112205-vrwnfr`, `claude-20261224-112320-twoz9c`, `claude-20261224-112701-k7dty4`

## Delegation Decision

- Implemented in an isolated worktree (`/tmp/wt-observability-alert-spine`) branched from `origin/main` and merged cleanly on top of PR #1028.
- Independent code review delegated to `claude` (`delegate-to-claude --role review --model-tier balanced`); all High and Medium findings were fixed and re-verified before landing.

## Commands Executed

- `curl -sf http://127.0.0.1:8003/metrics | grep -E "requests_total|5[0-9]{2}|status="`
- `time journalctl --since "5 minutes ago" -u 'ai-*' -u llama-cpp -u command-center-dashboard-api -p err..emerg -n 10 --output=json`
- `python3 scripts/testing/test-observability-alert-spine.py -v`
- `python3 scripts/testing/test-health-spider-osi-layered-probe.py`
- `python3 scripts/testing/test-rsi-osi-trigger.py`
- `semgrep --validate --config config/semgrep/aq-os-taint.yaml`
- `python3 scripts/governance/check-python-types.py --staged`
- `scripts/governance/tier0.d/check-ci-test-coverage.sh`
- `scripts/governance/ci-clean-env.sh --all --only harness-first-static-gates`
- `nix fmt -- --fail-on-change`
- `nix eval --raw "path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath"`

## Validation Evidence

- **Live metric scrape (`http://127.0.0.1:8003/metrics`)**: Confirmed `hybrid_requests_total{endpoint=...,status="200"|"404"|"5.."}` is exported by `ai-hybrid-coordinator`; `OurosCoordinator5xxSurge` queries `hybrid_requests_total`.
- **Live system-journal timing**: `journalctl --since "5 minutes ago" -u 'ai-*' -u llama-cpp -u command-center-dashboard-api -p err..emerg -n 10 --output=json` measured `0.157s` warm (`350ms` timeout + 30s user-private cache in `XDG_STATE_HOME/ouros/sysjnl-cache.json`).
- **Automated tests & gates**:
  - `test-observability-alert-spine.py`: 13/13 PASS (including real Semgrep positive/negative scan, 3-pass non-bypass, Service DOWN reconciliation, NATS dedup guard, unknown slot/speed states, and journal cache/fail-open)
  - `test-health-spider-osi-layered-probe.py`: PASS
  - `test-rsi-osi-trigger.py`: 16/16 PASS (clean git status)
  - `semgrep --validate --config config/semgrep/aq-os-taint.yaml`: PASS (0 errors, 5 rules)
  - `check-python-types.py --staged`: PASS within baseline
  - `check-ci-test-coverage.sh`: PASS (942 tests: 854 declared, 88 exempt)
  - `nix fmt -- --fail-on-change`: PASS (0 changed)
  - `nix eval`: PASS
- **Activation Attestation (Rule 15)**:
  - `aq-health-spider`, `nats_events.py`, `ouros-quickshell-telemetry`, and `config/semgrep/aq-os-taint.yaml` are integrated and active on merge.
  - `config/prometheus/ouros-alerts.yml` activates in `services.prometheus` on the next owner `nixos-rebuild switch` (exposing `/api/v1/alerts`; Alertmanager routing to external receivers is explicitly deferred to a follow-up wave).

## Rollback Plan

- Revert PR `#1030` (`git revert <merge-sha>`) and run `sudo nixos-rebuild switch --flake .#hyperd-ai-dev` to remove `config/prometheus/ouros-alerts.yml` from `services.prometheus.ruleFiles` and restore previous `aq-health-spider` and `ouros-quickshell-telemetry` behavior.
- Remove any local streak/cache files (`~/.local/state/ouros/sysjnl-cache.json`, `.agents/telemetry/health-spider-probe-streaks.json`) if needed.

## Residual Risk

- Alertmanager is not yet enabled; Prometheus alert rules evaluate and surface on `/api/v1/alerts` after `nixos-rebuild switch` but do not push externally until a follow-up wave enables Alertmanager.
- Cold `journalctl` scans exceeding 350ms fail open and cache `[]` for 30s so HUD polling never stalls; warm scans complete in ~120–170ms.

## Hint Feedback

- Live metric verification (`:8003/metrics`) and live `journalctl` timing caught real-world mismatches (`hybrid_requests_total` vs `http_requests_total`; unbounded `journalctl` latency vs `--since "5 minutes ago"`) that unit mocks alone cannot detect.
