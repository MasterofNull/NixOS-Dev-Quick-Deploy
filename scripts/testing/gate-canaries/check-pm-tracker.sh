#!/usr/bin/env bash
# Gate canary: check-pm-tracker must FAIL when a plan's tracker.json does not validate (see _lib.sh).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"
CANARY_NAME=check-pm-tracker
CHK=scripts/governance/tier0.d/check-pm-tracker.sh
canary_fixture
fx_copy "$CHK" scripts/ai/aq-pm-tracker scripts/ai/aq-refactor-status scripts/ai/lib \
  config/pm-tracker-legacy-acceptances.json
# Smallest real tracker that projects; the canary breaks a copy of it.
SRC_PLAN=.agents/plans/pm-tracker-standard
PLAN=""
for d in "$CANARY_REPO"/.agents/plans/*/; do
  [[ -f "${d}tracker.json" ]] && { PLAN=".agents/plans/$(basename "$d")"; break; }
done
[[ -n "$PLAN" ]] || canary_die "no tracker.json plan available to copy"
fx_copy "$PLAN"
fx_git_init
fx_run bash "$CHK" --maintenance; expect_pass clean
echo '{ this is not json' > "$FX/$PLAN/tracker.json"
fx_run bash "$CHK" --maintenance; expect_fail broken-tracker "does not validate/project"
canary_ok "plan tracker.json that no longer validates"
