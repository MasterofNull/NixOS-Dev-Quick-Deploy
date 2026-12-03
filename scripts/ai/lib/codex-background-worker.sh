#!/usr/bin/env bash
# Fixed background worker for delegate-to-codex. Every dynamic value is argv data and
# is never re-parsed by a shell; launch/run errors land in the task output file.
#   codex-background-worker.sh OUTPUT AUDIT_HELPER COORD_URL REGISTRY ID MODE PROMPT \
#       SCRIPT_PATH WT_PATH WT_BRANCH CD_DIR -- CMD...
set -uo pipefail

output_file="$1"; audit_helper="$2"; coord_url="$3"; registry="$4"; task_id="$5"
mode="$6"; prompt="$7"; script_path="$8"; wt_path="$9"; wt_branch="${10}"; cd_dir="${11}"
shift 11
[[ "${1:-}" == "--" ]] && shift

lib_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# shellcheck disable=SC1091
source "$lib_dir/pgroup.sh"
start_ms="$(date +%s%3N 2>/dev/null || echo 0)"
# CLI chain in its own process group: a TERM to this worker kills the group, never orphans children.
unset AQ_PGROUP_LEADER  # a detached worker is an outermost group leader (it owns the SIGKILL escalation)
pgroup_init
# Cancellation kills the group and then falls through to the normal finalization (quota capture,
# handback of the isolated worktree, registry status) with exit status 143: exiting here would
# leave an isolated task "running" with its partial edits stranded in the worktree.
cancelled=0
trap 'cancelled=1; pgroup_kill' TERM INT HUP
# A signal before launch finds no pid to kill; check `cancelled` around the launch so it is never dropped.
if [[ "$cancelled" -eq 0 ]]; then
    pgroup_launch bash -c 'cd "$1" && shift && "$@"' _ "$cd_dir" "$@" >> "$output_file" 2>&1
fi
if [[ "$cancelled" -eq 0 ]]; then
    pgroup_wait_provider
else
    pgroup_kill
    pgroup_wait_provider 2>/dev/null || true
fi
exit_code="$(pgroup_rc)"
[[ "$cancelled" -eq 0 ]] || exit_code=143
pgroup_release
end_ms="$(date +%s%3N 2>/dev/null || echo 0)"
latency_ms=$(( end_ms - start_ms ))
prompt_brief="${prompt:0:100}"

python3 "$lib_dir/registry-update.py" model-codex "$registry" "$task_id" "$output_file" "${AQ_CODEX_MODEL_FLAG:-}" \
    || echo "[codex-background-worker] model record failed for $task_id" >> "$output_file"
"$script_path" --internal-quota-capture "$output_file" >/dev/null 2>&1 || true
handback_rc=0
"$script_path" --internal-worktree-handback "$task_id" "$wt_path" "$wt_branch" >/dev/null 2>&1 || handback_rc=$?
if [[ "$handback_rc" -ne 0 ]]; then
    exit "$handback_rc"
fi

if [[ "$exit_code" -eq 0 ]]; then
    status="done"
    bash "$audit_helper" "$coord_url" task_completed codex success "$latency_ms" "$task_id" \
        "completed: $prompt_brief" "$mode" "$prompt" "$output_file" || true
else
    status="failed"
    bash "$audit_helper" "$coord_url" error_resolution codex error "$latency_ms" "$task_id" \
        "failed exit=$exit_code: $prompt_brief" "$mode" "$prompt" "$output_file" || true
fi

python3 "$lib_dir/registry-update.py" set "$registry" "$task_id" status "$status" \
    || echo "[codex-background-worker] registry update failed for $task_id" >> "$output_file"

exit "$exit_code"
