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
readlink_bin="$(command -v readlink)"
ln -s "$readlink_bin" "$fixture/bin/readlink"
expected_script="$(readlink -f -- "$0")"
for tool in nix git curl python3; do
  printf '#!%s\n[[ "$NIXOS_QUICK_DEPLOY_BOOTSTRAPPED" == 1 ]] || exit 1\nprintf "%%s\\n" "$@"\n' "$BASH" > "$fixture/bin/$tool"
  chmod +x "$fixture/bin/$tool"
done

actual="$(
  unset NIXOS_QUICK_DEPLOY_BOOTSTRAPPED
  PATH="$fixture/bin"
  bootstrap_preflight_tools_if_needed --host testbox --user alice --profile ai-dev
)"
expected="$(printf '%s\n' --extra-experimental-features 'nix-command flakes' shell \
  nixpkgs#jq nixpkgs#pciutils nixpkgs#usbutils nixpkgs#dmidecode nixpkgs#age nixpkgs#sops \
  --command bash "$expected_script" --host testbox --user alice --profile ai-dev)"
[[ "$actual" == "$expected" ]]
for flag in --help -h --version --self-check --list-phases --run-privileged-helper; do
  [[ -z "$(NIXOS_QUICK_DEPLOY_BOOTSTRAPPED=0 PATH="$fixture/bin" bootstrap_preflight_tools_if_needed "$flag")" ]]
done
[[ -z "$(NIXOS_QUICK_DEPLOY_BOOTSTRAPPED=1 PATH="$fixture/bin" bootstrap_preflight_tools_if_needed --host hptower)" ]]
printf 'PASS: missing-tool bootstrap arguments and bypasses\n'

REPO_ROOT="$fixture/repo"
HOST_NAME=testbox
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

# Discovery/scaffold must precede model selection, or a host without facts.nix skips it.
# shellcheck disable=SC1090
source <(sed -n '
  /^run_host_discovery_phase() {$/,/^}$/p
  /^main() {$/,/^}$/p
' "$deploy")
for discovery in true false; do
  order="$(
    # shellcheck disable=SC2034
    RUN_DISCOVERY="$discovery" PRE_DEPLOY_PREFLIGHT_ONLY=true
    run_timed_step() { shift; "$@"; }
    run_discovery_step() { echo discovery; }
    ensure_new_host_scaffold() { echo scaffold; }
    run_phase1_model_selection() { echo selection; }
    run_preflight_phase() { echo preflight; }
    log() { :; }
    main
  )"
  first=discovery
  [[ "$discovery" == true ]] || first=scaffold
  [[ "$order" == "$(printf '%s\n' "$first" selection preflight)" ]]
done
printf 'PASS: host discovery/scaffold runs before model selection\n'

# An expanded NAME=value array is only an assignment list when passed through env.
[[ "$(grep -cF 'env "${local_ai_env[@]}" \' "$deploy")" == 2 ]]
! grep -qE '^[[:space:]]*"\$\{local_ai_env\[@\]\}"' "$deploy"
printf 'PASS: AI override variables exported to discovery\n'
python3 - "$fixture/repo" <<'PYTEST'
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("manage_secrets", "scripts/governance/manage-secrets.py")
manager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manager)
args = manager.build_parser().parse_args(
    manager.normalize_global_flags(["paths", "--host", "testbox", "--user", "alice"])
)
with patch.object(manager, "repo_root", return_value=Path(sys.argv[1])), \
     patch.object(manager.pwd, "getpwuid", return_value=SimpleNamespace(pw_name="installer")), \
     patch.object(manager.Path, "home", return_value=Path("/home/installer")):
    _, host, user, paths = manager.resolve_runtime_context(args)
assert (host, user) == ("testbox", "alice")
assert paths["bundle"] == Path("/home/installer/.local/share/nixos-quick-deploy/users/alice/secrets/testbox/secrets.sops.yaml")
assert paths["age_key_file"] == Path("/home/installer/.local/share/nixos-quick-deploy/users/alice/age/keys.txt")
PYTEST
printf 'PASS: arbitrary-user secrets path resolution\n'
