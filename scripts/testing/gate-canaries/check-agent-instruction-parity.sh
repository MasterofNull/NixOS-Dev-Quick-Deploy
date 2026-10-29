#!/usr/bin/env bash
# Gate canary: check-agent-instruction-parity must FAIL when an agent file loses a required canon block (see _lib.sh).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"
CANARY_NAME=check-agent-instruction-parity
CHK=scripts/governance/tier0.d/check-agent-instruction-parity.sh
canary_fixture
fx_copy "$CHK" scripts/governance/check-agent-instruction-parity.py canon CLAUDE.md AGENTS.md \
  .agent/CODEX.md .agent/GEMINI.md .agent/LOCAL-AGENT.md
fx_run bash "$CHK"; expect_pass clean
printf '# CLAUDE.md\n\nall canon blocks removed\n' > "$FX/CLAUDE.md"
fx_run bash "$CHK"; expect_fail missing-block "VIOLATION: CLAUDE.md"
canary_ok "agent instruction file stripped of its canon blocks"
