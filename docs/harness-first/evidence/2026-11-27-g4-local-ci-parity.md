# Harness-First Evidence: G4-LOCAL-CI-PARITY

## Objective

Implement frozen slice `G4-LOCAL-CI-PARITY` from `.agents/plans/greenlight-gating-20261119/DESIGN.md` (G4, Revision 1 F14, Acceptance J5) so local `aq-greenlight` and integrity scans predict CI results without environment drift or silent timeout degradation:

1. Run all `aq-greenlight` gate subprocesses with `TZ=UTC` and stripped Git locator variables (`ci_gate_env()`), and wire changed-path CI manifest checks (`scripts/governance/run-ci-checks.sh --changed --base <main_sha>`, or `scripts/governance/ci-clean-env.sh --changed --base <main_sha>` via `--ci-clean-env` / `AQ_GREENLIGHT_CI_CLEAN_ENV=1`) with fail-closed behavior and `TZ=UTC` enforced inside `ci-clean-env.sh`.
2. Replace fixed integrity scan timeouts (`DEFAULT_TIMEOUT_SECONDS = 15.0` in `scripts/ai/aq-integrity-scan` and hardcoded `35s`/`45s` in `scripts/testing/check-aq-integrity-logical-baseline.py`) with load-and-size-derived budgets (`derive_scan_timeout()` using `os.getloadavg()[0] / max(os.cpu_count() or 1, 1)` and target file count, clamped between `15.0s` and `300.0s`), and ALWAYS FAIL (exit `3`, never WARN) with a recorded `timeout_reason` if the derived budget is still exceeded.
3. Fix `scripts/testing/test-routing-profile-registry.py` (confirmed failing on unmodified `main` with `RuntimeError: Missing required environment variable: QDRANT_URL`) by setting `os.environ.setdefault("AI_STRICT_ENV", "false")` before importing `core.routing_contract`, matching the existing test suite convention.
4. Add unit and J5 parity coverage in `scripts/testing/test-g4-local-ci-parity.py` and register it in `config/ci-checks.json` (`tests-aq`), while leaving `scripts/governance/git-hooks/pre-commit` and `scripts/testing/test-aq-greenlight.py` untouched.

## Workflow/Session IDs

- Plan SSOT: `.agents/plans/greenlight-gating-20261119/DESIGN.md` (Slice G4-LOCAL-CI-PARITY, Revision 1 F14, Acceptance J5)
- Worktree: `.agents/delegation/worktrees/feat-g4-local-ci-parity`
- Branch: `feat/g4-local-ci-parity` (base `origin/main` @ `1e0f03a59`)
- Implementer lane: `Simurg@gemini/antigravity#a130f5ba-22c7-4794-9ec7-08368371ba30`

## Delegation Decision

Executed as a bounded headless implementer slice in an isolated git worktree (`feat-g4-local-ci-parity`) with strict non-overlap against PR #893 (`scripts/governance/git-hooks/pre-commit` and `scripts/testing/test-aq-greenlight.py` untouched). All new tests were isolated to `scripts/testing/test-g4-local-ci-parity.py` and registered in `config/ci-checks.json`. Changes are staged only; tier0 pre-commit gating, review, and commit remain with the orchestrator.

## Commands Executed

```bash
python3 -m py_compile \
  scripts/ai/lib/greenlight.py \
  scripts/ai/aq-greenlight \
  scripts/ai/aq-integrity-scan \
  scripts/testing/check-aq-integrity-logical-baseline.py \
  scripts/testing/test-routing-profile-registry.py \
  scripts/testing/test-g4-local-ci-parity.py

ruff check \
  scripts/ai/lib/greenlight.py \
  scripts/ai/aq-greenlight \
  scripts/ai/aq-integrity-scan \
  scripts/testing/check-aq-integrity-logical-baseline.py \
  scripts/testing/test-routing-profile-registry.py \
  scripts/testing/test-g4-local-ci-parity.py

basedpyright \
  scripts/ai/lib/greenlight.py \
  scripts/ai/aq-greenlight \
  scripts/ai/aq-integrity-scan \
  scripts/testing/check-aq-integrity-logical-baseline.py \
  scripts/testing/test-routing-profile-registry.py \
  scripts/testing/test-g4-local-ci-parity.py

bash -n scripts/governance/ci-clean-env.sh
shellcheck scripts/governance/ci-clean-env.sh

python3 scripts/testing/test-aq-greenlight.py
python3 scripts/testing/test-g4-local-ci-parity.py
python3 scripts/testing/test-aq-integrity-scan-contract.py
python3 scripts/testing/check-aq-integrity-logical-baseline.py
python3 scripts/testing/test-routing-profile-registry.py
bash scripts/governance/tier0.d/check-ci-test-coverage.sh
bash scripts/governance/tier0.d/check-ci-manifest-coverage.sh
python3 scripts/governance/check-activation-manifest.py --base origin/main --repo-root .
git diff --check
```

