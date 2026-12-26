# L6 community validation

## Pre-Fix Failure Evidence (against `origin/main`)

Running `scripts/testing/test-public-launch-l6-community.py` against `origin/main` before adding the L6 community files fails all 3 tests:

```text
FEE
======================================================================
ERROR: test_relative_links (builtins.CommunityTests.test_relative_links)
FileNotFoundError: [Errno 2] No such file or directory: '.../.github/CONTRIBUTING.md'
======================================================================
ERROR: test_template_parses (builtins.CommunityTests.test_template_parses)
FileNotFoundError: [Errno 2] No such file or directory: '.../nix/hosts/community/template.nix'
======================================================================
FAIL: test_files_and_sections (builtins.CommunityTests.test_files_and_sections)
AssertionError: False is not true
----------------------------------------------------------------------
Ran 3 tests in 0.003s

FAILED (failures=1, errors=2)
```

## Post-Fix Validation Evidence

### `python3 scripts/testing/test-public-launch-l6-community.py`

Exit 0

```text
...
----------------------------------------------------------------------
Ran 3 tests in 0.186s

OK
```

### `ruff check scripts/testing/test-public-launch-l6-community.py`

Exit 0

```text
All checks passed!
```

### `XDG_CACHE_HOME=/tmp/ouros-l6-cache nix fmt -- --fail-on-change --no-cache nix/hosts/community/template.nix`

Exit 0

```text
traversed 1 files
emitted 1 files for processing
formatted 1 files (0 changed) in 5ms
```
