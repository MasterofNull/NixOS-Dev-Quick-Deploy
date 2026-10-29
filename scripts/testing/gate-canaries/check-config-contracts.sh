#!/usr/bin/env bash
# Gate canary: check-config-contracts must FAIL when a registered config violates its schema (see _lib.sh).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"
CANARY_NAME=check-config-contracts
CHK=scripts/governance/tier0.d/check-config-contracts.sh
canary_fixture
fx_copy "$CHK" contracts scripts/ai/lib/config_loader.py config/switchboard-profiles.yaml
fx_run bash "$CHK"; expect_pass clean
echo 'profiles: [this, is, not, the, schema' > "$FX/config/switchboard-profiles.yaml"
fx_run bash "$CHK"; expect_fail invalid-config "FAIL (validate)"
canary_ok "registered config file that no longer validates"
