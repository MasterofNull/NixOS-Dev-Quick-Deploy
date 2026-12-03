#!/usr/bin/env bash
# Host-local override mechanism: flake input `hostLocal` (nix/lib/host-local-modules.nix).
# Uses a temp fake host dir with a harmless probe override; never touches a real deploy-options.local.nix.
# Needs nix; the full-flake case evaluates one option and builds nothing.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
command -v nix >/dev/null || { echo "SKIP: nix not on PATH"; exit 0; }
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
fails=0
ok() { echo "PASS: $1"; }
bad() { echo "FAIL: $1"; fails=$((fails+1)); }
NIXF=(--extra-experimental-features "nix-command flakes")

# 1. unit: selection function (pure, no nixpkgs)
mkdir -p "$TMP/src/h1" "$TMP/tree"
echo '{ probe = "input"; }' > "$TMP/src/h1/deploy-options.local.nix"
echo '{ probe = "tree"; }' > "$TMP/tree/deploy-options.local.nix"
sel() { nix "${NIXF[@]}" eval --impure --raw --expr "let m = import $ROOT/nix/lib/host-local-modules.nix { hostLocalSrc = $TMP/src; hostName = \"$1\"; inTreeLocalPath = $2; }; in toString (map (f: (import f).probe) m)" 2>/dev/null || echo ERR; }
[[ "$(sel h1 $TMP/tree/deploy-options.local.nix)" == input ]] && ok "input wins over in-tree" || bad "input wins over in-tree"
[[ "$(sel h2 $TMP/tree/deploy-options.local.nix)" == tree ]] && ok "in-tree fallback (path: build)" || bad "in-tree fallback"
[[ -z "$(sel h2 $TMP/none.nix)" ]] && ok "neither present -> no module (CI case)" || bad "neither present"

# 2. flake: --override-input applies the probe; without it the stub evaluates and probe is absent
mkdir -p "$TMP/hosts/hyperd"
printf '{ ... }: { environment.etc."aq-local-override-probe".text = "applied"; }\n' > "$TMP/hosts/hyperd/deploy-options.local.nix"
REF="path:$ROOT"
ATTR="nixosConfigurations.hyperd-ai-dev.config.environment.etc.\"aq-local-override-probe\".text"
got="$(nix "${NIXF[@]}" eval --raw --override-input hostLocal "path:$TMP/hosts" "$REF#$ATTR" 2>/dev/null || true)"
[[ "$got" == applied ]] && ok "flake applies override via hostLocal" || bad "flake override not applied (got '$got')"
if nix "${NIXF[@]}" eval --raw "$REF#$ATTR" >/dev/null 2>&1; then bad "probe leaked without override"; else ok "stub default: probe absent, config still evaluates"; fi
nix "${NIXF[@]}" eval --raw "$REF#nixosConfigurations.hyperd-ai-dev.config.networking.hostName" >/dev/null 2>&1 && ok "no-override flake evaluation works" || bad "no-override evaluation failed"

((fails == 0)) && echo "ALL PASS" || { echo "$fails FAILED"; exit 1; }
