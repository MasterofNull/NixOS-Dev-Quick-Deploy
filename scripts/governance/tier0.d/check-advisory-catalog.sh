#!/usr/bin/env bash
# tier0.d: fail on a catalog schema or origin-vocabulary violation (contract-only, no database needed).
set -euo pipefail
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
exec python3 "$repo/scripts/testing/test-advisory-records.py" --contract-only
