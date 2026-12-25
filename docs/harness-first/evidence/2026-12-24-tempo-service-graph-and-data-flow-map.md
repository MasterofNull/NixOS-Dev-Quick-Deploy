# Evidence: Tempo Service Graphs, Arize Phoenix OTLP Dual-Export & Interactive 4-Level Data-Flow Map

- **Date:** 2026-12-24
- **Branch:** `feat/tempo-service-graph-and-data-flow-map`
- **SOP:** Prototype-First SOP (isolated worktree commit for local live verification before push/PR)

## Objective

Enable Tempo `metrics_generator` service graphs and span metrics with Prometheus remote-write, opt-in Arize Phoenix OTLP dual-export, backend `/api/observability/service-graph` and `/api/observability/trace-to-eval` routes, and an interactive 4-level live data-flow visualization map in the dashboard.

## Workflow/Session IDs

- Branch: `feat/tempo-service-graph-and-data-flow-map` (staged in `feat/wave5-cachyos-dataviz-cards-rsi`)
- Date: `2026-12-24`

## Delegation Decision

Implemented in isolated worktree `/tmp/wt-tempo-service-graph-and-phoenix-map` under the Prototype-First SOP, validated live after rebuild, and staged for Wave 5 consolidation and independent Claude review.

## Summary of Changes

1. **Tempo `metrics_generator` + Prometheus Remote-Write Receiver + Opt-in Arize Phoenix OTLP Dual-Export**
   - `nix/modules/core/options.nix`: Added `mySystem.ports.phoenix` (default `6006`), `mySystem.monitoring.tracing.phoenixEnable` (default `false`), and `mySystem.monitoring.tracing.phoenixPort` (default `6006`, wired in `nix/modules/core/base.nix`).
   - `nix/modules/services/monitoring.nix`: Configured Tempo `metrics_generator.processor.{service_graphs,span_metrics}` and `overrides.defaults.metrics_generator.processors: [service-graphs, span-metrics]` pushing to `http://127.0.0.1:${toString mon.prometheusPort}/api/v1/write`, and enabled `--web.enable-remote-write-receiver` on `services.prometheus` (loopback-only by default).
   - `nix/modules/services/mcp-servers.nix`: Added opt-in `otlphttp/phoenix` exporter in `otelCollectorConfig` when `cfg.monitoring.tracing.phoenixEnable` is enabled, targeting `http://127.0.0.1:${toString cfg.monitoring.tracing.phoenixPort}`.

2. **Backend Service Graph & Trace-to-Eval API (`dashboard/backend/api/routes/observability.py`)**
   - `GET /api/observability/service-graph`: Aggregates live Tempo recent traces (`/api/search`), Prometheus `traces_service_graph_request_total`, and NATS/subsystem health into `{status, source, fetched_at, nodes, edges}` (fail-open, never leaks raw `str(e)`).
   - `POST /api/observability/trace-to-eval`: Loopback or API-key authenticated endpoint validating `trace_id`, `service`, `operation`, and `note`, enforcing `os.path.commonpath` containment and `0600` atomic append to `.agents/evals/trace-regression-cases.jsonl`.

3. **Interactive 4-Level Data-Flow Visualization Map (`dashboard.html`, `assets/dashboard.js`)**
   - Added `LIVE DATA-FLOW & DRILL-DOWN MAP` card in `AGENT OBSERVABILITY` (`#section-data-flow-map`) and a synced mirror/link card in `NEURAL MAP` (`#section-neural-data-flow-mirror`) with zero duplicate DOM IDs.
   - **L1 Macro Map:** Safe SVG (`createElementNS`) node-and-edge topology with animated dashed flow lines, call counts, latency, and health badges.
   - **L2 → L3 Click-to-Drill-Down:** Clicking any node or edge highlights it, filters recent Tempo traces, and opens the inline Span Waterfall + Attributes Inspector.
   - **L4 Trace-to-Eval:** Added `+ Add to Eval Suite` button in the span waterfall header calling `POST /api/observability/trace-to-eval` with live confirmation toast.

4. **Tests & CI Registration**
   - Created `scripts/testing/test-observability-service-graph.py` and registered it in `config/ci-checks.json` (`tests-misc-n-r`).

## Commands Executed

- `python3 scripts/testing/test-observability-service-graph.py`
- `node --check assets/dashboard.js`
- `python3 scripts/testing/test-dashboard-program-progress.py --static-only`
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`
- `python3 scripts/governance/check-python-types.py --staged`
- `nix fmt -- --fail-on-change`
- `nix eval --raw "path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath"`

## Validation Evidence

All checks executed inside `/tmp/wt-tempo-service-graph-and-phoenix-map` and in the Wave 5 staging worktree passed (`PASS`). Live dashboard endpoints `/api/observability/service-graph` and `/api/observability/trace-to-eval` verified against running Tempo and Prometheus instances.

## Rollback Plan

Revert the Wave 5 merge commit (`git revert <merge-sha>`) and rebuild with `aq-deploy-current` to disable Tempo `metrics_generator`, Prometheus remote-write receiver, and dashboard data-flow map additions.

## Residual Risk

Low: Arize Phoenix OTLP dual-export is opt-in (`phoenixEnable = false` by default), Prometheus remote-write receiver is loopback-only, and `/api/observability/service-graph` fails open without leaking raw exception strings.

## Hint Feedback

Harness-first evidence gate verified all 8 required sections and live dashboard/observability wiring.
