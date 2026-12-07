#!/usr/bin/env bash
set -euo pipefail

# Phase 11.3 — Model Weight Integrity and Provenance
# Verifies GGUF model files for:
# 1. Pickle magic bytes in first 4KB (malicious model detection)
# 2. Records HuggingFace provenance metadata
#
# Usage: scripts/testing/verify-model-safety.sh [--provenance-dir PATH] <model.gguf>
#
# Exit codes:
#   0 — Model passed all safety checks
#   1 — Safety check failed (pickle detected or invalid GGUF)
#   2 — Usage/configuration error

PROVENANCE_DIR="${AI_MODEL_PROVENANCE_DIR:-${HOME}/.local/share/nixos-ai-stack/models}"
HF_API_BASE="https://huggingface.co/api"

usage() {
  cat <<'EOF'
Usage: scripts/testing/verify-model-safety.sh [--provenance-dir PATH] <model.gguf>

Phase 11.3 — Model Weight Integrity and Provenance verification.

Options:
  --provenance-dir PATH   Directory to store provenance.json (default: ~/.local/share/nixos-ai-stack/models)
  --published-path PATH  Record the installed path when verifying a staged file
  --hf-repo REPO          HuggingFace repo (org/name) for provenance recording
  --hf-commit HASH        HuggingFace commit hash for provenance recording
  -h, --help              Show this help message

Safety checks performed:
  1. GGUF magic bytes verification (first 4 bytes must be "GGUF")
  2. Pickle magic byte scan (first 4KB must not contain \\x80\\x04 or \\x80\\x05)
  3. Optional: Record HuggingFace provenance metadata

Exit codes:
  0 — Model passed all safety checks
  1 — Safety check failed (pickle detected, invalid GGUF, or malformed file)
  2 — Usage/configuration error
EOF
}

# Parse arguments
HF_REPO=""
HF_COMMIT=""
MODEL_PATH=""
PUBLISHED_PATH=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --provenance-dir)
      PROVENANCE_DIR="${2:?missing value for --provenance-dir}"
      shift 2
      ;;
    --published-path)
      PUBLISHED_PATH="${2:?missing value for --published-path}"
      shift 2
      ;;
    --hf-repo)
      HF_REPO="${2:?missing value for --hf-repo}"
      shift 2
      ;;
    --hf-commit)
      HF_COMMIT="${2:?missing value for --hf-commit}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    -*)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
    *)
      if [[ -z "${MODEL_PATH}" ]]; then
        MODEL_PATH="$1"
      else
        echo "Unexpected argument: $1" >&2
        usage >&2
        exit 2
      fi
      shift
      ;;
  esac
done

if [[ -z "${MODEL_PATH}" ]]; then
  echo "Error: Model path required" >&2
  usage >&2
  exit 2
fi

if [[ ! -f "${MODEL_PATH}" ]]; then
  echo -e "Error: Model file not found: ${MODEL_PATH}" >&2
  exit 2
fi

# Ensure provenance directory exists
mkdir -p "${PROVENANCE_DIR}"

# ── Safety Check 1: GGUF magic bytes ────────────────────────────────────────
# GGUF files start with the 4-byte ASCII magic "GGUF" (hex: 47 47 55 46).
# Use od instead of xxd so this works in minimal systemd service environments.
gguf_magic="$(od -An -tx1 -N4 "${MODEL_PATH}" 2>/dev/null | tr -d ' \n' || echo "")"
if [[ "${gguf_magic}" != "47475546" ]]; then
  echo -e "ERROR: Invalid GGUF magic bytes. Expected 47475546 (GGUF), got: ${gguf_magic}" >&2
  echo -e "This file may not be a valid GGUF model." >&2
  exit 1
fi
echo -e "✓ GGUF magic bytes verified"

# ── Safety Check 2: Pickle magic byte scan ───────────────────────────────────
# Python pickle protocol 4-5 use \\x80\\x04 or \\x80\\x05 as the first two bytes.
# Malicious models could embed pickle payloads in metadata sections.
# We scan the first 4KB for these patterns.
# Keep byte boundaries (space-delimited) so "18 00 41" cannot spell "8004" across two bytes.
first_4kb=" $(od -An -tx1 -N4096 "${MODEL_PATH}" 2>/dev/null | tr -s ' \n' '  ' || echo "") "

# Check for pickle protocol 4 (\\x80\\x04 = 8004 in hex)
if echo "${first_4kb}" | grep -q " 80 04 "; then
  printf '%s\n' "ERROR: Pickle protocol 4 magic bytes (\\x80\\x04) detected in first 4KB" >&2
  echo "GGUF files should NOT contain pickle data. This model may be malicious." >&2
  exit 1
fi

