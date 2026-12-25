# Evidence: Tempo Service Graphs, Arize Phoenix OTLP Dual-Export & Interactive 4-Level Data-Flow Map

- **Date:** 2026-12-24
- **Branch:** `feat/tempo-service-graph-and-data-flow-map`
- **SOP:** Prototype-First SOP (isolated worktree commit for local live verification before push/PR)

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

## Verification Results

All checks executed inside `/tmp/wt-tempo-service-graph-and-phoenix-map`:
- `python3 scripts/testing/test-observability-service-graph.py`: PASS
- `node --check assets/dashboard.js`: PASS
- `python3 scripts/testing/test-dashboard-program-progress.py --static-only`: PASS
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`: PASS
- `python3 scripts/governance/check-python-types.py --staged`: PASS
- `nix fmt -- --fail-on-change`: PASS
- `nix eval --raw "path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath"`: PASS