## Validation Evidence

- `py_compile`: PASS (0 errors across all 6 Python files)
- `ruff check`: `All checks passed!`
- `basedpyright`: `0 errors, 0 warnings, 0 notes`
- `bash -n scripts/governance/ci-clean-env.sh && shellcheck scripts/governance/ci-clean-env.sh`: PASS (0 errors/warnings)
- `python3 scripts/testing/test-aq-greenlight.py` (untouched): `Ran 20 tests in 10.480s — OK`
- `python3 scripts/testing/test-g4-local-ci-parity.py`: `Ran 8 tests in 2.038s — OK`
- `python3 scripts/testing/test-aq-integrity-scan-contract.py`: `PASS: aq-integrity-scan bounded JSON contract validated`
- `python3 scripts/testing/check-aq-integrity-logical-baseline.py`: `aq-integrity logical baseline: 78 known, 0 new`
- `python3 scripts/testing/test-routing-profile-registry.py`: `PASS: 24 intent mappings use canonical routing profiles` (previously failed on unmodified `main` with `RuntimeError: Missing required environment variable: QDRANT_URL`)
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`: `[tier0.d/check-ci-test-coverage] PASS (824 tests: 736 declared, 88 exempt)`
- `bash scripts/governance/tier0.d/check-ci-manifest-coverage.sh`: `[tier0.d/check-ci-manifest-coverage] PASS`
- `python3 scripts/governance/check-activation-manifest.py --base origin/main --repo-root .`: `[activation-manifest] 11 entries, 0 fail, 0 warn`
- `git diff --check`: PASS (no whitespace errors)

## Rollback Plan

Revert the single slice commit (or unstage and discard the modified files in `feat-g4-local-ci-parity`):
- `scripts/ai/lib/greenlight.py` and `scripts/ai/aq-greenlight` revert to `clean_git_env()` without `ci_manifest_checks` / `--ci-clean-env`.
- `scripts/governance/ci-clean-env.sh` reverts the `TZ=UTC` prefix.
- `scripts/ai/aq-integrity-scan` and `scripts/testing/check-aq-integrity-logical-baseline.py` revert to fixed scan timeouts.
- `scripts/testing/test-routing-profile-registry.py` reverts the `AI_STRICT_ENV` default.
- Archive `scripts/testing/test-g4-local-ci-parity.py` and remove its entry from `config/ci-checks.json`.

No schema migrations, systemd units, or NixOS activation scripts are modified by this slice.

## Residual Risk

- Offline hosts without a configured `PIP_FIND_LINKS` wheelhouse will fail closed when `--ci-clean-env` or `AQ_GREENLIGHT_CI_CLEAN_ENV=1` is enabled (intentional per G4 / no-silent-pass contract; default `aq-greenlight` runs `run-ci-checks.sh --changed --base <main_sha>` under `TZ=UTC` without requiring network pip installs).
- Under extreme sustained host load where even the `300.0s` ceiling is exceeded, `aq-integrity-scan` intentionally fails (exit `3`) rather than degrading to WARN; callers can pass an explicit `--timeout-seconds` override if needed for diagnostic runs.

## Hint Feedback

- Headless slice constraints and DESIGN.md Revision 1 F14 were clear and unambiguous.
- Checking `scripts/testing/test-aq-greenlight.py` before editing `scripts/ai/lib/greenlight.py` prevented breaking `test_f2_f12_record_and_verification`'s exact record-key assertion and disposable-repo gate expectations.
