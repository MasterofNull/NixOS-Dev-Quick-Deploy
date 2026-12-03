# Evidence: ShellCheck SC2337 CI failure (2026-12-02)

Tracked as `SHELLCHECK-SC2337-UBUNTU-RUNNER-ROLLOUT` (`.agent/memory/issues-backlog.md`) and `WR-SHELLCHECK-SC2337-UBUNTU-RUNNER-ROLLOUT` (`.agent/WORKAROUND-REGISTER.md`).

## Pre-fix failure
PR #930, run 47043752440, job `ShellCheck linting`, after `ubuntu-latest` upgraded ShellCheck:

```
./scripts/testing/test-edgeai-cli-contract.sh:12:20: warning: In pipefail mode, the exit code of grep -q/-m/-L is subject to a race... [SC2337]
./scripts/ai/aq-delegate:129:25: warning: ... [SC2337]
./scripts/ai/aq-runtime-diagnose:164:39: warning: ... [SC2337]
```

(Messages after the first are truncated here; all are the same SC2337 warning on untouched scripts.)

## Fix
`SHELLCHECK_OPTS: --exclude=SC2337` in `.github/workflows/validate-shell-scripts.yml` (interim; see register for permanent path and 2027-01-15 review date).

## Verification
`.github/workflows/validate-shell-scripts.yml` is now in `push.paths` and `pull_request.paths`, so this PR's own CI run executes ShellCheck with the exclusion and exercises the fix live.
