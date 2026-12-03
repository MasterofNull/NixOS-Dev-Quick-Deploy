# Flake Validation runner loss: single-process flake check exhausts runner memory

## Objective
Recurring CI failure: job "Flake Validation", step "Flake show/check" (test.yml) runs about 46 min and fails with "The hosted runner lost communication with the server". Find the cause from run data and fix the producer: bound resources, add a job timeout, make sampler data survive, without silently dropping coverage.

## Workflow/Session IDs
- Failed job 140803412336 (PR #883, run 46088437859): step "Flake show/check" started 00:32:48Z, never completed, job failed 01:18:37Z (46 min), runner "GitHub Actions 1000079324". Annotation text matches the report.
- Other hits: PR #900 run 46129...; one earlier (same signature).
- Sampler artifacts (flake-validation-resource-samples) from successful runs 46129953945, 46127133219, 46121094775, 46129065271, 46128093109.
- Branch: fix/flake-validation-starvation (headless slice, staged, uncommitted).

## Delegation Decision
Bounded single-workflow change plus one static test, done directly by the delegated sub-agent (Sonnet) as instructed; no further dispatch. No local-lane use: the work is GitHub API analysis and workflow editing.

## Commands Executed
- `gh run list --workflow test.yml --limit 25`; `gh run view <id> --json jobs` for step timings of 12 runs
- `gh api repos/.../actions/jobs/140803412336` and `.../check-runs/140803412336/annotations`
- `gh run download <run> -n flake-validation-resource-samples` for 5 successful runs
- `nix flake show --json`, `nix eval --json .#checks|.#nixosConfigurations|.#homeConfigurations --apply builtins.attrNames`
- Local memory measurement: `/usr/bin/env time -f maxrss_kb=%M nix eval --offline --option eval-cache false --raw .#nixosConfigurations.<host>.config.system.build.toplevel.drvPath` for single hosts, and one process evaluating all 12 hosts
- Local run of the new per-output loops for homeConfigurations, checks, packages, devShells (printed LOOPS_OK)
- `scripts/testing/test-flake-validation-bounds.py` against `git show origin/main:.github/workflows/test.yml` and the fixed workflow
- `check-workflow-masks.py`, `test-check-workflow-masks.py`, `test-ci-test-coverage-gate.py`, YAML parse, `tier0-validation-gate.sh --pre-commit`

## Validation Evidence
Cause (memory starvation from one giant eval process):
- The step ran `nix flake check --offline --no-build`, which evaluates every output in one nix process. Outputs: 12 nixosConfigurations, 5 homeConfigurations, 2 checks, packages, devShells.
- Sampler data from green runs shows nix RSS climbing within 2 min: run 46129953945 `top_rss=nix:5450MB` then `nix:14575MB` with `mem_avail_mb=567`, `swap_used_mb=1177`; run 46127133219 `nix:14650MB`, `mem_avail_mb=378`; run 46121094775 `nix:14587MB`, `mem_avail_mb=559`, `swap_used_mb=2435`. Other greens: 9384 MB and 6673 MB at the first heavy sample. Runner is 15-16 GB RAM, so passing runs sit within ~400-600 MB of exhaustion, with swap in use.
- Disk is not the cause: `root_avail_gb` 85-87G in every sample. Load ~1.5 (eval is single-threaded).
- Normal wall time is short: Flake Validation job succeeded in 4-6 min in 11 of 12 recent runs (step 2m10s for this step). The failed job sat 46 min, so the loss is a stall/thrash, not slowness; the log blob is unrecoverable (BlobNotFound) and the artifact upload never ran, so no sampler data exists for the failed runs.
- Local reproduction of the cause: evaluating all 12 hosts in one process peaks at 11.2 GB RSS (152 s); one host alone peaks at 1.1 to 1.4 GB (hyperd-minimal 1.11 GB, aqos-vm-gaming 1.43 GB, hyperd-ai-dev 1.38 GB, 17 s each).
- Not duplication: "Build NixOS Configuration" and the closure scan build the closure; this job was already eval-only (`--no-build`), so CI-DUPLICATE-CLOSURE-BUILD does not explain this failure. It is a separate cost issue and is not changed here.

Fix (.github/workflows/test.yml, job flake-validation):
- `timeout-minutes: 40` on the job (was none).
- Step env `NIX_CONFIG: max-jobs = 1, cores = 2` (bounds any build or IFD that does occur).
- `nix flake check` replaced by `nix flake show` plus one `nix eval` process per output: every nixosConfiguration toplevel.drvPath, every homeConfiguration activationPackage.drvPath, and x86_64-linux checks, packages, devShells drvPaths. Each process holds about one host in memory (1.1 to 1.4 GB) instead of 11-14 GB.
- Sampler now ticks every 5 s (GUARD_INTERVAL), logs a line every 60 s to stdout and `.reports/resource-samples.log`, and when `mem_avail_mb < MEM_FLOOR_MB` (200) emits `::error::` and `pkill -x nix`, so the step fails cleanly with logs and the `if: always()` artifact upload runs rather than the runner being lost. The step uses `set -euo pipefail`; listings are captured with `$(...)` so a failed listing fails the step.

Coverage before and after:
- Before: `nix flake show`; `nix flake check --no-build` (all outputs for the current system: 12 nixosConfigurations toplevel, 5 homeConfigurations, checks, packages, devShells, plus flake-schema checks of output types).
- After: `nix flake show`; the same set evaluated explicitly per output (12 nixosConfigurations, 5 homeConfigurations, 2 checks, packages, devShells for x86_64-linux). Lost: the generic flake-schema output-type validation that `nix flake check` performs; this flake exports only checks, devShells, homeConfigurations, nixosConfigurations, packages (no nixosModules/overlays), all of which are forced as derivations or configurations by the explicit evals. aarch64 devShells/packages were not checked before either (no `--all-systems`).
- Unchanged: the "Profile eval smoke tests" step (profile values, negative assertions, 3 concrete hosts) and later steps. Closure builds remain in "Build NixOS Configuration" and the closure scan.

Tests (scripts/testing/test-flake-validation-bounds.py, declared in config/ci-checks.json as flake-validation-bounds-test):
- Against the current main workflow: FAIL (6 findings: no timeout-minutes, no max-jobs, no cores, single-process `nix flake check`, no per-host toplevel eval, no memory floor), rc=1.
- Against the fixed workflow: PASS, rc=0.
- `check-workflow-masks.py` PASS, `test-check-workflow-masks.py` PASS, `test-ci-test-coverage-gate.py` PASS, YAML parses. No check-workflow-trust script exists in this repo.
- Not verified here: the CI run itself (peak memory with the split) will only be confirmed by the sampler artifact of the first runs after merge.

## Rollback Plan
Revert the test.yml hunk (restores `nix flake check --offline --no-build`, drops the timeout, NIX_CONFIG and guard), and remove the test script plus its `flake-validation-bounds-test` entry in config/ci-checks.json. Single commit, no data or runtime state involved.

## Residual Risk
- The memory-starvation cause is strongly supported (14.6 GB of 16 GB, swap in use, 11.2 GB reproduced locally) but the failed runs themselves left no sampler data, so the final trigger on those runs is inferred. Check the first post-merge `flake-validation-resource-samples` artifacts: expected `top_rss` of nix near 1.5 to 3 GB.
- The memory guard can false-positive if another process drives `mem_avail_mb` under 200; the step then fails with an `::error::` line and samples uploaded. Tune MEM_FLOOR_MB from the artifact.
- Sequential per-output evals add wall time (12 hosts x ~17 s locally, plus eval of 5 home configs); expected a few minutes more, still far under the 40 min cap. The three hosts also re-evaluated in "Profile eval smoke tests" are a small duplicate.
- If the runner dies before the guard fires (sudden kernel OOM), samples are still lost; the 5 s guard and the 1/12-size process make this unlikely. A larger runner or swap file is the next step if it recurs.
- CI-DUPLICATE-CLOSURE-BUILD (Build NixOS Configuration vs closure scan) is untouched.

## Hint Feedback
No aq-hints query (headless slice); GitHub API step timings and sampler artifacts were the source of truth. Useful gap: no tool fetches sampler artifacts across runs or flags runner-lost annotations; gathered by hand with `gh`. The log API returned empty for these jobs, so artifacts were the only data source.
