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

# 1. Syntax + flake wiring.
nix-instantiate --parse "$REPO_ROOT/nix/iso/aqos-cosmic-iso.nix" >/dev/null || fail "iso module does not parse"
if [[ "${AQOS_SKIP_DRVPATH:-0}" != 1 ]]; then
  nix eval --raw "$REPO_ROOT#packages.x86_64-linux.aqos-cosmic-iso.drvPath" >/dev/null || fail "aqos-cosmic-iso drvPath does not evaluate"
fi

# 2. Build installer + first-boot + embedded repo snapshot from the ISO config
#    (same specialArgs as flake.nix, so /etc/aqos-repo is what the ISO ships).
EXPR="
  let f = builtins.getFlake (toString $REPO_ROOT);
      sys = f.inputs.nixpkgs.lib.nixosSystem {
        system = \"x86_64-linux\";
        modules = [ $REPO_ROOT/nix/iso/aqos-cosmic-iso.nix ];
        specialArgs = { aqosRepoSrc = f; };
      };
      pk = n: builtins.head (builtins.filter (p: (p.name or \"\") == n) sys.config.environment.systemPackages);
  in { installer = pk \"aqos-install-flake\"; firstBoot = pk \"aqos-first-boot\"; repo = sys.config.environment.etc.\"aqos-repo\".source; }"
INSTALLER="${AQOS_INSTALLER_BIN:-}"
OFFLINE="${AQOS_OFFLINE_REPO_PATH:-}"
FIRST_BOOT=""
if [[ -z "$INSTALLER" ]]; then
  out="$(nix build --no-link --json --impure --expr "$EXPR")"
  INSTALLER="$(jq -r '.[] | select(.outputs.out | test("aqos-install-flake")) | .outputs.out' <<<"$out")/bin/aqos-install-flake"
  FIRST_BOOT="$(jq -r '.[] | select(.outputs.out | test("aqos-first-boot")) | .outputs.out' <<<"$out")/bin/aqos-first-boot"
  OFFLINE="$(nix eval --impure --raw --expr "(${EXPR}).repo")"
fi
[[ -x "$INSTALLER" ]] || fail "cannot locate aqos-install-flake (set AQOS_INSTALLER_BIN)"
[[ -z "$FIRST_BOOT" || -x "$FIRST_BOOT" ]] || fail "aqos-first-boot missing from ISO"
[[ -n "$OFFLINE" && -f "$OFFLINE/flake.nix" ]] || fail "embedded /etc/aqos-repo snapshot missing flake.nix"
for ex in .git .agents .reports result; do [[ ! -e "$OFFLINE/$ex" ]] || fail "snapshot contains excluded $ex"; done
# The installer must default to the embedded path.
grep -a -q -F 'AQOS_OFFLINE_REPO:-/etc/aqos-repo' "$INSTALLER" || fail "installer does not default to /etc/aqos-repo"

printf '%s\n' "$PLAIN_PW" > "$WORK/pw"
chmod 600 "$WORK/pw"
TARGET="$WORK/target"
LOG="$WORK/out.log"

HOST=$HOST USER_NAME=$USER_NAME PROFILE=$PROFILE \
AQOS_DRY_RUN=1 AQOS_TARGET_ROOT="$TARGET" AQOS_OFFLINE_REPO="$OFFLINE" \
AQOS_PASSWORD_FILE="$WORK/pw" AQOS_DISK=/dev/vda AQOS_SKIP_EVAL="${AQOS_SKIP_EVAL:-0}" \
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

grep -a -q -F 'Disk plan: disk=/dev/vda luks=1 fs=btrfs(zstd)' "$LOG" || fail "LUKS/btrfs disk plan missing"
grep -a -q -F 'would run: disko --mode destroy,format,mount' "$LOG" || fail "disko dry-run plan missing"
DISKO="$H/disko-install.nix"
[[ -s "$DISKO" ]] || fail "missing disko-install.nix"
nix-instantiate --parse "$DISKO" >/dev/null || fail "generated disko layout does not parse"
for needle in 'type = "luks"' 'type = "btrfs"' 'compress=zstd' '"@root"' '"@home"' '"@nix"'; do
  grep -a -q -F "$needle" "$DISKO" || fail "disko layout lacks $needle"
done
grep -a -q -F '../../modules/aqos-first-boot.nix' "$H/default.nix" || fail "scaffold does not import aqos-first-boot"
[[ -f "$DEST/nix/modules/aqos-first-boot.nix" ]] || fail "first-boot module absent from repo copy"

# --no-luks variant must produce a plain btrfs layout.
NL="$WORK/nl"
HOST=nolukbox USER_NAME=bob PROFILE=ai-dev AQOS_DRY_RUN=1 AQOS_TARGET_ROOT="$NL" AQOS_OFFLINE_REPO="$OFFLINE" \
AQOS_PASSWORD_FILE="$WORK/pw" AQOS_DISK=/dev/vda AQOS_SKIP_EVAL=1 "$INSTALLER" --no-luks </dev/null >"$WORK/nl.log" 2>&1 \
  || { cat "$WORK/nl.log" >&2; fail "--no-luks dry run failed"; }
NLD="$NL/home/bob/Documents/NixOS-Dev-Quick-Deploy/nix/hosts/nolukbox/disko-install.nix"
nix-instantiate --parse "$NLD" >/dev/null || fail "no-luks layout does not parse"
grep -a -q -F 'type = "luks"' "$NLD" && fail "no-luks layout still has LUKS"
grep -a -q -F 'type = "btrfs"' "$NLD" || fail "no-luks layout lacks btrfs"

# Without LUKS passphrase source and without --no-luks, a real (non-dry) run must refuse.
if HOST=x USER_NAME=carol PROFILE=ai-dev AQOS_TARGET_ROOT="$WORK/refuse" AQOS_PASSWORD_FILE="$WORK/pw" AQOS_DISK=/dev/null \
  "$INSTALLER" </dev/null >"$WORK/refuse.log" 2>&1; then fail "installer proceeded without LUKS passphrase"; fi

git -C "$DEST" ls-files --error-unmatch "nix/hosts/$HOST/facts.nix" >/dev/null || fail "host not git-added"

if grep -a -q -F -r --exclude-dir=aqos-passwords -e "$PLAIN_PW" "$TARGET" "$LOG"; then
  fail "plaintext password found on disk or in log"
fi
eval_tail="$(tail -n 3 "$LOG")"
[[ "${AQOS_SKIP_EVAL:-0}" == 1 || "$eval_tail" == *"/etc/aqos-passwords/alice.hash"* ]] || fail "flake eval did not report hashedPasswordFile"

if [[ -n "$FIRST_BOOT" ]]; then
  AQOS_FIRST_BOOT_ASSUME=no XDG_STATE_HOME="$WORK/state" "$FIRST_BOOT" </dev/null >"$WORK/fb.log" 2>&1 || { cat "$WORK/fb.log" >&2; fail "aqos-first-boot failed"; }
  grep -a -q -F 'System Ready' "$WORK/fb.log" || fail "aqos-first-boot did not print System Ready banner"
fi

echo "PASS: aqos-install-flake dry-run scaffolded $HOST/$USER_NAME ($PROFILE)"
