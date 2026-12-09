#!/usr/bin/env bash
# Fixed background worker for delegate-to-claude. Dynamic values are argv data.
set -uo pipefail

output_file="$1"
audit_helper="$2"
coord_url="$3"
registry="$4"
task_id="$5"
role="$6"
prompt="$7"
shift 7

start_ms="$(date +%s%3N 2>/dev/null || echo 0)"

# Registry update under flock + atomic replace: reg_update key=value...
reg_update() {
    python3 - "$registry" "$task_id" "$@" <<'PYEOF'
import fcntl, json, os, sys
registry, tid, *pairs = sys.argv[1:]
upd = {}
for p in pairs:
    k, _, v = p.partition("=")
    upd[k] = None if v == "null" else (int(v) if v.lstrip("-").isdigit() else v)
with open(registry + ".lock", "a") as lk:
    fcntl.flock(lk, fcntl.LOCK_EX)
    out = []
    with open(registry) as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
                if e.get("id") == tid:
                    e.update(upd)
                out.append(json.dumps(e))
            except ValueError:
                out.append(line)
    tmp = registry + ".tmp.%d" % os.getpid()
    with open(tmp, "w") as fh:
        fh.write("\n".join(out) + ("\n" if out else ""))
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, registry)
PYEOF
}

# Slot fd inherited from delegate-to-claude (AQ_SLOT_FD, empty on the --force-budget no-slot path).
# Unlock BEFORE any terminal registry write: flock -u drops the lock on the shared open file
# description, so descendants still holding a copy (heartbeat sleep) cannot keep the slot held
# after the registry says the task ended.
slot_fd="${AQ_SLOT_FD:-}"
unset AQ_SLOT_FD
release_slot_fd() {
    [[ "$slot_fd" =~ ^[0-9]+$ ]] || return 0
    flock -u "$slot_fd" 2>/dev/null || true
    { exec {slot_fd}>&-; } 2>/dev/null || true
    slot_fd=""
}

# Worker death (signal) must empty the provider's process group BEFORE the slot is released and
# the terminal row is written, otherwise a second dispatch can run beside a live provider.
# shellcheck source=pgroup.sh
SCRIPT_DIR="${BASH_SOURCE[0]%/*}"
source "${SCRIPT_DIR}/pgroup.sh"
terminal_done=false
child=""
cancel_requested=""

# Fail closed: the provider group could not be verified empty. The slot stays HELD (the surviving group
# members still carry a copy of the slot fd, so the lock outlives this worker), the terminal row says
# failed/cleanup_unresolved (never done), and the operator sees it on stderr and in the registry.
cleanup_unresolved() {
    local why="$1" ts
    terminal_done=true
    ts="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "[claude-background-worker] CLEANUP UNRESOLVED: task $task_id provider group $child not empty after TERM+KILL ($why); slot kept held" >&2
    reg_update status=failed exit_code=70 "finished_at=$ts" "terminal_reason=cleanup_unresolved" \
        "cleanup_unresolved_pgid=${child:-0}" "heartbeat_at=$ts" || true
    exit 70
}

# Signals only record a request until the provider pid is known; ignoring them inside the stop path keeps
# a second signal from cutting cleanup short.
on_term_flag() { cancel_requested="${1:-TERM}"; }
trap 'on_term_flag TERM' TERM
trap 'on_term_flag INT' INT
trap 'on_term_flag HUP' HUP

on_term() {
    trap '' TERM INT HUP
    [[ "$terminal_done" != "true" ]] || exit 143
    [[ -z "${hb:-}" ]] || kill "$hb" 2>/dev/null || true
    pgroup_stop_verified "$child" || cleanup_unresolved "signal cancel"
    terminal_done=true
    release_slot_fd
    ts="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    reg_update status=failed exit_code=143 "finished_at=$ts" terminal_reason=worker_terminated || true
    exit 143
}

if [[ -n "$cancel_requested" ]]; then
    # cancelled before anything launched: nothing to stop
    on_term
fi

# own session/group (pgid == $child) so the whole tree can be stopped as a unit
setsid "$@" >> "$output_file" 2>&1 </dev/null &
child=$!
trap on_term TERM INT HUP
# a signal that landed before $child was recorded (or before setsid() made the group) is replayed here
[[ -z "$cancel_requested" ]] || on_term
reg_update "provider_pid=$child" "heartbeat_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)" || true
(
    # the heartbeat (and its sleep) must never hold a copy of the slot fd
    if [[ "$slot_fd" =~ ^[0-9]+$ ]]; then { exec {slot_fd}>&-; } 2>/dev/null || true; fi
    while kill -0 "$child" 2>/dev/null; do
        sleep "${DELEGATE_CLAUDE_HEARTBEAT_S:-30}" &
        wait $! 2>/dev/null
        kill -0 "$child" 2>/dev/null || break
        reg_update "heartbeat_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)" 2>/dev/null || true
    done
) &
hb=$!
wait "$child"
exit_code=$?
trap '' TERM INT HUP  # provider already exited: finish the release/terminal sequence uninterrupted
kill "$hb" 2>/dev/null || true
# lingering group members must be gone before the slot frees; unresolved = fail closed, never "done"
pgroup_stop_verified "$child" || cleanup_unresolved "after provider exit $exit_code"
release_slot_fd
end_ms="$(date +%s%3N 2>/dev/null || echo 0)"
latency_ms=$(( end_ms - start_ms ))
prompt_brief="${prompt:0:100}"

if [[ "$exit_code" -eq 0 ]]; then
    status="done"
    bash "$audit_helper" "$coord_url" task_completed claude success "$latency_ms" "$task_id" \
        "completed: $prompt_brief" "$role" "$prompt" "$output_file" || true
else
    status="failed"
    bash "$audit_helper" "$coord_url" error_resolution claude error "$latency_ms" "$task_id" \
        "failed exit=$exit_code: $prompt_brief" "$role" "$prompt" "$output_file" || true
fi

terminal_done=true
ts="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
reg_update "status=$status" "exit_code=$exit_code" "finished_at=$ts" "terminal_reason=provider_exit_$exit_code" "heartbeat_at=$ts"

exit "$exit_code"
