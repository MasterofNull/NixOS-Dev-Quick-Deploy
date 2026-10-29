#!/usr/bin/env bash
# Gate canary: check-deleted-links must FAIL when a still-linked doc is deleted (see _lib.sh).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"
CANARY_NAME=check-deleted-links
CHK=scripts/governance/tier0.d/check-deleted-links.sh
canary_fixture
fx_copy "$CHK"
mkdir -p "$FX/docs"
echo "# a" > "$FX/docs/a.md"
echo "# c" > "$FX/docs/c.md"
printf 'see [a](a.md)\n' > "$FX/docs/b.md"
fx_git_init
(cd "$FX" && git rm -q docs/c.md)
fx_run bash "$CHK"; expect_pass unreferenced-delete
(cd "$FX" && git reset -q --hard && git rm -q docs/a.md)
fx_run bash "$CHK"; expect_fail referenced-delete "still referenced"
canary_ok "staged deletion of a doc still linked from another doc"
