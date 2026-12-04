#!/usr/bin/env bash
# verify_backup must pass on a large valid gzip'd dump (decoder drained to EOF; no SIGPIPE under
# pipefail) and fail on a corrupt gzip and on a valid gzip with no SQL marker.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SRC="${BACKUP_SCRIPT:-$ROOT/scripts/data/backup-postgresql.sh}"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
log() { :; }
error() { :; }
update_metrics() { :; }
# shellcheck disable=SC2034 # read by the eval-extracted decompress_and_decrypt
ENCRYPTION_KEY=""
eval "$(sed -n '/^decompress_and_decrypt() {/,/^}/p' "$SRC")"
eval "$(sed -n '/^verify_backup() {/,/^}/p' "$SRC")"

awk 'BEGIN { srand(7); print "-- PostgreSQL database dump"; for (i = 0; i < 400000; i++) printf "INSERT INTO t VALUES (%d,%d,%d);\n", i, rand() * 1e9, rand() * 1e9 }' | gzip -c > "$TMP/large.sql.gz"
[[ "$(stat -c %s "$TMP/large.sql.gz")" -ge 1000000 ]] || { echo "FAIL: fixture too small" >&2; exit 1; }
verify_backup "$TMP/large.sql.gz" || { echo "FAIL: large valid gzip dump must verify" >&2; exit 1; }

# corrupt: valid head (marker present) but damaged tail -> decoder exits non-zero
head -c 600000 "$TMP/large.sql.gz" > "$TMP/corrupt.sql.gz"
if verify_backup "$TMP/corrupt.sql.gz" 2>/dev/null; then echo "FAIL: truncated gzip must fail verification" >&2; exit 1; fi

# valid gzip, no SQL marker
awk 'BEGIN { for (i = 0; i < 1000; i++) print "just text", i }' | gzip -c > "$TMP/nosql.sql.gz"
if verify_backup "$TMP/nosql.sql.gz"; then echo "FAIL: non-SQL content must fail verification" >&2; exit 1; fi
echo "PASS: backup-postgresql verify_backup drains the decoder and checks its status"
