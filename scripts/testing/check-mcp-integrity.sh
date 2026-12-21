#!/usr/bin/env bash
# Phase 12.4.2 — MCP server source file integrity check.
# Compares current sha256 hashes of all .py files under MCP_SERVER_DIR
# against a stored baseline. Writes a JSON alert if any file changed.
# Run hourly via systemd timer (see nix/modules/services/mcp-servers.nix).
set -euo pipefail

MCP_SERVER_DIR="${MCP_SERVER_DIR:-}"
if [[ -z "$MCP_SERVER_DIR" ]]; then
  # Try to locate the repo relative to this script
  MCP_SERVER_DIR="$(cd "$(dirname "$0")/../.." && pwd)/ai-stack/mcp-servers"
fi

BASELINE_FILE="${MCP_INTEGRITY_BASELINE:-/var/lib/nixos-ai-stack/mcp-source-baseline.sha256}"
ALERT_DIR="${MCP_INTEGRITY_ALERT_DIR:-/var/lib/nixos-ai-stack/alerts}"

if [[ ! -f "$BASELINE_FILE" ]]; then
  # No baseline means nothing was verified. Fail loudly (never exit 0) and never
  # auto-create it here: that would bless whatever is currently installed.
  mkdir -p "$ALERT_DIR" 2>/dev/null || true
  alert_file="$ALERT_DIR/mcp-integrity-baseline-missing.json"
  printf '{"timestamp":"%s","alert":"mcp_integrity_baseline_missing","baseline_file":"%s"}\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$BASELINE_FILE" > "$alert_file" 2>/dev/null || true
  echo "[mcp-integrity] ERROR: no baseline at $BASELINE_FILE - integrity NOT verified (run scripts/security/update-mcp-integrity-baseline.sh as root once)" >&2
  exit 2
fi

changed_files=()
missing_files=()
verified=0
malformed=0

while IFS=" " read -r expected_hash filepath || [[ -n "${expected_hash:-}" ]]; do
  [[ -z "$expected_hash" && -z "${filepath:-}" ]] && continue
  if [[ ! "$expected_hash" =~ ^[0-9a-f]{64}$ || -z "${filepath:-}" ]]; then
    malformed=$((malformed + 1))
    continue
  fi
  if [[ ! -f "$filepath" ]]; then
    missing_files+=("$filepath")
    continue
  fi
  actual_hash=$(sha256sum "$filepath" | cut -d' ' -f1)
  if [[ "$actual_hash" != "$expected_hash" ]]; then
    changed_files+=("$filepath")
  fi
  verified=$((verified + 1))
done < "$BASELINE_FILE"

if [[ "${#changed_files[@]}" -eq 0 && "${#missing_files[@]}" -eq 0 ]]; then
  if [[ "$verified" -eq 0 || "$malformed" -gt 0 ]]; then
    # An empty/malformed baseline verified nothing (or not everything): never a pass.
    mkdir -p "$ALERT_DIR" 2>/dev/null || true
    alert_file="$ALERT_DIR/mcp-integrity-baseline-invalid.json"
    printf '{"timestamp":"%s","alert":"mcp_integrity_baseline_invalid","baseline_file":"%s","verified":%s,"malformed":%s}\n' \
      "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$BASELINE_FILE" "$verified" "$malformed" > "$alert_file" 2>/dev/null || true
    echo "[mcp-integrity] ERROR: baseline $BASELINE_FILE is empty or malformed (verified=$verified malformed=$malformed) - integrity NOT verified (regenerate with scripts/security/update-mcp-integrity-baseline.sh as root)" >&2
    exit 2
  fi
  state_dir="${STATE_DIRECTORY:-${ALERT_DIR%/*}}"
  if [[ -n "$state_dir" && -d "$state_dir" && -w "$state_dir" ]]; then
    printf '{"timestamp":"%s","file_count":%d,"status":"pass"}\n' \
      "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$verified" 2>/dev/null > "$state_dir/last-pass.json" || true
  fi
  echo "[mcp-integrity] PASS — all $verified source files match baseline"
  exit 0
fi

# Write alert
mkdir -p "$ALERT_DIR"
alert_file="$ALERT_DIR/mcp-integrity-$(date +%Y%m%d-%H%M%S).json"
changed_json='[]'
if [[ "${#changed_files[@]}" -gt 0 ]]; then
  changed_json=$(printf '%s\n' "${changed_files[@]}" | jq -R . | jq -s .)
fi
missing_json='[]'
if [[ "${#missing_files[@]}" -gt 0 ]]; then
  missing_json=$(printf '%s\n' "${missing_files[@]}" | jq -R . | jq -s .)
fi
cat > "$alert_file" <<EOF
{
  "timestamp": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "alert": "mcp_source_integrity_violation",
  "changed_files": ${changed_json},
  "missing_files": ${missing_json}
}
EOF

echo "[mcp-integrity] ALERT: ${#changed_files[@]} changed, ${#missing_files[@]} missing — wrote $alert_file" >&2
if command -v notify-send &>/dev/null; then
  notify-send -u critical "AI Stack Integrity Alert" \
    "${#changed_files[@]} MCP source files changed, ${#missing_files[@]} missing"
fi
exit 1
