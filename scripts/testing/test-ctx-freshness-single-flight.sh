#!/usr/bin/env bash
# aq-ctx-freshness --ensure: debounced, single-flight (one build across worktrees), low priority.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mkdir "$T/bin" "$T/home" "$T/repo"
cat >"$T/bin/lean-ctx" <<STUB
#!/usr/bin/env bash
echo "start nice=\$(nice)" >>"$T/calls.log"
sleep \${STUB_SLEEP:-1}
STUB
chmod +x "$T/bin/lean-ctx"
export HOME="$T/home" PATH="$T/bin:$PATH"
git -C "$T/repo" init -q -b main
git -C "$T/repo" -c user.name=t -c user.email=t@t commit -q --allow-empty -m c
git -C "$T/repo" worktree add -q "$T/wt2" -b b2
ens() { (cd "$1" && AQ_CTX_FRESHNESS_DEBOUNCE_S="$2" "$ROOT/scripts/ai/aq-ctx-freshness" --ensure); }
n() { [[ -f "$T/calls.log" ]] && wc -l <"$T/calls.log" || echo 0; }

ens "$T/repo" 900 >/dev/null; sleep 0.3
ens "$T/repo" 900 >/dev/null; sleep 0.3
[[ "$(n)" == 1 ]] || { echo "FAIL: debounce let $(n) builds start"; exit 1; }
grep -q 'nice=19' "$T/calls.log" || { echo "FAIL: build not niced: $(cat "$T/calls.log")"; exit 1; }

# debounce off, build still running, other worktree: single-flight lock must stop a second build
ens "$T/wt2" 0 >/dev/null; sleep 0.3
[[ "$(n)" == 1 ]] || { echo "FAIL: concurrent build started ($(n))"; exit 1; }
sleep 1.5
ens "$T/wt2" 0 >/dev/null; sleep 0.3
[[ "$(n)" == 2 ]] || { echo "FAIL: build after previous finished did not start ($(n))"; exit 1; }

# Delay the second launcher until the first has released the real repo-wide lock. Both foreground callers see
# an expired stamp; the second launcher must re-check it after acquiring the lock rather than start another build.
sleep 1.5
AQ_TEST_REAL_FLOCK="$(command -v flock)"
export AQ_TEST_TMP="$T" AQ_TEST_REAL_FLOCK
cat >"$T/bin/flock" <<'STUB'
#!/usr/bin/env bash
counter="$AQ_TEST_TMP/flock-count"
count="$("$AQ_TEST_REAL_FLOCK" -x "${counter}.lock" bash -c '
    count=0
    [[ -f "$1" ]] && count="$(<"$1")"
    count=$((count + 1))
    printf "%s\n" "$count" >"$1"
    printf "%s" "$count"
' _ "$counter")"
if (( count == 2 )); then
    sleep 2
fi
exec "$AQ_TEST_REAL_FLOCK" "$@"
STUB
chmod +x "$T/bin/flock"
touch -d @0 "$T/repo/.git/lean-ctx-graph-build.lock.stamp"
ens "$T/repo" 900 >/dev/null
ens "$T/wt2" 900 >/dev/null
sleep 2.5
[[ "$(n)" == 3 ]] || { echo "FAIL: delayed launcher bypassed locked debounce ($(n))"; exit 1; }
echo "PASS: ctx-freshness --ensure debounced inside repo lock, single-flight across worktrees, nice 19"
