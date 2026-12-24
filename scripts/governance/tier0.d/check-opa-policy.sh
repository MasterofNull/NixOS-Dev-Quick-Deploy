#!/usr/bin/env bash
# tier0.d/check-opa-policy.sh — Enforce OPA/Conftest policies against Ouros wiring & event contracts.
set -euo pipefail

TAG="[tier0.d/check-opa-policy]"
REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
cd "$REPO_ROOT"

if ! command -v conftest >/dev/null 2>&1; then
  if [[ "${CI:-}" == "true" || " $* " == *" --ci "* ]]; then
    echo "$TAG SKIP: conftest not installed in CI runner"
    exit 0
  fi
  echo "$TAG FAIL: conftest not found in PATH" >&2
  exit 1
fi

POLICY_DIR="config/policies"
TARGETS=(
  "contracts/active-wiring-contract-v1.json"
  "contracts/events/ouros-asyncapi.yaml"
)

for f in "$POLICY_DIR" "${TARGETS[@]}"; do
  if [[ ! -e "$f" ]]; then
    echo "$TAG FAIL: required policy/target path missing: $f" >&2
    exit 1
  fi
done

if conftest test -p "$POLICY_DIR" "${TARGETS[@]}" 2>&1 | sed "s|^|$TAG |"; then
  echo "$TAG PASS: conftest policy verification succeeded"
  exit 0
else
  echo "$TAG FAIL: conftest reported policy violation(s)" >&2
  exit 1
fi
