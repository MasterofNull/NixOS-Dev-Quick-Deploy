# CI flake-check 4G swap provisioning

## Objective

On `main` (`35e7d6826`) and PR #903, both `Build NixOS Configuration` (`.github/workflows/nix-build.yml`) and `Flake Validation` (`.github/workflows/test.yml`) dropped the `ubuntu-latest` hosted runner (`conclusion: ""`, OOM) during flake evaluation (`Check flake` / `Flake show/check`):

1. `.github/workflows/nix-build.yml` ran `Check flake` (`nix flake check --all-systems --no-build`) before `Add swap and pre-build llama-cpp alone`, leaving 0 swap on the 7 GB runner during flake evaluation.
2. `.github/workflows/test.yml` (`flake-validation`) had no swap step before `Flake show/check` (`nix flake show` + `nix flake check --offline --no-build`).

Split out a dedicated `Add 4G swap` step right after `Install Nix` and before flake evaluation in both workflows, keeping `Pre-build llama-cpp alone` clean in `nix-build.yml` without duplicating swap creation and logging `df -h /` headroom in `test.yml`.

## Workflow/Session IDs

Gemini headless implementer (`Simurg@gemini/antigravity#06c3f74e-9dec-40f9-a61e-92216bb57f7d`), worktree `fix-ci-flake-check-swap` based on `35e7d6826`.

## Delegation Decision

Bounded CI workflow root-cause fix across two GitHub Actions workflow files plus this evidence record, delegated to a headless Gemini implementer in an isolated worktree (stage only; orchestrator reviews and commits).

## Commands Executed

- `python3 -c 'import yaml; yaml.safe_load(open(".github/workflows/nix-build.yml")); yaml.safe_load(open(".github/workflows/test.yml")); print("YAML OK")'`
- `git diff --check`
- `git add .github/workflows/nix-build.yml .github/workflows/test.yml docs/harness-first/evidence/2026-12-01-ci-flake-check-swap.md`
- `git status --short`

## Validation Evidence

- `.github/workflows/nix-build.yml`: added `Add 4G swap` immediately after `Install Nix` and before `Check flake` (`sudo fallocate -l 4G /swapfile-ci && sudo chmod 600 /swapfile-ci && sudo mkswap /swapfile-ci >/dev/null && sudo swapon /swapfile-ci && free -g`); renamed the post-check step to `Pre-build llama-cpp alone` and removed duplicate swap creation.
- `.github/workflows/test.yml`: added `Add 4G swap` inside `flake-validation` immediately after `Install Nix` and before `Flake show/check`, logging `df -h /` before allocating `/swapfile-ci`.
- YAML parse check: `YAML OK` (exit 0).
- Whitespace / conflict marker check: `git diff --check` produced no output (exit 0).
- Live GitHub Actions runner verification occurs when this branch is pushed and CI runs on `ubuntu-latest`.

## Rollback Plan

Revert the commit touching `.github/workflows/nix-build.yml`, `.github/workflows/test.yml`, and this evidence file. No NixOS host state or runtime service is affected.

## Residual Risk

- `fallocate -l 4G /swapfile-ci` requires at least 4 GB free on `/` after `Install Nix` (`ubuntu-latest` starts with ~14 GB free; `nix-build.yml` also runs `Free disk space` first, and `test.yml` logs `df -h /` before allocation). If future runner images shrink root disk space further, `flake-validation` in `test.yml` may also need a `Free disk space` step.
- If flake evaluation memory grows beyond 11 GB (7 GB RAM + 4 GB swap), swap size or evaluation scope will need adjustment; `test.yml` already records `.reports/resource-samples.log` every 60s to observe peak RAM/swap usage.

## Hint Feedback

None.
