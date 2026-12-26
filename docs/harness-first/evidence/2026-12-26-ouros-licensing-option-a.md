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
