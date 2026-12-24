# Ouros OS UX, HUD, Update & Engineering Best Practices (Distilled from Live Walkthrough)

**Date:** 2026-12-23
**Source:** Live interactive VM walkthrough (`omarchy` 4.5.0) + `omacom/omarchy` `v4.6.2` architecture audit
**Brand Identity:** **Ouros** — Gold (`#f6c967` / `#e0af68`), Deep Obsidian Black (`#0d1012`), Emerald Green (`#34d399`), original Ouroboros emblem & pixel-art screensaver (zero copied third-party art).

## 1. Progressive Disclosure (Simple Surface, Full Pro Depth)
- Every everyday user action (install, update, Wi-Fi/DNS, Bluetooth, Audio, Display scale, Theme, Keybindings) must work in 1–2 keystrokes or clicks with zero clutter.
- Full developer, sysadmin, and AI-ops power (`--dry-run`, `--flake`, `--firmware`, `--gc`, AI Command Center, Active Defense, `aq-live-oracle`, `btop`, `lazygit`, `lazydocker`, NixOS generations) stays one submenu (`Power Tools >`) or CLI flag away — never hidden, never noisy.

## 2. One Calm HUD — Zero Tray-Icon Sprawl
- Keep the top bar minimal and monochrome; integrate developer popups into existing native icons/panels rather than bolting on extra GTK tray icons.
- Standardize popup visual hierarchy: dark obsidian card, thin accent border, live telemetry grid (e.g. Network: Ping, Loss, RX/TX, IP/Gateway + 1-click `DHCP | Cloudflare | Google | Custom` DNS switcher), and direct controls.

## 3. Collector vs. Display Separation (Never Block UI)
- Background updaters/timers write small JSON state snapshots (`~/.local/state/ouros/...` or `/var/lib/aq-active-defense/status.json`); UI panels and HUD widgets strictly watch/read and render them.
- Makes every panel instantaneously responsive, crash-isolated, and trivially testable via live probes.

## 4. Guided System Lifecycle & Fail-Safe Holds
- **Updates (`ouros-update`):** Pre-flight single-instance `flock`, free-space check (`>= 5 GiB`), power advisory, closure diff preview (`nvd diff`), interactive confirmation, `systemd-inhibit` (`☕` sleep-inhibit indicator), live `nom` progress, kernel-change reboot advisory, and **fail-safe error hold** (`Press any key to close...`) so failures never vanish before the user reads them.
- **Actionable onboarding toasts:** First-boot / system notifications (*Update Available*, *Set default agent*, *Setup Git*, *Learn Keybindings*) dismiss automatically once acted on.
- **Seed-once user defaults:** COSMIC themes, wallpapers, top-bar layout, and Omarchy-parity hotkeys (`~/.config/ouros-*-seeded`) seed once on first login and never overwrite user customizations on future rebuilds.

## 5. Cross-System Muscle-Memory Hotkeys (`Super + K` Overlay)
- Standardize Ouros COSMIC shortcuts to match Omarchy muscle memory so teams migrate effortlessly:
  - `Super + K` → Searchable Keybindings overlay (`ouros-keybindings`)
  - `Super + Alt + Space` → Ouros Menu (`ouros-menu`)
  - `Super + Space` → Launcher · `Super + Return` → Terminal · `Super + Shift + Return` → Browser · `Super + Shift + F` → Files
  - `Super + W` → Close · `Super + F` → Fullscreen · `Super + 1..5` → Workspaces
  - `Super + Escape` → System/Power Menu · `Super + Ctrl + T` → Theme/Appearance

## 6. High-ROI Upstream Lessons to Fold Into Ouros
- **NVMe LUKS performance:** Pass `--perf-no_read_workqueue --perf-no_write_workqueue` on NVMe `dm-crypt` volumes in ISO-3 & NixOS LUKS setups.
- **LUKS Recovery Key UX:** Provide a guided recovery-key backup flow post-install.
- **Unified Agents Panel:** One compact panel tracking all subscription accounts + local `llama.cpp` models via collector JSON snapshots.
- **Visual Verification ("Show Me, Don't Tell Me"):** Use `vhs` (TUI), `grim` (Wayland), Playwright (Web Dashboard), and QMP (VM/ISO) to visually inspect every UI/TUI slice before claiming done.
