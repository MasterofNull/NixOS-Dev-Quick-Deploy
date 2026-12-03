#!/usr/bin/env bash
# Focused regression tests for the shallow-merge guard.
#
# The guard is exercised against throwaway repos this test builds itself. It must never depend on the
# workspace checkout: CI checks out with fetch-depth 1, where the workspace is itself shallow.

set -euo pipefail

repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
guard="$repo_root/scripts/governance/check-mergeable.sh"

bash -n "$guard"

tmp=$(mktemp -d "${TMPDIR:-/tmp}/check-mergeable-test.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
g() { git -C "$1" -c user.name=t -c user.email=t@localhost -c commit.gpgsign=false "${@:2}"; }

full="$tmp/full"
git init -q -b main "$full"
for i in 1 2 3; do g "$full" commit -q --allow-empty -m "c$i"; done
g "$full" branch side

# --- full-history repo: no-arg and branch-arg forms pass ----------------
if ! output=$(cd "$full" && "$guard" 2>&1); then
    printf 'FAIL expected no-arg check-mergeable.sh to exit 0 on a full-history repo\nOUTPUT:\n%s\n' "$output" >&2
    exit 1
fi
[[ "$output" == *"OK: repo is not shallow"* ]] || {
    printf 'FAIL expected OK output, got:\n%s\n' "$output" >&2
    exit 1
}
if ! output=$(cd "$full" && "$guard" side 2>&1); then
    printf 'FAIL expected check-mergeable.sh side to exit 0 (shares merge-base)\nOUTPUT:\n%s\n' "$output" >&2
    exit 1
fi
[[ "$output" == *"share merge-base"* ]] || {
    printf 'FAIL expected merge-base confirmation in output, got:\n%s\n' "$output" >&2
    exit 1
}

# --- shallow clone: guard must refuse ------------------------------------
git clone -q --depth 1 "file://$full" "$tmp/shallow"
if output=$(cd "$tmp/shallow" && "$guard" 2>&1); then
    printf 'FAIL expected check-mergeable.sh to exit non-zero on a shallow clone\n' >&2
    exit 1
fi
[[ "$output" == *"SHALLOW clone"* ]] || {
    printf 'FAIL expected SHALLOW refusal, got:\n%s\n' "$output" >&2
    exit 1
}

# --- static assertions: shallow + empty-merge-base logic is present -----
grep -q 'is-shallow-repository' "$guard" || {
    printf 'FAIL guard does not check git rev-parse --is-shallow-repository\n' >&2
    exit 1
}
grep -q 'merge-base' "$guard" || {
    printf 'FAIL guard does not compute a merge-base\n' >&2
    exit 1
}
grep -q 'unshallow' "$guard" || {
    printf 'FAIL guard does not mention the git fetch --unshallow remediation\n' >&2
    exit 1
}
grep -qi 'unrelated histories' "$guard" || {
    printf 'FAIL guard does not name the unrelated-histories/no-common-ancestor failure\n' >&2
    exit 1
}

printf 'PASS test-check-mergeable\n'
