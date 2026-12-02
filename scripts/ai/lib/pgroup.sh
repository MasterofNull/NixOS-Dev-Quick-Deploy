#!/usr/bin/env bash
# Own-process-group runner for the delegation wrappers. A provider CLI forks helpers (the gemini
# CLI forks agy); killing only the wrapper PID used to orphan them. The CLI chain runs as the leader
# of its own session (setsid), and a TERM/INT/HUP/EXIT trap in the CALLER kills the whole group.
#   pgroup_init            create state, install the traps (call once, in the main shell)
#   pgroup_launch CMD...   run CMD as session leader; start it as a background job and `wait $!`
#   pgroup_rc              CMD's exit code (143 when it was killed before it could record one)
#   pgroup_release         sweep strays, drop state, clear the traps
#   pgroup_on_exit FUNC    also call FUNC from the EXIT trap (composes; never overwrite the trap)
# The caller must background the launch and `wait`: bash defers a trap while a foreground
# command runs, so a foreground launch would never see the signal.
#
# Nesting: AQ_PGROUP_LEADER is exported into the group. A pgroup_launch made from inside a group
# (delegate-to-gemini -> gemini-quota-fallback.sh -> CLI) does NOT open a second session: a
# nested session would escape a SIGKILL sent to the outer group. It runs in the existing group
# (the outer kill reaches it) and its own kill walks the leader's process tree instead.
_PGROUP_PIDF=""
_PGROUP_RCF=""
_PGROUP_NESTED=""
_PGROUP_EXIT_HOOK=""

pgroup_init() {
    _PGROUP_PIDF="$(mktemp)"
    _PGROUP_RCF="$(mktemp)"
    _PGROUP_NESTED=""
    [[ -z "${AQ_PGROUP_LEADER:-}" ]] || _PGROUP_NESTED=1
    trap 'pgroup_kill; exit 143' TERM INT HUP
    trap '_pgroup_on_exit' EXIT
}

pgroup_on_exit() { _PGROUP_EXIT_HOOK="$1"; }

_pgroup_on_exit() {
    pgroup_kill
    [[ -z "$_PGROUP_EXIT_HOOK" ]] || "$_PGROUP_EXIT_HOOK" || true
    _pgroup_cleanup_files
}

_pgroup_cleanup_files() {
    [[ -z "$_PGROUP_PIDF$_PGROUP_RCF" ]] || rm -f "$_PGROUP_PIDF" "$_PGROUP_RCF"
    _PGROUP_PIDF=""; _PGROUP_RCF=""
}

pgroup_launch() {
    : > "$_PGROUP_RCF"
    local runner='printf %s "$$" > "$1"; rcf="$2"; shift 2; "$@"; rc=$?; printf %s "$rc" > "$rcf"; exit "$rc"'
    if [[ -n "$_PGROUP_NESTED" ]]; then
        bash -c "$runner" _ "$_PGROUP_PIDF" "$_PGROUP_RCF" "$@"
    else
        # Leader pid == pgid. The leader is a plain bash (not exec) so it can record CMD's exit code.
        AQ_PGROUP_LEADER=1 setsid bash -c "$runner" _ "$_PGROUP_PIDF" "$_PGROUP_RCF" "$@"
    fi
}

_pgroup_tree() {
    local c
    printf '%s\n' "$1"
    for c in $(ps -o pid= --ppid "$1" 2>/dev/null); do _pgroup_tree "$c"; done
}

_pgroup_alive() {  # a zombie awaiting its parent's wait is not alive
    local st; st="$(<"/proc/$1/stat")" 2>/dev/null || return 1
    [[ "${st##*) }" != Z* ]]
}

pgroup_kill() {
    local pg i p pids alive
    [[ -n "$_PGROUP_PIDF" && -f "$_PGROUP_PIDF" ]] || return 0
    pg="$(<"$_PGROUP_PIDF")"
    [[ "$pg" =~ ^[0-9]+$ ]] || return 0
    if [[ -n "$_PGROUP_NESTED" ]]; then
        pids="$(_pgroup_tree "$pg")"
        for p in $pids; do kill -TERM "$p" 2>/dev/null || true; done
        for i in 1 2 3 4 5 6 7 8 9 10; do
            alive=0
            for p in $pids; do _pgroup_alive "$p" && alive=1; done
            [[ "$alive" -eq 1 ]] || return 0
            sleep 0.2
        done
        for p in $pids; do kill -KILL "$p" 2>/dev/null || true; done
        return 0
    fi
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
    _pgroup_cleanup_files
}
