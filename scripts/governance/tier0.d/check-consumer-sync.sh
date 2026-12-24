#!/usr/bin/env bash
# check-consumer-sync.sh — Tier 0 consumer/producer sync gate.
# Anti-pattern guarded: a consumer (aq-workspace subcommand, ouros-menu entry, shell.qml)
# calls a CLI that is absent on disk or not packaged/on PATH on the deployed system.
#   1. aq-workspace research|skills|skill-audit|sandbox|hud targets exist and are packaged
#      (ouros-branding.nix "$out/bin/<name>", ai-stack.nix writeShellScriptBin, or scripts/ai/ on sessionPath).
#   2. ouros-menu aq-*/ouros-* tools exist; unguarded unpackaged = FAIL, `command -v` guarded = WARN.
#   3. nix/home/base.nix shell.qml pins telemetryBin via the Nix store path; no bare
#      ouros-quickshell-telemetry invocations inside shell.qml.
# Diagnostics: "File:Line | Rule | Fix". CONSUMER_SYNC_ROOT overrides the repo root (unit tests).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${CONSUMER_SYNC_ROOT:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"
WORKSPACE="scripts/ai/aq-workspace"
MENU="scripts/system/ouros-menu"
BRANDING="nix/modules/core/ouros-branding.nix"
BASE_NIX="nix/home/base.nix"
FAILURES=0

fail() { echo "FAIL: $1 | $2 | $3" >&2; FAILURES=$((FAILURES + 1)); }
warn() { echo "WARN: $1 | $2 | $3" >&2; }

