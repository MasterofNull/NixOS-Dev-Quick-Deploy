#!/usr/bin/env bash
# Host-local override mechanism: flake input `hostLocal` (nix/lib/host-local-modules.nix) and the
# scripts/maintenance/aq-deploy-current wrapper that feeds it.
# Uses temp fake hosts with a harmless probe override; never touches a real deploy-options.local.nix.
# Needs nix; the flake case evaluates one option and builds nothing.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
command -v nix >/dev/null || { echo "SKIP: nix not on PATH"; exit 0; }
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
fails=0
ok() { echo "PASS: $1"; }
bad() { echo "FAIL: $1"; fails=$((fails+1)); }
NIXF=(--extra-experimental-features "nix-command flakes")

# 1. unit: selection function (pure, no nixpkgs). Diagnostics stay visible on failure.
mkdir -p "$TMP/src/h1" "$TMP/tree"
echo '{ probe = "input"; }' > "$TMP/src/h1/deploy-options.local.nix"
echo '{ probe = "tree"; }' > "$TMP/tree/deploy-options.local.nix"
sel() {
  nix "${NIXF[@]}" eval --impure --raw --expr "let m = import $ROOT/nix/lib/host-local-modules.nix { hostLocalSrc = $TMP/src; hostName = \"$1\"; inTreeLocalPath = $2; }; in toString (map (f: (import f).probe) m)" 2>"$TMP/sel.err" \
    || { echo ERR; sed 's/^/  sel stderr: /' "$TMP/sel.err" >&2; }
}
[[ "$(sel h1 $TMP/tree/deploy-options.local.nix)" == input ]] && ok "input wins over in-tree" || bad "input wins over in-tree"
[[ "$(sel h2 $TMP/tree/deploy-options.local.nix)" == tree ]] && ok "in-tree fallback (path: build)" || bad "in-tree fallback"
[[ -z "$(sel h2 $TMP/none.nix)" ]] && ok "neither present -> no module (CI case)" || bad "neither present"

# 2. flake through the production pin form: a git+file:// ref at an exact rev of a copy of the tracked tree
# (what aq-deploy-current builds; the staged index tree, so uncommitted-but-staged changes are what is tested), with the override supplied by --override-input.
mkdir -p "$TMP/flake" "$TMP/hosts/hyperd"
git -C "$ROOT" archive -o "$TMP/tree.tar" "$(git -C "$ROOT" write-tree)" && tar -xf "$TMP/tree.tar" -C "$TMP/flake"
git -C "$TMP/flake" init -q -b main
git -C "$TMP/flake" -c user.email=t@t -c user.name=t add -Af
git -C "$TMP/flake" -c user.email=t@t -c user.name=t commit -qm pin
REV="$(git -C "$TMP/flake" rev-parse HEAD)"
printf '{ ... }: { environment.etc."aq-local-override-probe".text = "applied"; }\n' > "$TMP/hosts/hyperd/deploy-options.local.nix"
REF="git+file://$TMP/flake?rev=$REV"
ATTR="nixosConfigurations.hyperd-ai-dev.config.environment.etc.\"aq-local-override-probe\".text"
got="$(nix "${NIXF[@]}" eval --raw --override-input hostLocal "path:$TMP/hosts" "$REF#$ATTR" 2>"$TMP/ev.err" || { sed 's/^/  nix stderr: /' "$TMP/ev.err" >&2; true; })"
[[ "$got" == applied ]] && ok "git+file rev pin applies override via hostLocal" || bad "flake override not applied (got '$got')"
if nix "${NIXF[@]}" eval --raw "$REF#$ATTR" >/dev/null 2>&1; then bad "probe leaked without override"; else ok "stub default: probe absent"; fi
nix "${NIXF[@]}" eval --raw "$REF#nixosConfigurations.hyperd-ai-dev.config.networking.hostName" >/dev/null 2>&1 && ok "no-override flake evaluation works" || bad "no-override evaluation failed"

