#!/usr/bin/env bash
# Gate canary: check-suspend-resume-contract must FAIL when a managed systemd service is added
# without a staged contract update (see _lib.sh).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"
CANARY_NAME=check-suspend-resume-contract
CHK=scripts/governance/tier0.d/check-suspend-resume-contract.sh
canary_fixture
fx_copy "$CHK" scripts/testing/test-suspend-resume-contract.py config/suspend-resume-workloads.json \
  nix/modules/roles/ai-stack.nix scripts/ai/lib/dispatch.py scripts/ai/aq-local-training-loop \
  scripts/ai/aq-local-dogfood-run nix/modules/core/auto-update.nix scripts/maintenance/aq-auto-update \
  scripts/ai/aq-capability-audit scripts/ai/lib/capability_audit.py
fx_git_init
fx_run bash "$CHK" --pre-commit; expect_pass clean
printf '{\n  systemd.services.canary-worker = {\n  };\n}\n' > "$FX/canary.nix"
(cd "$FX" && git add canary.nix)
fx_run bash "$CHK" --pre-commit; expect_fail undeclared-workload "added without a staged config/suspend-resume-workloads.json update"
canary_ok "systemd service added without suspend/resume contract update"
