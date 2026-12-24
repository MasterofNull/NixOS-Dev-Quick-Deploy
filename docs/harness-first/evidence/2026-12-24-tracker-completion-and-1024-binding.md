# Evidence — Program Tracker Completion & `#1024` Commit-Match Binding Sweep (2026-12-24)

## Summary

Bound merged commit `#1024` (`9dc426c0a`) — and `#1021` (`a9a7f061f`) for `EC-P1` — via anchored regexes (`(?m)\(#1024\)$`, `(?m)\(#1021\)$`) to genuinely landed Bucket D plan tracker items whose code and unit tests already exist on `main`, added fail-closed `advisory_catalog_visibility_summary()` + `--visibility-summary` CLI mode to `scripts/security/aq-advisory-sync`, repointed `scripts/testing/test-factory-hook-composition.py` to the archived path, and archived the deferred Nov-2026 stub plan `.agents/plans/factory-hook-composition-20261112` per Rule 12 and owner directive #76.

Zero `status` fields were hand-typed and zero `acceptance` fields were modified (Rule 19).

## Rollup Before vs After (`python3 scripts/ai/aq-pm-tracker --all-json`)

| Metric | Before | After | Delta |
|---|---:|---:|---:|
| `program_rollup_pct` | 63% | 70% | +7% |
| `known_items` | 287 | 281 | -6 (retired stub plan) |
| `unknown_items` | 0 | 0 | 0 |
| Active plan trackers | 33 | 32 | -1 (archived) |

### Per-Plan Rollup Changes

| Plan | Before | After | Bound Items |
|---|---:|---:|---|
| `public-factory-domain-packs` | 1% | 9% | `dp1-portable-core-kit` (`#1024`) |
| `learning-attribution` | 12% | 50% | `LA-2`, `LA-3`, `LA-4` (`#1024`) |
| `control-plane-consolidation-20261122` | 15% | 30% | `S1b`, `S3`, `S4`, `S5`, `S8`, `S9` (`#1024`) |
| `experience-capture-20261119` | 15% | 32% | `EC-C1`, `EC-C2`, `EC-M3` (`#1024`), `EC-P1` (`#1021`) |
| `agentic-routing` | 22% | 35% | `s2`, `s3` (`#1024`) |
| `athena-patterns-20261127` | 22% | 60% | `A2`, `A3`, `A4` (`#1024`) |
| `agent-work-durability-20261119` | 40% | 60% | `s0b-retention`, `s3-boot-resume`, `s6-coordinator-state`, `s7-coordinator-reconcile` (`#1024`) |
| `aqos-foundation-c` | 41% | 53% | `c2sci-activate`, `c6-activate`, `c4` (`#1024`) |
| `security-advisory-catalog-20261209` | 44% | 56% | `SAC-S3` (`#1024` + fail-closed `advisory_catalog_visibility_summary()` + `--visibility-summary` in `scripts/security/aq-advisory-sync`) |
| `herdr-agent-operations` | 52% | 64% | `h3-execution` (`#1024` + `scripts/ai/aq-workspace` caller of `aq-bwrap-sandbox` + `test-wave4c-security.py`) |
| `factory-hook-composition-20261112` | 2% | archived | Moved to `.agents/archive/20261224-retired-plans/factory-hook-composition-20261112`; `test-factory-hook-composition.py` repointed (16/16 PASS) |

## Verification

- `python3 scripts/testing/test-factory-hook-composition.py`: 16/16 PASS
- `python3 scripts/testing/test-security-advisory-catalog.py`: 3/3 PASS (including `--visibility-summary` CLI and 6 malformed-JSON fail-closed cases)
- `python3 scripts/governance/check-python-types.py --staged`: PASS (`{'basedpyright': 0, 'ruff': 0}` within baseline)
- `bash scripts/governance/tier0.d/check-pm-tracker.sh`: PASS (32 plan trackers valid + projecting from ground truth)
