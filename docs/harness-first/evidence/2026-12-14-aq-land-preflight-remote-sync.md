# AQ-LAND-DIVERGED-REMOTE-AFTER-REVIEW

Four CLI tests exercise preflight against a temporary Git remote. A clean worktree fast-forwards to an upstream commit and sends that commit for review. A staged change blocks the same fast-forward and preserves HEAD and the index. Diverged histories stop before tier0 and review, with both commit IDs in the diagnostic.

When the upstream branch has been deleted, preflight checks the live ref on origin and ignores the stale remote-tracking ref. The regression test confirms the stale ref exists locally and landing reviews the original local HEAD.

```console
$ python3 -m py_compile scripts/ai/aq-land scripts/testing/test-aq-land.py
$ python3 -m unittest scripts/testing/test-aq-land.py
...
----------------------------------------------------------------------
Ran 208 tests in 1197.605s

OK
```
