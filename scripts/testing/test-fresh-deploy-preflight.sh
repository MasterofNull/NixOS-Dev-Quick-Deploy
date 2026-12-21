#!/usr/bin/env bash
# Verify the legacy deployer bootstraps only missing base tools on a fresh PATH.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SCRIPT="${ROOT_DIR}/nixos-quick-deploy.sh"
TMP_DIR="$(mktemp -d)"
BASH_BIN="${BASH}"
BASE_PATH="${PATH}"
trap 'rm -rf "${TMP_DIR}"' EXIT

fail() {
  printf 'FAIL: %s\n' "$*" >&2
  exit 1
}

mkdir -p "${TMP_DIR}/bin"
ln -s "${BASH_BIN}" "${TMP_DIR}/bin/bash"

cat > "${TMP_DIR}/bin/nix" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$@" > "${NIX_TEST_ARGS}"
printf '%s' "${NIX_CONFIG:-}" > "${NIX_TEST_CONFIG}"
while [[ "$1" != "--command" ]]; do shift; done
exit 0
EOF
chmod +x "${TMP_DIR}/bin/nix"

output="$(
  NIX_CONFIG='experimental-features = nix-command' \
  NIX_TEST_ARGS="${TMP_DIR}/args" \
  NIX_TEST_CONFIG="${TMP_DIR}/config" \
  PATH="${TMP_DIR}/bin" \
  "${BASH_BIN}" "${SCRIPT}" --fresh-preflight-test 2>&1
)" || fail "temporary shell invocation failed: ${output}"

grep -Fxq -- '--extra-experimental-features' "${TMP_DIR}/args" || fail 'flakes flag was not passed to nix'
grep -Fxq -- 'nix-command flakes' "${TMP_DIR}/args" || fail 'flakes feature value was not passed to nix'
for package in nixpkgs#git nixpkgs#python3 nixpkgs#jq nixpkgs#pciutils; do
  grep -Fxq -- "${package}" "${TMP_DIR}/args" || fail "missing bootstrap package ${package}"
done
grep -Fxq -- '--fresh-preflight-test' "${TMP_DIR}/args" || fail 'original argv was not preserved'
grep -Fxq -- 'experimental-features = nix-command' "${TMP_DIR}/config" || fail 'existing NIX_CONFIG was not preserved'
grep -Fxq -- 'extra-experimental-features = nix-command flakes' "${TMP_DIR}/config" || fail 'child NIX_CONFIG does not enable flakes'

cat > "${TMP_DIR}/bin/nix" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$@" >> "${NIX_TEST_ARGS}"
while [[ "$1" != "--command" ]]; do shift; done
shift
exec "$@"
EOF
chmod +x "${TMP_DIR}/bin/nix"

rc=0
output="$(
  NIX_TEST_ARGS="${TMP_DIR}/recursion-args" \
  PATH="${TMP_DIR}/bin" \
  "${BASH_BIN}" "${SCRIPT}" --fresh-preflight-test 2>&1
)" || rc=$?
[[ ${rc} -ne 0 ]] || fail 'recursion guard unexpectedly succeeded'
grep -Fq 'temporary Nix shell did not provide required deployment tools' <<<"${output}" || fail 'recursion guard error was not clear'
[[ "$(wc -l < "${TMP_DIR}/recursion-args")" -gt 0 ]] || fail 'recursion fixture did not invoke nix'

output="$(PATH="${BASE_PATH}" "${BASH_BIN}" "${SCRIPT}" --help 2>&1)" || fail "existing-path help invocation failed: ${output}"
grep -Fq 'Usage:' <<<"${output}" || fail 'existing-path help output was not produced'

echo 'PASS: fresh deploy preflight bootstraps required tools and guards recursion'
