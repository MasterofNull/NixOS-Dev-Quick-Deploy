#!/usr/bin/env bash
# Validate rung contracts and detect drift in either generated artifact.
set -euo pipefail
cd "${REPO_ROOT:-$PWD}"
exec python3 scripts/governance/compile-system-ladder.py --check
