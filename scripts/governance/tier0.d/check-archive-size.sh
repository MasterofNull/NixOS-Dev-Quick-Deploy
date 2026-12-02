#!/usr/bin/env bash
# tier0.d: block oversized staged files under .agent/archive/ or .agents/archive/ (S8).
# Prevents large untracked dumps from entering tracked repo archives.
# Env override: AQ_ARCHIVE_MAX_FILE_BYTES (default: 5242880 = 5 MiB).

set -euo pipefail

MAX_BYTES="${AQ_ARCHIVE_MAX_FILE_BYTES:-5242880}"
if ! [[ "${MAX_BYTES}" =~ ^[0-9]+$ ]] || [[ "${MAX_BYTES}" -le 0 ]]; then
  echo "[tier0.d/check-archive-size] FAIL: AQ_ARCHIVE_MAX_FILE_BYTES must be a positive integer, got '${MAX_BYTES}'" >&2
  exit 1
fi

REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "${REPO_ROOT}"

violations=()
checked=0

while IFS= read -r -d '' f; do
  [[ -z "${f}" ]] && continue
  if [[ "${f}" != .agent/archive/* && "${f}" != .agents/archive/* ]]; then
    continue
  fi
  checked=$((checked + 1))
  size="$(git cat-file -s ":${f}" 2>/dev/null || echo 0)"
  if [[ "${size}" =~ ^[0-9]+$ ]] && [[ "${size}" -gt "${MAX_BYTES}" ]]; then
    violations+=("${f} (${size} bytes > ${MAX_BYTES} bytes)")
  fi
done < <(git diff --cached --name-only -z --diff-filter=ACMR 2>/dev/null || true)

if [[ ${#violations[@]} -gt 0 ]]; then
  echo "[tier0.d/check-archive-size] FAIL: ${#violations[@]} staged archive file(s) exceed ${MAX_BYTES} bytes:" >&2
  for v in "${violations[@]}"; do
    echo "  - ${v}" >&2
  done
  echo "  Use scripts/ai/aq-archive for large untracked work state instead of committing dumps to tracked archives." >&2
  exit 1
fi

echo "[tier0.d/check-archive-size] PASS: ${checked} staged archive file(s) within ${MAX_BYTES} bytes"
exit 0
