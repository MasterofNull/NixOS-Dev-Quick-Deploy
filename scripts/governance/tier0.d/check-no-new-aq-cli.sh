#!/usr/bin/env bash
# tier0.d/check-no-new-aq-cli.sh — block newly added scripts/**/aq-* CLIs (enforce ouros-* naming).
set -euo pipefail

tag='[tier0.d/check-no-new-aq-cli]'
mode="${1:-${TIER0_MODE:---pre-commit}}"
REPO_ROOT="${REPO_ROOT:-$(git rev-parse --show-toplevel)}"
cd "$REPO_ROOT"

case "$mode" in
  --pre-commit|--ci|--pre-deploy|--maintenance) ;;
  *) echo "$tag FAIL: unknown mode $mode" >&2; exit 1 ;;
esac

additions() {
  if [[ $mode != --pre-commit || "${TIER0_CI:-0}" == "1" ]]; then
    if ! git rev-parse --verify --quiet origin/main >/dev/null; then
      echo "$tag FAIL: origin/main ref missing in ${mode} (TIER0_CI=${TIER0_CI:-0}) mode; failing closed." >&2
      return 1
    fi
    git diff --no-renames --diff-filter=A --name-only -z origin/main...HEAD || return 1
  fi
  # Always also inspect staged index additions (applies to --pre-commit and CI/pre-deploy/maintenance).
  git diff --cached --no-renames --diff-filter=A --name-only -z
}

check_paths() {
  local path
  while IFS= read -r -d '' path; do
    if [[ $path =~ ^scripts/(.+/)?aq-[^/]+$ ]]; then
      printf '%s FAIL: %q added. Name new CLIs ouros-* instead of aq-*.\n' "$tag" "$path" >&2
      return 1
    fi
  done
}

if ! additions | check_paths; then
  exit 1
fi
echo "$tag PASS: no new aq-* CLI paths"
