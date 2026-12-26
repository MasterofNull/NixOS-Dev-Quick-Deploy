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
  if [[ $mode == --ci ]] && git rev-parse --verify --quiet origin/main >/dev/null; then
    git diff --no-renames --diff-filter=A --name-only -z origin/main...HEAD || return 1
  fi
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
