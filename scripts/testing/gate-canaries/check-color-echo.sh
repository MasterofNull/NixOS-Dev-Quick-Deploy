#!/usr/bin/env bash
# Gate canary: check-color-echo must FAIL on a staged shell script with a raw ANSI echo (see _lib.sh).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"
CANARY_NAME=check-color-echo
CHK=scripts/governance/tier0.d/check-color-echo.sh
canary_fixture
fx_copy "$CHK"
fx_git_init
printf '#!/usr/bin/env bash\necho hello\n' > "$FX/ok.sh"
(cd "$FX" && git add ok.sh)
fx_run bash "$CHK"; expect_pass clean
printf '#!/usr/bin/env bash\necho -e "\\033[31mred\\033[0m"\n' > "$FX/bad.sh"  # ok-raw-echo
(cd "$FX" && git add bad.sh)
fx_run bash "$CHK"; expect_fail raw-ansi "raw ANSI color codes found"
canary_ok "staged shell script with raw ANSI echo"
