#!/usr/bin/env bash
# Regression test for nixos-quick-deploy.sh fresh-ISO bootstrap and host scaffolding.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../.."
deploy=./nixos-quick-deploy.sh
bash -n "$deploy"
printf 'PASS: deployment script syntax\n'
"$deploy" --self-check

# Load only the functions under test so deployment side effects cannot run.
# shellcheck disable=SC1090
source <(sed -n '
  /^configure_nix_experimental_features() {$/,/^}$/p
  /^resolve_home_manager_nix_run_ref() {$/,/^}$/p
  /^bootstrap_preflight_tools_if_needed() {$/,/^}$/p
  /^ensure_new_host_scaffold() {$/,/^}$/p
' "$deploy")

(
  unset NIX_CONFIG
  configure_nix_experimental_features
  bash -c '[[ "$NIX_CONFIG" == "experimental-features = nix-command flakes" ]]'
  NIX_CONFIG='experimental-features = ca-derivations nix-command'
  configure_nix_experimental_features
  [[ "$NIX_CONFIG" == $'experimental-features = ca-derivations nix-command\nextra-experimental-features = nix-command flakes' ]]
  original="$NIX_CONFIG"
  configure_nix_experimental_features
  [[ "$NIX_CONFIG" == "$original" ]]
)
flags='nix --extra-experimental-features "nix-command flakes"'
for call in \
  'eval --json "${FLAKE_REF}#${attrset}"' \
  'eval --json \' \
  'run --accept-flake-config "${HOME_MANAGER_NIX_RUN_REF}" -- --version' \
  'run --accept-flake-config "${HOME_MANAGER_NIX_RUN_REF}" -- switch' \
  'build --out-link "$out_link"'; do
  grep -Fq -- "$flags $call" "$deploy"
done
printf 'PASS: NIX_CONFIG export and five explicit Nix feature flags\n'

fixture="$(mktemp -d)"
mkdir -p "$fixture/bin"
for tool in nix git curl python3; do
  printf '#!%s\n[[ "$NIXOS_QUICK_DEPLOY_BOOTSTRAPPED" == 1 ]] || exit 1\nprintf "%%s\\n" "$@"\n' "$BASH" > "$fixture/bin/$tool"
  chmod +x "$fixture/bin/$tool"
done

actual="$(
  unset NIXOS_QUICK_DEPLOY_BOOTSTRAPPED
  PATH="$fixture/bin"
  bootstrap_preflight_tools_if_needed --host hptower --user 'test user'
)"
expected="$(printf '%s\n' --extra-experimental-features 'nix-command flakes' shell \
  nixpkgs#jq nixpkgs#pciutils nixpkgs#usbutils nixpkgs#dmidecode nixpkgs#age nixpkgs#sops \
  --command "$0" --host hptower --user 'test user')"
[[ "$actual" == "$expected" ]]
for flag in --help -h --version --self-check --list-phases --run-privileged-helper; do
  [[ -z "$(NIXOS_QUICK_DEPLOY_BOOTSTRAPPED=0 PATH="$fixture/bin" bootstrap_preflight_tools_if_needed "$flag")" ]]
done
[[ -z "$(NIXOS_QUICK_DEPLOY_BOOTSTRAPPED=1 PATH="$fixture/bin" bootstrap_preflight_tools_if_needed --host hptower)" ]]
printf 'PASS: missing-tool bootstrap arguments and bypasses\n'

REPO_ROOT="$fixture/repo"
HOST_NAME=hptower
HOST_HARDWARE_CONFIG_SOURCE="$fixture/etc/nixos/hardware-configuration.nix"
example="$REPO_ROOT/nix/hosts/_example"
host="$REPO_ROOT/nix/hosts/$HOST_NAME"
mkdir -p "$example" "$(dirname "$HOST_HARDWARE_CONFIG_SOURCE")"
cp nix/hosts/_example/{default,home}.nix.sample "$example/"
printf '{ ... }: {}\n' > "$HOST_HARDWARE_CONFIG_SOURCE"
ensure_new_host_scaffold
cmp "$example/default.nix.sample" "$host/default.nix"
cmp "$example/home.nix.sample" "$host/home.nix"
cmp "$HOST_HARDWARE_CONFIG_SOURCE" "$host/hardware-configuration.nix"
printf '# local customization\n' > "$host/home.nix"
ensure_new_host_scaffold
[[ "$(cat "$host/home.nix")" == '# local customization' ]]
printf 'PASS: fresh host scaffold and preservation on rerun\n'

REPO_ROOT="$PWD"
hm_from_flake="$(sed -nE 's|.*"(github:nix-community/home-manager/[^"]+)".*|\1|p' flake.nix | head -n 1)#home-manager"
[[ "$(resolve_home_manager_nix_run_ref)" == "$hm_from_flake" ]]
! grep -qE '(^|[^[:alnum:]_])(userName|userEmail)([^[:alnum:]_]|$)' nix/hosts/_example/home.nix.sample scripts/governance/discover-system-facts.sh
printf 'PASS: flake.nix Home Manager SSOT derivation and 26.11 template hygiene\n'
