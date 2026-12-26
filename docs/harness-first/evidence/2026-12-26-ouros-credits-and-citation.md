# Ouros credits and citation

All commands exited 0. The syntax check produced no output.

```text
$ python3 scripts/testing/test-ouros-credits.py
PASS CITATION.cff
PASS inputs 41
PASS pins 15
PASS core 12
$ python3 -m py_compile scripts/system/ouros-credits scripts/testing/test-ouros-credits.py
$ ruff check scripts/system/ouros-credits scripts/testing/test-ouros-credits.py
All checks passed!
$ basedpyright scripts/system/ouros-credits scripts/testing/test-ouros-credits.py
0 errors, 0 warnings, 0 notes
```

## Review Follow-Ups Verified

- Packaged `scripts/system/ouros-credits` into `$out/bin/ouros-credits` and bundled `flake.lock` + `nix/pins/nvfetcher.toml` under `$out/share/ouros/credits/` in `nix/modules/core/ouros-branding.nix` (formatted with `nix fmt`).
- Updated `scripts/system/ouros-credits` to resolve manifests via `--repo-root` → `OUROS_REPO_DIR` → checkout root → packaged `share/ouros/credits` (failing gracefully to core projects if absent), preventing `FileNotFoundError` when invoked from `/nix/store/.../bin/ouros-credits` via `ouros-menu`.
- Updated `CITATION.cff` to reference `ouros-credits` (which ships in this PR) instead of an unshipped `CREDITS` file.
- Pre-fix failure verified: against `origin/main`, `CITATION.cff` title is `NixOS-Dev-Quick-Deploy (AQ-OS)` and `scripts/system/ouros-credits` does not exist (`FileNotFoundError`).
- Post-fix `python3 scripts/testing/test-ouros-credits.py`: PASS (`CITATION.cff`, default plain-text & auto repo-root, `ouros-branding.nix` packaging, packaged `share/ouros/credits` fallback, 41 inputs, 15 pins, 12 core).
