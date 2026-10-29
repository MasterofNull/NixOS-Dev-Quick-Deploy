#!/usr/bin/env bash
# Gate canary: check-anti-fabrication must FAIL on a hand-typed pct_hint in a plan tracker (see _lib.sh).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"
CANARY_NAME=check-anti-fabrication
CHK=scripts/governance/tier0.d/check-anti-fabrication.sh
canary_fixture
fx_copy "$CHK"
mkdir -p "$FX/.agents/plans/p"
echo '{"items": []}' > "$FX/.agents/plans/p/tracker.json"
fx_git_init
fx_run bash "$CHK"; expect_pass clean
echo '{"items": [], "pct_hint": 90}' > "$FX/.agents/plans/p/tracker.json"
fx_run bash "$CHK"; expect_fail pct_hint "Forbidden 'pct_hint'"
canary_ok "hand-typed pct_hint in a tracker"
