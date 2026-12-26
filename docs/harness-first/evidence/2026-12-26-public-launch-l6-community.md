# L6 community validation

## `python3 scripts/testing/test-public-launch-l6-community.py`

Exit 0

```text
...
----------------------------------------------------------------------
Ran 3 tests in 0.043s

OK
```

## `ruff check scripts/testing/test-public-launch-l6-community.py`

Exit 0

```text
All checks passed!
```

## `XDG_CACHE_HOME=/tmp/ouros-l6-cache nix fmt -- --fail-on-change --no-cache nix/hosts/community/template.nix`

Exit 0

```text
warning: Git tree '/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261225-213827-yszdr8' is dirty
traversed 1 files
emitted 1 files for processing
formatted 1 files (0 changed) in 5ms
```

## `python3 -m py_compile scripts/testing/test-public-launch-l6-community.py`

Exit 0

```text
```
