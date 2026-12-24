# PRD: Ouros SOTA System Bringup & Full Verification (2026-12-23)

## 1. Objective
Bring the **Ouros** NixOS + COSMIC + Local-First AI OS to peak performance, zero decorative metrics, native top-bar developer ergonomics, and full live-proven reliability across all 28 queued items (`Q-01`..`Q-28`) in [ouros-master-backlog-2026-12-23.md](file:///home/hyperd/.gemini/antigravity-cli/brain/a7345a84-2cb5-4834-86c0-27122d02df9d/ouros-master-backlog-2026-12-23.md).

## 2. Hard Constraints (Owner Directives)
1. **User & Active Agent Priority:** User-triggered work and active agentic actions ALWAYS preempt background timers (`Nice=19`, `CPUSchedulingPolicy=idle`, `IOSchedulingClass=idle`, `CPUWeight=1`, `IOWeight=10` on background timers; `MemoryLow=14G`, `MemorySwapMax=0` on `llama-cpp.service`).
2. **Retire Nothing:** Fix, wire, and enable every component before ever considering retirement.
3. **Branding ≠ Theming:** Preserve cyan COSMIC desktop/greeter and purple cyberpunk browser themes untouched; **Ouros** Gold (`#f6c967`/`#e0af68`) + Obsidian Black (`#0d1012`) + Emerald Green (`#34d399`) applies strictly to Ouros branding.
4. **Unified On-Demand Research Engine:** Prior-art and frontier exploration share one on-demand engine (`--mode prior-art|frontier`) invoked per task and per completion — never blind periodic timers.
5. **"Show Me, Don't Tell Me":** No item is marked complete without live non-mocked visual/behavioral proof (Playwright 0-JS-error screenshots, `vhs` TUI renders, live QEMU VM walkthrough, measured `VmSwap`/`tok/s` benchmarks).

## 3. Wave Breakdown & Acceptance Criteria
- **Wave 0 (`Q-01`..`Q-05`):** Program Tracker `.agents` symlink, Dashboard JS fixes, Health Spider `EROFS`, `continuous_learning` 15s cooldown, Ouros branding/updater/screensaver/Qt6 — **Built in `live-test-all`, awaiting live switch verification**.
- **Wave 1 (`Q-06`..`Q-10`):** AMD UMA `llama-cpp` (`--no-mmap`, `MemoryLow=14G`, `MemorySwapMax=0`), Idle-Priority cgroup v2 timers, `ai-ralph-wiggum` 503 jittered backoff, Active Defense loopback dedup, 18 CLI `--help` fixes.
- **Wave 2 (`Q-11`..`Q-14`):** Real-time WS/SSE pulse animations on `Neural Map` & `Logic DAG`, zero-stub Dashboard tabs (`Overview Alerts`, `Health Spider`, `Operations`, `Intelligence`), Zep/Mem0 chronological `GET /api/memory/facts` + RRF search, `ouros-vet` fail-closed gate.
- **Wave 3 (`Q-15`..`Q-20`):** Native Rust `libcosmic` `ouros-network-applet` (`zbus`), `systemd-resolved` DoT, Power/Thermal profile switcher, Game Dev/PipeWire/HiDPI polish, `Caddy` `*.localhost` HTTPS + DB/API TUIs + `ouros-init`, `ouros-setup` + `ouros-doctor`.
- **Wave 4 (`Q-21`..`Q-23`):** Drain PR queue (`#1016`, `#1003`, `#1002`, `#1018`, `#1021`, `#1015`), ISO-3 LUKS2 (`systemd-cryptenroll` + NVMe workqueue bypass + Btrfs snapshots), full `NixOS-Dev-Quick-Deploy` → `ouros` migration (249 files + compat symlink).
- **Wave 5 (`Q-24`..`Q-28`):** `Harmonia` LAN Nix cache, `llama-bench -ngl auto` host profiler, USBGuard + AI egress DLP + offline mode, `aq-viame` real-photo proof + `aq-research`, 48h age-gated `flake.lock` CVE wave.

## 4. Rollback Boundary
All work prototypes in `.agents/delegation/worktrees/live-test-all` (zero mutations to tracked main checkout). Every NixOS switch is atomically reversible via systemd-boot generations; every Home Manager switch creates a timestamped backup.
