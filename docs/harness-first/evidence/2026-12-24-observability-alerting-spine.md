# Evidence: Observability & Alerting Spine Wave

- **Date:** 2026-12-24
- **Branch:** `feat/observability-alerting-spine`
- **Scope:** Upstream-first observability & alerting spine (Prometheus alert rules, NATS CloudEvents, health-spider 3-pass auto-resolve reconciler, Semgrep silent-200 guard, system-journal HUD visibility).

## Changes Delivered

1. **Declarative Prometheus Alerting Rules**
   - Added [`config/prometheus/ouros-alerts.yml`](../../../config/prometheus/ouros-alerts.yml) defining `OurosServiceDown`, `OurosThermalCritical`, `OurosHighSwapUsage`, and `OurosCoordinator5xxSurge`.
   - Wired `ruleFiles = [../../../config/prometheus/ouros-alerts.yml];` into `services.prometheus` in [`nix/modules/services/monitoring.nix`](../../../nix/modules/services/monitoring.nix).
2. **Unified NATS Alert Spine**
   - Added `alert_subject()` and `publish_alert_event()` in [`scripts/ai/lib/nats_events.py`](../../../scripts/ai/lib/nats_events.py) emitting CloudEvents 1.0 onto `ouros.events.alert.<severity>` (fail-open, non-blocking).
   - Wired `scripts/ai/aq-health-spider` to publish alert lifecycle events (`raised` in `_push_alert` and `resolved` in `reconcile_resolved_alerts`).
3. **3-Pass Auto-Resolve Reconciler for Stale `health-spider` Alerts**
   - Added `reconcile_resolved_alerts()` and persistent streak tracking in [`scripts/ai/aq-health-spider`](../../../scripts/ai/aq-health-spider) plus optional `note` support in [`scripts/ai/lib/attention_queue.py`](../../../scripts/ai/lib/attention_queue.py).
   - Auto-resolves matching pending `source="health-spider"` alerts after 3 consecutive healthy passes with audit note `"Auto-resolved by health-spider after 3 consecutive healthy checks"`.
   - Explicitly refuses to auto-resolve security, active-defense, canary, aq-confine, AppArmor, `[GATE]`, or `rebuild_required` alerts.
4. **Semgrep "Silent HTTP 200 Failure" Guard**
   - Added `aq-os-python-silent-200-catchall` in [`config/semgrep/aq-os-taint.yaml`](../../../config/semgrep/aq-os-taint.yaml) scoped to `dashboard/backend/api/routes/**` and `ai-stack/mcp-servers/hybrid-coordinator/**`.
5. **System-Journal Critical/Error Visibility**
   - Added bounded fail-open `_collect_system_journal_notifications()` (`journalctl -u 'ai-*' -u llama-cpp -u command-center-dashboard-api -p err..emerg -n 10 --output=json`, 80ms timeout) in [`scripts/system/ouros-quickshell-telemetry`](../../../scripts/system/ouros-quickshell-telemetry) and wired it into `_read_notifications()`.
6. **Tests & CI Registration**
   - Added [`scripts/testing/test-observability-alert-spine.py`](../../../scripts/testing/test-observability-alert-spine.py) and registered it in `config/ci-checks.json` (`tests-misc-n-r`).

## Verification

- `python3 scripts/testing/test-observability-alert-spine.py` — PASS
- `semgrep --validate --config config/semgrep/aq-os-taint.yaml` — PASS
- `scripts/governance/check-ci-test-coverage.sh` — PASS
- `nix fmt -- --fail-on-change` — PASS
- `nix eval --raw "path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath"` — PASS
