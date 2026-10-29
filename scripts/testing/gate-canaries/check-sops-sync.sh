#!/usr/bin/env bash
# Gate canary: check-sops-sync must FAIL when secrets.nix declares a key missing from the SOPS file (see _lib.sh).
# The SOPS file is a plaintext stand-in (the check only reads top-level key names), reached via a fake HOME.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_lib.sh"
CANARY_NAME=check-sops-sync
CHK=scripts/governance/tier0.d/check-sops-sync.sh
canary_fixture
fx_copy "$CHK"
mkdir -p "$FX/nix/modules/core" "$FX/home/.local/share/nixos-quick-deploy/secrets/host"
cat > "$FX/nix/modules/core/options.nix" <<'EOF'
{ lib, ... }: {
  fooKey = lib.mkOption { type = lib.types.str; default = "foo_key"; };
  barKey = lib.mkOption { type = lib.types.str; default = "bar_key"; };
}
EOF
cat > "$FX/nix/modules/core/secrets.nix" <<'EOF'
{ sec, ... }: {
  sops.secrets."${sec.names.fooKey}" = { };
  sops.secrets."${sec.names.barKey}" = { };
}
EOF
SOPS="$FX/home/.local/share/nixos-quick-deploy/secrets/host/secrets.sops.yaml"
printf 'foo_key: ENC[AES256_GCM,data:abc,iv:x]\nbar_key: ENC[AES256_GCM,data:def,iv:y]\nsops:\n  version: 3\n' > "$SOPS"
fx_git_init
export HOME="$FX/home"
fx_run bash "$CHK"; expect_pass clean
printf 'foo_key: ENC[AES256_GCM,data:abc,iv:x]\nsops:\n  version: 3\n' > "$SOPS"
fx_run bash "$CHK"; expect_fail missing-key "MISSING from"
canary_ok "secret declared in secrets.nix but absent from the SOPS file"
