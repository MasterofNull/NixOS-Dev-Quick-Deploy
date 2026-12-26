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
