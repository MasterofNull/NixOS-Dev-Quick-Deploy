#!/usr/bin/env bash
# Gate canary: check-canon-drift must FAIL when a canon region in an agent file is edited by hand (see _lib.sh).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"
CANARY_NAME=check-canon-drift
CHK=scripts/governance/tier0.d/check-canon-drift.sh
canary_fixture
fx_copy "$CHK" scripts/governance/canon-compile.py canon CLAUDE.md AGENTS.md \
  .agent/CODEX.md .agent/GEMINI.md .agent/LOCAL-AGENT.md .agent/WORKFLOW-CANON.md
fx_run bash "$CHK"; expect_pass clean
printf '\nHAND-EDITED DRIFT LINE\n' >> "$FX/canon/blocks/fable-parity.md"
fx_run bash "$CHK"; expect_fail drift "canon drift"
canary_ok "canon block source changed without recompiling agent files"
