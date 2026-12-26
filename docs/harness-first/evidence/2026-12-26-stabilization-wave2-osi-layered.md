# Stabilization Wave 2 — osi-layered

Alert `attn-e717e5e8245948e0` reported `osi_layered_failed=1` from
`/api/health/layered`. Check 87.4.1 failed with `[Errno 13] Permission denied`.
The dashboard sandbox denied direct execution of the repository script under
`/home/hyperd` even though the executable permission check succeeded.

The probe now uses `sys.executable` to read the local script. When absent,
it searches PATH for `ouros-maint-brief` followed by `aq-maint-brief`.
The regression test ran a readable, non-executable script and verified the
argument vector and passing result. Live dashboard recovery remains unverified.

```text
python3 scripts/testing/test-system-maintenance-health.py
Ran 12 tests in 0.721s

OK

python3 -m py_compile scripts/testing/harness_qa/phases/phase0.py scripts/testing/test-system-maintenance-health.py
Exit 0, no output

ruff check scripts/testing/harness_qa/phases/phase0.py scripts/testing/test-system-maintenance-health.py
Found 39 errors.
[*] 16 fixable with `--fix` (3 unsafe fixes available with `--fix --unsafe-fixes`).
```

Ruff exited 1. All findings were outside the edited function in phase0.py.
