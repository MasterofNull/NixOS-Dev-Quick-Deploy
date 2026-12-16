#!/usr/bin/env bash
#
# Sync NixOS-Dev-Quick-Deploy documentation into the AIDB (AI-Optimizer) catalog.
#
# Usage:
#   ./scripts/data/sync-docs-to-ai.sh [--docs DIR] [--project NAME]
#
# Environment variables:
#   AIDB_BASE_URL   - Base URL for the AIDB MCP API (default: from config/service-endpoints.sh)
#   DOCS_DIR        - Documentation directory to sync (default: ./docs)
#   PROJECT_NAME    - Logical project name within AIDB (default: NixOS-Dev-Quick-Deploy)
#

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# service-endpoints.sh is the SSOT for AIDB_URL; keep a caller-supplied AIDB_BASE_URL across the sourcing.
_caller_aidb_base_url="${AIDB_BASE_URL:-}"
# shellcheck source=../../config/service-endpoints.sh
source "${REPO_ROOT}/config/service-endpoints.sh"
AIDB_BASE_URL="${_caller_aidb_base_url:-${AIDB_URL}}"
API_KEY_FILE_OVERRIDE=""
DOCS_DIR="${DOCS_DIR:-${REPO_ROOT}/docs}"
PROJECT_NAME="${PROJECT_NAME:-${AIDB_PROJECT_NAME:-NixOS-Dev-Quick-Deploy}}"
AIDB_API_KEY_FILE="${AIDB_API_KEY_FILE:-/run/secrets/aidb_api_key}"
# The stored AIDB credential is bound to the configured AIDB origin (AIDB_URL). It is resolved after
# option parsing, once the target origin is known, and is never sent to any other origin.
# shellcheck source=../ai/lib/origin-bind.sh
source "${REPO_ROOT}/scripts/ai/lib/origin-bind.sh"

usage() {
    cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Options:
  --docs DIR        Documentation directory to import (default: ${DOCS_DIR})
  --project NAME    Project name recorded in AIDB (default: ${PROJECT_NAME})
  --api-key-file F  Explicit credential file; required to authenticate to an AIDB origin other than
                    the configured one (the stored key is never sent elsewhere)
  -h, --help        Show this message

Environment variables:
  AIDB_BASE_URL   Override the MCP API endpoint
  AIDB_API_KEY_FILE Path to AIDB API key file (default: /run/secrets/aidb_api_key)
  DOCS_DIR        Default documentation directory
  PROJECT_NAME    Default project name
EOF
}

log_info()    { printf '[INFO] %s\n' "$*"; }
log_warning() { printf '[WARN] %s\n' "$*" >&2; }
log_error()   { printf '[ERROR] %s\n' "$*" >&2; }

while [[ $# -gt 0 ]]; do
    case "$1" in
        --docs)
            DOCS_DIR="$2"
            shift 2
            ;;
        --project)
            PROJECT_NAME="$2"
            shift 2
            ;;
        --api-key-file)
            API_KEY_FILE_OVERRIDE="$2"
            shift 2
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            log_error "Unknown option: $1"
            usage
            exit 1
            ;;
    esac
done

if ! command -v jq >/dev/null 2>&1; then
    log_error "jq is required for JSON encoding"
    exit 1
fi

if ! command -v curl >/dev/null 2>&1; then
    log_error "curl is required to communicate with AIDB"
    exit 1
fi

if [[ ! -d "$DOCS_DIR" ]]; then
    log_error "Documentation directory not found: $DOCS_DIR"
    exit 1
fi

_stored_key="${AIDB_API_KEY:-}"
AIDB_API_KEY=""
if [[ -n "$API_KEY_FILE_OVERRIDE" || -n "${AIDB_API_KEY_OVERRIDE:-}" ]]; then
    # Explicit caller-supplied credential: sent to the named origin.
    if [[ -n "$API_KEY_FILE_OVERRIDE" ]]; then
        [[ -r "$API_KEY_FILE_OVERRIDE" ]] || { log_error "--api-key-file not readable"; exit 1; }
        AIDB_API_KEY=$(<"$API_KEY_FILE_OVERRIDE")
    else
        AIDB_API_KEY="$AIDB_API_KEY_OVERRIDE"
    fi
elif [[ "$(_origin "$AIDB_BASE_URL")" == "$(_origin "$AIDB_URL")" ]]; then
    AIDB_API_KEY="$_stored_key"
    if [[ -z "$AIDB_API_KEY" && -f "$AIDB_API_KEY_FILE" ]]; then
        AIDB_API_KEY=$(<"$AIDB_API_KEY_FILE")
    fi
else
    log_warning "Target origin differs from the configured AIDB origin; the stored AIDB key is NOT sent (pass --api-key-file or AIDB_API_KEY_OVERRIDE to authenticate explicitly)"
