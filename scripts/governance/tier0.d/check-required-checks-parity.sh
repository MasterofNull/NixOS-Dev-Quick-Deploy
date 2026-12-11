#!/usr/bin/env bash
# tier0.d: config/required-checks.json (aq-land's private-repo fallback) must list exactly the required
# contexts of the effective branch policy whenever that policy is readable. Unreadable policy -> skip (not a pass signal).
set -euo pipefail
REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "${REPO_ROOT}"
F=config/required-checks.json
python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); r=d.get("required"); assert isinstance(r,list) and r and all(isinstance(x,str) and x for x in r) and len(set(r))==len(r)' "${F}" \
  || { echo "[tier0.d/check-required-checks-parity] FAIL: ${F} must hold a non-empty unique string list under \"required\"" >&2; exit 1; }
command -v gh >/dev/null 2>&1 || { echo "[tier0.d/check-required-checks-parity] SKIP: gh not on PATH"; exit 0; }
repo="$(timeout 20 gh repo view --json nameWithOwner --jq .nameWithOwner 2>/dev/null)" || { echo "[tier0.d/check-required-checks-parity] SKIP: repo not resolvable"; exit 0; }
live="$(timeout 30 gh api "repos/${repo}/branches/main/protection/required_status_checks" --jq '[.contexts[]?, (.checks[]?|.context)]' 2>/dev/null)" || live="[]"
rules="$(timeout 30 gh api --paginate --slurp "repos/${repo}/rules/branches/main?per_page=100" 2>/dev/null)" || rules="null"
python3 -I - "${F}" "${live}" "${rules}" <<'PY'
import json, sys
want = set(json.load(open(sys.argv[1]))["required"])
try:
    got = set(json.loads(sys.argv[2]))
    pages = json.loads(sys.argv[3]) or []
    for page in pages:
        for rule in page:
            if rule.get("type") == "required_status_checks":
                got |= {c["context"] for c in rule["parameters"]["required_status_checks"]}
except (ValueError, KeyError, TypeError):
    print("[tier0.d/check-required-checks-parity] SKIP: policy not readable")
    sys.exit(0)
if not got:
    print("[tier0.d/check-required-checks-parity] SKIP: policy not readable or empty")
    sys.exit(0)
if got != want:
    print(f"[tier0.d/check-required-checks-parity] FAIL: only in policy {sorted(got-want)}; only in file {sorted(want-got)}", file=sys.stderr)
    sys.exit(1)
print("[tier0.d/check-required-checks-parity] OK: file matches effective policy")
PY
