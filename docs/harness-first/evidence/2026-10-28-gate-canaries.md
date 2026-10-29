# Gate canaries (P5.1): every tier0.d gate must be able to fail

Date: 2026-10-28. Scope: `scripts/governance/tier0.d/` (22 scripts including the non-.sh `check-frontier-fold`, plus the new meta-check).

## What was added

- `config/gate-canaries.json`: one entry per tier0.d script, either a canary or a specific exemption.
- `scripts/testing/gate-canaries/*.sh` and `_lib.sh`: 17 canaries. Each builds a throwaway fixture in `mktemp -d` with all `GIT_*` variables unset, requires the check to PASS on the clean fixture, introduces the known-bad condition, and exits 0 only if the check then exited non-zero with the expected FAIL substring.
- `scripts/governance/tier0.d/check-gate-canaries.sh`: fails on a missing entry, an entry naming a missing check/canary, a blank or generic exemption (under 30 chars or a stock word), or any failing canary. Canaries run in parallel; canary exit 77 is a loud SKIP, not counted as proof.
- `scripts/testing/test-gate-canaries.py` (registered as `gate-canaries-tests` in `config/ci-checks.json`): proves the meta-check fails on a missing entry, an always-passing check (stub `exit 0`), blank/generic exemptions, and entries for missing check/canary, and passes on a valid set.

No existing tier0.d check was edited.

## Counts (22 gates in tier0.d, now 22 entries)

Canaried and proven to fail: 17 (agent-auth-policy, agent-instruction-parity, anti-fabrication, canon-drift, ci-manifest-coverage, color-echo, config-contracts, deleted-links, frontier-fold, gitleaks-ci-parity, grype-ignore-expiry, instruction-budget, owned-scope, pm-tracker, sops-sync, suspend-resume-contract, tool-pins-skew).

Exempt (5), with reasons:

| Check | Reason |
|---|---|
| check-commit-evidence-warn.sh | Advisory by design (DEC-S9): no failing path, always exits 0. Cannot fail. |
| check-lane-hook-parity.sh | Report-only by design (FT-7): every path ends in `exit 0`. Cannot fail. |
| check-shallow-repo.sh | WARN-only by design: exits 0 in both branches; hard block lives in `.githooks/pre-merge-commit`. Cannot fail. |
| check-dependency-cve.sh | Failure needs a live `npm audit` against the registry; offline fixture cannot produce a finding, and it passes silently when npm/network is absent. |
| check-gate-canaries.sh | The meta-check itself; proven by `test-gate-canaries.py`. |

## Gates found unable to fail

`check-commit-evidence-warn.sh` (whole script, exit 0 at line 18), `check-lane-hook-parity.sh` (line 70, `exit 0`), `check-shallow-repo.sh` (lines 18 and 21). All three are documented as warn-only; they are reported, not changed. Related weak spots: `check-owned-scope.sh` lines 11-14 pass when `OWNED_PATHS` is unset (it is only enforced for slices that export it), and `check-gitleaks-ci-parity.sh` line 8-11, `check-dependency-cve.sh` lines 12-15 pass when their tool is absent.

## Commands run

```
bash scripts/governance/tier0.d/check-gate-canaries.sh
GATE_CANARY_VERBOSE=1 bash scripts/governance/tier0.d/check-gate-canaries.sh
python3 scripts/testing/test-gate-canaries.py
bash scripts/governance/tier0.d/check-ci-manifest-coverage.sh
```

## Output

```
[tier0.d/check-gate-canaries] PASS: 22 gates; 17 canaried and proven to fail, 0 skipped, 5 exempt with reasons
```

Wall time about 1.5 s (canaries in parallel; the Rust scope-gate binary is cached under `${TMPDIR}/gate-canary-cargo-target-<uid>`, first run compiles a dependency-free crate).

```
test_always_passing_check_fails ... ok
test_blank_or_generic_exemption_fails ... ok
test_entry_for_missing_check_or_canary_fails ... ok
test_missing_entry_fails ... ok
test_real_repo_manifest_is_loadable ... ok
test_valid_set_passes ... ok
Ran 6 tests in 0.621s -- OK
```

`check-ci-manifest-coverage.sh`: `PASS` with the new manifest entry.

## Limits

- A canary proves the gate fails on one representative bad condition, not all of them.
- check-agent-auth-policy and check-frontier-fold run against the real tree read-only (they import code from their own repo) with the bad input supplied via `AQ_AGENT_AUTH_POLICY` / `FRONTIER_REPO_ROOT` pointing into the fixture.
- Activation (Rule 15): the meta-check is in tier0.d so it runs on every commit once merged; its CI registration is the `gate-canaries-tests` manifest entry. Not yet exercised through the real tier0 wrapper (not run by instruction).
