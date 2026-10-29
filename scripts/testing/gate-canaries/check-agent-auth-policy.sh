#!/usr/bin/env bash
# Gate canary: check-agent-auth-policy must FAIL on a structurally invalid policy file (see _lib.sh).
# The check imports the hybrid-coordinator middleware, so it runs against the real tree (read-only)
# with AQ_AGENT_AUTH_POLICY pointed at a bad policy inside the fixture dir.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"
CANARY_NAME=check-agent-auth-policy
CHK="$CANARY_REPO/scripts/governance/tier0.d/check-agent-auth-policy.sh"
canary_fixture
run_real() { OUT="$(cd "$CANARY_REPO" && "$@" 2>&1)" && RC=0 || RC=$?; }
run_real env -u AQ_AGENT_AUTH_POLICY bash "$CHK"; expect_pass clean
echo '{"scopes": "not-a-valid-policy"}' > "$FX/bad-policy.json"
run_real env AQ_AGENT_AUTH_POLICY="$FX/bad-policy.json" bash "$CHK"; expect_fail bad-policy "[lint-agent-auth-policy] FAIL"
canary_ok "invalid agent-auth policy file"
