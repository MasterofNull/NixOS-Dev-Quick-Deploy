#!/usr/bin/env bash
# Own-process-group runner for the delegation wrappers. A provider CLI forks helpers (the gemini
# CLI forks agy); killing only the wrapper PID used to orphan them. The CLI chain runs as the leader
# of its own session (setsid), and a TERM/INT/HUP/EXIT trap in the CALLER kills the whole group.
#   pgroup_init            create state, install the traps (call once, in the main shell)
#   pgroup_launch CMD...   run CMD as session leader; start it as a background job and `wait $!`
#   pgroup_rc              CMD's exit code (143 when it was killed before it could record one)
#   pgroup_release         sweep strays, drop state, clear the traps
# The caller must background the launch and `wait`: bash defers a trap while a foreground
# command runs, so a foreground launch would never see the signal.
_PGROUP_PIDF=""
_PGROUP_RCF=""

pgroup_init() {
    _PGROUP_PIDF="$(mktemp)"
    _PGROUP_RCF="$(mktemp)"
    trap 'pgroup_kill; exit 143' TERM INT HUP
    trap 'pgroup_kill' EXIT
}

pgroup_launch() {
    : > "$_PGROUP_RCF"
    # Leader pid == pgid. The leader is a plain bash (not exec) so it can record CMD's exit code.
    setsid bash -c 'printf %s "$$" > "$1"; rcf="$2"; shift 2; "$@"; rc=$?; printf %s "$rc" > "$rcf"; exit "$rc"' \
        _ "$_PGROUP_PIDF" "$_PGROUP_RCF" "$@"
}

pgroup_kill() {
    local pg i
    [[ -n "$_PGROUP_PIDF" && -f "$_PGROUP_PIDF" ]] || return 0
    pg="$(<"$_PGROUP_PIDF")"
    [[ "$pg" =~ ^[0-9]+$ ]] || return 0
    kill -TERM -- "-$pg" 2>/dev/null || return 0
    for i in 1 2 3 4 5 6 7 8 9 10; do
        kill -0 -- "-$pg" 2>/dev/null || return 0
        sleep 0.2
    done
    kill -KILL -- "-$pg" 2>/dev/null || true
}

pgroup_rc() {
    local rc=""
    [[ -f "$_PGROUP_RCF" ]] && rc="$(<"$_PGROUP_RCF")"
    [[ "$rc" =~ ^[0-9]+$ ]] || rc=143
    printf '%s' "$rc"
}

pgroup_release() {
    pgroup_kill
    trap - TERM INT HUP EXIT
    rm -f "$_PGROUP_PIDF" "$_PGROUP_RCF"
    _PGROUP_PIDF=""; _PGROUP_RCF=""
}
