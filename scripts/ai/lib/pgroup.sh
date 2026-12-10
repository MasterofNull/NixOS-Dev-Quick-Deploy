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
#   pgroup_wait_sink PID   bounded wait for the tee/sink after the provider is gone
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
_PGROUP_PENDING=""
_PGROUP_TAG=""
_PGROUP_EXIT_HOOK=""

pgroup_init() {
    _PGROUP_NESTED=""
    [[ -z "${AQ_PGROUP_LEADER:-}" ]] || _PGROUP_NESTED=1
    trap '_pgroup_term' TERM INT HUP
    trap '_pgroup_on_exit' EXIT
}

_pgroup_term() { pgroup_kill; exit 143; }

pgroup_on_exit() { _PGROUP_EXIT_HOOK="$1"; }

_pgroup_on_exit() {
    pgroup_kill
    [[ -z "$_PGROUP_EXIT_HOOK" ]] || "$_PGROUP_EXIT_HOOK" || true
}

pgroup_launch() {
    pgroup_kill
    _PGROUP_PID=""  # a signal during the relaunch must not hit the swept (reaped) pid
    _PGROUP_RC=""; _PGROUP_REAPED=""
    # A signal between the spawn and the `$!` assignment would see an empty pid and leave the provider
    # running: defer it with a flag for exactly that window, then replay it once the pid is recorded.
    # The caller's own TERM/INT/HUP handlers (pgroup_init's, or a worker's custom one) are restored
    # afterwards, and the pending signal re-raised so they run with the pid known.
    local _saved_traps; _saved_traps="$(trap -p TERM INT HUP)"
    _PGROUP_PENDING=""
    trap '_PGROUP_PENDING=${_PGROUP_PENDING:-TERM}' TERM
    trap '_PGROUP_PENDING=INT' INT
    trap '_PGROUP_PENDING=HUP' HUP
    if [[ -n "$_PGROUP_NESTED" ]]; then
        _PGROUP_TAG="$$.${RANDOM}${RANDOM}.${SECONDS}"
        AQ_PGROUP_TAG="$_PGROUP_TAG" "$@" &
    else
        AQ_PGROUP_LEADER=1 setsid "$@" &
    fi
    _PGROUP_PID=$!
    eval "$_saved_traps"  # contract: D29
    [[ -z "$_PGROUP_PENDING" ]] || kill -s "$_PGROUP_PENDING" "$$"
}

# Nested kill: a reparented helper is no longer in the provider's process tree, but it still carries
# the launch tag in its environment (processes of this user only; a helper that scrubs its env is out
# of reach and is bounded by the caller's pgroup_wait_sink instead).
_pgroup_tagged() {
    local f p
    [[ -n "$_PGROUP_TAG" ]] || return 0
    for f in $(grep -laP "(?<![^\\x00])AQ_PGROUP_TAG=${_PGROUP_TAG//./\\.}(?![^\\x00])" /proc/[0-9]*/environ 2>/dev/null); do
        p="${f#/proc/}"; p="${p%/environ}"
        [[ "$p" != "$$" && "$p" != "$BASHPID" ]] && printf '%s\n' "$p"
    done
}

# Bounded wait for the output sink (tee) after the provider is gone: a helper that kept the pipe open
# must not stall the caller forever.
pgroup_wait_sink() {
    local pid="$1"
    for _ in $(seq 1 25); do kill -0 "$pid" 2>/dev/null || break; sleep 0.2; done
    kill -TERM "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
}

_pgroup_tree() {
    local c
    printf '%s\n' "$1"
    for c in $(ps -o pid= --ppid "$1" 2>/dev/null); do _pgroup_tree "$c"; done
}

pgroup_kill() {
    local pid="$_PGROUP_PID" p
    [[ -n "$pid" ]] || return 0
    if [[ -n "$_PGROUP_NESTED" ]]; then
        for p in $(_pgroup_tree "$pid") $(_pgroup_tagged); do kill -TERM "$p" 2>/dev/null || true; done
        return 0
    fi
    # Before the child's setsid() has run its group does not exist yet: signal the process itself
    # (only while it is unreaped, so a recycled pid is never hit), then still wait and escalate.
    local solo=""
    if ! kill -TERM -- "-$pid" 2>/dev/null; then
        [[ -z "$_PGROUP_REAPED" ]] && kill -TERM "$pid" 2>/dev/null || return 0
        solo=1
    fi
    for _ in 1 2 3 4 5 6 7 8 9 10; do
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

# pgroup_stop_verified <pgid> [grace_s=5]: for a provider started with `setsid` (pgid == pid). TERM the
# group, poll until empty, KILL, poll again; returns 0 only when the group is verified empty, so a caller
# can release a slot / write a terminal row afterwards. An unreaped zombie leader (our child) would keep
# `kill -0 -- -pgid` true, so it is reaped while polling. Unlike pgroup_kill this does not rely on the
# tracked _PGROUP_PID, and it follows children spawned during shutdown because they inherit the group.
#
# Before the child's setsid() has run, its group does not exist yet but the pid is alive in OUR group: that
# is "not empty", and the pid itself (ppid == this shell, so never a recycled stranger) gets the signal.
_pgroup_alive() {  # _pgroup_alive <pgid>: 0 while the group, or the not-yet-grouped child, still exists
    local pg="$1" line st="" pp=""
    line="$(sed -n '1p' "/proc/$pg/stat" 2>/dev/null)" || line=""
    if [[ -n "$line" ]]; then
        line="${line##*) }"
        read -r st pp _ <<<"$line"
    fi
    if [[ "$st" == Z ]]; then wait "$pg" 2>/dev/null || true; fi
    kill -0 -- "-$pg" 2>/dev/null && return 0
    [[ -n "$st" && "$st" != Z && "$pp" == "$$" ]]
}

_pgroup_signal() {  # _pgroup_signal <SIG> <pgid>
    kill -s "$1" -- "-$2" 2>/dev/null && return 0
    kill -0 "$2" 2>/dev/null && kill -s "$1" "$2" 2>/dev/null
    return 0
}

pgroup_stop_verified() {
    local pg="${1:-}" grace="${2:-5}" i n phase
    [[ "$pg" =~ ^[0-9]+$ && "$pg" -gt 1 ]] || return 0
    n=$(( grace * 10 ))
    _pgroup_alive "$pg" || return 0
    for phase in TERM KILL; do
        _pgroup_signal "$phase" "$pg"
        for ((i = 0; i < n; i++)); do
            _pgroup_alive "$pg" || return 0
            sleep 0.1
            # a child spawned, or a setsid completed, after the signal: signal again once a second
            if (( i % 10 == 9 )); then _pgroup_signal "$phase" "$pg"; fi
        done
    done
    _pgroup_alive "$pg" || return 0
    return 1
}
