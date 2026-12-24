#!/usr/bin/env bash
# tier0.d/check-active-wiring.sh — Mechanical Rule 23 (No Decorative Code) guard.
#
# Prevents "garbage drawer" commits: any newly added Nix service module or
# system/AI CLI script MUST have at least one non-test active caller reference
# in scripts/, ai-stack/, dashboard/, nix/, or .agent/ (excluding tests/docs/archive).
#
# Modes:
#   default (pre-commit): checks newly added staged files (`git diff --cached --diff-filter=A`)
#   --audit-all         : scans all nix/modules/services/*.nix and scripts/system/* for unwired islands
set -euo pipefail

REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
cd "$REPO_ROOT"

MODE="staged"
if [[ "${1:-}" == "--audit-all" ]]; then
  MODE="all"
elif [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  echo "Usage: check-active-wiring.sh [--audit-all]"
  exit 0
fi

collect_targets() {
  if [[ "$MODE" == "all" ]]; then
    find nix/modules/services -maxdepth 1 -name '*.nix' ! -name 'default.nix' 2>/dev/null
    find scripts/system -maxdepth 1 -type f 2>/dev/null
  else
    git diff --cached --diff-filter=A --name-only 2>/dev/null | grep -E '^(nix/modules/services/[^/]+\.nix|scripts/(system|ai)/[^/]+)$' || true
  fi
}

has_active_caller() {
  local target="$1"
  local base
  base="$(basename "$target")"
  local stem="${base%.nix}"
  stem="${stem%.py}"
  stem="${stem%.sh}"

  # Skip library/helper modules that are imported by name rather than invoked as services
  [[ "$base" == "default.nix" || "$base" == "__init__.py" ]] && return 0

  # Search active runtime/config/wiring directories (exclude tests, archive, docs, and the file itself)
  local hits
  hits="$(grep -rnF --exclude-dir=.git --exclude-dir=archive --exclude-dir=tests --exclude-dir=testing \
    --exclude='test-*' --exclude='test_*' --exclude='*.md' \
    "$stem" nix/ scripts/ ai-stack/ dashboard/ .agent/ 2>/dev/null \
    | grep -v "^${target}:" \
    | grep -v "^scripts/governance/tier0\.d/check-active-wiring\.sh:" \
    | head -n 5 || true)"

  [[ -n "$hits" ]]
}

failures=0
checked=0

while IFS= read -r path; do
  [[ -z "$path" || ! -f "$path" ]] && continue
  checked=$((checked + 1))
  if ! has_active_caller "$path"; then
    echo "FAIL [active-wiring]: ${path} has 0 non-test active caller references (Rule 23: wire into an active caller/workflow before committing)." >&2
    failures=$((failures + 1))
  fi
done < <(collect_targets)

if (( failures > 0 )); then
  echo "check-active-wiring: ${failures} unwired file(s) out of ${checked} checked." >&2
  exit 1
fi

echo "PASS [active-wiring]: ${checked} target(s) checked, all wired into active callers."
exit 0
