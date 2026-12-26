# Ouros Host Generator (`ouros-host-init`, Slice L2)

## Pre-Fix Failure Evidence

Against `origin/main` (before Slice L2), `scripts/deploy/ouros-host-init` and `scripts/testing/test-ouros-init-hw-agnostic.py` do not exist, and before bundling `$out/share/ouros/host-init/` in `nix/modules/core/ouros-branding.nix`, invoking the packaged binary failed with `FileNotFoundError` for `aq-hw-profile` and `_example/*.nix.sample`.

## Validation Evidence

```text
$ python3 scripts/testing/test-ouros-init-hw-agnostic.py
PASS tier0-8g (tier=0, nix_parse=True)
PASS tier1-amd-apu (tier=1, nix_parse=True)
PASS tier1-intel-igpu (tier=1, nix_parse=True)
PASS tier1-arm-mali (tier=1, nix_parse=True)
PASS tier2-24g (tier=2, nix_parse=True)
PASS tier3-nvidia-64g (tier=3, nix_parse=True)
PASS minimal-profile (tier=2, nix_parse=True)
PASS gaming-profile (tier=3, nix_parse=True)
PASS invalid names, overwrite protection, and packaged share layout

$ ruff check scripts/deploy/ouros-host-init scripts/testing/test-ouros-init-hw-agnostic.py
All checks passed!

$ basedpyright scripts/deploy/ouros-host-init scripts/testing/test-ouros-init-hw-agnostic.py
0 errors, 0 warnings, 0 notes
```
