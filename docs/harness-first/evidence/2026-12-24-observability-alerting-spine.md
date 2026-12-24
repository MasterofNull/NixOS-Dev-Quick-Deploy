# Evidence: Observability & Alerting Spine Wave

- **Date:** 2026-12-24
- **Branch:** `feat/observability-alerting-spine`
- **Scope:** Upstream-first observability & alerting spine (Prometheus alert rules, NATS CloudEvents, health-spider 3-pass auto-resolve reconciler, Semgrep silent-200 guard, system-journal HUD visibility).

## Changes Delivered

1. **Declarative Prometheus Alerting Rules**
   - Added [`config/prometheus/ouros-alerts.yml`](../../../config/prometheus/ouros-alerts.yml) defining `OurosServiceDown`, `OurosThermalCritical`, `OurosHighSwapUsage`, and `OurosCoordinator5xxSurge` (using live-verified `hybrid_requests_total{job="hybrid-coordinator",status=~"5.."}`).
   - Wired `ruleFiles = [../../../config/prometheus/ouros-alerts.yml];` into `services.prometheus` in [`nix/modules/services/monitoring.nix`](../../../nix/modules/services/monitoring.nix).
2. **Unified NATS Alert Spine**
   - Added `alert_subject()` and `publish_alert_event()` in [`scripts/ai/lib/nats_events.py`](../../../scripts/ai/lib/nats_events.py) emitting CloudEvents 1.0 onto `ouros.events.alert.<severity>` (fail-open, non-blocking).
   - Wired `scripts/ai/aq-health-spider` to publish alert lifecycle events (`raised` in `_push_alert` only when `push()` returns a new alert ID, and `resolved` in `reconcile_resolved_alerts`).
3. **3-Pass Auto-Resolve Reconciler for Stale `health-spider` Alerts**
   - Added `reconcile_resolved_alerts()` and persistent streak tracking in [`scripts/ai/aq-health-spider`](../../../scripts/ai/aq-health-spider) plus optional `note` support in [`scripts/ai/lib/attention_queue.py`](../../../scripts/ai/lib/attention_queue.py).
   - Removed 1-pass immediate alert dismissal from `sample_zone()` so zone HTTP and dashboard probe alerts consistently resolve only after 3 consecutive healthy checks with audit note `"Auto-resolved by health-spider after 3 consecutive healthy checks"`.
   - Added `_llama_slot_probe_state()` so unreachable `/slots` or active local-agent runs return `"unknown"` and never advance the 3-pass auto-resolve streak.
   - Matched real LLM speed advisory title (`Closed-loop advisory: llm_speed_slow`).
   - Explicitly refuses to auto-resolve security, active-defense, canary, aq-confine, AppArmor, `[GATE]`, or `rebuild_required` alerts.
4. **Semgrep "Silent HTTP 200 Failure" Guard**
   - Added `aq-os-python-silent-200-catchall` in [`config/semgrep/aq-os-taint.yaml`](../../../config/semgrep/aq-os-taint.yaml) scoped to `dashboard/backend/api/routes/**` and `ai-stack/mcp-servers/hybrid-coordinator/**`.
5. **System-Journal Critical/Error Visibility**
   - Added bounded fail-open `_collect_system_journal_notifications()` (`journalctl --since "5 minutes ago" -u 'ai-*' -u llama-cpp -u command-center-dashboard-api -p err..emerg -n 10 --output=json`, 350ms timeout + 30s file cache) in [`scripts/system/ouros-quickshell-telemetry`](../../../scripts/system/ouros-quickshell-telemetry) and wired it into `_read_notifications()`.
6. **Tests & CI Registration**
   - Added [`scripts/testing/test-observability-alert-spine.py`](../../../scripts/testing/test-observability-alert-spine.py) (including positive/negative Semgrep scan, 3-pass non-bypass, NATS dedup guard, unknown slot state, and journal cache/fail-open) and registered it in `config/ci-checks.json` (`tests-misc-n-r`).

## Verification & Activation Attestation (Rule 15)

- **Live metric scrape (`http://127.0.0.1:8003/metrics`)**: Verified `hybrid_requests_total{endpoint=...,status="200"|"404"}` is exported by `ai-hybrid-coordinator`.
- **Live system-journal timing**: `journalctl --since "5 minutes ago" -u 'ai-*' -u llama-cpp -u command-center-dashboard-api -p err..emerg -n 10 --output=json` measured `0.157s` wall (vs `1.63s` at 15m); cached for 30s so steady-state HUD polls stay `<1ms`.
- **Unit & static checks**:
  - `python3 scripts/testing/test-observability-alert-spine.py -v` — 11/11 PASS
  - `semgrep --validate --config config/semgrep/aq-os-taint.yaml` — PASS (0 errors, 5 rules)
  - `scripts/governance/check-python-types.py --staged` — PASS within baseline
  - `scripts/governance/tier0.d/check-ci-test-coverage.sh` — PASS
  - `nix fmt -- --fail-on-change` — PASS
  - `nix eval --raw "path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath"` — PASS
- **Activation status**:
  - `aq-health-spider`, `nats_events.py`, `ouros-quickshell-telemetry`, and `config/semgrep/aq-os-taint.yaml` are integrated and active in the repo/runtime once merged.
  - `config/prometheus/ouros-alerts.yml` activates in `services.prometheus` on the next owner `nixos-rebuild switch` (exposing rule evaluation on Prometheus `/api/v1/alerts`; Alertmanager routing to external receivers is explicitly deferred to a follow-up wave).
