# Dependency bot alignment validation

Local checks passed. The first hosted Renovate run must confirm root flake.lock maintenance and grouped SHA updates. The baseline failure is expected.

```sh
python3 -m json.tool .github/renovate.json > /dev/null
```

Exit code `0`. Output was empty.

```sh
python3 -m py_compile scripts/testing/test-dependency-bot-alignment.py
```

Exit code `0`. Output was empty.

```sh
tmp=$(mktemp -d)
mkdir -p "$tmp/.github"
git show origin/main:.github/dependabot.yml > "$tmp/.github/dependabot.yml"
python3 scripts/testing/test-dependency-bot-alignment.py --repo-root "$tmp"
```

Exit code `1`. Combined output follows.

```text
Traceback (most recent call last):
  File "/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261214-195136-rc28i0/scripts/testing/test-dependency-bot-alignment.py", line 54, in <module>
    check(args.repo_root)
    ~~~~~^^^^^^^^^^^^^^^^
  File "/home/hyperd/Documents/NixOS-Dev-Quick-Deploy/.agents/delegation/worktrees/codex-20261214-195136-rc28i0/scripts/testing/test-dependency-bot-alignment.py", line 13, in check
    assert config.is_file(), "missing .github/renovate.json"
           ~~~~~~~~~~~~~~^^
AssertionError: missing .github/renovate.json
```

```sh
python3 scripts/testing/test-dependency-bot-alignment.py
```

Exit code `0`. Combined output follows.

```text
PASS: dependency bot ownership and schedules align
```

```sh
bash scripts/governance/check-root-file-hygiene.sh
```

Exit code `0`. Combined output follows.

```text
[root-hygiene] PASS: tracked root files match allowlist (33 files).
```

```sh
bash scripts/governance/tier0.d/check-ci-test-coverage.sh
```

Exit code `0`. Combined output follows.

```text
[tier0.d/check-ci-test-coverage] PASS (861 tests: 774 declared, 87 exempt)
```
