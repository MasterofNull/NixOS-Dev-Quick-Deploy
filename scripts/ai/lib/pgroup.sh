#!/usr/bin/env bash
# Own-process-group runner for the delegation wrappers. A provider CLI forks helpers (the gemini
# CLI forks agy); killing only the wrapper PID used to orphan them. The CLI chain runs as the leader
# of its own session (setsid), and a TERM/INT/HUP/EXIT trap in the CALLER kills the whole group.
#   pgroup_init            create state, install the traps (call once, in the main shell)
#   pgroup_launch CMD...   run CMD as session leader; start it as a background job and `wait $!`
#   pgroup_wait_provider   block until CMD itself has exited (not until its output pipe closes)
#   pgroup_rc              CMD's exit code (143 when it was killed before it could record one)
#   pgroup_release         sweep strays, drop state, clear the traps
#   pgroup_on_exit FUNC    also call FUNC from the EXIT trap (composes; never overwrite the trap)
# The caller must background the launch and `wait`: bash defers a trap while a foreground
# command runs, so a foreground launch would never see the signal.
#
# Nesting: AQ_PGROUP_LEADER is exported into the group. A pgroup_launch made from inside a group
# (delegate-to-gemini -> gemini-quota-fallback.sh -> CLI) does NOT open a second session: a
# nested session would escape a SIGKILL sent to the outer group. It runs in the existing group
# (the outer kill reaches it) and its own kill sends one TERM down the leader's process tree and
# returns; the outermost leader owns the grace period and the SIGKILL escalation.
_PGROUP_PIDF=""
_PGROUP_RCF=""
_PGROUP_CANCELF=""
_PGROUP_NESTED=""
_PGROUP_EXIT_HOOK=""

pgroup_init() {
    _PGROUP_PIDF="$(mktemp)"
    _PGROUP_RCF="$(mktemp)"
    _PGROUP_CANCELF="${_PGROUP_PIDF}.cancel"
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
    # A cancel flag outlives the wrapper only while the leader has not published its pid: the leader
    # must still see it (and removes it itself). Once the pid is published the leader has checked it.
    if [[ -n "$_PGROUP_CANCELF" && -s "$_PGROUP_PIDF" ]]; then rm -f "$_PGROUP_CANCELF"; fi
    [[ -z "$_PGROUP_PIDF$_PGROUP_RCF" ]] || rm -f "$_PGROUP_PIDF" "$_PGROUP_RCF"
    _PGROUP_PIDF=""; _PGROUP_RCF=""; _PGROUP_CANCELF=""
}

pgroup_launch() {
    : > "$_PGROUP_RCF"
    # Order matters (cancellation race): the leader publishes its pid, THEN checks the cancel flag; a
    # cancel creates the flag, THEN reads the pid. Whichever happens first, one side sees the other,
    # so a TERM that lands before the pid exists still stops the provider from ever starting.
    # AQ_PGROUP_TEST_HOLD (test seam): the leader announces "$hold.reached" and waits for "$hold"
    # before publishing its pid, which makes that window deterministic.
    local runner='hold="${AQ_PGROUP_TEST_HOLD:-}"; if [[ -n "$hold" ]]; then : > "$hold.reached"; for _ in $(seq 1 600); do [[ -e "$hold" ]] && break; sleep 0.05; done; fi; [[ -e "$3" ]] && { rm -f "$3"; exit 143; }; printf %s "$$" > "$1"; [[ -e "$3" ]] && { rm -f "$1" "$3"; exit 143; }; rcf="$2"; shift 3; "$@"; rc=$?; printf %s "$rc" > "$rcf"; exit "$rc"'
    if [[ -n "$_PGROUP_NESTED" ]]; then
        bash -c "$runner" _ "$_PGROUP_PIDF" "$_PGROUP_RCF" "$_PGROUP_CANCELF" "$@"
    else
        # Leader pid == pgid. The leader is a plain bash (not exec) so it can record CMD's exit code.
        AQ_PGROUP_LEADER=1 setsid bash -c "$runner" _ "$_PGROUP_PIDF" "$_PGROUP_RCF" "$_PGROUP_CANCELF" "$@"
    fi
}

_pgroup_tree() {
    local c
    printf '%s\n' "$1"
    for c in $(ps -o pid= --ppid "$1" 2>/dev/null); do _pgroup_tree "$c"; done
}

pgroup_kill() {
    local pg i p
    [[ -n "$_PGROUP_PIDF" && -f "$_PGROUP_PIDF" ]] || return 0
    : > "$_PGROUP_CANCELF"  # before reading the pid: see pgroup_launch
    pg="$(<"$_PGROUP_PIDF")"
    [[ "$pg" =~ ^[0-9]+$ ]] || return 0
    if [[ -n "$_PGROUP_NESTED" ]]; then
        # Signal the tree once and return: the outermost leader owns the grace period and the SIGKILL
        # escalation (it kills the whole group), so waiting here would only double the stop time.
        for p in $(_pgroup_tree "$pg"); do kill -TERM "$p" 2>/dev/null || true; done
        return 0
    fi
    kill -TERM -- "-$pg" 2>/dev/null || return 0
    for i in 1 2 3 4 5 6 7 8 9 10; do
        kill -0 -- "-$pg" 2>/dev/null || return 0
        sleep 0.2
    done
    kill -KILL -- "-$pg" 2>/dev/null || true
}

# Block until the provider (the group leader's command) has recorded its exit code, or the leader is
# gone without one. Callers that pipe the provider through tee must not wait on tee itself: a helper
# that keeps the pipe open would hold tee, and the group release that kills the helper, forever.
pgroup_wait_provider() {
    local pg
    while [[ ! -s "$_PGROUP_RCF" ]]; do
        pg=""
        [[ -s "$_PGROUP_PIDF" ]] && pg="$(<"$_PGROUP_PIDF")"
        if [[ -n "$pg" ]] && ! kill -0 "$pg" 2>/dev/null; then break; fi
        sleep 0.1
    done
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
