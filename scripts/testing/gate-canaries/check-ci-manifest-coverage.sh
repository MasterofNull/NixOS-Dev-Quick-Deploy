#!/usr/bin/env bash
# Gate canary: check-ci-manifest-coverage must FAIL when a workflow runs a script absent from the manifest (see _lib.sh).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"
CANARY_NAME=check-ci-manifest-coverage
CHK=scripts/governance/tier0.d/check-ci-manifest-coverage.sh
canary_fixture
fx_copy "$CHK"
mkdir -p "$FX/config" "$FX/.github/workflows" "$FX/scripts/testing"
echo "#!/bin/sh" > "$FX/scripts/testing/known.sh"
echo "#!/bin/sh" > "$FX/scripts/testing/rogue.sh"
printf 'name: x\njobs:\n  j:\n    steps:\n      - run: scripts/testing/known.sh\n' > "$FX/.github/workflows/ci.yml"
cat > "$FX/config/ci-checks.json" <<'EOF'
{"checks":[{"id":"known","cmd":"scripts/testing/known.sh","ci_workflow":".github/workflows/ci.yml"}],"ci_exempt":[]}
EOF
fx_run bash "$CHK"; expect_pass clean
printf '      - run: scripts/testing/rogue.sh\n' >> "$FX/.github/workflows/ci.yml"
fx_run bash "$CHK"; expect_fail uncovered "invokes scripts/testing/rogue.sh"
canary_ok "workflow runs a script that is not in the CI manifest"
