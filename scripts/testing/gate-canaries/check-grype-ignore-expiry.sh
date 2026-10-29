#!/usr/bin/env bash
# Gate canary: check-grype-ignore-expiry must FAIL (maintenance mode) on an expired ignore (see _lib.sh).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"
CANARY_NAME=check-grype-ignore-expiry
CHK=scripts/governance/tier0.d/check-grype-ignore-expiry.sh
canary_fixture
fx_copy "$CHK"
cat > "$FX/g.yaml" <<'EOF'
ignore:
  - vulnerability: CVE-2000-0001
    reason: "accepted expires=2999-01-01"
EOF
export GRYPE_IGNORE_FILE="$FX/g.yaml" GRYPE_IGNORE_TODAY=2026-01-01
fx_run bash "$CHK" --maintenance; expect_pass clean
export GRYPE_IGNORE_TODAY=3000-01-01
fx_run bash "$CHK" --maintenance; expect_fail expired "expired: CVE-2000-0001"
canary_ok "grype ignore past its expires= date in maintenance mode"