# Check for pickle protocol 5 (\\x80\\x05 = 8005 in hex)
if echo "${first_4kb}" | grep -q " 80 05 "; then
  printf '%s\n' "ERROR: Pickle protocol 5 magic bytes (\\x80\\x05) detected in first 4KB" >&2
  echo "GGUF files should NOT contain pickle data. This model may be malicious." >&2
  exit 1
fi
echo -e "✓ No pickle magic bytes detected in first 4KB"

# ── Safety Check 3: Basic file integrity ─────────────────────────────────────
file_size="$(stat -c%s "${MODEL_PATH}" 2>/dev/null || echo "0")"
if [[ "${file_size}" -lt 1048576 ]]; then
  echo -e "ERROR: Model file suspiciously small (${file_size} bytes). Expected >= 1MB for valid GGUF." >&2
  exit 1
fi
echo -e "✓ File size reasonable (${file_size} bytes)"

# ── Provenance Recording (Phase 11.3.1) ──────────────────────────────────────
# If HF_REPO is provided, record provenance metadata
published_path="${PUBLISHED_PATH:-${MODEL_PATH}}"
model_basename="$(basename -- "${published_path}")"
model_id="${model_basename%.gguf}"
provenance_file="${PROVENANCE_DIR}/provenance.json"

# Compute SHA256 of the model file without awk dependency (unit PATH-safe).
read -r model_sha256 _ < <(sha256sum "${MODEL_PATH}")

# If HF_REPO and HF_COMMIT are provided, use them; otherwise try to fetch from HF API
hf_commit_to_record="${HF_COMMIT}"
hf_repo_to_record="${HF_REPO}"

if [[ -n "${HF_REPO}" && -n "${HF_COMMIT}" ]]; then
  echo -e "✓ Recording provenance with provided HF commit: ${HF_COMMIT}"
elif [[ -n "${HF_REPO}" ]]; then
  # Try to fetch latest commit from HF API
  echo -e "Fetching latest commit from HuggingFace API for ${HF_REPO}..."
  hf_api_json="$(curl -sf --connect-timeout 10 --max-time 30 "${HF_API_BASE}/models/${HF_REPO}/revision/main" 2>/dev/null || echo "")"
  hf_commit_to_record="$(
    printf '%s' "${hf_api_json}" \
      | sed -n 's/.*"oid"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' \
      | head -n 1
  )"
  if [[ -z "${hf_commit_to_record}" ]]; then
    echo -e "Warning: Could not fetch commit hash from HuggingFace API for ${HF_REPO}" >&2
    hf_commit_to_record="unknown"
  else
    echo -e "✓ Fetched HF commit: ${hf_commit_to_record}"
  fi
else
  echo -e "Note: No HuggingFace repo provided. Recording provenance without HF metadata." >&2
  hf_repo_to_record="unknown"
  hf_commit_to_record="unknown"
fi

# Create or update provenance file
timestamp="$(date -Iseconds)"

# JSON escape helper (avoid jq/python dependency in unit runtime).
json_escape() {
  printf '%s' "$1" \
    | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e ':a;N;$!ba;s/\n/\\n/g'
}

model_id_json="$(json_escape "${model_id}")"
model_path_json="$(json_escape "${published_path}")"
model_sha256_json="$(json_escape "${model_sha256}")"
hf_repo_json="$(json_escape "${hf_repo_to_record}")"
hf_commit_json="$(json_escape "${hf_commit_to_record}")"
timestamp_json="$(json_escape "${timestamp}")"

provenance_tmp="$(mktemp "${PROVENANCE_DIR}/.provenance-XXXXXX")"
trap 'rm -f "${provenance_tmp}"' EXIT
cat > "${provenance_tmp}" <<EOF
{
  "model": "${model_id_json}",
  "model_path": "${model_path_json}",
  "sha256": "${model_sha256_json}",
  "huggingface": {
    "repo": "${hf_repo_json}",
    "commit": "${hf_commit_json}"
  },
  "downloaded_at": "${timestamp_json}",
  "safety_check": {
    "status": "passed",
    "checked_at": "${timestamp_json}",
    "checks_performed": [
      "gguf_magic_bytes",
      "pickle_scan_first_4kb",
      "file_size_minimum"
    ]
  }
}
EOF
mv -fT -- "${provenance_tmp}" "${provenance_file}"
trap - EXIT

echo -e "✓ Provenance recorded: ${provenance_file}"
echo ""
echo -e "Model safety verification PASSED"
echo -e "  Model: ${model_id}"
echo -e "  SHA256: ${model_sha256}"
echo -e "  HF Repo: ${hf_repo_to_record}"
echo -e "  HF Commit: ${hf_commit_to_record}"

exit 0
