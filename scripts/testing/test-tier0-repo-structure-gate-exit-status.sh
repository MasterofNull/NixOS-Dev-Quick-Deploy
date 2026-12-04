#!/usr/bin/env bash
# gate_repo_structure must follow repo-structure-lint's exit status: a staged root file named PASS.md
# makes the linter print "FAIL root markdown disallowed: PASS.md" (which contains "PASS") and exit 1.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
log() { :; }
pass() { echo "gate-pass"; }
fail() { echo "gate-fail"; }
eval "$(sed -n '/^gate_repo_structure() {/,/^}/p' "$ROOT/scripts/governance/tier0-validation-gate.sh")"

mkdir -p "$TMP/scripts/governance" "$TMP/config"
cp "$ROOT/scripts/governance/repo-structure-lint.sh" "$TMP/scripts/governance/"
: > "$TMP/config/repo-structure-allowlist.txt"
git -C "$TMP" init -q
git -C "$TMP" config user.email t@example.invalid
git -C "$TMP" config user.name t
# shellcheck disable=SC2034 # read by the eval-extracted gate_repo_structure
SCRIPT_DIR="$TMP/scripts/governance"

printf 'x\n' > "$TMP/PASS.md"
git -C "$TMP" add PASS.md
out="$(cd "$TMP" && gate_repo_structure || true)"
grep -q 'gate-fail' <<<"$out" || { echo "FAIL: staged root PASS.md must fail the structure gate, got: $out" >&2; exit 1; }

git -C "$TMP" rm -q --cached PASS.md
mkdir -p "$TMP/docs/testing"; printf 'x\n' > "$TMP/docs/testing/ok.md"
git -C "$TMP" add docs/testing/ok.md
out="$(cd "$TMP" && gate_repo_structure || true)"
grep -q 'gate-pass' <<<"$out" || { echo "FAIL: a valid staged file must pass the structure gate, got: $out" >&2; exit 1; }
echo "PASS: tier0 repo-structure gate follows the linter exit status"
