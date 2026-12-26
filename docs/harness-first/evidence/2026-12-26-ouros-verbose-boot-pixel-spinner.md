# Evidence: Ouros Verbose Boot/Shutdown Stream & Pixel-Art Ouroboros Spinner

- **Date**: 2026-12-26
- **Branch**: `feat/ouros-verbose-boot-pixel-spinner`
- **Owner Directive**: Startup and shutdown branding must never obscure the live kernel/systemd command stream and outputs; replace the centered full-screen splash with a detailed gold/emerald/black pixel-art Ouroboros spinner eating its own tail while spinning clockwise.

## Summary of Changes
1. **Non-obscuring boot & shutdown kernel parameters** (`nix/modules/core/ouros-branding.nix`, `nix/modules/hardware/mobile.nix`):
   - Removed `"quiet"`, `"systemd.show_status=false"`, and `"rd.systemd.show_status=false"`.
   - Added `"systemd.show_status=true"` and `"rd.systemd.show_status=true"`, and raised `boot.consoleLogLevel` default from `3` to `5`.
2. **Sysadmin Plymouth layout (`ouros.script`)**:
   - Main left viewport (`x=16`, full height minus bottom prompt bar, width `Window.GetWidth() - 160`) renders a live scrolling monospace log stream wired to both `Plymouth.SetUpdateStatusFunction` and `Plymouth.SetMessageFunction` with color-coded status (emerald OK/started, gold active/starting/stopping, red fail/error).
   - Compact top-right corner HUD (`Window.GetWidth() - 124`, `y=16`) spins the 16-frame 96×96 pixel-art Ouroboros emblem clockwise with an `OUROS <mode>` badge underneath, clear of the console stream.
3. **Deterministic 16-frame pixel-art Ouroboros spinner** (`scripts/system/generate-ouros-pixel-spinner.py`, `assets/branding/ouros/spinner/frame-00.png`..`frame-15.png`):
   - Pure-Python stdlib generator producing 48×48 logical pixel art upscaled 2× nearest-neighbor to 96×96 RGBA PNGs depicting the golden scaled dragon-serpent with glowing emerald eye and inner aura biting its own tapered tail on obsidian black while rotating 22.5° per frame.
4. **Automated verification** (`scripts/testing/test-ouros-boot-branding.py`, registered in `config/ci-checks.json`):
   - Verifies verbose kernel/systemd flags, Plymouth corner-HUD/log-stream wiring, and all 16 PNG frames (valid CRC/IHDR/IDAT, 96×96 RGBA, gold/emerald/obsidian palette, 16 distinct frames).
