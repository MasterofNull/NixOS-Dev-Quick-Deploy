# Ouros init L2

All commands exited 0.

```text
$ python3 scripts/testing/test-ouros-init.py
Tier 0 passed (Nix parse=True)
Tier 1 passed (Nix parse=True)
Tier 2 passed (Nix parse=True)
Tier 3 passed (Nix parse=True)
Invalid names and overwrite protection passed

$ python3 -m py_compile scripts/deploy/ouros-init scripts/testing/test-ouros-init.py

$ ruff check scripts/deploy/ouros-init scripts/testing/test-ouros-init.py
All checks passed!

$ basedpyright scripts/deploy/ouros-init scripts/testing/test-ouros-init.py
0 errors, 0 warnings, 0 notes
```
