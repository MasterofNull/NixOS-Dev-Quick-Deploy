# AQ-LAND-DIVERGED-REMOTE-AFTER-REVIEW

Two CLI tests exercise preflight against a temporary Git remote. When the remote branch is strictly ahead, landing fast-forwards and records its commit as the reviewed head. When histories diverge, landing stops in preflight, reports both commit IDs, and preserves the local head.

The check reads the remote-tracking ref after the existing fetch. If pruning is disabled, a deleted upstream branch can leave a stale local ref. The test fixture prunes its temporary remote after deleting the branch between scenarios.

```console
$ python3 -m py_compile scripts/ai/aq-land
$ python3 -m unittest scripts/testing/test-aq-land.py
...
----------------------------------------------------------------------
Ran 206 tests in 723.268s

OK
```
