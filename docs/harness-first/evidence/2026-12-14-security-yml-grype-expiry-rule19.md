# Grype ignore expiry on pull requests

The first command exercises the new routing assertion against the original workflow. Its failure reproduces the unconditional maintenance invocation. The remaining commands validate the worktree. The mode test uses December 15 as the reference date for an ignore expiring December 14 and checks a missing WR-SEC expiry in both modes.

Exit code 1

```console
$ git show origin/main:.github/workflows/security.yml | python3 -c 'import runpy, sys; runpy.run_path("scripts/testing/test-security-workflow-grype-expiry-mode.py")["check_workflow"](sys.stdin.read())'
Traceback (most recent call last):
  File "<string>", line 1, in <module>
    import runpy, sys; runpy.run_path("scripts/testing/test-security-workflow-grype-expiry-mode.py")["check_workflow"](sys.stdin.read())
                       ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^
  File "scripts/testing/test-security-workflow-grype-expiry-mode.py", line 25, in check_workflow
    raise AssertionError(f"Expected event-specific Grype gates, found {routes!r}")
AssertionError: Expected event-specific Grype gates, found [(None, 'scripts/governance/run-ci-checks.sh --all --only grype-ignore-expiry')]
```

Exit code 0, no output

```console
$ python3 -m py_compile scripts/testing/test-security-workflow-grype-expiry-mode.py
```

Exit code 0

```console
$ python3 scripts/testing/test-security-workflow-grype-expiry-mode.py
..
----------------------------------------------------------------------
Ran 2 tests in 0.248s

OK
```

Exit code 0, no output

```console
$ bash -n scripts/governance/tier0.d/check-grype-ignore-expiry.sh
```

Exit code 0

```console
$ bash scripts/governance/check-script-header-standards.sh
[script-header] PASS: header standards validated (1 files checked).
```

Exit code 0

```console
$ bash scripts/governance/tier0.d/check-ci-test-coverage.sh
[tier0.d/check-ci-test-coverage] PASS (861 tests: 774 declared, 87 exempt)
```

Exit code 0

```console
$ ruff check scripts/testing/test-security-workflow-grype-expiry-mode.py
All checks passed!
```
