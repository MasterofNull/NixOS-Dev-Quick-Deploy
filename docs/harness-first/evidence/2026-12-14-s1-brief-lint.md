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

## Review round fixes (codex-20261216-105515-j1ozst)

Four independent-review probes, run against the pre-fix `git show HEAD:scripts/ai/lib/brief_lint.py` and the fixed file. Pre-fix revision: parent of ccee2023 (`3aa46e754`), i.e. `git show 3aa46e754:scripts/ai/lib/brief_lint.py > old.py`; command per probe: `printf '%s' "<brief>" | python3 <old.py|scripts/ai/lib/brief_lint.py> --mode safe --repo-root .; echo exit=$?` (exit 0 = accepted, 2 = rejected). Expected: 1 accept, 2 reject, 3 accept, 4 accept.

Probe 1: `Do not run `git fetch origin` or `git push origin`.`
```console
pre-fix: exit=2 brief lint: line 1: remove git mutation from safe brief
post-fix: exit=0
```

Probe 2: `Run git -C . push origin main.`
```console
pre-fix: exit=0
post-fix: exit=2 brief lint: line 1: remove git mutation from safe brief
```

Probe 3: `## Owned Paths
- `.agents/[!p]*/**``
```console
pre-fix: exit=2 brief lint: line 2: remove protected plan path .agents/[!p]*/**
post-fix: exit=0
```

Probe 4: `## Owned Paths
- `scripts/ai/delegate-to-code[x]``
```console
pre-fix: exit=2 brief lint: line 2: scripts/ai/delegate-to-code[x] is missing; mark new paths (NEW)
post-fix: exit=0
```

```console
$ python3 scripts/testing/test-brief-lint.py
PASS brief lint CLI and Codex wrapper integration
```

## Review round 2 fixes (head ccee2023729f7ff4cd25ed3d95e34834341be41b)

Pre-fix revision for all probes below: `ccee2023729f7ff4cd25ed3d95e34834341be41b`
(`git show ccee2023729f7ff4cd25ed3d95e34834341be41b:scripts/ai/lib/brief_lint.py > old.py`).
Command: `printf '%s' "<brief>" | python3 <old.py|scripts/ai/lib/brief_lint.py> --mode safe --repo-root .; echo exit=$?`

Probe 5: `Run git -C ./scripts push origin main.`
```console
pre-fix: exit=0
post-fix: exit=2 brief lint: line 1: remove git mutation from safe brief
```

Probe 6: `Do not commit, merge, or run git push.`
```console
pre-fix: exit=2 brief lint: line 1: remove git mutation from safe brief
post-fix: exit=0
```

Also post-fix: `Run git -C ../repo push origin main`, `Run git --git-dir=./x/.git push origin main` and `Do not commit. Run git push.` exit 2.

Owned-path existence in isolated dispatch is now checked against the worktree base commit
(`delegate-to-codex` resolves it as `wt_create` does and passes `--base-ref`; shared mode keeps the checkout check).
Covered by `scripts/testing/test-brief-lint.py` (`brief.md` absent from base: exit 2 isolated, exit 0 with `--shared`).

```console
$ python3 scripts/testing/test-brief-lint.py
PASS brief lint CLI and Codex wrapper integration
```
