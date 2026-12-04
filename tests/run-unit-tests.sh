#!/usr/bin/env bash
#
# Run all BATS unit tests
# Usage: ./tests/run-unit-tests.sh
#
# Requires: bats-core (installed via nix-shell or system package)
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNIT_DIR="$SCRIPT_DIR/unit"

shopt -s nullglob
unit_tests=("$UNIT_DIR"/*.bats)
if (( ${#unit_tests[@]} == 0 )); then
    echo "ERROR: No BATS unit tests found in $UNIT_DIR" >&2
    exit 1
fi

# Try to find bats
if ! command -v bats >/dev/null 2>&1; then
    if [[ "${BATS_NIX_SHELL:-}" != "1" ]]; then
        echo "bats not found in PATH. Attempting nix-shell..."
        printf -v runner_quoted '%q' "$0"
        exec nix-shell -p bats --run "BATS_NIX_SHELL=1 $runner_quoted"
    fi

    echo "ERROR: bats was unavailable inside nix-shell" >&2
    exit 127
fi

test_count="$(bats --count "${unit_tests[@]}")"
if ! [[ "$test_count" =~ ^[1-9][0-9]*$ ]]; then
    echo "ERROR: No BATS test cases found in $UNIT_DIR" >&2
    exit 1
fi

echo "Running unit tests..."
echo "======================================"
bats --tap "${unit_tests[@]}"
