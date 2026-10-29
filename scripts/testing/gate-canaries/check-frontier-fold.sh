#!/usr/bin/env bash
# Gate canary: check-frontier-fold must FAIL on a scheduled candidate whose folded slice is missing (see _lib.sh).
# Code is imported from the real tree; the backlog/plans it validates come from the fixture via FRONTIER_REPO_ROOT.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"
CANARY_NAME=check-frontier-fold
CHK="$CANARY_REPO/scripts/governance/tier0.d/check-frontier-fold"
canary_fixture
mkdir -p "$FX/.agents/plans/frontier-evidence-intake" "$FX/.agents/plans/target"
printf '{"id": "C1", "status": "scheduled", "target_plan": ".agents/plans/target"}\n' \
  > "$FX/.agents/plans/frontier-evidence-intake/BACKLOG.jsonl"
echo '{"items": [{"id": "frontier-c1"}]}' > "$FX/.agents/plans/target/tracker.json"
export FRONTIER_REPO_ROOT="$FX"
fx_run python3 "$CHK"; expect_pass clean
echo '{"items": []}' > "$FX/.agents/plans/target/tracker.json"
fx_run python3 "$CHK"; expect_fail orphan-slice "orphan slice"
canary_ok "scheduled backlog item whose folded slice is missing from the target tracker"