# configurationRevision: --override-input makes Nix drop self.rev, so the explicit deployRev input must carry it;
# anything that is not 40 lowercase hex is rejected to "unknown".
mkdir -p "$TMP/rev"; printf '%s\n' "$REV" > "$TMP/rev/rev"
REVATTR="nixosConfigurations.hyperd-ai-dev.config.system.configurationRevision"
got="$(nix "${NIXF[@]}" eval --raw --override-input hostLocal "path:$TMP/hosts" --override-input deployRev "path:$TMP/rev" "$REF#$REVATTR" 2>"$TMP/ev.err" || { sed 's/^/  nix stderr: /' "$TMP/ev.err" >&2; true; })"
[[ "$got" == "$REV" ]] && ok "configurationRevision recorded via deployRev under --override-input" || bad "configurationRevision not recorded (got '$got')"
printf 'not-a-revision\n' > "$TMP/rev/rev"
got="$(nix "${NIXF[@]}" eval --raw --override-input hostLocal "path:$TMP/hosts" --override-input deployRev "path:$TMP/rev" "$REF#$REVATTR" 2>/dev/null || true)"
[[ "$got" == unknown ]] && ok "malformed deployRev -> unknown" || bad "malformed deployRev accepted (got '$got')"
got="$(nix "${NIXF[@]}" eval --raw "$REF#$REVATTR" 2>/dev/null || true)"
[[ "$got" == "$REV" ]] && ok "no override: self.rev still recorded" || bad "self.rev not recorded without override (got '$got')"

