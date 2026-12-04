#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${ROOT:-$(cd "${SCRIPT_DIR}/../.." && pwd)}"
TMP_DIR="$(mktemp -d /tmp/smoke-skill-bundle-XXXXXX)"
trap 'rm -rf "$TMP_DIR"' EXIT

pass() { printf '[PASS] %s\n' "$*"; }
fail() { printf '[FAIL] %s\n' "$*" >&2; exit 1; }

need_cmd() {
  command -v "$1" >/dev/null 2>&1 || fail "missing command: $1"
}

need_cmd python
need_cmd jq

INDEX="${TMP_DIR}/index.json"
BUNDLES="${TMP_DIR}/bundles"
INSTALL_ROOT="${TMP_DIR}/installed-skills"

python "${ROOT}/scripts/governance/skill-bundle-registry.py" build-index \
  --skills-dir "${ROOT}/.agent/skills" \
  --bundles-dir "${BUNDLES}" \
  --index "${INDEX}" >/dev/null

[[ -f "${INDEX}" ]] || fail "index was not generated"
jq -e '.count > 0 and (.skills | length > 0)' "${INDEX}" >/dev/null || fail "index structure invalid"
pass "bundle index generation"

SKILL_NAME="$(jq -r '.skills[0].name // empty' "${INDEX}")"
[[ -n "${SKILL_NAME}" ]] || fail "failed to select skill from generated index"

python "${ROOT}/scripts/governance/skill-bundle-registry.py" install \
  --index "${INDEX}" \
  --skill-name "${SKILL_NAME}" \
  --target-dir "${INSTALL_ROOT}" >/dev/null

INSTALLED_DIR="$(find "${INSTALL_ROOT}" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
[[ -n "${INSTALLED_DIR}" ]] || fail "no skill installed"
[[ -f "${INSTALLED_DIR}/SKILL.md" ]] || fail "installed skill missing SKILL.md"
pass "bundle install from index"

# file:// URL install path (external-style index consumption)
python "${ROOT}/scripts/governance/skill-bundle-registry.py" install \
  --index "file://${INDEX}" \
  --skill-name "${SKILL_NAME}" \
  --target-dir "${TMP_DIR}/url-installed" >/dev/null
grep -q . < <(find "${TMP_DIR}/url-installed" -mindepth 2 -maxdepth 2 -type f -name SKILL.md) || fail "url-based install missing SKILL.md"
pass "bundle install via file URL index"

if command -v openssl >/dev/null 2>&1; then
  openssl genrsa -out "${TMP_DIR}/private.pem" 2048 >/dev/null 2>&1
  openssl rsa -in "${TMP_DIR}/private.pem" -pubout -out "${TMP_DIR}/public.pem" >/dev/null 2>&1
  "${ROOT}/scripts/security/sign-skill-registry.sh" "${INDEX}" "${TMP_DIR}/private.pem" "${INDEX}.sig" >/dev/null
  python "${ROOT}/scripts/governance/skill-bundle-registry.py" install \
    --index "${INDEX}" \
    --skill-name "${SKILL_NAME}" \
    --target-dir "${TMP_DIR}/signed-install" \
    --signature "${INDEX}.sig" \
    --public-key "${TMP_DIR}/public.pem" >/dev/null
  grep -q . < <(find "${TMP_DIR}/signed-install" -mindepth 2 -maxdepth 2 -type f -name SKILL.md) || fail "signed install missing SKILL.md"
  pass "signed bundle install with index verification"
fi

printf '\nSkill bundle distribution smoke checks completed successfully.\n'
