#!/usr/bin/env bash
# Run a gemini CLI command; when the default/Argon model reports quota exhaustion,
# retry exactly once on gemini-4-hydrogen. Never retries on any other error, and
# never when the caller pinned a non-Argon model.
#   gemini-quota-fallback.sh CMD... [--model M]
# Env: GEMINI_FALLBACK_MODEL (default: model-coordinator tiers.google.gemini_lane.fallback).
set -uo pipefail

# shellcheck disable=SC1091
source "$(dirname "${BASH_SOURCE[0]}")/gemini-model-guard.sh"
fallback="${GEMINI_FALLBACK_MODEL:-$(gemini_lane_cfg fallback)}"
fallback="${fallback:-gemini-4-hydrogen}"
gemini_model_guard "$fallback" || exit 2
# shellcheck disable=SC1091
source "$(dirname "${BASH_SOURCE[0]}")/pgroup.sh"
cmd=("$@")

model=""
for ((i = 0; i < ${#cmd[@]}; i++)); do
    [[ "${cmd[i]}" == "--model" ]] && model="${cmd[i+1]:-}"
done

tmp="$(mktemp)"
pgroup_init
trap 'pgroup_kill; rm -f "$tmp"' EXIT

# Each attempt runs in its own process group so a TERM to this script also reaps the CLI's helpers.
run_attempt() { pgroup_launch "$@" > "$tmp" 2>&1 & wait $! || true; return "$(pgroup_rc)"; }

# Buffer attempt 1: its quota error must not reach the caller's output when a retry follows,
# otherwise two quota errors together look like "meaningful content" to the caller.
run_attempt "${cmd[@]}"
rc=$?
if [[ "$rc" -eq 0 ]]; then cat "$tmp"; exit 0; fi

# Only the default (Argon via CLI settings) or an explicit Argon model falls back.
case "${model,,}" in
    ""|gemini-4-argon*|"gemini 4 argon"*) ;;
    *) cat "$tmp"; exit "$rc" ;;
esac
grep -qE 'Individual quota reached|RESOURCE_EXHAUSTED' "$tmp" || { cat "$tmp"; exit "$rc"; }

echo "[gemini-fallback] quota exhausted on ${model:-default (Argon)}; retrying once with ${fallback}" >&2
retry=()
skip=0
for ((i = 0; i < ${#cmd[@]}; i++)); do
    if [[ "$skip" -eq 1 ]]; then skip=0; continue; fi
    if [[ "${cmd[i]}" == "--model" ]]; then skip=1; continue; fi
    retry+=("${cmd[i]}")
done
retry+=("--model" "$fallback")

run_attempt "${retry[@]}"
rc2=$?
if [[ "$rc2" -eq 0 ]]; then cat "$tmp"; exit 0; fi
if grep -qE 'Individual quota reached|RESOURCE_EXHAUSTED' "$tmp"; then
    # Exhausted lane: emit only the marker (both attempts' error text is dropped) and always exit non-zero.
    echo "GEMINI_LANE_UNAVAILABLE: Argon and ${fallback} both quota-exhausted"
    exit "${rc2:-1}"
fi
cat "$tmp"
exit "$rc2"