# 3. wrapper: run the real aq-deploy-current --dry-run in a throwaway primary checkout with stubbed
# nix/nixos-rebuild/sudo that record argv and what the override input contains at call time.
BARE="$TMP/origin.git"; WORK="$TMP/work"; BIN="$TMP/bin"; LOG="$TMP/calls.log"
git init -q --bare -b main "$BARE"; git clone -q "$BARE" "$WORK" 2>/dev/null
git -C "$WORK" config user.email t@t; git -C "$WORK" config user.name t
mkdir -p "$WORK/scripts/maintenance" "$WORK/scripts/governance" "$BIN"
cp "$ROOT/scripts/maintenance/aq-deploy-current" "$WORK/scripts/maintenance/"
printf '#!/bin/sh\ninert_re='"'"'^docs/'"'"'\nexit 0\n' > "$WORK/scripts/governance/check-deploy-source.sh"
printf '#!/bin/sh\nexit 0\n' > "$WORK/scripts/governance/pre-rebuild-preflight.sh"
chmod +x "$WORK"/scripts/governance/*.sh
git -C "$WORK" checkout -q -b main; git -C "$WORK" add -A; git -C "$WORK" commit -qm base; git -C "$WORK" push -q origin main
cat > "$BIN/stub" <<'EOF'
#!/usr/bin/env bash
# record argv; for flake commands also record the staged override input's file list and probe presence
echo "$(basename "$0") $*" >> "$STUB_LOG"
for a in "$@"; do
  if [[ "$a" == path:* && -d "${a#path:}" ]]; then
    ( cd "${a#path:}" && find . -type f | sort | sed "s|^|  stage-file: |" ) >> "$STUB_LOG"
    [[ -f "${a#path:}/rev" ]] && echo "  rev-content: $(<"${a#path:}/rev")" >> "$STUB_LOG"
  fi
done
[[ "$(basename "$0")" == nix && "$1" == build ]] && echo /nix/store/fake-out
[[ "$(basename "$0")" == nix && "${2:-}" == diff-closures && -n "${STUB_FAIL_DIFF:-}" ]] && exit 1
exit 0
EOF
chmod +x "$BIN/stub"; for n in nix nixos-rebuild sudo home-manager nixos-version; do ln -sf stub "$BIN/$n"; done
run_dry() { : > "$LOG"; STUB_LOG="$LOG" PATH="$BIN:$PATH" bash "$WORK/scripts/maintenance/aq-deploy-current" --dry-run 2>&1 || true; }

mkdir -p "$WORK/nix/hosts/hyperd" "$WORK/nix/hosts/other"
echo 'secret' > "$WORK/nix/hosts/other/secrets.sops.yaml"; echo '{ }' > "$WORK/nix/hosts/other/facts.nix"
out="$(run_dry)"
[[ "$out" == *"overrides: $WORK/nix/hosts/hyperd/deploy-options.local.nix: absent"* ]] && ok "wrapper: absent state reported" || bad "wrapper: absent state ($out)"
[[ "$(<"$LOG")" != *"--override-input"* ]] && ok "wrapper: no override args when file absent" || bad "wrapper: override args without a file"

echo '{ ... }: { }' > "$WORK/nix/hosts/hyperd/deploy-options.local.nix"
out="$(run_dry)"
[[ "$out" == *"DRY RUN OK"* ]] || bad "wrapper: dry run did not complete ($out)"
calls="$(<"$LOG")"
[[ "$calls" == *"nixos-rebuild dry-build"*"--override-input hostLocal path:"* ]] && ok "wrapper forwards --override-input to nixos-rebuild" || bad "wrapper: nixos-rebuild missing override ($calls)"
[[ "$calls" == *"nix build --no-link --print-out-paths --override-input hostLocal path:"* ]] && ok "wrapper forwards override to the with-overrides build" || bad "wrapper: with-overrides build missing override"
[[ "$calls" == *"stage-file: ./hyperd/deploy-options.local.nix"* ]] && ok "override input holds the selected host file" || bad "wrapper: stage missing host file"
[[ "$calls" != *"secrets.sops.yaml"* && "$calls" != *"facts.nix"* && "$calls" != *"other/"* ]] && ok "override input excludes other hosts' files" || bad "wrapper: other hosts leaked into the override input"
[[ "$out" == *"--override-input hostLocal"*"DRY"* || "$out" == *"flake <HEAD-pinned>#hyperd-ai-dev --override-input hostLocal"* ]] && ok "printed switch command carries the override args" || bad "wrapper: printed switch command lacks override ($out)"

want_rev="$(git -C "$WORK" rev-parse HEAD)"
[[ "$calls" == *"--override-input deployRev path:"* && "$calls" == *"rev-content: $want_rev"* ]] && ok "wrapper passes the pinned HEAD revision via deployRev" || bad "wrapper: deployRev missing or not the pinned HEAD ($calls)"

# lookup and rebuild target use one host: AQ_DEPLOY_HOST must not redirect the lookup away from the built host
echo '{ ... }: { }' > "$WORK/nix/hosts/hyperd/deploy-options.local.nix"
out="$(AQ_DEPLOY_HOST=nixos run_dry)"
[[ "$(<"$LOG")" == *"nixos-rebuild dry-build"*"#hyperd-ai-dev"*"--override-input hostLocal"* ]] && ok "override lookup follows the built host (AQ_DEPLOY_HOST ignored)" || bad "wrapper: lookup host differs from built host"

out="$(STUB_FAIL_DIFF=1 run_dry)"
[[ "$out" != *"DRY RUN OK"* && "$out" == *"closure diff failed"* ]] && ok "failed closure diff fails the dry run" || bad "wrapper: failed closure diff was ignored ($out)"

echo '{ imports = [ ../../modules/x.nix ]; }' > "$WORK/nix/hosts/hyperd/deploy-options.local.nix"
out="$(run_dry)"
[[ "$out" == *"relative path literals"* && "$out" != *"DRY RUN OK"* ]] && ok "relative-import override is refused" || bad "wrapper: relative import override not refused ($out)"

((fails == 0)) && echo "ALL PASS" || { echo "$fails FAILED"; exit 1; }
