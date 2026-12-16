# S1 brief lint validation

The pre-fix working copy and origin/main had the same wrapper blob.

```console
$ git rev-parse origin/main:scripts/ai/delegate-to-codex
9e5b492a93b43405b38ed9cb6d57855128909990
$ git hash-object scripts/ai/delegate-to-codex
9e5b492a93b43405b38ed9cb6d57855128909990
$ AQ_DELEGATION_DIR=$(mktemp -d) scripts/ai/delegate-to-codex --print-prompt --mode safe --prompt "Run git merge origin/main" >/tmp/s1-pref-4vuylw
profile=lean injected_bytes=5640 est_tokens=1410
$ echo $?
0
```

```console
$ python3 -m py_compile scripts/ai/lib/brief_lint.py scripts/testing/test-brief-lint.py
$ echo $?
0
```

```console
$ bash -n scripts/ai/delegate-to-codex
$ echo $?
0
```

```console
$ python3 scripts/testing/test-brief-lint.py
PASS brief lint CLI and Codex wrapper integration
$ echo $?
0
```

```console
$ AQ_DELEGATION_DIR=$(mktemp -d) scripts/ai/delegate-to-codex --print-prompt --mode safe --prompt "Run git merge origin/main"
brief lint: line 1: remove git mutation from safe brief
$ echo $?
2
```

```console
$ AQ_DELEGATION_DIR=$(mktemp -d) python3 scripts/testing/test-delegate-headless-budget.py
PASS: harness-grounding.sh syntax valid
PASS: delegate-to-codex syntax valid
PASS: grounding DELEGATE MODE section: 459 bytes
PASS: budget parsing: 15100 tokens from 3 logs
PASS: --effort flag recognized with levels
PASS: --budget-check-only flag behavior correct
PASS: rolling window, review reserve, force-budget, next-free time

7/7 tests passed
$ echo $?
0
```

```console
$ bash scripts/governance/tier0.d/check-ci-test-coverage.sh
[tier0.d/check-ci-test-coverage] PASS (861 tests: 774 declared, 87 exempt)
$ echo $?
0
```

```console
$ /usr/bin/env time -f "%e seconds" python3 scripts/ai/lib/brief_lint.py --mode safe --repo-root . <<< "bounded task"
0.08 seconds
$ echo $?
0
```

Post-merge review regression checks for fence indentation and negation order passed.

```console
$ python3 scripts/testing/test-brief-lint.py
PASS brief lint CLI and Codex wrapper integration
```

Review-fix regression (multi-command negation, glob owned paths covering `.agents/plans`):

```console
$ python3 scripts/testing/test-brief-lint.py
PASS brief lint CLI and Codex wrapper integration
$ echo $?
0
```
