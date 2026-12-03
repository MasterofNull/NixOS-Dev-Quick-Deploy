# Per-file timeouts for CI manifest tests

PR #927 reported `FAIL scripts/testing/test-aq-land.py rc=124` in job 144049442419 (dispatch evidence). The group runner previously applied the same deadline to every subprocess.

## Measure the suite on this branch

Base commit `9e6e8a749b488bee5bc36cc1024f337727d1a545`. The manifest uses 225 seconds, twice the measured 112.17 seconds rounded up. The reported 255–320 seconds under load with queued changes exceeds this branch-specific cap.

```sh
/usr/bin/env time -p python3 scripts/testing/test-aq-land.py > /tmp/test-timeouts-20261203-aq-land.log 2>&1
tail -8 /tmp/test-timeouts-20261203-aq-land.log
```

```text
.................................................................................................................................................................
----------------------------------------------------------------------
Ran 161 tests in 111.503s

OK
real 112.17
user 517.83
sys 270.26
```

## Reproduce with the original runner

With only the regression extension applied, this exited 1. Both files timed out despite the manifest granting ten seconds to one of them.

```sh
python3 scripts/testing/test-run-test-group-state-isolation.py >/tmp/test-timeouts-20261203-red.log 2>&1
tail -6 /tmp/test-timeouts-20261203-red.log
```

```text
Traceback (most recent call last):
  File "/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261202-222110-tljseg/scripts/testing/test-run-test-group-state-isolation.py", line 61, in <module>
    assert timed.returncode == 1 and "1/2 passed" in timed.stdout, (timed.stdout, timed.stderr)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
AssertionError: ('run-test-group g: 0/2 passed\n', 'FAIL slow.py rc=124\ntimeout after 1s\n\n\nFAIL limited.py rc=124\ntimeout after 1s\n\n\n')
```

## Verify the change

The same regression now passes. It checks actual timeout selection, the 120-second default, and rejection of missing reasons and values above 600 seconds. The existing test file is registered in both the tests and changed paths of `tests-misc-n-r`.

```sh
python3 -m py_compile scripts/testing/run-test-group.py scripts/testing/test-run-test-group-state-isolation.py && python3 scripts/testing/test-run-test-group-state-isolation.py > /tmp/test-timeouts-20261203-green.log 2>&1
tail -6 /tmp/test-timeouts-20261203-green.log
```

```text
PASS test-run-test-group-state-isolation
```

Run just this registration through the group entry point with a temporary manifest.

```sh
python3 - <<'PYTHON'
import json
from pathlib import Path
manifest=json.loads(Path('config/ci-checks.json').read_text())
test="scripts/testing/test-run-test-group-state-isolation.py"
group=next(c for c in manifest["checks"] if test in c.get("tests", []))
assert test in group["paths"]
Path('/tmp/test-timeouts-20261203-focused.json').write_text(json.dumps({"checks":[{"id":group["id"],"tests":[test]}]}))
PYTHON
CI_CHECKS_MANIFEST=/tmp/test-timeouts-20261203-focused.json python3 scripts/testing/run-test-group.py tests-misc-n-r >/tmp/test-timeouts-20261203-focused.log 2>&1
tail -4 /tmp/test-timeouts-20261203-focused.log
```

```text
scripts/testing/test-run-test-group-state-isolation.py timeout=120s wall=17.1s
run-test-group tests-misc-n-r: 1/1 passed
```
