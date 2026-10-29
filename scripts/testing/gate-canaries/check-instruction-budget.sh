#!/usr/bin/env bash
# Gate canary: check-instruction-budget must FAIL on an agent instruction file over 200 lines (see _lib.sh).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"
CANARY_NAME=check-instruction-budget
CHK=scripts/governance/tier0.d/check-instruction-budget.sh
canary_fixture
fx_copy "$CHK"
mkdir -p "$FX/.agent"
for f in CLAUDE.md AGENTS.md .agent/CODEX.md .agent/GEMINI.md .agent/LOCAL-AGENT.md; do echo "# small" > "$FX/$f"; done
fx_run bash "$CHK"; expect_pass clean
seq 1 250 > "$FX/CLAUDE.md"
fx_run bash "$CHK"; expect_fail over-budget "exceeds budget"
canary_ok "instruction file over 200 lines"
