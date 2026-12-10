#!/usr/bin/env bash
# Shared by delegate-to-claude and claude-background-worker.sh. A provider is started with
# `setsid` (pgid == pid), so every descendant, including ones spawned during shutdown,
# stays in its group and the group is the single unit to stop.

# stop_process_group <pgid> [reap-pid]: TERM the group, poll until empty (5 s grace), KILL,
# poll again. Returns 0 only when the group is verified empty. reap-pid is the group leader
# when it is our child: an unreaped zombie leader would keep `kill -0 -- -pgid` true.
stop_process_group() {
    local pg="${1:-}" reap="${2:-}" i
    [[ "$pg" =~ ^[0-9]+$ && "$pg" -gt 1 ]] || return 0
    _spg_empty() {
        local st
        if [[ -n "$reap" ]]; then
            st="$(sed -n 's/^[0-9]* (.*) \(.\) .*/\1/p' "/proc/$reap/stat" 2>/dev/null || true)"
            [[ "$st" != Z ]] || wait "$reap" 2>/dev/null || true
        fi
        ! kill -0 -- "-$pg" 2>/dev/null
    }
    _spg_empty && return 0
    kill -TERM -- "-$pg" 2>/dev/null || true
    for ((i = 0; i < 50; i++)); do _spg_empty && return 0; sleep 0.1; done
    kill -KILL -- "-$pg" 2>/dev/null || true
    for ((i = 0; i < 50; i++)); do _spg_empty && return 0; sleep 0.1; done
    return 1
}
