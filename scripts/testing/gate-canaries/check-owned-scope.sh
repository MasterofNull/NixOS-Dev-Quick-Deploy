#!/usr/bin/env bash
# Gate canary: check-owned-scope must FAIL when a file outside the declared OWNED_PATHS is modified (see _lib.sh).
# Exit 77 = SKIP: the check itself only WARNs and passes when cargo is missing.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"
CANARY_NAME=check-owned-scope
CHK=scripts/governance/tier0.d/check-owned-scope.sh
command -v cargo >/dev/null 2>&1 || { echo "CANARY-SKIP [$CANARY_NAME]: cargo not on PATH" >&2; exit 77; }
canary_fixture
fx_copy "$CHK" crates/contract-validator/Cargo.toml crates/contract-validator/src
mkdir -p "$FX/owned" "$FX/other"
echo base > "$FX/owned/a.txt"
echo base > "$FX/other/b.txt"
fx_git_init
# Build outside the fixture so the artifact tree neither pollutes git status nor is rebuilt per run.
export CARGO_TARGET_DIR="${TMPDIR:-/tmp}/gate-canary-cargo-target-${UID:-0}"
export OWNED_PATHS="owned/**" ALLOW_UNCOMMITTED=1
echo changed > "$FX/owned/a.txt"
fx_run bash "$CHK"; expect_pass in-scope-edit
echo changed > "$FX/other/b.txt"
fx_run bash "$CHK"; expect_fail out-of-scope "outside declared owned paths"
canary_ok "tracked file modified outside the slice's owned paths"
