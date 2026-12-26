# Ouros licensing option A

The regression test pins the pre-edit LICENSE SHA-256 and checks policy text.
All three commands exited 0. Compilation produced no output.

```text
$ python3 scripts/testing/test-licensing-option-a.py
PASS: AGPL-3.0 checksum and Ouros licensing documents
$ python3 -m py_compile scripts/testing/test-licensing-option-a.py
$ ruff check scripts/testing/test-licensing-option-a.py
All checks passed!
```

## Reconciled Review Follow-Ups

- Reconciled root `COMMERCIAL-LICENSE` with `docs/development/COMMERCIAL-LICENSE.md` (Ouros branding, buyout scope, discretionary refusal, GitHub Discussions / direct owner inquiry).
- Verified fails-without-the-fix against `origin/main` (where `NOTICE` lacks Section 7(b) attribution and `docs/development/COMMERCIAL-LICENSE.md` is absent; `test-licensing-option-a.py` exits non-zero with `NOTICE missing 'AGPLv3 Section 7(b) Additional Terms — Attribution'`).
- Strengthened `scripts/testing/test-licensing-option-a.py` to assert `COMMERCIAL-LICENSE`, `TRADEMARKS.md` (`Powered by Ouros`, white-labeling), and `CLA.md` (commercial sublicensing, patent license).
- Governance gates verified: `bash scripts/governance/check-root-file-hygiene.sh` (PASS: 34 files), `bash scripts/governance/check-doc-metadata-standards.sh` (PASS), `scripts/governance/tier0-validation-gate.sh --pre-commit` (PASS: 88/88).
