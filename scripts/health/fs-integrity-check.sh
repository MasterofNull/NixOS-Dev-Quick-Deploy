#!/usr/bin/env bash
# Detect filesystem integrity failure signatures from journal logs.
set -euo pipefail

info() {
  printf '[fs-integrity-check] %s\n' "$*"
}

# status= codes are only meaningful on fsck-unit lines: a bare status=4 matched
# the "401" in unrelated HTTP log lines and status=1/FAILURE matched any unit.
pattern='Failed to start File System Check on|Dependency failed for /sysroot|You are in emergency mode|systemd-fsck.*failed|(systemd-fsck|fsck@|fsck-root|File System Check).*status=(1/FAILURE|4([^0-9]|$))|EXT4-fs error|has unrepaired errors, please fix them manually|mounting fs with errors, running e2fsck is recommended|error count since last fsck'
pattern="${FS_INTEGRITY_PATTERN:-$pattern}"

# Stream every log source through grep; never hold journal text in a shell
# variable. Four whole-boot journals expanded into one bash string made bash
# SEGV (remove_quoted_nulls) at ~6 GB RSS on a ~2 GB journal.
# awk drains all input (so journalctl never gets SIGPIPE under pipefail), prints
# the match count and keeps the first 5 matching lines per stream (truncated);
# the report then applies one global dedupe + 5-line cap across all streams.
raw_file="$(mktemp)"
match_file="$(mktemp)"
trap 'rm -f "$raw_file" "$match_file"' EXIT
count_matches() {
  { grep -Ei -- "$pattern" || true; } | awk -v out="$raw_file" '
    NR <= 5 { print substr($0, 1, 200) >> out }
    END { print NR + 0 }'
}

matches=0
if [[ -n "${FS_INTEGRITY_LOG_TEXT:-}" ]]; then
  matches="$(count_matches <<<"${FS_INTEGRITY_LOG_TEXT}")"
elif [[ -n "${FS_INTEGRITY_LOG_FILE:-}" && -f "${FS_INTEGRITY_LOG_FILE}" ]]; then
  matches="$(count_matches <"${FS_INTEGRITY_LOG_FILE}")"
else
  for jargs in "-b" "-k -b" "-b -1" "-k -b -1"; do
    # shellcheck disable=SC2086 # intentional word splitting of fixed flag sets
    n="$({ journalctl $jargs --no-pager 2>/dev/null || true; } | count_matches)"
    matches=$((matches + n))
  done
fi

if ((matches > 0)); then
  awk '!seen[$0]++ && ++kept <= 5' "$raw_file" >"$match_file"
  root_src="${ROOT_SOURCE_OVERRIDE:-$(findmnt -no SOURCE / 2>/dev/null || true)}"
  root_real="${ROOT_REAL_OVERRIDE:-$(readlink -f "$root_src" 2>/dev/null || true)}"
  root_uuid="${ROOT_UUID_OVERRIDE:-}"
  if [[ -z "$root_real" ]]; then
    root_real="$root_src"
  fi
  if [[ -z "$root_uuid" && -n "$root_real" && -b "$root_real" ]]; then
    root_uuid="$(blkid -s UUID -o value "$root_real" 2>/dev/null || true)"
    if [[ -z "$root_uuid" ]]; then
      root_uuid="$(lsblk -no UUID "$root_real" 2>/dev/null | head -n1 || true)"
    fi
  fi

  info "CRITICAL: filesystem integrity signatures detected."
  while IFS= read -r line; do
    info "matched: $line"
  done <"$match_file"
  if [[ -n "$root_uuid" ]]; then
    info "Recommended offline repair: e2fsck -f /dev/disk/by-uuid/$root_uuid"
  else
    info "Recommended offline repair: e2fsck -f <root-device>"
  fi
  exit 2
fi

info "No filesystem integrity failure signatures detected in current/previous boot logs."
