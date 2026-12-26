# Ouros Verbose Boot/Shutdown & 16-Frame Pixel-Art Ouroboros Spinner (PR #1040)

## Summary

Configures `nix/modules/core/ouros-branding.nix` and `nix/modules/hardware/mobile.nix` so `"quiet"`, `"splash"`, `"systemd.show_status=false"`, and `"rd.systemd.show_status=false"` are omitted, `mySystem.branding.plymouth` defaults to `false`, and `"systemd.show_status=true"` + `"rd.systemd.show_status=true"` are enabled. Ships 16 generated 96x96 pixel-art Ouroboros PNG frames (`assets/branding/ouros/spinner/frame-00.png..frame-15.png`) wired into `scripts/system/ouros-spinner --pixel` (falling back to single-line mode on terminals `< 20` columns, clamping wide Unicode titles with `ESC[K`, draining child stdout incrementally in a reader thread, and clearing only after drawing a frame). Live boot/shutdown behavior will be verified after the next owner `nixos-rebuild switch` + reboot.

## Pre-Fix Failure Evidence

- Before this PR, `origin/main` had `plymouth` defaulting to `true`, included `"quiet"` and `"splash"` in `boot.kernelParams`, and lacked `assets/branding/ouros/spinner/frame-*.png` and `ouros-spinner --pixel`, causing `python3 scripts/testing/test-ouros-boot-branding.py` to fail on `test_boot`, `test_pixel_loader`, `test_pixel_title_clamps_to_single_line`, and `test_frames`.
- Before clamping completion lines in `ouros-spinner`, `test_pixel_title_clamps_to_single_line` failed with `AssertionError: 'XXXXXXXX...X' unexpectedly found in ...`.

## Validation Evidence

```text
$ python3 scripts/testing/test-ouros-boot-branding.py
....
----------------------------------------------------------------------
Ran 4 tests in 0.25s

OK

$ nix fmt -- --fail-on-change --no-cache
formatted 178 files (0 changed)

$ ./scripts/testing/check-package-count-drift.sh
Package count baseline check passed.
```