fi

log_info "Verifying AI-Optimizer availability at ${AIDB_BASE_URL}"
# Healthy means a 2xx status: with --max-redirs 0 and no -L, curl -f would also accept a 3xx.
health_code=$(curl --disable -s --max-time 5 --max-redirs 0 -o /dev/null -w '%{http_code}' "${AIDB_BASE_URL}/health" 2>/dev/null) || health_code=""
if [[ ! "$health_code" =~ ^2[0-9][0-9]$ ]]; then
    log_error "Unable to reach AI-Optimizer at ${AIDB_BASE_URL}/health (HTTP ${health_code:-000}; a healthy endpoint answers 2xx)"
    exit 1
fi

log_info "Syncing markdown files from ${DOCS_DIR} (project: ${PROJECT_NAME})"
synced=0
skipped=0
failed=0
# AIDB rejects content over 51,200 characters (validate_document) and has no chunked-import
# endpoint, so larger documents are skipped and counted, never truncated.
MAX_DOC_CHARS=51200

# Credentials and bulk data stay out of argv: headers go through a 0600 file (curl -H @file),
# request bodies through files (jq --rawfile, curl --data-binary @file).
work_dir="$(mktemp -d)"
trap 'rm -rf -- "$work_dir"' EXIT
header_file="${work_dir}/headers"
payload_file="${work_dir}/payload.json"
response_file="${work_dir}/response.json"
( umask 077; : > "$header_file" )
printf 'Content-Type: application/json\n' >> "$header_file"
if [[ -n "$AIDB_API_KEY" ]]; then
    if [[ "$AIDB_API_KEY" == *$'\n'* || "$AIDB_API_KEY" == *$'\r'* ]]; then
        log_error "API key contains a line break; refusing to send it"
        exit 1
    fi
    printf 'Authorization: Bearer %s\n' "$AIDB_API_KEY" >> "$header_file"
fi

# Collect the file list first: find inside a process substitution would hide its failures
# (unreadable directories, a vanished DOCS_DIR) and the sync would report success on a partial list.
list_file="${work_dir}/docs.list"
find_err="${work_dir}/find.err"
find_rc=0
find "$DOCS_DIR" -type f -name '*.md' -print0 > "$list_file" 2> "$find_err" || find_rc=$?
if [[ "$find_rc" -ne 0 ]]; then
    log_error "Listing ${DOCS_DIR} failed (find exit ${find_rc}): $(head -c 300 "$find_err" | tr '\n' ' ')"
    exit 1
fi

while IFS= read -r -d '' doc_file; do
    relative_path="${doc_file#${DOCS_DIR}/}"

    char_count=$(jq -Rs 'length' < "$doc_file")
    if (( char_count > MAX_DOC_CHARS )); then
        log_warning "Skipped ${relative_path}: too large (${char_count} characters; AIDB limit ${MAX_DOC_CHARS}, no chunked import)"
        ((skipped++)) || true
        continue
    fi

    checksum=$(sha256sum "$doc_file" | awk '{print $1}')

    jq -n \
        --arg project "$PROJECT_NAME" \
        --arg relpath "$relative_path" \
        --arg title "$(basename "$doc_file" .md)" \
        --arg checksum "$checksum" \
        --rawfile content "$doc_file" \
        '{
            project: $project,
            relative_path: $relpath,
            title: $title,
            content_type: "text/markdown",
            checksum: $checksum,
            content: $content
        }' > "$payload_file"

    # --disable (must be first) ignores ~/.curlrc, which could otherwise enable redirects and
    # send the credential or document to another host. No -f and no -L: the status is judged
    # here. A transfer error after a 2xx status line (dropped connection) still fails.
    curl_rc=0
    http_code=$(curl --disable -sS --max-time 10 --connect-timeout 3 --max-redirs 0 \
        -X POST "${AIDB_BASE_URL}/documents" \
        -H "@${header_file}" \
        --data-binary "@${payload_file}" \
        -o "$response_file" -w '%{http_code}') || curl_rc=$?

    if [[ "$curl_rc" -ne 0 || ! "$http_code" =~ ^2[0-9][0-9]$ ]]; then
        log_warning "Upload failed for ${relative_path} (HTTP ${http_code:-000}, curl exit ${curl_rc})"
        ((failed++)) || true
        continue
    fi

    status=$(jq -r '.status // .message // "ok"' "$response_file" 2>/dev/null || echo "ok")
    log_info "Imported ${relative_path} (${status})"
    ((synced++)) || true
done < "$list_file"

log_info "Documentation sync complete: ${synced} files processed, ${skipped} skipped (too large), ${failed} failed."
if [[ "$failed" -gt 0 ]]; then
    log_error "${failed} document upload(s) failed"
    exit 1
fi
