# Prior-Art Research & Architecture Findings (2026-12-23)

**Policy (Owner Directive 2026-12-23):**
- **Unified Engine, Two Lenses:** Prior-art exploration (battle-tested solutions for a concrete PRD/task) and frontier exploration (emerging SOTA models/tools/patterns) share **one single on-demand research & memory-ingestion engine** (`--mode prior-art|frontier`), applied for different intents — never two overlapping daemons or cron stacks.
- **No Timer Resource Bombs:** Research, exploration, and heavy analysis run **on-demand per task and per completion** (PRD/plan/implement/closeout), NOT on periodic timers that collide during active workloads and push `llama-server` into swap. Any essential background timer must be load/thermal-gated and subordinate to interactive + LLM cgroup protections.

## 1. AMD UMA `llama.cpp` Swap & Throughput
- **Finding:** On AMD Unified Memory APUs (27 GB RAM), `--load-mode mmap` double-buffers model weights across Linux page cache + Vulkan/HIP UMA heaps, causing heavy swap thrashing (`3.2 GiB` swap on `llama-server`, dropping gen speed to `4.8 tok/s`).
- **Battle-tested fix:** Use **`--no-mmap` + `--flash-attn on` + `--cache-type-k q8_0 --cache-type-v q8_0`** + systemd cgroup v2 **`MemoryAccounting=true` + `MemoryLow=14G` + `MemorySwapMax=0`**.
- **Avoid:** `--mlock` on tight 27 GB UMA hosts with 35B models (risks hard OOM on context spikes).

## 2. Near-Real-Time Topology & Workflow Graphs (Kiali / React Flow Pattern)
- **Finding:** `Neural Map` (`d3.v7`) and `Logic DAG` (`mermaid`) render real graphs but only fetch static snapshots on tab click, even though `dashboard.js` already maintains `/ws/agent-state` WebSocket + SSE `EventSource`.
- **Battle-tested pattern:** Wire SSE (uni-directional telemetry/lifecycle pulses) and WebSocket (bi-directional steering) into existing D3/Mermaid SVG nodes/edges using CSS `@keyframes` node glow + `stroke-dashoffset` flow animations and live `ms` edge labels.

## 3. Native COSMIC Network/DNS Panel Applet (`pop-os/cosmic-applet-template` + `zbus`)
- **Pattern:** Use System76's `pop-os/cosmic-applet-template` (`libcosmic` Rust, `cosmic::SingleThreadExecutor`) + blocking `zbus` D-Bus calls to NetworkManager, packaged via `rustPlatform.buildRustPackage` (`pkg-config`, `libxkbcommon`, `wayland`, `udev`, `glib`), replacing `CosmicAppletNetwork` in `plugins_wings`.

## 4. Bitemporal Agent Memory & Recall (`Zep/Graphiti` + `Mem0` Pattern)
- **Pattern:** Never overload `GET /api/memory/facts` with a hidden hardcoded semantic query (`"procedural constraints"`). Separate deterministic chronological active-fact listing (`GET`) from hybrid RRF semantic + lexical + graph search (`?query=` / `POST /query`). Preserve bitemporal `valid_from`/`valid_to` + `ingestion_time`.

## 5. Autonomous Loop Backpressure & Watcher Cooldown (`Temporal`/`Envoy` Pattern)
- **Pattern:** Never tight-loop on `HTTP 503 local_slot_busy` (use exponential backoff with jitter + fallback lane), and always put a trailing debounce/cooldown (15–30s) on `awatch`/`inotify` telemetry watchers so they never self-trigger 3x/sec.

## 6. Fail-Closed Real-User Vetting (`Playwright` + `charmbracelet/vhs`)
- **Pattern:** Attach global `page.on('console')`, `page.on('pageerror')`, and `page.on('response' >= 400)` listeners in Playwright and fail-closed (`errors === []`) across every Dashboard tab; use `vhs` golden-frame screenshots to visually verify every TUI.
