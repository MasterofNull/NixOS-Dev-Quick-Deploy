# aq-land: required-check fallback for private repos without branch protection

Problem: `aq-land` read required checks only from `branches/main/protection/required_status_checks`. On a private repo without a paid
GitHub plan that API answers `HTTP 403: Upgrade to GitHub Pro or make this repository public`, so every landing stopped.

Fix: only on that exact plan/visibility error (HTTP 403/404 plus the message) the list comes from `config/required-checks.json`
read from the target repo's main (`contents/...?ref=main`, never the PR head). Existing polling, timeout and per-check
pass/pending/fail evaluation are unchanged. The log names the source: "required checks from branch protection" or
"required checks from config/required-checks.json@main (protection unavailable: private repo plan)".

Fail closed (STOP): any other API error; file missing on main; malformed file or empty list; any listed check missing, failing or
pending at the deadline.

Parity: `tier0.d/check-required-checks-parity.sh` compares the file with the effective policy (classic protection plus rulesets) when
readable and SKIPs, without claiming a pass, when it is not. For this repo the policy lives in a ruleset (classic protection answers 404).

Pre-fix output (origin/main aq-land, new tests): FAILED (failures=4) of 10 selected:
test_fallback_file_is_read_from_main_never_the_pr_head, test_plan_error_uses_file_from_main_and_merges_when_green,
test_plan_error_with_file_missing_stops, test_protection_readable_does_not_read_the_fallback_file.
The remaining new tests (empty/malformed file, pending/failed check, other API errors) assert STOPs that origin/main already
produced; they guard the fallback against fail-open regressions. Post-fix: test-aq-land.py 190 tests OK; gate-mutation 51/51.

Root cause (Rule 19): the gate's source of truth assumed a paid GitHub feature (branch protection API on private repos).
