#!/usr/bin/env bash
# Merge declared Claude Code plugin states into <settings.json> (.enabledPlugins only).
# Usage: merge-claude-enabled-plugins.sh <settings.json> '<json object of plugin->bool>'
# Preserves every other key (and enabledPlugins keys not declared). A missing file is
# created; a malformed file is NEVER overwritten (exit 1, file untouched).
set -euo pipefail

settings="${1:?settings.json path}"
declared="${2:?declared plugins JSON}"

printf '%s' "$declared" | jq -e 'type == "object"' >/dev/null \
  || { echo "merge-claude-enabled-plugins: declared plugins is not a JSON object" >&2; exit 1; }

if [ -f "$settings" ]; then
  jq -e 'type == "object"' "$settings" >/dev/null 2>&1 \
    || { echo "merge-claude-enabled-plugins: $settings is malformed or not an object; left untouched" >&2; exit 1; }
else
  mkdir -p "$(dirname "$settings")"
  printf '{}\n' >"$settings"
fi

tmp="$(mktemp "${settings}.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
jq --argjson decl "$declared" '.enabledPlugins = ((.enabledPlugins // {}) + $decl)' "$settings" >"$tmp"
chmod --reference="$settings" "$tmp" 2>/dev/null || true
mv "$tmp" "$settings"
trap - EXIT
