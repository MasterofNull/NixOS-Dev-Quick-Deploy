#!/usr/bin/env bash
# Regression: merge-claude-enabled-plugins.sh sets only .enabledPlugins keys,
# preserves unrelated keys, and never overwrites a malformed file.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
MERGE="$ROOT/scripts/deploy/merge-claude-enabled-plugins.sh"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

# 1. unrelated keys + undeclared plugin keys preserved; declared keys set
cat >"$work/s.json" <<'EOF'
{"model":"opus","hooks":{"X":[1]},"enabledPlugins":{"user-added@m":true,"gopls-lsp@m":false}}
EOF
"$MERGE" "$work/s.json" '{"gopls-lsp@m":true,"swift-lsp@m":false}'
jq -e '.model=="opus" and .hooks.X==[1] and .enabledPlugins["user-added@m"]==true
       and .enabledPlugins["gopls-lsp@m"]==true and .enabledPlugins["swift-lsp@m"]==false' "$work/s.json" >/dev/null \
  || fail "merge did not preserve unrelated keys / set declared keys: $(jq -c . "$work/s.json")"

# 2. no enabledPlugins yet
printf '{"a":1}\n' >"$work/t.json"
"$MERGE" "$work/t.json" '{"p@m":true}'
jq -e '.a==1 and .enabledPlugins["p@m"]==true' "$work/t.json" >/dev/null || fail "case 2"

# 3. malformed file untouched, non-zero exit
printf '{"a":1,' >"$work/bad.json"
before="$(md5sum <"$work/bad.json")"
if "$MERGE" "$work/bad.json" '{"p@m":true}' 2>/dev/null; then fail "malformed file must exit non-zero"; fi
[ "$before" = "$(md5sum <"$work/bad.json")" ] || fail "malformed file was modified"

# 4. missing file created
"$MERGE" "$work/new/settings.json" '{"p@m":true}'
jq -e '.enabledPlugins["p@m"]==true' "$work/new/settings.json" >/dev/null || fail "case 4"

echo "PASS: merge-claude-enabled-plugins (preserves unrelated keys, refuses malformed)"