is_packaged() {
    local name="$1" path="${2:-}"
    case "$path" in scripts/ai/*) return 0 ;; esac   # scripts/ai is on home.sessionPath
    grep -Fq "bin/${name}\"" "$ROOT/$BRANDING" 2>/dev/null && return 0
    grep -Eq "writeShellScriptBin \"${name}\"" -r "$ROOT/nix" 2>/dev/null && return 0
    return 1
}

resolve_on_disk() {  # name -> repo-relative path (stdout), non-zero if absent
    local name="$1" d
    for d in scripts/ai scripts/system scripts/security scripts/testing scripts/governance scripts/data; do
        [ -f "$ROOT/$d/$name" ] && { echo "$d/$name"; return 0; }
    done
    return 1
}

[ -f "$ROOT/$WORKSPACE" ] || fail "$WORKSPACE:1" "consumer-missing" "restore $WORKSPACE"
[ -f "$ROOT/$BRANDING" ] || fail "$BRANDING:1" "producer-missing" "restore $BRANDING"

# 1. aq-workspace subcommands -> target scripts
if [ -f "$ROOT/$WORKSPACE" ]; then
    while IFS='|' read -r lineno rel; do
        [ -n "$rel" ] || continue
        name="$(basename "$rel")"
        if [ ! -f "$ROOT/$rel" ]; then
            fail "$WORKSPACE:$lineno" "cli-missing-on-disk: '$rel' invoked by aq-workspace does not exist" \
                 "create $rel or point the subcommand at the real script"
        elif ! is_packaged "$name" "$rel"; then
            fail "$WORKSPACE:$lineno" "cli-not-packaged: '$name' is not installed by $BRANDING and not under scripts/ai (sessionPath)" \
                 "add: install -m 0755 \${../../../$rel} \"\$out/bin/$name\" to $BRANDING"
        fi
    done < <(awk '
        /^  (hud|research|skills|skill-audit|sandbox)(\||\))/ { arm = 1 }
        arm && /exec/ {
            line = $0
            if (match(line, /"\$\{(SCRIPT_DIR|REPO_ROOT)\}\/[^"]+"/)) {
                tok = substr(line, RSTART + 1, RLENGTH - 2)
                if (tok ~ /^\$\{SCRIPT_DIR\}\//) { sub(/^\$\{SCRIPT_DIR\}\//, "scripts/ai/", tok) }
                else { sub(/^\$\{REPO_ROOT\}\//, "", tok) }
                print NR "|" tok
            }
        }
        /;;/ { arm = 0 }
    ' "$ROOT/$WORKSPACE")
fi

# 2. ouros-menu tools
if [ -f "$ROOT/$MENU" ]; then
    declare -A seen=()
    while IFS=: read -r lineno text; do
        guarded=0
        [[ "$text" == *"command -v"* ]] && guarded=1
        while read -r name; do
            [ -n "$name" ] || continue
            key="$name"
            [ -n "${seen[$key]:-}" ] && continue
            seen[$key]=1
            if ! rel="$(resolve_on_disk "$name")"; then
                fail "$MENU:$lineno" "cli-missing-on-disk: '$name' referenced by ouros-menu has no script under scripts/" \
                     "add scripts/<dir>/$name or remove the menu entry"
            elif ! is_packaged "$name" "$rel"; then
                if [ "$guarded" -eq 1 ]; then
                    warn "$MENU:$lineno" "cli-not-packaged (guarded by command -v): '$name' ($rel) not installed" \
                         "package it: install -m 0755 \${../../../$rel} \"\$out/bin/$name\" in $BRANDING"
                else
                    fail "$MENU:$lineno" "cli-not-packaged: '$name' ($rel) invoked unguarded but not installed" \
                         "add install line to $BRANDING or guard with command -v"
                fi
            fi
        done < <(printf '%s\n' "$text" | grep -Eo '\b(aq|ouros)-[a-z0-9-]+\b' | grep -Ev '^ouros-menu$' | sort -u)
    done < <(grep -En -e '(command -v +|^[[:space:]]*(exec +)?)(aq|ouros)-[a-z0-9-]+' "$ROOT/$MENU" | grep -Ev '^[0-9]+:[[:space:]]*#' || true)
fi

# 3. shell.qml telemetry pin
if [ -f "$ROOT/$BASE_NIX" ]; then
    start="$(grep -Fn 'xdg.configFile."quickshell/ouros/shell.qml"' "$ROOT/$BASE_NIX" | head -1 | cut -d: -f1 || true)"
    if [ -z "$start" ]; then
        fail "$BASE_NIX:1" "shell-qml-missing: quickshell/ouros/shell.qml block not found" "restore the xdg.configFile shell.qml definition"
    else
        end="$(awk -v s="$start" 'NR>s && /^[[:space:]]*'"''"';[[:space:]]*$/ {print NR; exit}' "$ROOT/$BASE_NIX")"
        end="${end:-$(wc -l < "$ROOT/$BASE_NIX")}"
        grep -Eq 'ourosQuickshellTelemetry = pkgs\.runCommand' "$ROOT/$BASE_NIX" \
            || fail "$BASE_NIX:1" "telemetry-derivation-missing" "define ourosQuickshellTelemetry via pkgs.runCommand in the let block"
        pin_line="$(awk -v s="$start" -v e="$end" 'NR>s && NR<e && /property string telemetryBin:/ {print NR; exit}' "$ROOT/$BASE_NIX")"
        if [ -z "$pin_line" ]; then
            fail "$BASE_NIX:$start" "telemetryBin-unpinned: no 'property string telemetryBin' in shell.qml" \
                 "add: readonly property string telemetryBin: \"\${ourosQuickshellTelemetry}/bin/ouros-quickshell-telemetry\""
        elif ! grep -Fq "\${ourosQuickshellTelemetry}" <<< "$(sed -n "${pin_line}p" "$ROOT/$BASE_NIX")"; then
            fail "$BASE_NIX:$pin_line" "telemetryBin-not-store-path: telemetryBin is not pinned via \${ourosQuickshellTelemetry}" \
                 "set telemetryBin to \"\${ourosQuickshellTelemetry}/bin/ouros-quickshell-telemetry\""
        fi
        while IFS=: read -r ln _; do
            [ "$ln" = "$pin_line" ] && continue
            fail "$BASE_NIX:$ln" "bare-telemetry-call: shell.qml references ouros-quickshell-telemetry without the Nix store path" \
                 "use root.telemetryBin (pinned to \${ourosQuickshellTelemetry}/bin/...) instead of the bare name"
        done < <(awk -v s="$start" -v e="$end" 'NR>s && NR<e && /ouros-quickshell-telemetry/ && !/\$\{ourosQuickshellTelemetry\}/ {print NR ":" $0}' "$ROOT/$BASE_NIX")
    fi
else
    fail "$BASE_NIX:1" "consumer-missing" "restore $BASE_NIX"
fi

if [ "$FAILURES" -gt 0 ]; then
    echo "[tier0/check-consumer-sync] FAILED with $FAILURES violation(s)" >&2
    exit 1
fi
echo "[tier0/check-consumer-sync] PASS: aq-workspace/ouros-menu CLIs exist and are packaged; shell.qml telemetryBin is store-pinned"
