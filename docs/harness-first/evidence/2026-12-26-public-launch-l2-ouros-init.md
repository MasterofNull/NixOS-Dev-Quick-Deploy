# Ouros Host Generator (`ouros-host-init`, Slice L2)

## Pre-Fix Failure Evidence

Running `scripts/testing/test-ouros-init-hw-agnostic.py` against `origin/main` (where `ouros-host-init` and its Nix share bundle do not yet exist) fails on the first assertion:
```text
Traceback (most recent call last):
  File "scripts/testing/test-ouros-init-hw-agnostic.py", line 158, in <module>
    main()
    ~~~~^^
  File "scripts/testing/test-ouros-init-hw-agnostic.py", line 35, in main
    assert "ouros-host-init" in branding and "share/ouros/host-init/aq-hw-profile" in branding, "ouros-host-init share bundle missing"
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
AssertionError: ouros-host-init share bundle missing
```

## Post-Fix Validation Evidence

```text
$ python3 scripts/testing/test-ouros-init-hw-agnostic.py
PASS tier0-8g (tier=0, nix_parse=True)
PASS tier1-16g-nominal (tier=1, nix_parse=True)
PASS tier1-amd-apu (tier=1, nix_parse=True)
PASS tier1-intel-igpu (tier=1, nix_parse=True)
PASS tier1-arm-mali (tier=1, nix_parse=True)
PASS tier3-hybrid-nv-intel (tier=3, nix_parse=True)
PASS tier3-dual-dgpu-nv-amd (tier=3, nix_parse=True)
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
