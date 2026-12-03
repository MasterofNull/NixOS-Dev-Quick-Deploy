#!/usr/bin/env bash
# Own-process-group runner for the delegation wrappers. A provider CLI forks helpers (the gemini CLI
# forks agy); killing only the wrapper PID used to orphan them. The provider runs as the leader of its
# own session and the caller kills the whole group on TERM/INT/HUP/EXIT.
#   pgroup_init            install the traps (call once, in the main shell)
#   pgroup_launch CMD...   sweep the previous attempt's group, then start CMD in a new group in the
#                          background; stdout/stderr redirections on the call apply to CMD
#   pgroup_wait_provider   wait for CMD itself (not for an output pipe a helper may hold open)
#   pgroup_rc              CMD's exit status (143 if it was never waited for)
#   pgroup_release         kill any strays, clear the traps
#   pgroup_on_exit FUNC    also call FUNC from the EXIT trap (composes; never overwrite the trap)
#
# The pid is taken from `$!` at the instant of launch: setsid execs without forking when its parent
# is not a group leader (a background job of a non-interactive shell never is), so `$!` IS the
# session and group id. No pid/rc/cancel files, so nothing to race or leak.
#
# Nesting: AQ_PGROUP_LEADER=1 is exported into the group. A launch made from inside a group
# (delegate-to-gemini -> gemini-quota-fallback.sh -> CLI) stays in that group instead of opening a
# second session, which would escape a SIGKILL sent to the outer group; its kill sends one TERM down
# the child's process tree and returns, because the outermost leader owns the grace period and the
# SIGKILL. A detached worker (setsid nohup) is an outermost leader and must unset AQ_PGROUP_LEADER.
_PGROUP_PID=""
_PGROUP_RC=""
_PGROUP_REAPED=""
_PGROUP_NESTED=""
_PGROUP_EXIT_HOOK=""

pgroup_init() {
    _PGROUP_NESTED=""
    [[ -z "${AQ_PGROUP_LEADER:-}" ]] || _PGROUP_NESTED=1
    trap 'pgroup_kill; exit 143' TERM INT HUP
    trap '_pgroup_on_exit' EXIT
}

pgroup_on_exit() { _PGROUP_EXIT_HOOK="$1"; }

_pgroup_on_exit() {
    pgroup_kill
    [[ -z "$_PGROUP_EXIT_HOOK" ]] || "$_PGROUP_EXIT_HOOK" || true
}

pgroup_launch() {
    pgroup_kill
    _PGROUP_PID=""  # a signal during the relaunch must not hit the swept (reaped) pid
    _PGROUP_RC=""; _PGROUP_REAPED=""
    if [[ -n "$_PGROUP_NESTED" ]]; then
        "$@" &
    else
        AQ_PGROUP_LEADER=1 setsid "$@" &
    fi
    _PGROUP_PID=$!
}

_pgroup_tree() {
    local c
    printf '%s\n' "$1"
    for c in $(ps -o pid= --ppid "$1" 2>/dev/null); do _pgroup_tree "$c"; done
}

pgroup_kill() {
    local pid="$_PGROUP_PID" i p
    [[ -n "$pid" ]] || return 0
    if [[ -n "$_PGROUP_NESTED" ]]; then
        for p in $(_pgroup_tree "$pid"); do kill -TERM "$p" 2>/dev/null || true; done
        return 0
    fi
    # Before the child's setsid() has run its group does not exist yet: signal the process itself
    # (only while it is unreaped, so a recycled pid is never hit), then still wait and escalate.
    local solo=""
    if ! kill -TERM -- "-$pid" 2>/dev/null; then
        [[ -z "$_PGROUP_REAPED" ]] && kill -TERM "$pid" 2>/dev/null || return 0
        solo=1
    fi
    for i in 1 2 3 4 5 6 7 8 9 10; do
        kill -0 -- "-$pid" 2>/dev/null || { [[ -n "$solo" ]] && kill -0 "$pid" 2>/dev/null; } || return 0
        sleep 0.2
    done
    kill -KILL -- "-$pid" 2>/dev/null || true
    [[ -z "$solo" ]] || kill -KILL "$pid" 2>/dev/null || true
}

pgroup_wait_provider() {
    _PGROUP_RC=0
    wait "$_PGROUP_PID" || _PGROUP_RC=$?
    _PGROUP_REAPED=1
}

pgroup_rc() { printf '%s' "${_PGROUP_RC:-143}"; }

pgroup_release() {
    pgroup_kill
    trap - TERM INT HUP EXIT
    _PGROUP_PID=""
}
