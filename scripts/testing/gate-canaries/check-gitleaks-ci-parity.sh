#!/usr/bin/env bash
# Gate canary: check-gitleaks-ci-parity must FAIL when a file in the scanned tree holds a token-shaped
# secret (see _lib.sh). Exit 77 = SKIP: the check itself only WARNs when gitleaks is not installed.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"
CANARY_NAME=check-gitleaks-ci-parity
CHK=scripts/governance/tier0.d/check-gitleaks-ci-parity.sh
command -v gitleaks >/dev/null 2>&1 || { echo "CANARY-SKIP [$CANARY_NAME]: gitleaks not on PATH" >&2; exit 77; }
canary_fixture
fx_copy "$CHK" .gitleaks.toml
echo "nothing secret here" > "$FX/notes.txt"
export GITLEAKS_PARITY_ROOT="$FX"
fx_run bash "$CHK"; expect_pass clean
# Token assembled at runtime so this source file never contains a scannable secret literal.
tok="gh""p_""$(printf '%s' 'Zq8Xv3Lm9Rt2Wk7Nb4Jc6Hd1Fs5Gp0Yu8Ae' | cut -c1-36)"
printf 'GITHUB_TOKEN=%s\n' "$tok" > "$FX/app.env"
fx_run bash "$CHK"; expect_fail secret "FAIL: gitleaks findings"
canary_ok "token-shaped secret in the scanned tree"
