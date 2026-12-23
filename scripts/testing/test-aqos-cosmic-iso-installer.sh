#!/usr/bin/env bash
# Dry-run test of aqos-install-flake: scaffolds a brand-new host/user into a temp
# target root and checks the result. No disk is touched.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
HOST=testbox USER_NAME=alice PROFILE=ai-dev
PLAIN_PW="correct-horse-battery-staple-$$"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

INSTALLER="${AQOS_INSTALLER_BIN:-}"
if [[ -z "$INSTALLER" ]]; then
  out="$(nix build --no-link --print-out-paths --impure --expr "
    let f = builtins.getFlake (toString $REPO_ROOT);
        sys = f.inputs.nixpkgs.lib.nixosSystem {
          system = \"x86_64-linux\";
          modules = [ $REPO_ROOT/nix/iso/aqos-cosmic-iso.nix ];
        };
    in builtins.head (builtins.filter (p: (p.name or \"\") == \"aqos-install-flake\") sys.config.environment.systemPackages)")"
  INSTALLER="$out/bin/aqos-install-flake"
fi
[[ -x "$INSTALLER" ]] || fail "cannot locate aqos-install-flake (set AQOS_INSTALLER_BIN)"

printf '%s\n' "$PLAIN_PW" > "$WORK/pw"
chmod 600 "$WORK/pw"
TARGET="$WORK/target"
LOG="$WORK/out.log"

HOST=$HOST USER_NAME=$USER_NAME PROFILE=$PROFILE \
AQOS_DRY_RUN=1 AQOS_TARGET_ROOT="$TARGET" AQOS_OFFLINE_REPO="$REPO_ROOT" \
AQOS_PASSWORD_FILE="$WORK/pw" AQOS_SKIP_EVAL="${AQOS_SKIP_EVAL:-0}" \
  "$INSTALLER" </dev/null >"$LOG" 2>&1 || { cat "$LOG" >&2; fail "installer exited non-zero"; }

DEST="$TARGET/home/$USER_NAME/Documents/NixOS-Dev-Quick-Deploy"
H="$DEST/nix/hosts/$HOST"
for f in facts.nix default.nix home.nix hardware-configuration.nix; do
  [[ -s "$H/$f" ]] || fail "missing scaffolded $H/$f"
done
awk 'index($0,"primaryUser = \"alice\";"){f=1} END{exit !f}' "$H/facts.nix" || fail "primaryUser not alice"
awk 'index($0,"hostName    = \"testbox\";"){f=1} END{exit !f}' "$H/facts.nix" || fail "hostName not testbox"
awk 'index($0,"profile     = \"ai-dev\";"){f=1} END{exit !f}' "$H/facts.nix" || fail "profile not ai-dev"
awk 'index($0,"hyperd"){f=1} END{exit f}' "$H/facts.nix" "$H/default.nix" || fail "hyperd leaked into scaffold"
awk 'index($0,"/etc/aqos-passwords/alice.hash"){f=1} END{exit !f}' "$H/default.nix" || fail "hashedPasswordFile not wired"

HASH="$TARGET/etc/aqos-passwords/alice.hash"
[[ -s "$HASH" ]] || fail "missing hash file"
[[ "$(stat -c %a "$HASH")" == 600 ]] || fail "hash file mode != 0600"
[[ "$(stat -c %a "$TARGET/etc/aqos-passwords")" == 700 ]] || fail "hash dir mode != 0700"
[[ "$(head -c3 "$HASH")" == '$6$' ]] || fail "hash is not sha-512 crypt"
[[ -s "$TARGET/etc/nixos/hardware-configuration.nix" ]] || fail "missing target hardware config"

git -C "$DEST" ls-files --error-unmatch "nix/hosts/$HOST/facts.nix" >/dev/null || fail "host not git-added"

if rg -a -q -F --hidden --no-ignore --glob "!aqos-passwords/**" -e "$PLAIN_PW" "$TARGET" "$LOG"; then
  fail "plaintext password found on disk or in log"
fi
eval_tail="$(tail -n 3 "$LOG")"
[[ "${AQOS_SKIP_EVAL:-0}" == 1 || "$eval_tail" == *"/etc/aqos-passwords/alice.hash"* ]] || fail "flake eval did not report hashedPasswordFile"

echo "PASS: aqos-install-flake dry-run scaffolded $HOST/$USER_NAME ($PROFILE)"
