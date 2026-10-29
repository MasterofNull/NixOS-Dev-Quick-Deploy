#!/usr/bin/env bash
# Gate canary: check-tool-pins-skew must FAIL when config/tool-pins.json is missing (see _lib.sh).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"
CANARY_NAME=check-tool-pins-skew
CHK=scripts/governance/tier0.d/check-tool-pins-skew.sh
canary_fixture
fx_copy "$CHK" config/tool-pins.json
fx_run bash "$CHK"; expect_pass clean
mv "$FX/config/tool-pins.json" "$FX/config/tool-pins.json.gone"
fx_run bash "$CHK"; expect_fail missing-pins "missing config/tool-pins.json"
canary_ok "config/tool-pins.json missing"
