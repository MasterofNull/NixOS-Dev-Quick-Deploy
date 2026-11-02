#!/usr/bin/env bash
# tier0.d: Enforce In-House Software Factory Gates & GitHub Runner Courtesy Policy.
# Heavy CI/CD suites must stay workflow_dispatch on GitHub and run in-house locally.
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
python3 "$REPO/scripts/ai/aq-inhouse-gate" verify --courtesy-only --repo "$REPO"
echo "[tier0.d/check-inhouse-ci-courtesy] PASS"
