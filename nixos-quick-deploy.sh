#!/usr/bin/env bash
#
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# ⚠️  DEPRECATION NOTICE
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#
# This script is being replaced by the unified deployment CLI.
#
# Migration:
#   OLD: ./nixos-quick-deploy.sh           NEW: ./deploy system
#   OLD: ./nixos-quick-deploy.sh --help    NEW: ./deploy system --help
#
# Benefits of new CLI:
#   • Unified interface for all operations
#   • Better error handling and recovery
#   • Comprehensive health checks
#   • Configuration management
#   • Dashboard integration
#
# Documentation: .agents/plans/SYSTEM-EXCELLENCE-ROADMAP-2026-Q2.md
#
# This legacy script will be removed in a future release.
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

set -Eeuo pipefail

readonly SCRIPT_VERSION="5.0.0"

# NixOS places the setuid sudo wrapper in /run/wrappers/bin, not in the nix
# store path that ends up in the default PATH.  Prepend it here so every sudo
# call in this script (sudo -n true, sudo systemctl start, etc.) resolves the
# correct binary.  Without this, sudo reports "must be owned by uid 0 and have
# the setuid bit set" and all privilege-escalation paths silently degrade.
if [[ -d /run/wrappers/bin ]]; then
  PATH="/run/wrappers/bin:${PATH}"
  export PATH
fi

configure_nix_experimental_features() {
  local line features=""
  local feature_setting='^[[:blank:]]*(extra-)?experimental-features[[:blank:]]*=(.*)$'
  while IFS= read -r line; do
    line="${line%%#*}"
    if [[ "$line" =~ $feature_setting ]]; then
      if [[ -z "${BASH_REMATCH[1]}" ]]; then
        features=""
      fi
      features+=" ${BASH_REMATCH[2]}"
    fi
  done <<< "${NIX_CONFIG:-}"

  if [[ ! "$features" =~ (^|[[:space:]])nix-command([[:space:]]|$) ||
        ! "$features" =~ (^|[[:space:]])flakes([[:space:]]|$) ]]; then
    if [[ -n "${NIX_CONFIG:-}" ]]; then
      NIX_CONFIG+=$'\nextra-experimental-features = nix-command flakes'
    else
      NIX_CONFIG='experimental-features = nix-command flakes'
    fi
  fi
  export NIX_CONFIG
}

configure_nix_experimental_features

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "${SCRIPT_DIR}/flake.nix" && -d "${SCRIPT_DIR}/nix" ]]; then
  REPO_ROOT="${SCRIPT_DIR}"
else
  REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
fi

if [[ "${1:-}" == "--run-privileged-helper" ]]; then
  shift
  [[ "${1:-}" == "--" ]] && shift
  if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
    echo "[clean-deploy] privileged helper requires root" >&2
    exit 1
  fi
  [[ $# -gt 0 ]] || exit 0
  exec "$@"
fi

# Batched root helper (S5): sudo caches no credentials (timestamp_timeout=0), so every
# run_privileged call re-prompts. Privileged steps are queued as typed ops and run by ONE
# `sudo <script> --run-privileged-batch -- op args...` after strict validation of every
# op (allowlisted ops, fixed arity, anchored path/name regexes); nothing is shell-interpolated
# and nothing executes unless the whole batch validates.
if [[ "${1:-}" == "--run-privileged-batch" ]]; then
  shift
  [[ "${1:-}" == "--" ]] && shift
  if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
    echo "[clean-deploy] privileged batch requires root" >&2
    exit 1
  fi
  _pb_path_ok() { [[ "$1" =~ ^/[A-Za-z0-9._@+/-]+$ && "$1" != *..* ]]; }
  _pb_name_ok() { [[ "$1" =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] && id -u -- "$1" >/dev/null 2>&1; }
  _pb_group_ok() { [[ "$1" =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] && getent group -- "$1" >/dev/null 2>&1; }
  _pb_args=("$@")
  _pb_n=${#_pb_args[@]}
  _pb_i=0
  _pb_ops=()
  while (( _pb_i < _pb_n )); do
    _pb_op="${_pb_args[_pb_i]}"
    case "$_pb_op" in
      install-model)  _pb_ar=4 ;;
      facts-perms)    _pb_ar=3 ;;
      hwconf-copy)    _pb_ar=3 ;;
      nixos-rebuild)  _pb_ar=2 ;;
      *) echo "[clean-deploy] batch: op not allowed: ${_pb_op}" >&2; exit 2 ;;
    esac
    (( _pb_i + 1 + _pb_ar <= _pb_n )) || { echo "[clean-deploy] batch: truncated ${_pb_op}" >&2; exit 2; }
    _pb_a1="${_pb_args[_pb_i+1]}"; _pb_a2="${_pb_args[_pb_i+2]:-}"; _pb_a3="${_pb_args[_pb_i+3]:-}"; _pb_a4="${_pb_args[_pb_i+4]:-}"
    case "$_pb_op" in
      install-model)
        # src dst meta mode(move|copy)
        _pb_path_ok "$_pb_a1" && [[ "$_pb_a1" =~ ^(/var/tmp/|/home/[^/]+/\.cache/|/root/\.cache/) && -f "$_pb_a1" ]] \
          || { echo "[clean-deploy] batch: bad model source" >&2; exit 2; }
        _pb_path_ok "$_pb_a2" && [[ "$_pb_a2" =~ ^/var/lib/llama-cpp/models/[A-Za-z0-9._+-]+$ ]] \
          || { echo "[clean-deploy] batch: bad model destination" >&2; exit 2; }
        [[ "${#_pb_a3}" -le 512 && "$_pb_a3" =~ ^[A-Za-z0-9._/:+@-]*$ ]] || { echo "[clean-deploy] batch: bad model meta" >&2; exit 2; }
        case "$_pb_a4" in move) [[ ! -L "$_pb_a1" ]] || { echo "[clean-deploy] batch: refusing symlink move" >&2; exit 2; } ;; copy) ;; *) echo "[clean-deploy] batch: bad mode" >&2; exit 2 ;; esac
        ;;
      facts-perms)
        _pb_path_ok "$_pb_a1" && [[ "$_pb_a1" =~ /nix/hosts/[A-Za-z0-9._-]+/facts\.nix$ && -f "$_pb_a1" ]] \
          && _pb_name_ok "$_pb_a2" && _pb_group_ok "$_pb_a3" || { echo "[clean-deploy] batch: bad facts-perms args" >&2; exit 2; }
        ;;
      hwconf-copy)
        _pb_path_ok "$_pb_a1" && [[ -f "$_pb_a1" ]] \
          && _pb_path_ok "$_pb_a2" && [[ "$_pb_a2" =~ /nix/hosts/[A-Za-z0-9._-]+/hardware-configuration\.nix$ ]] \
          && _pb_name_ok "$_pb_a3" || { echo "[clean-deploy] batch: bad hwconf-copy args" >&2; exit 2; }
        ;;
      nixos-rebuild)
        [[ "$_pb_a1" == "switch" || "$_pb_a1" == "boot" ]] \
          && [[ "$_pb_a2" =~ ^(path:)?/[A-Za-z0-9._@+/-]+#[A-Za-z0-9._-]+$ && "$_pb_a2" != *..* ]] \
          || { echo "[clean-deploy] batch: bad nixos-rebuild args" >&2; exit 2; }
        ;;
    esac
    _pb_ops+=("${_pb_i}")
    _pb_i=$(( _pb_i + 1 + _pb_ar ))
  done
  for _pb_i in "${_pb_ops[@]}"; do
    _pb_op="${_pb_args[_pb_i]}"
    _pb_a1="${_pb_args[_pb_i+1]}"; _pb_a2="${_pb_args[_pb_i+2]:-}"; _pb_a3="${_pb_args[_pb_i+3]:-}"; _pb_a4="${_pb_args[_pb_i+4]:-}"
    case "$_pb_op" in
      install-model)
        mkdir -p -- "$(dirname -- "$_pb_a2")"
        if [[ "$_pb_a4" == move ]]; then mv -- "$_pb_a1" "$_pb_a2"; else cp -L -- "$_pb_a1" "$_pb_a2"; fi || exit 1
        chmod 0644 -- "$_pb_a2" || exit 1
        if [[ -n "$_pb_a3" ]]; then
          printf '%s\n' "$_pb_a3" > "${_pb_a2}.source-meta" && chmod 0644 -- "${_pb_a2}.source-meta" || exit 1
        fi
        ;;
      facts-perms)
        chown -- "${_pb_a2}:${_pb_a3}" "$_pb_a1" && chmod 0644 -- "$_pb_a1" || exit 1
        ;;
      hwconf-copy)
        cp -- "$_pb_a1" "$_pb_a2" && chown -- "$_pb_a3" "$_pb_a2" || exit 1
        ;;
      nixos-rebuild)
        nixos-rebuild "$_pb_a1" --flake "$_pb_a2" || exit $?
        ;;
    esac
  done
  exit 0
fi

HOST_NAME="${HOSTNAME_OVERRIDE:-$(hostname -s 2>/dev/null || hostname)}"
PRIMARY_USER="${PRIMARY_USER_OVERRIDE:-${SUDO_USER:-${USER:-$(id -un)}}}"
PROFILE="${PROFILE_OVERRIDE:-ai-dev}"
FLAKE_REF="path:${REPO_ROOT}"
MODE="switch" # switch|build|boot
RUN_HEALTH_CHECK=true
RUN_DISCOVERY=true
UPDATE_FLAKE_LOCK=false
RUN_PHASE0_DISKO=false
RUN_SECUREBOOT_ENROLL=false
RUN_FLATPAK_SYNC=true
RUN_READINESS_ANALYSIS=true
RUN_AI_SECRETS_BOOTSTRAP=true
FORCE_AI_SECRETS_BOOTSTRAP=false
SKIP_MODEL_SELECTION="${SKIP_MODEL_SELECTION:-false}"
# Heavy GGUF downloads default to the post-install dashboard (AI Command Center -> Models).
SKIP_MODEL_DOWNLOAD="${SKIP_MODEL_DOWNLOAD:-true}"
ENFORCE_PRE_DEPLOY_DRY_RUN=true
ENFORCE_PRE_DEPLOY_HOME_DRY_RUN=true
PRE_DEPLOY_PREFLIGHT_ONLY=false
SELF_CHECK_ONLY=false
PRE_DEPLOY_LOOP_MAX_PASSES="${PRE_DEPLOY_LOOP_MAX_PASSES:-3}"
PRE_DEPLOY_LOOP_RETRY_SECONDS="${PRE_DEPLOY_LOOP_RETRY_SECONDS:-2}"
ENABLE_PREFLIGHT_AUTO_REMEDIATION=false
ANALYZE_ONLY=false
SKIP_ROADMAP_VERIFICATION=false
RECOVERY_MODE=false
ALLOW_PREVIOUS_BOOT_FSCK_FAILURE=false
# sudo credential caching is disabled (timestamp_timeout=0): priming/keep-alive
# cannot hold a ticket, so every privileged step prompts on its own.
PRIME_SUDO_EARLY="${PRIME_SUDO_EARLY:-false}"
KEEP_SUDO_ALIVE="${KEEP_SUDO_ALIVE:-false}"
PRE_DEPLOY_PARALLEL_VALIDATION="${PRE_DEPLOY_PARALLEL_VALIDATION:-true}"
DISCOVERY_CACHE_TTL_SECONDS="${DISCOVERY_CACHE_TTL_SECONDS:-1800}"
PRECHECK_SHADOW_WITH_SUDO_PROMPT="${PRECHECK_SHADOW_WITH_SUDO_PROMPT:-false}"
SKIP_SYSTEM_SWITCH=false
SKIP_HOME_SWITCH=false
NIXOS_TARGET_OVERRIDE=""
HM_TARGET_OVERRIDE=""
HOST_EXPLICIT=false
AUTO_GUI_SWITCH_FALLBACK="${AUTO_GUI_SWITCH_FALLBACK:-false}"
ALLOW_GUI_SWITCH="${ALLOW_GUI_SWITCH:-true}"
HOME_MANAGER_BACKUP_EXTENSION="${HOME_MANAGER_BACKUP_EXTENSION:-backup-$(date +%Y%m%d%H%M%S)}"
REQUIRE_HOME_MANAGER_CLI="${REQUIRE_HOME_MANAGER_CLI:-false}"
PREFER_NIX_RUN_HOME_MANAGER="${PREFER_NIX_RUN_HOME_MANAGER:-true}"
resolve_home_manager_nix_run_ref() {
  local hm_url=""
  if [[ -f "${REPO_ROOT}/flake.nix" ]]; then
    hm_url="$(sed -nE 's|.*"(github:nix-community/home-manager/[^"]+)".*|\1|p' "${REPO_ROOT}/flake.nix" | head -n 1)"
  fi
  if [[ -n "${hm_url}" ]]; then
    printf '%s#home-manager\n' "${hm_url}"
  else
    printf '%s\n' "github:nix-community/home-manager/release-26.11#home-manager"
  fi
}
HOME_MANAGER_NIX_RUN_REF="${HOME_MANAGER_NIX_RUN_REF:-$(resolve_home_manager_nix_run_ref)}"
AI_SECRETS_BOOTSTRAP_STATUS="not-evaluated"
SUDO_KEEPALIVE_PID=""
AI_STACK_DATA_DIR="${AI_STACK_DATA_DIR:-/var/lib/ai-stack}"
DEPLOY_START_EPOCH="$(date +%s)"
declare -a PHASE_TIMINGS=()
POST_FLIGHT_MODE="${POST_FLIGHT_MODE:-declarative}" # declarative|inline|both
POST_FLIGHT_HEALTH_POLICY="${POST_FLIGHT_HEALTH_POLICY:-strict}" # strict|warn
STATEFUL_DOWNGRADE_POLICY="${STATEFUL_DOWNGRADE_POLICY:-strict}" # strict|warn
POST_FLIGHT_REBUILD_TIMEOUT_SECONDS="${POST_FLIGHT_REBUILD_TIMEOUT_SECONDS:-900}"
POST_FLIGHT_REPORT_TIMEOUT_SECONDS="${POST_FLIGHT_REPORT_TIMEOUT_SECONDS:-60}"
POST_FLIGHT_SEED_TIMEOUT_SECONDS="${POST_FLIGHT_SEED_TIMEOUT_SECONDS:-120}"
POST_FLIGHT_CONVERGE_START_DELAY_SECONDS="${POST_FLIGHT_CONVERGE_START_DELAY_SECONDS:-2}"
POST_SWITCH_REPO_SERVICE_RESTART_TIMEOUT_SECONDS="${POST_SWITCH_REPO_SERVICE_RESTART_TIMEOUT_SECONDS:-90}"
POST_SWITCH_REPO_CAPABILITY_VERIFY_TIMEOUT_SECONDS="${POST_SWITCH_REPO_CAPABILITY_VERIFY_TIMEOUT_SECONDS:-45}"
POST_SWITCH_REPO_CAPABILITY_RETRY_COUNT="${POST_SWITCH_REPO_CAPABILITY_RETRY_COUNT:-2}"
ACTIVATION_MEMORY_RELIEF_ENABLED="${ACTIVATION_MEMORY_RELIEF_ENABLED:-true}"
ACTIVATION_MEMORY_RELIEF_UNITS="${ACTIVATION_MEMORY_RELIEF_UNITS:-llama-cpp.service}"
declare -a ACTIVATION_MEMORY_RELIEF_PAUSED_UNITS=()
COMPLETION_PRINT_TEST_RESULTS="${COMPLETION_PRINT_TEST_RESULTS:-true}"
COMPLETION_TEST_MODE="${COMPLETION_TEST_MODE:-summary}" # summary|full|off
COMPLETION_TEST_HEALTH_TIMEOUT_SECONDS="${COMPLETION_TEST_HEALTH_TIMEOUT_SECONDS:-45}"
COMPLETION_TEST_REPORT_TIMEOUT_SECONDS="${COMPLETION_TEST_REPORT_TIMEOUT_SECONDS:-45}"
UI_COLOR_RESET=""
UI_COLOR_INFO=""
UI_COLOR_SECTION=""
UI_COLOR_SUCCESS=""
UI_COLOR_WARN=""
UI_COLOR_ERROR=""

AUTO_STAGED_FLAKE_PATH=""
# Tracks untracked files we temporarily add so Nix can evaluate local git flakes.
# We unstage them on exit to avoid leaving a dirty index that blocks `git pull --rebase`.
declare -a AUTO_STAGED_FLAKE_FILES=()

# Generated host file restore policy:
#   auto  -> restore only for --analyze-only runs
#   true  -> always restore generated files on exit (temporary projection)
#   false -> persist generated files to repo (declarative update)
RESTORE_GENERATED_REPO_FILES="${RESTORE_GENERATED_REPO_FILES:-auto}"
GENERATED_FILE_SNAPSHOT_DIR=""
declare -a GENERATED_FILE_SNAPSHOT_TARGETS=()
FLAKE_PROJECTION_DIR=""

usage() {
  cat <<'USAGE'
Usage: ./nixos-quick-deploy.sh [options]

Flake-first deployment entrypoint for both:
- fresh NixOS bootstrap (minimal host, missing optional tooling)
- ongoing updates/upgrades on already-deployed systems

No template rendering. No legacy phase path.

Options:
  --host NAME             Hostname for flake target (default: current host)
  --user NAME             Home Manager user (default: current user)
  --profile NAME          Profile: ai-dev | gaming | minimal (default: ai-dev)
  --nixos-target NAME     Explicit nixosConfigurations target override
  --home-target NAME      Explicit homeConfigurations target override
  --flake-ref REF         Flake ref (default: path:<repo-root>)
  --update-lock           Update flake.lock before build/switch
  --boot                  Build and stage next boot generation (no live switch)
  --recovery-mode         Force recovery-safe facts (root fsck skip + initrd emergency shell)
  --allow-prev-fsck-fail  Continue even if previous boot had root fsck failure
  --phase0-disko          Run optional disko pre-install partition/apply step (destructive)
  --enroll-secureboot-keys
                          Run optional sbctl key enrollment when secure boot is enabled
  --build-only            Run dry-build/home build instead of switch
  --allow-gui-switch      Allow live switch from graphical session
  --no-gui-fallback       Disable auto-fallback to --boot in graphical session
  --skip-system-switch    Skip system apply/build action
  --skip-home-switch      Skip Home Manager apply/build action
  --skip-health-check     Skip post-switch health check script
  --require-home-manager-cli
                          Fail if home-manager binary is not already in PATH
  --skip-discovery        Skip hardware facts discovery
  --skip-flatpak-sync     Skip declarative Flatpak profile sync
  --skip-readiness-check  Skip bootstrap/deploy readiness analysis preflight
  --skip-model-selection  Keep current model selections; do not prompt in Phase 1
  --skip-model-download   Skip Phase 1 and post-switch model downloads (default; use the dashboard)
  --download-models       Download GGUF models during install (default: defer to dashboard Models panel)
  --skip-ai-secrets-bootstrap
                          Skip interactive AI stack secrets bootstrap prompt
  --ai-secrets-bootstrap  Enable interactive AI stack secrets bootstrap prompt
  --force-ai-secrets-bootstrap
                          Force interactive AI stack secrets bootstrap prompt
  --analyze-only          Run readiness analysis and exit (no build/switch)
  --skip-pre-deploy-dry-run
                          Skip mandatory nixos/home dry-build preflight gate
                          (emergency use only)
  --skip-pre-deploy-home-dry-run
                          Skip Home Manager dry-build during preflight gate
  --preflight-only        Run mandatory pre-deploy validation loop and exit
                          (no switch/boot/home activation)
  --self-check            Validate script runtime contract (function wiring/order)
                          and exit without sudo/build/switch
  --enable-preflight-auto-remediation
                          Run scripts/governance/preflight-auto-remediate.sh between
                          failed preflight loop passes when available
  --preflight-loop-max-passes N
                          Maximum preflight loop passes (default: 3)
  --preflight-loop-retry-seconds N
                          Delay between failed preflight passes (default: 2)
  --skip-roadmap-verification
                          Skip flake-first roadmap completion verification preflight
  --list-phases           Print the declarative phase inventory and exit
  --version               Print script version and exit
  --restore-generated-files
                          Restore generated host files on exit (temporary run projection)
  --persist-generated-files
                          Persist generated host files after run (declarative update)
  --post-flight-mode MODE
                          Post-flight behavior: declarative | inline | both
  -h, --help              Show this help

Environment overrides:
  ALLOW_GUI_SWITCH=true     Allow live switch from graphical session (default)
  AUTO_GUI_SWITCH_FALLBACK=false
                            Keep switch mode in graphical sessions (default)
  ENFORCE_PRE_DEPLOY_DRY_RUN=true
                            Require nixos/home dry-build preflight before switch/boot
                            (recommended default)
  ENFORCE_PRE_DEPLOY_HOME_DRY_RUN=true
                            Include Home Manager dry-build in preflight gate (default)
  PRE_DEPLOY_LOOP_MAX_PASSES=3
                            Number of dry-run/fix/retry passes before failing
  PRE_DEPLOY_LOOP_RETRY_SECONDS=2
                            Sleep seconds between failed preflight passes
  ENABLE_PREFLIGHT_AUTO_REMEDIATION=false
                            Run scripts/governance/preflight-auto-remediate.sh between passes
  PRIME_SUDO_EARLY=false    No effect while sudo caching is disabled (timestamp_timeout=0)
  KEEP_SUDO_ALIVE=false     No effect while sudo caching is disabled (timestamp_timeout=0)
  PRE_DEPLOY_PARALLEL_VALIDATION=true
                            Run system + Home Manager preflight builds in parallel
  DISCOVERY_CACHE_TTL_SECONDS=1800
                            Skip rediscovery when host/profile facts were refreshed recently
  PRECHECK_SHADOW_WITH_SUDO_PROMPT=false
                            Allow password prompt for /etc/shadow prechecks
  SKIP_MODEL_SELECTION=false
  SKIP_MODEL_DOWNLOAD=true
                            Keep current model selections and skip the Phase 1
                            interactive prompt when set to true.
  MIN_ACTIVATION_MEM_AVAILABLE_MB=1024
                            Warn in readiness analysis when available memory falls
                            below this threshold before live activation.
  ACTIVATION_MEMORY_RELIEF_ENABLED=true
                            Pause selected high-memory services before live switch
                            and resume them afterward.
  ACTIVATION_MEMORY_RELIEF_UNITS="llama-cpp.service"
                            Space-separated unit list paused during live switch
                            when memory relief is enabled.
  HOME_MANAGER_BACKUP_EXTENSION=backup-<timestamp>
                            Backup suffix used for Home Manager file collisions.
                            Default is timestamped per run to prevent clobbering
                            existing *.backup files.
  REQUIRE_HOME_MANAGER_CLI=false
                            Require home-manager command in PATH (disable fallback paths)
  PREFER_NIX_RUN_HOME_MANAGER=true
                            Try `nix run` home-manager before activation fallback when CLI missing
  HOME_MANAGER_NIX_RUN_REF=github:nix-community/home-manager/release-26.11#home-manager
                            Flake ref used for nix-run Home Manager fallback
  POST_FLIGHT_MODE=declarative
                            Post-flight behavior: declarative|inline|both
                            declarative (default): trigger ai-post-deploy-converge service
                            inline: run seed/reindex/report directly in this script
                            both: trigger service and run inline fallbacks
  POST_FLIGHT_SEED_TIMEOUT_SECONDS=120
                            Timeout for inline routing seed task
  POST_SWITCH_REPO_SERVICE_RESTART_TIMEOUT_SECONDS=90
                            Per-service timeout for mutable repo-backed AI restarts
  POST_SWITCH_REPO_CAPABILITY_VERIFY_TIMEOUT_SECONDS=45
                            Timeout for each mutable repo-backed capability probe
  POST_SWITCH_REPO_CAPABILITY_RETRY_COUNT=2
                            Maximum restart+verify attempts for repo-backed AI services
  POST_FLIGHT_REBUILD_TIMEOUT_SECONDS=900
                            Timeout for inline Qdrant rebuild task
  POST_FLIGHT_REPORT_TIMEOUT_SECONDS=60
                            Timeout for inline aq-report generation
  COMPLETION_PRINT_TEST_RESULTS=true
                            Print completion test output before exit
  COMPLETION_TEST_MODE=summary
                            completion test output: summary|full|off
  COMPLETION_TEST_HEALTH_TIMEOUT_SECONDS=45
                            Timeout for completion MCP health check
  COMPLETION_TEST_REPORT_TIMEOUT_SECONDS=45
                            Timeout for completion ai report print
  ALLOW_ROOT_DEPLOY=true    Allow running this script as root (not recommended)
  BOOT_ESP_MIN_FREE_MB=128  Override minimum required free space on ESP
  RESTORE_GENERATED_REPO_FILES=auto
                            auto: restore only for --analyze-only runs
                            true: always restore generated files on exit
                            false: persist generated files after run
USAGE
}

print_version() {
  printf 'nixos-quick-deploy.sh %s\n' "${SCRIPT_VERSION}"
}

list_phases() {
  local phases_dir="${REPO_ROOT}/phases"
  if [[ ! -d "${phases_dir}" ]]; then
    printf 'No phases directory found at %s\n' "${phases_dir}" >&2
    return 1
  fi

  printf 'Declarative phase inventory:\n'
  find "${phases_dir}" -maxdepth 1 -type f -name 'phase-*.sh' -printf '%f\n' | sort
}

log() {
  printf '[clean-deploy] %b%s%b\n' "${UI_COLOR_INFO}" "$*" "${UI_COLOR_RESET}"
}

die() {
  printf '[clean-deploy] %bERROR%b: %s\n' "${UI_COLOR_ERROR}" "${UI_COLOR_RESET}" "$*" >&2
  exit 1
}

section() {
  printf '\n[clean-deploy] %b%s%b\n' "${UI_COLOR_SECTION}" "==== $* ====" "${UI_COLOR_RESET}"
}

log_success() {
  printf '[clean-deploy] %bOK%b: %s\n' "${UI_COLOR_SUCCESS}" "${UI_COLOR_RESET}" "$*"
}

log_warn() {
  printf '[clean-deploy] %bWARN%b: %s\n' "${UI_COLOR_WARN}" "${UI_COLOR_RESET}" "$*"
}

setup_ui() {
  UI_COLOR_RESET=""
  UI_COLOR_INFO=""
  UI_COLOR_SECTION=""
  UI_COLOR_SUCCESS=""
  UI_COLOR_WARN=""
  UI_COLOR_ERROR=""
  if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
    UI_COLOR_RESET=$'\033[0m'
    UI_COLOR_INFO=$'\033[1;37m'
    UI_COLOR_SECTION=$'\033[1;36m'
    UI_COLOR_SUCCESS=$'\033[1;32m'
    UI_COLOR_WARN=$'\033[1;33m'
    UI_COLOR_ERROR=$'\033[1;31m'
  fi
}

has_timeout_cmd() {
  command -v timeout >/dev/null 2>&1
}

run_with_timeout_if_available() {
  local timeout_secs="$1"
  shift
  if has_timeout_cmd && [[ "${timeout_secs}" =~ ^[0-9]+$ ]] && (( timeout_secs > 0 )); then
    timeout "${timeout_secs}" "$@"
  else
    "$@"
  fi
}

run_timed_step() {
  local label="$1"
  shift
  local start_epoch end_epoch rc duration
  log ">> ${label} (start)"
  start_epoch="$(date +%s)"
  set +e
  "$@"
  rc=$?
  set -e
  end_epoch="$(date +%s)"
  duration=$(( end_epoch - start_epoch ))
  PHASE_TIMINGS+=("${label}:${duration}:${rc}")
  if [[ "${rc}" -eq 0 ]]; then
    log_success "${label} completed in ${duration}s"
  else
    log_warn "${label} failed in ${duration}s (rc=${rc})"
  fi
  return "${rc}"
}

discovery_cache_file() {
  local cache_root host_s profile_s
  cache_root="${XDG_CACHE_HOME:-${HOME}/.cache}/nixos-quick-deploy"
  host_s="$(printf '%s' "${HOST_NAME}" | tr -c '[:alnum:]._-' '_')"
  profile_s="$(printf '%s' "${PROFILE}" | tr -c '[:alnum:]._-' '_')"
  printf '%s/discovery-%s-%s-%s.stamp\n' "${cache_root}" "${host_s}" "${profile_s}" "$(printf '%s' "${PRIMARY_USER}" | tr -c '[:alnum:]._-' '_')"
}

should_skip_discovery_by_cache() {
  [[ "${RUN_DISCOVERY}" == true ]] || return 1
  [[ "${DISCOVERY_CACHE_TTL_SECONDS}" =~ ^[0-9]+$ ]] || return 1
  (( DISCOVERY_CACHE_TTL_SECONDS > 0 )) || return 1

  # Any explicit AI override means discovery should run and refresh facts.
  if [[ -n "${AI_STACK_ENABLED_OVERRIDE:-}" || -n "${AI_BACKEND_OVERRIDE:-}" || -n "${AI_MODELS_OVERRIDE:-}" ||
        -n "${AI_UI_ENABLED_OVERRIDE:-}" || -n "${AI_VECTOR_DB_ENABLED_OVERRIDE:-}" ]]; then
    return 1
  fi

  local facts_file cache_file last_run now_epoch age
  facts_file="${REPO_ROOT}/nix/hosts/${HOST_NAME}/facts.nix"
  [[ -f "${facts_file}" ]] || return 1

  cache_file="$(discovery_cache_file)"
  [[ -f "${cache_file}" ]] || return 1
  last_run="$(cat "${cache_file}" 2>/dev/null || true)"
  [[ "${last_run}" =~ ^[0-9]+$ ]] || return 1

  now_epoch="$(date +%s)"
  age=$(( now_epoch - last_run ))
  (( age < DISCOVERY_CACHE_TTL_SECONDS ))
}

mark_discovery_cache() {
  local cache_file cache_root
  cache_file="$(discovery_cache_file)"
  cache_root="$(dirname "${cache_file}")"
  mkdir -p "${cache_root}" 2>/dev/null || true
  date +%s > "${cache_file}" 2>/dev/null || true
}

prepare_filtered_flake_projection() {
  local flake_path
  flake_path="$(resolve_local_flake_path "${FLAKE_REF}")"
  [[ -n "${flake_path}" && -d "${flake_path}" ]] || return 0

  if [[ -n "${FLAKE_PROJECTION_DIR}" && -d "${FLAKE_PROJECTION_DIR}" ]]; then
    rm -rf "${FLAKE_PROJECTION_DIR}" >/dev/null 2>&1 || true
    FLAKE_PROJECTION_DIR=""
  fi

  FLAKE_PROJECTION_DIR="$(mktemp -d)"
  (
    cd "${flake_path}"
    tar \
      --exclude=.git \
      --exclude=.aidb \
      --exclude=.coverage \
      --exclude=.cache \
      --exclude=.direnv \
      --exclude=result \
      --exclude='result-*' \
      -cf - .
  ) | (
    cd "${FLAKE_PROJECTION_DIR}"
    tar -xf -
  )

  FLAKE_REF="path:${FLAKE_PROJECTION_DIR}"
  log "Prepared filtered flake projection for evaluation/builds at ${FLAKE_PROJECTION_DIR}"
}

print_deploy_completion_summary() {
  local end_epoch elapsed
  end_epoch="$(date +%s)"
  elapsed=$(( end_epoch - DEPLOY_START_EPOCH ))
  log "Execution time: ${elapsed}s"

  local telemetry_dir latest_report latest_converge latest_tooling
  telemetry_dir="${AI_STACK_DATA_DIR}/hybrid/telemetry"
  latest_report="${telemetry_dir}/latest-aq-report.json"
  latest_converge="${telemetry_dir}/post-deploy-converge-latest.json"
  latest_tooling="${telemetry_dir}/ai-tooling-prime-latest.json"

  if [[ -f "${latest_report}" ]]; then
    log "Latest report snapshot: ${latest_report}"
  fi
  if [[ -f "${latest_converge}" ]]; then
    log "Latest convergence summary: ${latest_converge}"
  fi
  if [[ -f "${latest_tooling}" ]]; then
    log "Latest tooling snapshot: ${latest_tooling}"
  fi

  if (( ${#PHASE_TIMINGS[@]} > 0 )); then
    log "Phase timings:"
    printf '[clean-deploy]   %-38s %-8s %-6s\n' "Step" "Duration" "RC"
    printf '[clean-deploy]   %-38s %-8s %-6s\n' "--------------------------------------" "--------" "------"
    local item label duration rc
    for item in "${PHASE_TIMINGS[@]}"; do
      label="${item%%:*}"
      duration="$(printf '%s' "${item}" | cut -d: -f2)"
      rc="$(printf '%s' "${item}" | cut -d: -f3)"
      printf '[clean-deploy]   %-38s %-8s %-6s\n' "${label}" "${duration}s" "${rc}"
    done
  fi
}

print_completion_test_results() {
  [[ "${RUN_HEALTH_CHECK}" == true ]] || return 0
  [[ "${COMPLETION_PRINT_TEST_RESULTS}" == "true" ]] || return 0
  [[ "${COMPLETION_TEST_MODE}" != "off" ]] || return 0

  local health_script="${REPO_ROOT}/scripts/testing/check-mcp-health.sh"
  local report_script="${REPO_ROOT}/scripts/ai/aq-report"
  local qa_script="${REPO_ROOT}/scripts/ai/aq-qa"
  local output

  _print_report_summary_from_json() {
    local json="$1"
    local routing_local routing_remote cache_hit hint_rate eval_latest eval_trend
    local intent_cov security_cache recommendations top_hint top_hint_count
    local semantic_route_calls hint_diversity_status hint_dominant_share hint_unique
    local cache_hits cache_misses cache_total cache_summary
    local recent_hint_window recent_hint_total recent_hint_status recent_hint_dominant_share
    local recent_hint_adoption_total recent_hint_adoption_rate hint_adoption_label
    local historical_hint_watch_has_items historical_hint_watch_window historical_hint_watch_id historical_hint_watch_share historical_hint_watch_alt
    local recent_route_window recent_route_local recent_route_remote recent_route_label
    local rag_posture_status rag_posture_recent rag_posture_gaps rag_posture_label
    local rag_recent_route rag_recent_tree rag_recent_memory rag_mix_label
    local rag_memory_share rag_prewarm_prompt rag_prewarm_label
    local feedback_accel_status feedback_accel_trend feedback_accel_failures feedback_accel_lessons feedback_accel_label
    local gap_remediation_status gap_remediation_count gap_remediation_top gap_remediation_label
    local retrieval_breadth_avg retrieval_breadth_profile retrieval_breadth_label
    local provider_fallback_window provider_fallback_count provider_fallback_pct provider_fallback_status provider_fallback_label
    local remote_profile_window remote_profile_top remote_profile_calls remote_profile_success remote_profile_label
    local continue_editor_available continue_editor_healthy continue_editor_failed continue_editor_total continue_editor_first_fail continue_editor_label
    local agent_lesson_label
    local workflow_review_required workflow_reviewed workflow_accepted workflow_rejected workflow_pending
    local workflow_top_review_type workflow_patch_reviews workflow_accepted_task_class workflow_accepted_reviewed_profile
    local i=0

    routing_local="$(printf '%s' "${json}" | jq -r '.routing.local_n // 0')"
    routing_remote="$(printf '%s' "${json}" | jq -r '.routing.remote_n // 0')"
    cache_hit="$(printf '%s' "${json}" | jq -r '.cache.hit_pct // 0')"
    cache_hits="$(printf '%s' "${json}" | jq -r '.cache.hits // 0')"
    cache_misses="$(printf '%s' "${json}" | jq -r '.cache.misses // 0')"
    hint_rate="$(printf '%s' "${json}" | jq -r '.hint_adoption.adoption_pct // 0')"
    eval_latest="$(printf '%s' "${json}" | jq -r '.eval_trend.latest_pct // "n/a"')"
    eval_trend="$(printf '%s' "${json}" | jq -r '.eval_trend.trend // "unknown"')"
    intent_cov="$(printf '%s' "${json}" | jq -r '.intent_contract_compliance.contract_coverage_pct // "n/a"')"
    workflow_review_required="$(printf '%s' "${json}" | jq -r '.intent_contract_compliance.reviewer_gate_required_runs // 0')"
    workflow_reviewed="$(printf '%s' "${json}" | jq -r '.intent_contract_compliance.sessions_with_reviews // 0')"
    workflow_accepted="$(printf '%s' "${json}" | jq -r '.intent_contract_compliance.accepted_reviews // 0')"
    workflow_rejected="$(printf '%s' "${json}" | jq -r '.intent_contract_compliance.rejected_reviews // 0')"
    workflow_pending="$(printf '%s' "${json}" | jq -r '.intent_contract_compliance.pending_reviews // 0')"
    workflow_top_review_type="$(printf '%s' "${json}" | jq -r '.intent_contract_compliance.top_review_types[0] | if . then "\(.[0])(\(.[1]))" else empty end')"
    workflow_patch_reviews="$(printf '%s' "${json}" | jq -r '"accepted=\(.intent_contract_compliance.accepted_patch_reviews // 0) rejected=\(.intent_contract_compliance.rejected_patch_reviews // 0)"')"
    workflow_accepted_task_class="$(printf '%s' "${json}" | jq -r '.intent_contract_compliance.accepted_task_classes[0] | if . then "\(.[0])(\(.[1]))" else empty end')"
    workflow_accepted_reviewed_profile="$(printf '%s' "${json}" | jq -r '.intent_contract_compliance.accepted_by_reviewed_profile[0] | if . then "\(.[0])(\(.[1]))" else empty end')"
    security_cache="$(printf '%s' "${json}" | jq -r '.tool_security_auditor.cache_hit_pct // "n/a"')"
    semantic_route_calls="$(printf '%s' "${json}" | jq -r '.semantic_tooling_autorun.route_calls // 0')"
    hint_unique="$(printf '%s' "${json}" | jq -r '.hint_diversity.unique_hints // 0')"
    hint_dominant_share="$(printf '%s' "${json}" | jq -r '.hint_diversity.dominant_share_pct // "n/a"')"
    hint_diversity_status="$(printf '%s' "${json}" | jq -r '.hint_diversity.status // "unknown"')"
    recent_hint_window="$(printf '%s' "${json}" | jq -r '.recent_hint_diversity.window // "1h"')"
    recent_hint_total="$(printf '%s' "${json}" | jq -r '.recent_hint_diversity.total_injections // 0')"
    recent_hint_status="$(printf '%s' "${json}" | jq -r '.recent_hint_diversity.status // "unknown"')"
    recent_hint_dominant_share="$(printf '%s' "${json}" | jq -r '.recent_hint_diversity.dominant_share_pct // "n/a"')"
    recent_hint_adoption_total="$(printf '%s' "${json}" | jq -r '.recent_hint_adoption.total // 0')"
    recent_hint_adoption_rate="$(printf '%s' "${json}" | jq -r '.recent_hint_adoption.adoption_pct // "n/a"')"
    recent_route_window="$(printf '%s' "${json}" | jq -r '.recent_routing.window // "1h"')"
    recent_route_local="$(printf '%s' "${json}" | jq -r '.recent_routing.local_n // 0')"
    recent_route_remote="$(printf '%s' "${json}" | jq -r '.recent_routing.remote_n // 0')"
    routing_24h_local="$(printf '%s' "${json}" | jq -r '.routing_windows.windows["24h"].local_n // 0')"
    routing_24h_remote="$(printf '%s' "${json}" | jq -r '.routing_windows.windows["24h"].remote_n // 0')"
    routing_7d_local="$(printf '%s' "${json}" | jq -r '.routing_windows.windows["7d"].local_n // 0')"
    routing_7d_remote="$(printf '%s' "${json}" | jq -r '.routing_windows.windows["7d"].remote_n // 0')"
    rag_posture_status="$(printf '%s' "${json}" | jq -r '.rag_posture.status // "unknown"')"
    rag_posture_recent="$(printf '%s' "${json}" | jq -r '.rag_posture.recent_retrieval_calls // 0')"
    rag_posture_gaps="$(printf '%s' "${json}" | jq -r '.rag_posture.actionable_gap_count // 0')"
    rag_recent_route="$(printf '%s' "${json}" | jq -r '.rag_posture.retrieval_mix.recent.route_search // 0')"
    rag_recent_tree="$(printf '%s' "${json}" | jq -r '.rag_posture.retrieval_mix.recent.tree_search // 0')"
    rag_recent_memory="$(printf '%s' "${json}" | jq -r '.rag_posture.retrieval_mix.recent.recall_agent_memory // 0')"
    rag_memory_share="$(printf '%s' "${json}" | jq -r '.rag_posture.memory_recall_share_pct // "n/a"')"
    rag_prewarm_prompt="$(printf '%s' "${json}" | jq -r '.rag_posture.prewarm_candidates[0].id // empty')"
    feedback_accel_status="$(printf '%s' "${json}" | jq -r '.feedback_acceleration.status // "unknown"')"
    feedback_accel_trend="$(printf '%s' "${json}" | jq -r '.feedback_acceleration.trend // "unknown"')"
    feedback_accel_failures="$(printf '%s' "${json}" | jq -r '.feedback_acceleration.recent_failure_count // 0')"
    feedback_accel_lessons="$(printf '%s' "${json}" | jq -r '.feedback_acceleration.promotable_lessons // 0')"
    gap_remediation_status="$(printf '%s' "${json}" | jq -r '.gap_remediation.status // "unknown"')"
    gap_remediation_count="$(printf '%s' "${json}" | jq -r '.gap_remediation.candidate_count // 0')"
    gap_remediation_top="$(printf '%s' "${json}" | jq -r '.gap_remediation.top_strategies[0] | if . then "\(.[0])(\(.[1]))" else empty end')"
    retrieval_breadth_avg="$(printf '%s' "${json}" | jq -r '.route_retrieval_breadth.avg_collection_count // "n/a"')"
    retrieval_breadth_profile="$(printf '%s' "${json}" | jq -r '.route_retrieval_breadth.top_profiles[0] | if . then "\(.[0])(\(.[1]))" else empty end')"
    retrieval_breadth_24h_avg="$(printf '%s' "${json}" | jq -r '.route_retrieval_breadth_windows.windows["24h"].avg_collection_count // "n/a"')"
    retrieval_breadth_24h_profile="$(printf '%s' "${json}" | jq -r '.route_retrieval_breadth_windows.windows["24h"].top_profiles[0] | if . then "\(.[0])(\(.[1]))" else empty end')"
    retrieval_breadth_7d_avg="$(printf '%s' "${json}" | jq -r '.route_retrieval_breadth_windows.windows["7d"].avg_collection_count // "n/a"')"
    retrieval_breadth_7d_profile="$(printf '%s' "${json}" | jq -r '.route_retrieval_breadth_windows.windows["7d"].top_profiles[0] | if . then "\(.[0])(\(.[1]))" else empty end')"
    provider_fallback_window="$(printf '%s' "${json}" | jq -r '.provider_fallback_recovery.window // "1h"')"
    provider_fallback_count="$(printf '%s' "${json}" | jq -r '.provider_fallback_recovery.recovered_count // 0')"
    provider_fallback_pct="$(printf '%s' "${json}" | jq -r '.provider_fallback_recovery.recovered_pct // "n/a"')"
    provider_fallback_status="$(printf '%s' "${json}" | jq -r '(.provider_fallback_recovery.status_counts[0] // empty) | if length == 2 then "\(.[0])=\(.[1])" else empty end')"
    remote_profile_window="$(printf '%s' "${json}" | jq -r '.remote_profile_utilization.window // "1h"')"
    remote_profile_top="$(printf '%s' "${json}" | jq -r '.remote_profile_utilization.top_profiles[0] | if . then "\(.[0])(\(.[1]))" else empty end')"
    remote_profile_calls="$(printf '%s' "${json}" | jq -r '.remote_profile_utilization.total_calls // 0')"
    remote_profile_success="$(printf '%s' "${json}" | jq -r '.remote_profile_utilization.success_pct // "n/a"')"
    remote_profile_24h_top="$(printf '%s' "${json}" | jq -r '.remote_profile_utilization_windows.windows["24h"].top_profiles[0] | if . then "\(.[0])(\(.[1]))" else empty end')"
    remote_profile_24h_success="$(printf '%s' "${json}" | jq -r '.remote_profile_utilization_windows.windows["24h"].success_pct // "n/a"')"
    remote_profile_7d_top="$(printf '%s' "${json}" | jq -r '.remote_profile_utilization_windows.windows["7d"].top_profiles[0] | if . then "\(.[0])(\(.[1]))" else empty end')"
    remote_profile_7d_success="$(printf '%s' "${json}" | jq -r '.remote_profile_utilization_windows.windows["7d"].success_pct // "n/a"')"
    route_latency_window="$(printf '%s' "${json}" | jq -r '.route_search_latency_decomposition.window // "7d"')"
    route_latency_p95="$(printf '%s' "${json}" | jq -r '.route_search_latency_decomposition.overall_p95_ms // "n/a"')"
    route_latency_top="$(printf '%s' "${json}" | jq -r '.route_search_latency_decomposition.breakdown[0] | if . then "\(.label) p95=\(.p95_ms|floor)ms" else empty end')"
    delegated_failure_total="$(printf '%s' "${json}" | jq -r '.delegated_prompt_failures.total_failures // 0')"
    delegated_failure_salvageable="$(printf '%s' "${json}" | jq -r '.delegated_prompt_failures.salvageable_failures // 0')"
    delegated_failure_class="$(printf '%s' "${json}" | jq -r '.delegated_prompt_failures.top_failure_classes[0][0] // empty')"
    delegated_failure_class_count="$(printf '%s' "${json}" | jq -r '.delegated_prompt_failures.top_failure_classes[0][1] // 0')"
    delegated_failure_profile="$(printf '%s' "${json}" | jq -r '.delegated_prompt_failures.top_profiles[0][0] // empty')"
    delegated_failure_24h_total="$(printf '%s' "${json}" | jq -r '.delegated_prompt_failure_windows.windows["24h"].total_failures // 0')"
    delegated_failure_24h_salvageable="$(printf '%s' "${json}" | jq -r '.delegated_prompt_failure_windows.windows["24h"].salvageable_pct // "n/a"')"
    delegated_failure_7d_total="$(printf '%s' "${json}" | jq -r '.delegated_prompt_failure_windows.windows["7d"].total_failures // 0')"
    delegated_failure_7d_salvageable="$(printf '%s' "${json}" | jq -r '.delegated_prompt_failure_windows.windows["7d"].salvageable_pct // "n/a"')"
    continue_editor_available="$(printf '%s' "${json}" | jq -r '.continue_editor.available // false')"
    continue_editor_healthy="$(printf '%s' "${json}" | jq -r '.continue_editor.healthy // false')"
    continue_editor_failed="$(printf '%s' "${json}" | jq -r '.continue_editor.failed_n // 0')"
    continue_editor_total="$(printf '%s' "${json}" | jq -r '.continue_editor.total_checks // 0')"
    continue_editor_first_fail="$(printf '%s' "${json}" | jq -r '(.continue_editor.checks // [] | map(select(.status == "FAIL")) | .[0] // empty) | if .id then "\(.id) \(.description)" else empty end')"
    continue_editor_top_failure_category="$(printf '%s' "${json}" | jq -r '.continue_editor.top_failure_category // empty')"
    continue_editor_24h="$(printf '%s' "${json}" | jq -r '.continue_editor_windows.windows["24h"] | if .available then "\(.healthy_pct)%/\(.samples)" else "none" end')"
    continue_editor_24h_failure_categories="$(printf '%s' "${json}" | jq -r '(.continue_editor_windows.windows["24h"].latest_failure_categories // []) | if length > 0 then map("\(.[0])(\(.[1]))") | join(", ") else empty end')"
    continue_editor_7d="$(printf '%s' "${json}" | jq -r '.continue_editor_windows.windows["7d"] | if .available then "\(.healthy_pct)%/\(.samples)" else "none" end')"
    agent_lesson_label="$(printf '%s' "${json}" | jq -r '
      if .agent_lessons.registry.active_lessons[0].hint_id then
        (.agent_lessons.registry.active_lessons[0] | "\(.agent):\(.state) \(.hint_id)")
      elif .agent_lessons.candidates[0].hint_id then
        (.agent_lessons.candidates[0] | "\(.agent):\(.direction) \(.hint_id)")
      else
        empty
      end
    ')"
    report_generated_at="$(printf '%s' "${json}" | jq -r '.generated_at // empty')"
    recent_health_window="$(printf '%s' "${json}" | jq -r '.recent_health.window // "1h"')"
    recent_health_healthy="$(printf '%s' "${json}" | jq -r '.recent_health.healthy // false')"
    recent_health_slow_n="$(printf '%s' "${json}" | jq -r '(.recent_health.slow_tools // []) | length')"
    recent_health_flaky_n="$(printf '%s' "${json}" | jq -r '(.recent_health.flaky_tools // []) | length')"
    cache_prewarm_enabled_state="$(printf '%s' "${json}" | jq -r '.cache_prewarm.enabled_state // "unknown"')"
    cache_prewarm_active_state="$(printf '%s' "${json}" | jq -r '.cache_prewarm.active_state // "unknown"')"
    historical_watch_has_items="$(printf '%s' "${json}" | jq -r '.historical_watchlist.has_items // false')"
    historical_watch_window="$(printf '%s' "${json}" | jq -r '.historical_watchlist.window // "7d"')"
    historical_watch_flaky_tool="$(printf '%s' "${json}" | jq -r '.historical_watchlist.flaky_tools[0].tool // empty')"
    historical_watch_flaky_ok="$(printf '%s' "${json}" | jq -r '.historical_watchlist.flaky_tools[0].success_pct // empty')"
    historical_watch_flaky_calls="$(printf '%s' "${json}" | jq -r '.historical_watchlist.flaky_tools[0].calls // empty')"
    historical_watch_flaky_invalid="$(printf '%s' "${json}" | jq -r '.historical_watchlist.flaky_tools[0].client_error_count // 0')"
    historical_watch_flaky_status="$(printf '%s' "${json}" | jq -r '.historical_watchlist.flaky_tools[0].reliability_status // empty')"
    historical_watch_flaky_note="$(printf '%s' "${json}" | jq -r '.historical_watchlist.flaky_tools[0].reliability_note // empty')"
    historical_watch_slow_tool="$(printf '%s' "${json}" | jq -r '.historical_watchlist.slow_tools[0].tool // empty')"
    historical_watch_slow_p95="$(printf '%s' "${json}" | jq -r '.historical_watchlist.slow_tools[0].p95_ms // empty')"
    historical_watch_slow_calls="$(printf '%s' "${json}" | jq -r '.historical_watchlist.slow_tools[0].calls // empty')"
    historical_hint_watch_has_items="$(printf '%s' "${json}" | jq -r '.historical_hint_watchlist.has_items // false')"
    historical_hint_watch_window="$(printf '%s' "${json}" | jq -r '.historical_hint_watchlist.window // "7d"')"
    historical_hint_watch_id="$(printf '%s' "${json}" | jq -r '.historical_hint_watchlist.dominant_hint_id // empty')"
    historical_hint_watch_share="$(printf '%s' "${json}" | jq -r '.historical_hint_watchlist.dominant_share_pct // empty')"
    historical_hint_watch_alt="$(printf '%s' "${json}" | jq -r '.historical_hint_watchlist.alternative_hints[0].hint_id // empty')"
    top_hint="$(printf '%s' "${json}" | jq -r '.hint_adoption.top_hints[0][0] // "none"')"
    top_hint_count="$(printf '%s' "${json}" | jq -r '.hint_adoption.top_hints[0][1] // 0')"
    recommendations="$(printf '%s' "${json}" | jq -r '.recommendations[0:3][]?')"
    cache_total=$(( cache_hits + cache_misses ))
    if (( cache_total == 0 )); then
      cache_summary="n/a (0/0; no samples)"
    else
      cache_summary="${cache_hit}% (${cache_hits}/${cache_total})"
    fi
    if (( cache_total > 0 && cache_total < 50 )); then
      cache_summary="${cache_summary}; low sample"
    fi
    rag_posture_label="${rag_posture_status} (recent=${rag_posture_recent}, gaps=${rag_posture_gaps})"
    rag_mix_label="route=${rag_recent_route} tree=${rag_recent_tree} memory=${rag_recent_memory}"
    rag_prewarm_label="${rag_prewarm_prompt:-none}"
    feedback_accel_label="${feedback_accel_status}; trend=${feedback_accel_trend}; failures=${feedback_accel_failures}; lessons=${feedback_accel_lessons}"
    gap_remediation_label="${gap_remediation_status}; candidates=${gap_remediation_count}"
    if [[ -n "${gap_remediation_top}" ]]; then
      gap_remediation_label="${gap_remediation_label}; top=${gap_remediation_top}"
    fi
    retrieval_breadth_label="${retrieval_breadth_avg}"
    if [[ -n "${retrieval_breadth_profile}" ]]; then
      retrieval_breadth_label="${retrieval_breadth_label} (${retrieval_breadth_profile})"
    fi
    retrieval_breadth_trend_label="24h=${retrieval_breadth_24h_avg}"
    if [[ -n "${retrieval_breadth_24h_profile}" ]]; then
      retrieval_breadth_trend_label="${retrieval_breadth_trend_label} (${retrieval_breadth_24h_profile})"
    fi
    retrieval_breadth_trend_label="${retrieval_breadth_trend_label}  7d=${retrieval_breadth_7d_avg}"
    if [[ -n "${retrieval_breadth_7d_profile}" ]]; then
      retrieval_breadth_trend_label="${retrieval_breadth_trend_label} (${retrieval_breadth_7d_profile})"
    fi
    if [[ "${provider_fallback_count}" == "0" ]]; then
      provider_fallback_label="none (${provider_fallback_window})"
    else
      provider_fallback_label="${provider_fallback_count} recovered (${provider_fallback_pct}%"
      if [[ -n "${provider_fallback_status}" ]]; then
        provider_fallback_label="${provider_fallback_label}; upstream ${provider_fallback_status}"
      fi
      provider_fallback_label="${provider_fallback_label})"
    fi
    if [[ "${remote_profile_calls}" == "0" || -z "${remote_profile_top}" ]]; then
      remote_profile_label="none (${remote_profile_window})"
    else
      remote_profile_label="${remote_profile_top}; success=${remote_profile_success}%"
    fi
    remote_profile_trend_label="24h="
    if [[ -n "${remote_profile_24h_top}" ]]; then
      remote_profile_trend_label="${remote_profile_trend_label}${remote_profile_24h_top}/${remote_profile_24h_success}%"
    else
      remote_profile_trend_label="${remote_profile_trend_label}none"
    fi
    remote_profile_trend_label="${remote_profile_trend_label}  7d="
    if [[ -n "${remote_profile_7d_top}" ]]; then
      remote_profile_trend_label="${remote_profile_trend_label}${remote_profile_7d_top}/${remote_profile_7d_success}%"
    else
      remote_profile_trend_label="${remote_profile_trend_label}none"
    fi
    route_latency_label="p95=${route_latency_p95}ms"
    if [[ -n "${route_latency_top}" ]]; then
      route_latency_label="${route_latency_label}; top=${route_latency_top}"
    fi
    if [[ "${delegated_failure_total}" == "0" ]]; then
      delegated_failure_label="none"
    else
      delegated_failure_label="${delegated_failure_total} failure(s)"
      if [[ -n "${delegated_failure_class}" ]]; then
        delegated_failure_label="${delegated_failure_label}; top=${delegated_failure_class}(${delegated_failure_class_count})"
      fi
      if [[ -n "${delegated_failure_profile}" ]]; then
        delegated_failure_label="${delegated_failure_label}; profile=${delegated_failure_profile}"
      fi
      delegated_failure_label="${delegated_failure_label}; salvageable=${delegated_failure_salvageable}"
    fi
    delegated_failure_trend_label="24h=${delegated_failure_24h_total} (${delegated_failure_24h_salvageable}% salvageable)  7d=${delegated_failure_7d_total} (${delegated_failure_7d_salvageable}% salvageable)"
    if [[ "${rag_memory_share}" != "n/a" ]]; then
      rag_memory_share="${rag_memory_share}%"
    fi
    if [[ "${recent_hint_adoption_total}" == "0" ]]; then
      hint_adoption_label="${hint_rate}% (historical)"
    else
      hint_adoption_label="${hint_rate}% (recent ${recent_hint_window}: ${recent_hint_adoption_rate}%)"
    fi
    if [[ "${recent_hint_total}" == "0" ]]; then
      hint_diversity_label="${hint_diversity_status} (historical)"
    else
      hint_diversity_label="${hint_diversity_status}"
    fi
    if (( recent_route_local + recent_route_remote == 0 )); then
      recent_route_label="historical only; no recent route_search traffic in ${recent_route_window}"
    else
      recent_route_label="recent ${recent_route_window}: local=${recent_route_local} remote=${recent_route_remote}"
    fi
    routing_trend_label="24h: local=${routing_24h_local} remote=${routing_24h_remote}  7d: local=${routing_7d_local} remote=${routing_7d_remote}"
    if [[ -n "${report_generated_at}" ]]; then
      report_freshness_label="$(
        python3 - "${report_generated_at}" <<'PY'
from datetime import datetime, timezone
import sys

raw = sys.argv[1]
try:
    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    now = datetime.now(timezone.utc)
    age_s = max(0, int((now - dt).total_seconds()))
    age_m = age_s // 60
    if age_m >= 15:
        print(f"stale ({age_m}m old)")
    else:
        print(f"current ({age_m}m old)")
except Exception:
    print(raw)
PY
      )"
    else
      report_freshness_label="unknown"
    fi
    if [[ "${recent_health_healthy}" == "true" ]]; then
      recent_health_label="clean (${recent_health_window})"
    else
      recent_health_label="slow=${recent_health_slow_n} flaky=${recent_health_flaky_n} (${recent_health_window})"
    fi
    if [[ "${continue_editor_available}" != "true" ]]; then
      continue_editor_label="unavailable"
    elif [[ "${continue_editor_healthy}" == "true" ]]; then
      continue_editor_label="clean (${continue_editor_total}/${continue_editor_total})"
    else
      continue_editor_label="fail=${continue_editor_failed}/${continue_editor_total}"
      if [[ -n "${continue_editor_first_fail}" ]]; then
        continue_editor_label="${continue_editor_label}; ${continue_editor_first_fail}"
      fi
      if [[ -n "${continue_editor_top_failure_category}" ]]; then
        continue_editor_label="${continue_editor_label}; category=${continue_editor_top_failure_category}"
      fi
    fi
    continue_editor_trend_label="24h=${continue_editor_24h}  7d=${continue_editor_7d}"
    if [[ -n "${continue_editor_24h_failure_categories}" ]]; then
      continue_editor_trend_label="${continue_editor_trend_label}; latest24h=${continue_editor_24h_failure_categories}"
    fi
    cache_prewarm_label="${cache_prewarm_enabled_state}/${cache_prewarm_active_state}"

    log "AI stack report (summary):"
    printf '  %-28s %s\n' "Routing" "local=${routing_local} remote=${routing_remote} (${recent_route_label})"
    printf '  %-28s %s\n' "Routing trend" "${routing_trend_label}"
    printf '  %-28s %s\n' "Report freshness" "${report_freshness_label}"
    printf '  %-28s %s\n' "Semantic cache hit rate" "${cache_summary}"
    printf '  %-28s %s\n' "RAG posture" "${rag_posture_label}"
    printf '  %-28s %s\n' "RAG mix (1h)" "${rag_mix_label}"
    printf '  %-28s %s\n' "Feedback acceleration" "${feedback_accel_label}"
    printf '  %-28s %s\n' "Gap remediation" "${gap_remediation_label}"
    printf '  %-28s %s\n' "Retrieval breadth (1h)" "${retrieval_breadth_label}"
    printf '  %-28s %s\n' "Retrieval breadth trend" "${retrieval_breadth_trend_label}"
    printf '  %-28s %s\n' "Memory recall share" "${rag_memory_share}"
    printf '  %-28s %s\n' "Provider fallback (${provider_fallback_window})" "${provider_fallback_label}"
    printf '  %-28s %s\n' "Remote profile use (${remote_profile_window})" "${remote_profile_label}"
    printf '  %-28s %s\n' "Remote profile trend" "${remote_profile_trend_label}"
    printf '  %-28s %s\n' "Route latency (${route_latency_window})" "${route_latency_label}"
    printf '  %-28s %s\n' "Delegated prompt failures" "${delegated_failure_label}"
    printf '  %-28s %s\n' "Delegated failure trend" "${delegated_failure_trend_label}"
    printf '  %-28s %s\n' "Prewarm candidate" "${rag_prewarm_label}"
    if [[ -n "${agent_lesson_label}" ]]; then
      printf '  %-28s %s\n' "Agent lesson" "${agent_lesson_label}"
    fi
    printf '  %-28s %s\n' "Cache prewarm" "${cache_prewarm_label}"
    printf '  %-28s %s\n' "Hint adoption success" "${hint_adoption_label}"
    printf '  %-28s %s (unique=%s dominant=%s%%)\n' "Hint diversity" "${hint_diversity_label}" "${hint_unique}" "${hint_dominant_share}"
    if [[ "${recent_hint_total}" == "0" ]]; then
      printf '  %-28s %s\n' "Recent hint activity (${recent_hint_window})" "none"
      printf '  %-28s %sx %s\n' "Top hint (historical)" "${top_hint_count}" "${top_hint}"
    else
      printf '  %-28s %s (dominant=%s%%)\n' "Recent hint activity (${recent_hint_window})" "${recent_hint_status}" "${recent_hint_dominant_share}"
      printf '  %-28s %sx %s\n' "Top hint" "${top_hint_count}" "${top_hint}"
    fi
    printf '  %-28s %s%% (%s)\n' "Eval latest" "${eval_latest}" "${eval_trend}"
    printf '  %-28s %s%%\n' "Intent-contract coverage" "${intent_cov}"
    printf '  %-28s required=%s reviewed=%s accepted=%s rejected=%s pending=%s\n' \
      "Workflow reviews" \
      "${workflow_review_required}" \
      "${workflow_reviewed}" \
      "${workflow_accepted}" \
      "${workflow_rejected}" \
      "${workflow_pending}"
    if [[ -n "${workflow_top_review_type}" ]]; then
      printf '  %-28s %s; patch=%s\n' "Workflow review mix" "${workflow_top_review_type}" "${workflow_patch_reviews}"
    fi
    if [[ -n "${workflow_accepted_task_class}" || -n "${workflow_accepted_reviewed_profile}" ]]; then
      local workflow_acceptance_label=""
      if [[ -n "${workflow_accepted_task_class}" ]]; then
        workflow_acceptance_label="task=${workflow_accepted_task_class}"
      fi
      if [[ -n "${workflow_accepted_reviewed_profile}" ]]; then
        if [[ -n "${workflow_acceptance_label}" ]]; then
          workflow_acceptance_label="${workflow_acceptance_label}; "
        fi
        workflow_acceptance_label="${workflow_acceptance_label}profile=${workflow_accepted_reviewed_profile}"
      fi
      printf '  %-28s %s\n' "Workflow acceptance" "${workflow_acceptance_label}"
    fi
    printf '  %-28s %s%%\n' "Security-auditor cache hit" "${security_cache}"
    printf '  %-28s %s\n' "Recent health" "${recent_health_label}"
    printf '  %-28s %s\n' "Continue/editor" "${continue_editor_label}"
    printf '  %-28s %s\n' "Continue trend" "${continue_editor_trend_label}"
    if [[ "${historical_watch_has_items}" == "true" ]]; then
      if [[ -n "${historical_watch_flaky_tool}" ]]; then
        historical_watch_label="${historical_watch_flaky_tool} backend OK ${historical_watch_flaky_ok}% (${historical_watch_flaky_calls} valid calls)"
        if [[ "${historical_watch_flaky_invalid}" != "0" ]]; then
          historical_watch_label="${historical_watch_label}; +${historical_watch_flaky_invalid} invalid"
        fi
        if [[ -n "${historical_watch_flaky_status}" ]]; then
          historical_watch_label="${historical_watch_label}; ${historical_watch_flaky_status}"
        fi
        if [[ -n "${historical_watch_flaky_note}" ]]; then
          historical_watch_label="${historical_watch_label}; ${historical_watch_flaky_note}"
        fi
        printf '  %-28s %s\n' \
          "Historical watchlist (${historical_watch_window})" \
          "${historical_watch_label}"
      elif [[ -n "${historical_watch_slow_tool}" ]]; then
        printf '  %-28s %s p95 %sms (%s calls)\n' \
          "Historical watchlist (${historical_watch_window})" \
          "${historical_watch_slow_tool}" \
          "${historical_watch_slow_p95}" \
          "${historical_watch_slow_calls}"
      fi
    fi
    if [[ "${historical_hint_watch_has_items}" == "true" && -n "${historical_hint_watch_id}" ]]; then
      local hint_watch_label
      hint_watch_label="${historical_hint_watch_id} dominant ${historical_hint_watch_share}%"
      if [[ -n "${historical_hint_watch_alt}" ]]; then
        hint_watch_label="${hint_watch_label}; alternate remediation candidate=${historical_hint_watch_alt}"
      fi
      printf '  %-28s %s\n' "Hint watchlist (${historical_hint_watch_window})" "${hint_watch_label}"
    fi
    printf '  %-28s %s\n' "Semantic autorun route calls" "${semantic_route_calls}"

    if [[ -n "${recommendations}" ]]; then
      if [[ "${recommendations}" == "No critical issues detected. System is operating within normal parameters." ]]; then
        log "Top recommended next actions: none"
        return
      fi
      log "Top recommended next actions:"
      while IFS= read -r rec; do
        [[ -z "${rec}" ]] && continue
        i=$((i + 1))
        if (( ${#rec} > 180 )); then
          rec="${rec:0:177}..."
        fi
        printf '  %d. %s\n' "${i}" "${rec}"
      done <<< "${recommendations}"
    fi
  }

  section "Completion Tests"

  if [[ -x "${health_script}" ]]; then
    if [[ "${COMPLETION_TEST_MODE}" == "full" ]]; then
      log "MCP health (full):"
      run_with_timeout_if_available "${COMPLETION_TEST_HEALTH_TIMEOUT_SECONDS}" \
        "${health_script}" --optional || true
    else
      output="$(
        run_with_timeout_if_available "${COMPLETION_TEST_HEALTH_TIMEOUT_SECONDS}" \
          "${health_script}" --optional 2>&1 || true
      )"
      log "MCP health (summary):"
      printf '%s\n' "${output}" | awk '/^Result:|^All required MCP services are healthy\.|^Optional:/{print}'
    fi
  fi

  if [[ -x "${report_script}" ]]; then
    if [[ "${COMPLETION_TEST_MODE}" == "full" ]]; then
      log "AI stack report (full):"
      run_with_timeout_if_available "${COMPLETION_TEST_REPORT_TIMEOUT_SECONDS}" \
        "${report_script}" --since=7d --format=text 2>/dev/null || true
    else
      if command -v jq >/dev/null 2>&1; then
        # Try up to 4 times with progressive delays (services need time to warm up)
        local attempt=1
        local max_attempts=4
        output=""

        # Initial delay to let services initialize
        sleep 2

        while [[ $attempt -le $max_attempts ]] && [[ -z "$output" || ! $(printf '%s' "${output}" | jq -e '.' >/dev/null 2>&1 && echo "valid") ]]; do
          if [[ $attempt -gt 1 ]]; then
            # Progressive delay: 3s, 5s, 8s
            local delay=$((3 + (attempt - 2) * 2))
            sleep "$delay"
          fi

          output="$(
            run_with_timeout_if_available "${COMPLETION_TEST_REPORT_TIMEOUT_SECONDS}" \
              "${report_script}" --since=7d --format=json 2>/dev/null || true
          )"
          ((attempt++))
        done

        if [[ -n "${output}" ]] && printf '%s' "${output}" | jq -e '.' >/dev/null 2>&1; then
          _print_report_summary_from_json "${output}"
        else
          # Only warn if we tried multiple times and still failed
          if [[ $attempt -gt $max_attempts ]]; then
            log_warn "AI report JSON summary unavailable after ${max_attempts} retries; using text fallback."
          fi
          output="$(
            run_with_timeout_if_available "${COMPLETION_TEST_REPORT_TIMEOUT_SECONDS}" \
              "${report_script}" --since=7d --format=text 2>/dev/null || true
          )"
          if [[ -n "${output}" ]]; then
            log "AI stack report (summary):"
            printf '%s\n' "${output}" \
              | awk '/^\[ 2\. Routing Split \]/, /^\[ 3\./ { if ($0 !~ /^\[ 3\./) print }'
            printf '%s\n' "${output}" \
              | awk '/^\[ 3\. Semantic Cache \]/, /^\[ 4\./ { if ($0 !~ /^\[ 4\./) print }'
            printf '%s\n' "${output}" \
              | awk '/^\[ 9\. Hint Adoption/, /^\[ 10\./ { if ($0 !~ /^\[ 10\./) print }'
          fi
        fi
      else
        output="$(
          run_with_timeout_if_available "${COMPLETION_TEST_REPORT_TIMEOUT_SECONDS}" \
            "${report_script}" --since=7d --format=text 2>/dev/null || true
        )"
        if [[ -n "${output}" ]]; then
          log "AI stack report (summary):"
          printf '%s\n' "${output}" \
            | awk '/^\[ 2\. Routing Split \]/, /^\[ 3\./ { if ($0 !~ /^\[ 3\./) print }'
          printf '%s\n' "${output}" \
            | awk '/^\[ 3\. Semantic Cache \]/, /^\[ 4\./ { if ($0 !~ /^\[ 4\./) print }'
          printf '%s\n' "${output}" \
            | awk '/^\[ 9\. Hint Adoption/, /^\[ 10\./ { if ($0 !~ /^\[ 10\./) print }'
        fi
      fi
    fi
  fi

  if [[ -x "${qa_script}" ]]; then
    # Try up to 4 times with progressive delays (services need time to warm up)
    local attempt=1
    local max_attempts=4
    output=""

    # Initial delay to let services initialize
    sleep 2

    while [[ $attempt -le $max_attempts ]] && [[ -z "$output" || ! $(printf '%s' "${output}" | jq -e '.' >/dev/null 2>&1 && echo "valid") ]]; do
      if [[ $attempt -gt 1 ]]; then
        # Progressive delay: 3s, 5s, 8s
        local delay=$((3 + (attempt - 2) * 2))
        sleep "$delay"
      fi

      output="$(
        run_with_timeout_if_available "${COMPLETION_TEST_HEALTH_TIMEOUT_SECONDS}" \
          "${qa_script}" 0 --json 2>/dev/null || true
      )"
      ((attempt++))
    done

    if [[ -n "${output}" ]] && command -v jq >/dev/null 2>&1 && printf '%s' "${output}" | jq -e '.' >/dev/null 2>&1; then
      log "AI stack QA phase 0:"
      printf '  %-28s %s\n' "Pass" "$(printf '%s' "${output}" | jq -r '(.passed // .pass // 0)')"
      printf '  %-28s %s\n' "Fail" "$(printf '%s' "${output}" | jq -r '(.failed // .fail // 0)')"
      printf '  %-28s %s\n' "Skip" "$(printf '%s' "${output}" | jq -r '(.skipped // .skip // 0)')"
    else
      # Only warn if we tried multiple times and still failed
      if [[ $attempt -gt $max_attempts ]] || [[ -z "${output}" ]]; then
        log_warn "AI stack QA phase 0 summary unavailable after ${max_attempts} retries (services may still be initializing)."
      fi
    fi
  fi
}

run_script_runtime_contract_check() {
  local required=(
    run_timed_step
    persist_home_git_credentials_declarative
    run_discovery_step
    run_pre_deploy_validation_loop
    prime_sudo_session
    pause_activation_memory_relief_units
    resume_activation_memory_relief_units
  )
  local missing=()
  local fn
  for fn in "${required[@]}"; do
    if ! declare -F "${fn}" >/dev/null 2>&1; then
      missing+=("${fn}")
    fi
  done
  if (( ${#missing[@]} > 0 )); then
    die "Script runtime contract failed: missing functions: ${missing[*]}"
  fi
  log "Script runtime contract validated: ${#required[@]} required functions present"
}

load_service_endpoints() {
  local endpoints_file="${REPO_ROOT}/config/service-endpoints.sh"
  if [[ -f "${endpoints_file}" ]]; then
    # shellcheck source=config/service-endpoints.sh
    source "${endpoints_file}"
  fi
}

resolve_hybrid_api_key() {
  local key="${HYBRID_API_KEY:-}"
  local key_file="${HYBRID_API_KEY_FILE:-/run/secrets/hybrid_coordinator_api_key}"
  if [[ -z "${key}" && -r "${key_file}" ]]; then
    key="$(tr -d '[:space:]' < "${key_file}")"
  fi
  if [[ -z "${key}" && -r "/run/secrets/hybrid_api_key" ]]; then
    key="$(tr -d '[:space:]' < /run/secrets/hybrid_api_key)"
  fi
  printf '%s' "${key}"
}

hybrid_post_json_capture() {
  local endpoint="$1"
  local payload="$2"
  local output_file="$3"
  local api_key="$4"
  local -a curl_args=(
    -sS
    -o "${output_file}"
    -w "%{http_code}"
    --connect-timeout 3
    --max-time "${POST_SWITCH_REPO_CAPABILITY_VERIFY_TIMEOUT_SECONDS}"
    -H "Content-Type: application/json"
    -X POST
  )
  if [[ -n "${api_key}" ]]; then
    curl_args+=(-H "X-API-Key: ${api_key}")
  fi
  curl "${curl_args[@]}" "${HYBRID_URL%/}${endpoint}" -d "${payload}"
}

verify_repo_backed_ai_service_capabilities_once() {
  load_service_endpoints

  if ! command -v curl >/dev/null 2>&1; then
    die "curl is required to verify repo-backed AI service capabilities."
  fi
  if ! command -v python3 >/dev/null 2>&1; then
    die "python3 is required to verify repo-backed AI service capabilities."
  fi

  if ! systemd_unit_declared ai-hybrid-coordinator.service; then
    log "Skipping repo-backed AI capability verification: ai-hybrid-coordinator.service is not declared"
    return 0
  fi

  if ! systemd_unit_enabled_or_running ai-hybrid-coordinator.service; then
    log "Skipping repo-backed AI capability verification: ai-hybrid-coordinator.service is not enabled for this host"
    return 0
  fi

  local hybrid_api_key workflow_plan_body qa_check_body learning_export_body http_code
  hybrid_api_key="$(resolve_hybrid_api_key)"
  if [[ -z "${hybrid_api_key}" ]]; then
    die "Unable to verify repo-backed AI service capabilities: missing hybrid coordinator API key."
  fi

  workflow_plan_body="$(mktemp)"
  qa_check_body="$(mktemp)"
  learning_export_body="$(mktemp)"
  chmod 0600 "${workflow_plan_body}" "${qa_check_body}" "${learning_export_body}"

  http_code="$(hybrid_post_json_capture \
    "/workflow/plan" \
    '{"query":"validate deploy health and smoke checks after patch"}' \
    "${workflow_plan_body}" \
    "${hybrid_api_key}" || true)"
  if [[ ! "${http_code}" =~ ^2 ]]; then
    log_warn "Repo-backed AI capability check failed: /workflow/plan returned HTTP ${http_code}"
    sed -n '1,40p' "${workflow_plan_body}" >&2 || true
    rm -f "${workflow_plan_body}" "${qa_check_body}" "${learning_export_body}"
    return 1
  fi
  if ! python3 - "${workflow_plan_body}" <<'PY'
import json
import sys

with open(sys.argv[1], "r", encoding="utf-8") as handle:
    payload = json.load(handle)

phases = payload.get("phases", [])
validate_phase = next((phase for phase in phases if phase.get("id") == "validate"), {})
tools = set()
for tool in validate_phase.get("tools", []):
    if isinstance(tool, str):
        name = tool.strip()
    elif isinstance(tool, dict):
        name = str(tool.get("name", "")).strip()
    else:
        name = ""
    if name:
        tools.add(name)
metadata = payload.get("metadata", {})
prompt_coaching = metadata.get("prompt_coaching")

if "qa_check" not in tools:
    raise SystemExit(1)
if not isinstance(prompt_coaching, dict):
    raise SystemExit(2)
PY
  then
    log_warn "Repo-backed AI capability check failed: /workflow/plan is missing validate.qa_check or metadata.prompt_coaching"
    sed -n '1,80p' "${workflow_plan_body}" >&2 || true
    rm -f "${workflow_plan_body}" "${qa_check_body}" "${learning_export_body}"
    return 1
  fi

  if ! "${REPO_ROOT}/scripts/ai/aq-qa" 0 --json > "${qa_check_body}"; then
    log_warn "Repo-backed AI capability check failed: local aq-qa 0 returned non-zero"
    sed -n '1,80p' "${qa_check_body}" >&2 || true
    rm -f "${workflow_plan_body}" "${qa_check_body}" "${learning_export_body}"
    return 1
  fi
  if ! python3 - "${qa_check_body}" <<'PY'
import json
import sys

with open(sys.argv[1], "r", encoding="utf-8") as handle:
    payload = json.load(handle)

if int(payload.get("failed", 0) or 0) != 0:
    raise SystemExit(1)
PY
  then
    log_warn "Repo-backed AI capability check failed: local aq-qa 0 reported failures"
    sed -n '1,80p' "${qa_check_body}" >&2 || true
    rm -f "${workflow_plan_body}" "${qa_check_body}" "${learning_export_body}"
    return 1
  fi

  http_code="$(hybrid_post_json_capture \
    "/learning/export" \
    '{}' \
    "${learning_export_body}" \
    "${hybrid_api_key}" || true)"
  if [[ ! "${http_code}" =~ ^2 ]]; then
    log_warn "Repo-backed AI capability check failed: /learning/export returned HTTP ${http_code}"
    sed -n '1,80p' "${learning_export_body}" >&2 || true
    rm -f "${workflow_plan_body}" "${qa_check_body}" "${learning_export_body}"
    return 1
  fi
  if ! python3 - "${learning_export_body}" <<'PY'
import json
import sys

with open(sys.argv[1], "r", encoding="utf-8") as handle:
    payload = json.load(handle)

dataset_path = payload.get("dataset_path")
if payload.get("status") != "ok":
    raise SystemExit(1)
if not isinstance(dataset_path, str) or not dataset_path.strip():
    raise SystemExit(2)
PY
  then
    log_warn "Repo-backed AI capability check failed: /learning/export did not return status=ok with dataset_path"
    sed -n '1,80p' "${learning_export_body}" >&2 || true
    rm -f "${workflow_plan_body}" "${qa_check_body}" "${learning_export_body}"
    return 1
  fi

  rm -f "${workflow_plan_body}" "${qa_check_body}" "${learning_export_body}"
  log "Repo-backed AI capability verification passed: workflow plan, qa_check, learning export"
}

resolve_configured_repo_path() {
  nix_eval_raw_safe "${FLAKE_REF}#nixosConfigurations.\"${NIXOS_TARGET}\".config.mySystem.mcpServers.repoPath" 2>/dev/null || true
}

systemd_unit_declared() {
  local unit="$1"
  systemctl list-unit-files "${unit}" >/dev/null 2>&1
}

systemd_unit_enabled_or_running() {
  local unit="$1"
  systemctl is-enabled --quiet "${unit}" 2>/dev/null || \
    systemctl is-active --quiet "${unit}" 2>/dev/null || \
    systemctl is-activating --quiet "${unit}" 2>/dev/null
}

should_manage_repo_backed_ai_services() {
  local action_label="${1:-repo-backed AI service action}"
  local configured_repo="" current_repo=""

  [[ "${MODE}" == "switch" ]] || return 1
  [[ "${SKIP_SYSTEM_SWITCH}" == false ]] || return 1

  if ! command -v systemctl >/dev/null 2>&1; then
    return 1
  fi

  configured_repo="$(resolve_configured_repo_path)"
  current_repo="$(readlink -f "${REPO_ROOT}" 2>/dev/null || printf '%s\n' "${REPO_ROOT}")"

  if [[ -z "${configured_repo}" ]]; then
    log "Skipping mutable repo-backed AI ${action_label}: unable to resolve configured repoPath"
    return 1
  fi

  configured_repo="$(readlink -f "${configured_repo}" 2>/dev/null || printf '%s\n' "${configured_repo}")"
  if [[ "${configured_repo}" != "${current_repo}" ]]; then
    log "Skipping mutable repo-backed AI ${action_label}: configured repoPath (${configured_repo}) does not match deploy repo (${current_repo})"
    return 1
  fi

  return 0
}

restart_repo_backed_ai_services_if_needed() {
  if ! should_manage_repo_backed_ai_services "service restart"; then
    return 0
  fi

  local -a candidates=(
    "ai-aidb.service"
    "ai-hybrid-coordinator.service"
    "ai-ralph-wiggum.service"
    "ai-aider-wrapper.service"
    "ai-nixos-docs.service"
    "command-center-dashboard-api.service"
  )
  local -a restart_units=()
  local unit=""

  for unit in "${candidates[@]}"; do
    if ! systemd_unit_declared "${unit}"; then
      continue
    fi
    if systemd_unit_enabled_or_running "${unit}"; then
      restart_units+=("${unit}")
    fi
  done

  if (( ${#restart_units[@]} == 0 )); then
    log "No mutable repo-backed AI services required restart"
    return 0
  fi

  _log_repo_backed_ai_service_restart_failure() {
    local failed_unit="$1"
    log_warn "Mutable repo-backed AI service restart failed for ${failed_unit}; collecting systemd diagnostics"
    run_privileged systemctl show \
      "${failed_unit}" \
      -p Id \
      -p ActiveState \
      -p SubState \
      -p Result \
      -p ExecMainStatus >&2 || true
    run_privileged journalctl -u "${failed_unit}" -n 60 --no-pager >&2 || true
  }

  _restart_repo_backed_ai_service_one() {
    local restart_unit="$1"
    if has_timeout_cmd && [[ "${POST_SWITCH_REPO_SERVICE_RESTART_TIMEOUT_SECONDS}" =~ ^[0-9]+$ ]] && \
       (( POST_SWITCH_REPO_SERVICE_RESTART_TIMEOUT_SECONDS > 0 )); then
      if sudo_passwordless_ready && sudo_passwordless_command_allowed systemctl; then
        timeout "${POST_SWITCH_REPO_SERVICE_RESTART_TIMEOUT_SECONDS}" \
          sudo -n systemctl restart "${restart_unit}"
      else
        run_privileged timeout "${POST_SWITCH_REPO_SERVICE_RESTART_TIMEOUT_SECONDS}" \
          systemctl restart "${restart_unit}"
      fi
    else
      run_privileged systemctl restart "${restart_unit}"
    fi
  }

  log "Restarting mutable repo-backed AI services so live processes pick up checkout changes"
  for unit in "${restart_units[@]}"; do
    log "Restarting mutable repo-backed AI service: ${unit}"
    if _restart_repo_backed_ai_service_one "${unit}"; then
      log "Mutable repo-backed AI service restarted: ${unit}"
      continue
    fi
    _log_repo_backed_ai_service_restart_failure "${unit}"
    die "Mutable repo-backed AI service restart failed: ${unit}"
  done
  log "Mutable repo-backed AI services restarted: ${restart_units[*]}"
}

verify_repo_backed_ai_services_are_live_if_needed() {
  local attempts attempt
  if ! should_manage_repo_backed_ai_services "capability verification"; then
    return 0
  fi

  attempts="${POST_SWITCH_REPO_CAPABILITY_RETRY_COUNT}"
  if [[ ! "${attempts}" =~ ^[0-9]+$ ]] || (( attempts < 1 )); then
    attempts=1
  fi

  for (( attempt=1; attempt<=attempts; attempt++ )); do
    if verify_repo_backed_ai_service_capabilities_once; then
      return 0
    fi

    if (( attempt < attempts )); then
      log_warn "Repo-backed AI capability verification failed on attempt ${attempt}/${attempts}; restarting services and retrying"
      restart_repo_backed_ai_services_if_needed
      wait_for_ai_services
    fi
  done

  die "Mutable repo-backed AI service capability verification failed after ${attempts} attempt(s)."
}

run_declarative_postflight_converge() {
  [[ "${MODE}" != "build" ]] || return 0
  [[ "${RUN_HEALTH_CHECK}" == true ]] || return 0

  if ! command -v systemctl >/dev/null 2>&1; then
    return 1
  fi
  if ! systemctl list-unit-files ai-post-deploy-converge.service >/dev/null 2>&1; then
    return 1
  fi

  log "Dispatching declarative post-flight convergence service"
  if run_privileged systemctl start --no-block ai-post-deploy-converge.service; then
    sleep "${POST_FLIGHT_CONVERGE_START_DELAY_SECONDS}"
    log "Declarative convergence service triggered asynchronously"
    return 0
  fi

  log "WARNING: Failed to trigger ai-post-deploy-converge.service; falling back to inline post-flight tasks."
  return 1
}

run_nonfatal_postflight_check() {
  local start_message="$1"
  local success_message="$2"
  local failure_message="$3"
  shift 3

  log "${start_message}"
  if "$@"; then
    log "${success_message}"
  else
    log "${failure_message}"
  fi
}

run_required_postflight_check() {
  local start_message="$1"
  local success_message="$2"
  local failure_message="$3"
  shift 3

  log "${start_message}"
  if "$@"; then
    log "${success_message}"
    return 0
  fi

  if [[ "${POST_FLIGHT_HEALTH_POLICY}" == "warn" ]]; then
    log "${failure_message} (warning only: POST_FLIGHT_HEALTH_POLICY=warn)"
    return 0
  fi

  die "${failure_message}"
}

version_lt() {
  local lhs="$1"
  local rhs="$2"
  [[ "${lhs}" != "${rhs}" ]] && [[ "$(printf '%s\n%s\n' "${lhs}" "${rhs}" | sort -V | head -n1)" == "${lhs}" ]]
}

current_redis_version() {
  local exec_start redis_bin
  exec_start="$(systemctl show redis-mcp.service -p ExecStart --value 2>/dev/null || true)"
  redis_bin="$(grep -oE '/nix/store/[^ ]+/bin/redis-server' <<<"${exec_start}" | head -n1 || true)"
  [[ -n "${redis_bin}" && -x "${redis_bin}" ]] || return 1
  "${redis_bin}" --version 2>/dev/null | sed -nE 's/.*v=([0-9.]+).*/\1/p'
}

target_redis_version() {
  nix --extra-experimental-features 'nix-command flakes' eval --raw \
    "${FLAKE_REF}#nixosConfigurations.\"${HOST_NAME}-${PROFILE}\".pkgs.redis.version" \
    2>/dev/null
}

guard_stateful_service_downgrades() {
  command -v systemctl >/dev/null 2>&1 || return 0
  command -v nix >/dev/null 2>&1 || return 0

  local current_version target_version
  current_version="$(current_redis_version || true)"
  target_version="$(target_redis_version || true)"
  [[ -n "${current_version}" && -n "${target_version}" ]] || return 0

  if version_lt "${target_version}" "${current_version}"; then
    local message="Refusing Redis downgrade from ${current_version} to ${target_version}: newer on-disk state may not be readable by the older target package."
    if [[ "${STATEFUL_DOWNGRADE_POLICY}" == "warn" ]]; then
      log "WARNING: ${message} (STATEFUL_DOWNGRADE_POLICY=warn)"
      return 0
    fi
    die "${message}"
  fi
}

run_inline_postflight_script_if_present() {
  local script_path="$1"
  local start_message="$2"
  local timeout_seconds="$3"
  shift 3

  [[ -x "${script_path}" ]] || return 0
  log "${start_message}"
  run_with_timeout_if_available "${timeout_seconds}" "${script_path}" "$@" 2>/dev/null || true
}

run_postflight_convergence() {
  local run_inline_postflight=true

  section "Post-flight Convergence"
  if [[ "${POST_FLIGHT_MODE}" == "declarative" || "${POST_FLIGHT_MODE}" == "both" ]]; then
    if run_declarative_postflight_converge; then
      if [[ "${POST_FLIGHT_MODE}" == "declarative" ]]; then
        run_inline_postflight=false
      fi
    fi
  fi

  if [[ "${run_inline_postflight}" != true ]]; then
    return 0
  fi

  run_inline_postflight_script_if_present \
    "${REPO_ROOT}/scripts/automation/prime-ai-tooling-defaults.sh" \
    "Priming AI harness tooling defaults..." \
    "${POST_FLIGHT_REPORT_TIMEOUT_SECONDS}"

  # Sends a small batch of queries through hybrid-coordinator so routing split
  # and semantic cache metrics are populated after each deploy.
  run_inline_postflight_script_if_present \
    "${REPO_ROOT}/scripts/data/seed-routing-traffic.sh" \
    "Seeding routing traffic (bootstrap §2/§3 metrics)..." \
    "${POST_FLIGHT_SEED_TIMEOUT_SECONDS}" \
    --count 4

  # Re-indexes any documents that were imported but not yet embedded.
  run_inline_postflight_script_if_present \
    "${REPO_ROOT}/scripts/data/rebuild-qdrant-collections.sh" \
    "Rebuilding Qdrant vector index from AIDB documents..." \
    "${POST_FLIGHT_REBUILD_TIMEOUT_SECONDS}"

  run_inline_postflight_script_if_present \
    "${REPO_ROOT}/scripts/ai/aq-report" \
    "AI stack performance digest (last 7d):" \
    "${POST_FLIGHT_REPORT_TIMEOUT_SECONDS}" \
    --since=7d --format=text
}

current_system_generation() {
  readlink -f /nix/var/nix/profiles/system 2>/dev/null || true
}

current_home_generation() {
  local home_profile="${HOME_MANAGER_PROFILE_PATH:-$HOME/.local/state/nix/profiles/home-manager}"
  readlink -f "$home_profile" 2>/dev/null || true
}

assert_post_switch_desktop_outcomes() {
  [[ "${MODE}" == "switch" ]] || return 0
  [[ "${SKIP_SYSTEM_SWITCH}" == false ]] || return 0

  local desktop_enabled="false"
  desktop_enabled="$(nix_eval_raw_safe "${FLAKE_REF}#nixosConfigurations.${NIXOS_TARGET}.config.mySystem.roles.desktop.enable" 2>/dev/null || true)"
  if [[ "${desktop_enabled}" != "true" ]]; then
    return 0
  fi

  local cosmic_session="/run/current-system/sw/share/wayland-sessions/cosmic.desktop"
  if [[ ! -f "${cosmic_session}" ]]; then
    die "Desktop role is enabled but COSMIC session file is missing (${cosmic_session}). nixos-rebuild switch may not have applied the intended desktop generation."
  fi

  if command -v systemctl >/dev/null 2>&1; then
    if ! systemctl is-enabled --quiet display-manager 2>/dev/null; then
      die "Desktop role is enabled but display-manager is not enabled after switch."
    fi
  fi
}

assert_non_root_entrypoint() {
  if [[ "${EUID:-$(id -u)}" -eq 0 && "${ALLOW_ROOT_DEPLOY:-false}" != "true" ]]; then
    die "Do not run nixos-quick-deploy.sh as root/sudo. Run as your normal user; the script escalates only privileged steps. Override only if required: ALLOW_ROOT_DEPLOY=true."
  fi
}

require_command() {
  local cmd="$1"
  command -v "$cmd" >/dev/null 2>&1 || die "'${cmd}' is required"
}

run_git_safe() {
  if command -v git >/dev/null 2>&1; then
    git "$@"
    return
  fi

  if [[ -x "${REPO_ROOT}/scripts/governance/git-safe.sh" ]]; then
    "${REPO_ROOT}/scripts/governance/git-safe.sh" "$@"
    return
  fi

  if command -v nix >/dev/null 2>&1; then
    nix --extra-experimental-features 'nix-command flakes' shell nixpkgs#git --command git "$@"
    return
  fi

  return 127
}

resolve_local_flake_path() {
  local ref="${1:-}"
  case "$ref" in
    path:*) printf '%s\n' "${ref#path:}" ;;
    /*) printf '%s\n' "$ref" ;;
    .|./*|../*)
      (cd "$ref" >/dev/null 2>&1 && pwd) || true
      ;;
    *) ;;
  esac
}


list_flake_hosts() {
  local flake_path
  flake_path="$(resolve_local_flake_path "$FLAKE_REF")"
  [[ -n "$flake_path" && -d "$flake_path/nix/hosts" ]] || return 0

  find "$flake_path/nix/hosts" -mindepth 1 -maxdepth 1 -type d -printf '%f\n'     | while IFS= read -r host; do
        [[ -f "$flake_path/nix/hosts/$host/default.nix" ]] && printf '%s\n' "$host"
      done     | sort -u
}

resolve_host_from_flake_if_needed() {
  [[ "$HOST_EXPLICIT" == true ]] && return 0

  local flake_path host_dir
  flake_path="$(resolve_local_flake_path "$FLAKE_REF")"
  [[ -n "$flake_path" ]] || return 0

  host_dir="$flake_path/nix/hosts/$HOST_NAME"
  if [[ -d "$host_dir" && -f "$host_dir/default.nix" ]]; then
    return 0
  fi

  local -a detected_hosts=()
  mapfile -t detected_hosts < <(list_flake_hosts)
  if [[ ${#detected_hosts[@]} -eq 1 ]]; then
    log "Host '${HOST_NAME}' not found in flake; using discovered host '${detected_hosts[0]}'"
    HOST_NAME="${detected_hosts[0]}"
  fi
}

list_configuration_names() {
  local attrset="$1"
  nix --extra-experimental-features "nix-command flakes" eval --json "${FLAKE_REF}#${attrset}" --apply 'x: builtins.attrNames x' 2>/dev/null \
    | tr -d '[]\" ' | tr ',' ' '
}

has_configuration_name() {
  local attrset="$1"
  local target="$2"
  case "$attrset" in
    nixosConfigurations)
      nix_eval_raw_safe "${FLAKE_REF}#nixosConfigurations.\"${target}\".config.system.stateVersion" >/dev/null 2>&1
      ;;
    homeConfigurations)
      run_nix_eval_with_timeout \
        nix --extra-experimental-features "nix-command flakes" eval --json \
        "${FLAKE_REF}#homeConfigurations.\"${target}\".activationPackage.type" \
        >/dev/null 2>&1
      ;;
    *)
      local names
      names="$(list_configuration_names "$attrset")"
      [[ " ${names} " == *" ${target} "* ]]
      ;;
  esac
}

ensure_flake_visible_to_nix() {
  local ref="${1:-}"
  local flake_path
  flake_path="$(resolve_local_flake_path "$ref")"
  [[ -n "$flake_path" ]] || return 0
  [[ -d "$flake_path" ]] || return 0

  if ! run_git_safe -C "$flake_path" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    return 0
  fi

  local -a scope=(flake.nix flake.lock nix)
  local -a untracked=()

  while IFS= read -r path; do
    [[ -n "${path}" ]] || continue
    untracked+=("${path}")
  done < <(run_git_safe -C "$flake_path" ls-files --others --exclude-standard -- "${scope[@]}" 2>/dev/null || true)

  if (( ${#untracked[@]} == 0 )); then
    return 0
  fi

  log "Temporarily staging ${#untracked[@]} untracked flake file(s) so Nix can evaluate local config"
  run_git_safe -C "$flake_path" add -- "${untracked[@]}"
  AUTO_STAGED_FLAKE_PATH="$flake_path"
  AUTO_STAGED_FLAKE_FILES=("${untracked[@]}")
}

cleanup_auto_staged_flake_files() {
  if [[ -z "${AUTO_STAGED_FLAKE_PATH}" || ${#AUTO_STAGED_FLAKE_FILES[@]} -eq 0 ]]; then
    return 0
  fi

  if run_git_safe -C "${AUTO_STAGED_FLAKE_PATH}" restore --staged -- "${AUTO_STAGED_FLAKE_FILES[@]}" >/dev/null 2>&1; then
    log "Restored git index after temporary flake staging"
    return 0
  fi

  if run_git_safe -C "${AUTO_STAGED_FLAKE_PATH}" reset -q -- "${AUTO_STAGED_FLAKE_FILES[@]}" >/dev/null 2>&1; then
    log "Restored git index after temporary flake staging"
    return 0
  fi

  log "Could not automatically unstage temporary flake files; run: git -C '${AUTO_STAGED_FLAKE_PATH}' restore --staged -- ${AUTO_STAGED_FLAKE_FILES[*]}"
}


snapshot_generated_repo_files() {
  [[ "${RESTORE_GENERATED_REPO_FILES}" == "true" ]] || return 0

  local flake_path host_dir
  flake_path="$(resolve_local_flake_path "${FLAKE_REF}")"
  [[ -n "${flake_path}" && -d "${flake_path}" ]] || return 0

  if ! run_git_safe -C "${flake_path}" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    return 0
  fi

  host_dir="${flake_path}/nix/hosts/${HOST_NAME}"
  [[ -d "${host_dir}" ]] || return 0

  GENERATED_FILE_SNAPSHOT_DIR="$(mktemp -d)"
  GENERATED_FILE_SNAPSHOT_TARGETS=(
    "${host_dir}/facts.nix"
    "${host_dir}/home-deploy-options.nix"
  )

  local target key
  for target in "${GENERATED_FILE_SNAPSHOT_TARGETS[@]}"; do
    key="$(printf '%s' "${target}" | sha256sum | awk '{print $1}')"
    if [[ -f "${target}" ]]; then
      cp -f "${target}" "${GENERATED_FILE_SNAPSHOT_DIR}/${key}.snapshot"
      printf 'present\n' > "${GENERATED_FILE_SNAPSHOT_DIR}/${key}.state"
    else
      printf 'absent\n' > "${GENERATED_FILE_SNAPSHOT_DIR}/${key}.state"
    fi
  done
}

restore_generated_repo_files() {
  [[ "${RESTORE_GENERATED_REPO_FILES}" == "true" ]] || return 0
  [[ -n "${GENERATED_FILE_SNAPSHOT_DIR}" && -d "${GENERATED_FILE_SNAPSHOT_DIR}" ]] || return 0

  local target key state
  for target in "${GENERATED_FILE_SNAPSHOT_TARGETS[@]}"; do
    key="$(printf '%s' "${target}" | sha256sum | awk '{print $1}')"
    state="$(cat "${GENERATED_FILE_SNAPSHOT_DIR}/${key}.state" 2>/dev/null || echo absent)"

    if [[ "${state}" == "present" ]]; then
      if ! install -m 0644 "${GENERATED_FILE_SNAPSHOT_DIR}/${key}.snapshot" "${target}"; then
        log "WARNING: Failed to restore generated file snapshot: ${target}"
      fi
    else
      if ! rm -f "${target}" >/dev/null 2>&1; then
        log "WARNING: Failed to remove generated file on cleanup: ${target}"
      fi
    fi
  done

  rm -rf "${GENERATED_FILE_SNAPSHOT_DIR}" >/dev/null 2>&1 || true
  GENERATED_FILE_SNAPSHOT_DIR=""
  return 0
}

cleanup_on_exit() {
  if [[ -n "${SUDO_KEEPALIVE_PID}" ]] && kill -0 "${SUDO_KEEPALIVE_PID}" >/dev/null 2>&1; then
    kill "${SUDO_KEEPALIVE_PID}" >/dev/null 2>&1 || true
  fi
  cleanup_auto_staged_flake_files
  restore_generated_repo_files
  if [[ -n "${FLAKE_PROJECTION_DIR}" && -d "${FLAKE_PROJECTION_DIR}" ]]; then
    rm -rf "${FLAKE_PROJECTION_DIR}" >/dev/null 2>&1 || true
  fi
  resume_activation_memory_relief_units || true
}

pause_activation_memory_relief_units() {
  ACTIVATION_MEMORY_RELIEF_PAUSED_UNITS=()
  [[ "${ACTIVATION_MEMORY_RELIEF_ENABLED}" == true ]] || {
    log "Activation memory relief disabled; keeping high-memory services running."
    return 0
  }

  local unit=""
  for unit in ${ACTIVATION_MEMORY_RELIEF_UNITS}; do
    [[ -n "${unit}" ]] || continue
    if systemctl is-active --quiet "${unit}" 2>/dev/null; then
      log "Activation memory relief: stopping ${unit} before live switch."
      run_privileged systemctl stop "${unit}"
      ACTIVATION_MEMORY_RELIEF_PAUSED_UNITS+=("${unit}")
    else
      log "Activation memory relief: ${unit} is not active; no stop needed."
    fi
  done
}

resume_activation_memory_relief_units() {
  [[ ${#ACTIVATION_MEMORY_RELIEF_PAUSED_UNITS[@]} -gt 0 ]] || return 0

  local unit=""
  for unit in "${ACTIVATION_MEMORY_RELIEF_PAUSED_UNITS[@]}"; do
    [[ -n "${unit}" ]] || continue
    log "Activation memory relief: starting ${unit} after live switch."
    run_privileged systemctl start "${unit}" || \
      log "WARNING: failed to restart ${unit} after activation memory relief."
  done
  ACTIVATION_MEMORY_RELIEF_PAUSED_UNITS=()
}

on_unexpected_error() {
  local rc="${1:-1}"
  local line="${2:-unknown}"
  local cmd="${3:-unknown}"

  log "Deployment failed at line ${line} (exit=${rc}): ${cmd}"
  log "Cleanup trap executed (temporary git index / generated file projections restored as configured)."

  if [[ "${MODE:-switch}" == "switch" ]]; then
    log "Rollback guidance: sudo nixos-rebuild switch --rollback"
    log "If system is degraded, reboot and select a previous generation in the boot menu."
  elif [[ "${MODE:-switch}" == "boot" ]]; then
    log "Boot mode rollback guidance: reboot and select a previous generation in the boot menu."
    log "Optional: sudo nixos-rebuild switch --rollback after boot."
  fi
}

run_roadmap_completion_verification() {
  [[ "${SKIP_ROADMAP_VERIFICATION}" == true ]] && return 0

  local verifier="${REPO_ROOT}/scripts/testing/verify-flake-first-roadmap-completion.sh"
  if [[ ! -x "$verifier" ]]; then
    log "Roadmap-completion verifier missing/not executable (${verifier}); skipping verification."
    return 0
  fi

  log "Running roadmap-completion verification preflight"
  "$verifier"
}

run_readiness_analysis() {
  local analyzer="${REPO_ROOT}/scripts/governance/analyze-clean-deploy-readiness.sh"
  [[ "${RUN_READINESS_ANALYSIS}" == true ]] || return 0

  if [[ ! -x "$analyzer" ]]; then
    log "Readiness analyzer not executable (${analyzer}); skipping readiness preflight."
    return 0
  fi

  local -a args=(
    --host "${HOST_NAME}"
    --profile "${PROFILE}"
    --flake-ref "${FLAKE_REF}"
  )

  if [[ "${UPDATE_FLAKE_LOCK}" == true ]]; then
    args+=(--update-lock)
  fi

  log "Running readiness analysis preflight"
  "${analyzer}" "${args[@]}"
}

run_pre_deploy_validation_loop() {
  [[ "${ENFORCE_PRE_DEPLOY_DRY_RUN}" == true ]] || {
    log "Pre-deploy dry-run gate is disabled (ENFORCE_PRE_DEPLOY_DRY_RUN=false)."
    return 0
  }

  [[ "${SKIP_SYSTEM_SWITCH}" == false ]] || {
    log "Skipping pre-deploy dry-run gate (--skip-system-switch)."
    return 0
  }

  [[ "${MODE}" != "build" ]] || return 0

  [[ "${PRE_DEPLOY_LOOP_MAX_PASSES}" =~ ^[0-9]+$ ]] || die "PRE_DEPLOY_LOOP_MAX_PASSES must be an integer (got '${PRE_DEPLOY_LOOP_MAX_PASSES}')"
  [[ "${PRE_DEPLOY_LOOP_RETRY_SECONDS}" =~ ^[0-9]+$ ]] || die "PRE_DEPLOY_LOOP_RETRY_SECONDS must be an integer (got '${PRE_DEPLOY_LOOP_RETRY_SECONDS}')"
  (( PRE_DEPLOY_LOOP_MAX_PASSES >= 1 )) || die "PRE_DEPLOY_LOOP_MAX_PASSES must be >= 1"

  local remediation_hook="${REPO_ROOT}/scripts/governance/preflight-auto-remediate.sh"
  local pass failed
  for ((pass=1; pass<=PRE_DEPLOY_LOOP_MAX_PASSES; pass++)); do
    failed=0
    if [[ "${PRE_DEPLOY_PARALLEL_VALIDATION}" == "true" &&
          "${SKIP_HOME_SWITCH}" == false &&
          "${ENFORCE_PRE_DEPLOY_HOME_DRY_RUN}" == true ]]; then
      log "Pre-deploy validation loop pass ${pass}/${PRE_DEPLOY_LOOP_MAX_PASSES}: parallel system + Home Manager dry-build"
      local system_pid home_pid system_rc=0 home_rc=0
      (
        nix --extra-experimental-features 'nix-command flakes' build --no-link \
          "${FLAKE_REF}#nixosConfigurations.\"${NIXOS_TARGET}\".config.system.build.toplevel"
      ) &
      system_pid=$!
      ( home_build "${HM_TARGET}" ) &
      home_pid=$!

      wait "${system_pid}" || system_rc=$?
      wait "${home_pid}" || home_rc=$?
      if [[ ${system_rc} -ne 0 || ${home_rc} -ne 0 ]]; then
        failed=1
      fi
    else
      log "Pre-deploy validation loop pass ${pass}/${PRE_DEPLOY_LOOP_MAX_PASSES}: system dry-run"
      if ! nix --extra-experimental-features 'nix-command flakes' build --no-link \
        "${FLAKE_REF}#nixosConfigurations.\"${NIXOS_TARGET}\".config.system.build.toplevel"; then
        failed=1
      fi

      if [[ ${failed} -eq 0 && "${SKIP_HOME_SWITCH}" == false && "${ENFORCE_PRE_DEPLOY_HOME_DRY_RUN}" == true ]]; then
        log "Pre-deploy validation loop pass ${pass}/${PRE_DEPLOY_LOOP_MAX_PASSES}: Home Manager dry-build"
        if ! home_build "${HM_TARGET}"; then
          failed=1
        fi
      elif [[ ${failed} -eq 0 && "${SKIP_HOME_SWITCH}" == false ]]; then
        log "Skipping Home Manager pre-deploy dry-run gate (ENFORCE_PRE_DEPLOY_HOME_DRY_RUN=false)."
      fi
    fi

    if [[ ${failed} -eq 0 ]]; then
      log "Pre-deploy validation loop pass ${pass}/${PRE_DEPLOY_LOOP_MAX_PASSES}: declarative validation"
      if ! bash "${REPO_ROOT}/scripts/testing/validate-runtime-declarative.sh"; then
        failed=1
      fi
    fi

    if [[ ${failed} -eq 0 ]]; then
      log "Pre-deploy validation loop passed on pass ${pass}/${PRE_DEPLOY_LOOP_MAX_PASSES}."
      return 0
    fi

    if [[ "${ENABLE_PREFLIGHT_AUTO_REMEDIATION}" == "true" && -x "${remediation_hook}" ]]; then
      log "Running preflight auto-remediation hook: ${remediation_hook}"
      if ! "${remediation_hook}"; then
        log "Preflight auto-remediation hook failed; continuing to next pass."
      fi
    fi

    if (( pass < PRE_DEPLOY_LOOP_MAX_PASSES )); then
      log "Pre-deploy validation loop failed on pass ${pass}; retrying in ${PRE_DEPLOY_LOOP_RETRY_SECONDS}s."
      sleep "${PRE_DEPLOY_LOOP_RETRY_SECONDS}"
    fi
  done

  die "Pre-deploy validation loop failed after ${PRE_DEPLOY_LOOP_MAX_PASSES} pass(es). Fix errors and rerun preflight before deploy."
}

# ---------------------------------------------------------------------------
# Free blocked AI stack ports — prevents systemd service failures when
# manual processes are left running from previous debugging/testing sessions.
# ---------------------------------------------------------------------------
free_blocked_ai_ports() {
  local ports_to_check=(8080 8081 8085 8092 8002)
  local port pid process_name killed_any
  killed_any=false

  for port in "${ports_to_check[@]}"; do
    local port_info
    port_info="$(ss -H -ltnp "sport = :${port}" 2>/dev/null | head -1 || true)"
    [[ -n "${port_info}" ]] || continue

    pid="$(printf '%s\n' "${port_info}" | sed -n 's/.*pid=\([0-9]*\).*/\1/p' | head -1)"
    process_name="$(printf '%s\n' "${port_info}" | sed -n 's/.*("\([^"]*\)".*/\1/p' | head -1)"
    [[ -n "${pid}" ]] || continue

    # Skip systemd-managed service processes.
    if [[ -r "/proc/${pid}/cgroup" ]] && grep -qE '\.service|\.slice' "/proc/${pid}/cgroup"; then
      continue
    fi

    # Only kill known dev-runtime blockers (python/node/java) to avoid collateral damage.
    if ps -p "${pid}" -o comm= 2>/dev/null | grep -Eq "python|node|java"; then
      log "Port ${port} is blocked by manual process '${process_name}' (PID ${pid}) — killing..."
      kill "${pid}" 2>/dev/null || true
      sleep 1
      if ps -p "${pid}" >/dev/null 2>&1; then
        log "Process ${pid} still running, sending SIGKILL..."
        kill -9 "${pid}" 2>/dev/null || true
      fi
      killed_any=true
    fi
  done

  # Give systemd a moment to reclaim ports only when we actually killed blockers.
  if [[ "${killed_any}" == true ]]; then
    sleep 2
  fi
}

enable_flakes_runtime() {
  local feature_line="experimental-features = nix-command flakes"
  if [[ -n "${NIX_CONFIG:-}" ]]; then
    export NIX_CONFIG="${NIX_CONFIG}"$'\n'"${feature_line}"
  else
    export NIX_CONFIG="${feature_line}"
  fi
}

nix_eval_raw_safe() {
  local expr="$1"
  run_nix_eval_with_timeout nix eval --raw "${expr}"
}

nix_eval_bool_safe() {
  local expr="$1"
  local raw
  raw="$(run_nix_eval_with_timeout nix eval --json "${expr}")" || return 1
  case "$raw" in
    true|false) printf '%s\n' "$raw" ;;
    *) return 1 ;;
  esac
}

run_nix_eval_with_timeout() {
  local timeout_secs="${NIX_EVAL_TIMEOUT_SECONDS:-60}"
  local retry_timeout_secs="${NIX_EVAL_RETRY_TIMEOUT_SECONDS:-$((timeout_secs * 2))}"

  if ! command -v timeout >/dev/null 2>&1; then
    "$@"
    return $?
  fi

  timeout "${timeout_secs}" "$@"
  local rc=$?
  if [[ $rc -ne 124 && $rc -ne 137 ]]; then
    return $rc
  fi

  timeout "${retry_timeout_secs}" "$@"
}

is_interactive_tty() {
  [[ -t 0 && -t 1 ]]
}

bootstrap_ai_stack_secrets_if_needed() {
  [[ "${RUN_AI_SECRETS_BOOTSTRAP}" == true ]] || return 0
  [[ "${SKIP_SYSTEM_SWITCH}" == false ]] || return 0

  local ai_enabled secrets_enabled profile_hint
  local -a manage_secrets_cmd=("${REPO_ROOT}/scripts/governance/manage-secrets.sh" --user "$PRIMARY_USER")
  if ! ai_enabled="$(nix_eval_raw_safe "${FLAKE_REF}#nixosConfigurations.\"${NIXOS_TARGET}\".config.mySystem.roles.aiStack.enable" 2>/dev/null)"; then
    ai_enabled="unknown"
  fi
  if ! secrets_enabled="$(nix_eval_raw_safe "${FLAKE_REF}#nixosConfigurations.\"${NIXOS_TARGET}\".config.mySystem.secrets.enable" 2>/dev/null)"; then
    secrets_enabled="unknown"
  fi
  if [[ "${ai_enabled}" == "unknown" ]]; then
    profile_hint="$(nix_eval_raw_safe "${FLAKE_REF}#nixosConfigurations.\"${NIXOS_TARGET}\".config.mySystem.profile" 2>/dev/null || true)"
    if [[ "${profile_hint}" == "ai-dev" ]]; then
      ai_enabled="true"
      log "AI secrets bootstrap fallback: profile '${profile_hint}' implies aiStack enabled."
    else
      ai_enabled="false"
      log "AI secrets bootstrap fallback: unable to evaluate aiStack role; defaulting to disabled."
    fi
  fi
  if [[ "${secrets_enabled}" == "unknown" ]]; then
    # Fallback 1: check deploy-options.local.nix for secrets.enable = true
    local _local_opts="${REPO_ROOT}/nix/hosts/${HOST_NAME}/deploy-options.local.nix"
    local existing_bundle
    existing_bundle="$("${manage_secrets_cmd[@]}" paths --host "$HOST_NAME" 2>/dev/null | sed -n 's/^bundle=//p')" || existing_bundle=""
    if grep -qE 'secrets\.enable\s*=.*true' "${_local_opts}" 2>/dev/null; then
      secrets_enabled="true"
      log "AI secrets bootstrap fallback: secrets.enable=true found in deploy-options.local.nix."
    # Fallback 2: sops secrets file already exists → already bootstrapped
    elif [[ -n "$existing_bundle" && -f "$existing_bundle" ]]; then
      secrets_enabled="true"
      log "AI secrets bootstrap fallback: secrets file exists — already bootstrapped."
    else
      secrets_enabled="false"
      log "AI secrets bootstrap fallback: unable to evaluate secrets role; defaulting to disabled."
    fi
  fi
  log "AI secrets bootstrap check: aiStack=${ai_enabled}, secrets=${secrets_enabled}"

  if [[ "${ai_enabled}" != "true" && "${FORCE_AI_SECRETS_BOOTSTRAP}" != "true" ]]; then
    AI_SECRETS_BOOTSTRAP_STATUS="skipped:ai-stack-disabled"
    return 0
  fi

  if [[ "${secrets_enabled}" == "true" && "${FORCE_AI_SECRETS_BOOTSTRAP}" != "true" ]]; then
    if [[ -x "${manage_secrets_cmd[0]}" ]]; then
      "${manage_secrets_cmd[@]}" ensure-local-config --host "${HOST_NAME}" >/dev/null 2>&1 || true
      # Backfill any newly required core secrets (non-destructive: preserves existing keys)
      # so upgrades or partial bundles never fail sops-install-secrets at switch time.
      local _secrets_core_ready="unknown"
      _secrets_core_ready="$("${manage_secrets_cmd[@]}" status --host "${HOST_NAME}" --format json 2>/dev/null \
        | python3 -c 'import json,sys; d=json.load(sys.stdin); print("true" if d.get("core_ready") else "false")' 2>/dev/null || echo "unknown")"
      if [[ "${_secrets_core_ready}" == "false" ]]; then
        log "AI stack secrets bundle is missing required core keys; backfilling via manage-secrets.sh"
        "${manage_secrets_cmd[@]}" bootstrap --host "${HOST_NAME}" --mode auto \
          || die "AI stack secrets backfill failed."
        AI_SECRETS_BOOTSTRAP_STATUS="backfilled"
        return 0
      fi
    fi
    log "AI stack secrets already enabled; skipping bootstrap prompt."
    AI_SECRETS_BOOTSTRAP_STATUS="skipped:already-enabled"
    return 0
  fi

  if ! is_interactive_tty; then
    log "WARNING: AI stack API key protection is not configured. All AI stack services (AIDB, hybrid"
    log "coordinator, embeddings, aider-wrapper) are reachable without authentication. To enable"
    log "protection, rerun interactively or set mySystem.secrets in deploy-options.local.nix."
    AI_SECRETS_BOOTSTRAP_STATUS="skipped:no-tty"
    return 0
  fi

  local choice paths_output bundle_path override_path

  printf '\n'
  printf '[clean-deploy] ── AI Stack Security Setup ──────────────────────────────────────────\n'
  printf '  The AI stack services on %s have no API key protection configured.\n' "${NIXOS_TARGET}"
  printf '  Without protection, any local process can call AIDB, the hybrid coordinator,\n'
  printf '  embeddings, aider-wrapper, and other services without a password or API key.\n'
  printf '\n'
  printf '  Enable protection now (recommended):\n'
  printf '    Generates encrypted API keys and passwords for each service.\n'
  printf '    Services will reject requests that do not present the correct key.\n'
  printf '\n'
  printf '  Skip protection (not recommended for shared or networked machines):\n'
  printf '    Services start without authentication. You can enable protection\n'
  printf '    later by rerunning with: --force-ai-secrets-bootstrap\n'
  printf '[clean-deploy] ─────────────────────────────────────────────────────────────────────\n'
  printf '\n'
  read -r -p "Enable AI stack API key protection? [Y/n] (default: Yes — recommended): " choice
  choice="${choice:-Y}"
  if [[ ! "${choice}" =~ ^[Yy]$ && "${FORCE_AI_SECRETS_BOOTSTRAP}" != "true" ]]; then
    printf '\n'
    log "AI stack API key protection was skipped. Services will run WITHOUT authentication."
    log "To enable protection at any time, rerun with: --force-ai-secrets-bootstrap"
    AI_SECRETS_BOOTSTRAP_STATUS="skipped:declined"
    return 0
  fi

  [[ -x "${manage_secrets_cmd[0]}" ]] || die "Missing secrets manager: ${manage_secrets_cmd}"
  log "Bootstrapping AI stack secrets via manage-secrets.sh"
  "${manage_secrets_cmd[@]}" bootstrap --host "${HOST_NAME}" || die "AI stack secrets bootstrap failed."

  paths_output="$("${manage_secrets_cmd[@]}" paths --host "${HOST_NAME}" 2>/dev/null || true)"
  bundle_path="$(printf '%s\n' "${paths_output}" | awk -F= '$1=="bundle"{print $2; exit}')"
  override_path="$(printf '%s\n' "${paths_output}" | awk -F= '$1=="deploy_options_local"{print $2; exit}')"

  printf '\n[clean-deploy] Initial AI stack secrets have been configured.\n'
  if [[ -n "${bundle_path}" ]]; then
    printf '[clean-deploy] Encrypted secrets file: %s\n' "${bundle_path}"
  fi
  if [[ -n "${override_path}" ]]; then
    printf '[clean-deploy] Local override ensured at: %s\n' "${override_path}"
  fi
  printf '[clean-deploy] Manage or rotate secrets later with: ./scripts/governance/manage-secrets.sh\n'
  AI_SECRETS_BOOTSTRAP_STATUS="configured"
}

update_flake_lock() {
  local ref="$1"
  local -a targets=()
  local target=""

  if [[ "$ref" == path:* ]]; then
    targets+=("$ref" "${ref#path:}")
  else
    targets+=("$ref")
  fi

  for target in "${targets[@]}"; do
    [[ -n "$target" ]] || continue

    log "Updating flake lock: ${target}"
    if nix flake update --flake "$target"; then
      return 0
    fi

    log "Flake lock update failed for '${target}', retrying with ephemeral git toolchain"
    if nix shell nixpkgs#git --command nix flake update --flake "$target"; then
      return 0
    fi
  done

  die "Unable to update flake lock for '${ref}'."
}

PRIV_BATCH_QUEUE=()
priv_queue() { PRIV_BATCH_QUEUE+=("$@"); }
priv_flush() {
  (( ${#PRIV_BATCH_QUEUE[@]} > 0 )) || return 0
  local -a batch=("${PRIV_BATCH_QUEUE[@]}")
  PRIV_BATCH_QUEUE=()
  run_privileged "${BASH_SOURCE[0]}" --run-privileged-batch -- "${batch[@]}"
}

run_privileged() {
  if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
    "$@"
  else
    require_command sudo
    if sudo_passwordless_ready && sudo_passwordless_command_allowed "${1:-}"; then
      sudo -n "$@"
    elif sudo_passwordless_ready && sudo_passwordless_command_allowed "${BASH_SOURCE[0]}"; then
      sudo -n "${BASH_SOURCE[0]}" --run-privileged-helper -- "$@"
    elif [[ ! -t 0 ]]; then
      return 1
    else
      sudo "$@"
    fi
  fi
}

sudo_passwordless_command_allowed() {
  local cmd="${1:-}"
  local base=""
  [[ -n "${cmd}" ]] || return 1
  base="$(basename -- "${cmd}")"
  case "${base}" in
    systemctl|journalctl|nixos-rebuild|bootctl|nixos-quick-deploy.sh)
      return 0
      ;;
  esac
  return 1
}

sudo_passwordless_ready() {
  [[ "${EUID:-$(id -u)}" -eq 0 ]] && return 0
  require_command sudo
  sudo -n true >/dev/null 2>&1 && return 0

  local -a probes=(
    "/run/current-system/sw/bin/systemctl --version"
    "/run/current-system/sw/bin/journalctl --version"
    "/run/current-system/sw/bin/nixos-rebuild --help"
  )
  local probe
  for probe in "${probes[@]}"; do
    if sudo -n ${probe} >/dev/null 2>&1; then
      return 0
    fi
  done
  return 1
}

prime_sudo_session() {
  [[ "${EUID:-$(id -u)}" -eq 0 ]] && return 0
  [[ "${PRIME_SUDO_EARLY}" == "true" ]] || return 0

  require_command sudo
  if ! sudo_passwordless_ready; then
    section "Privilege Auth"
    log "Requesting sudo authentication once upfront to avoid mid-run stalls..."
    sudo -v
  fi

  if [[ "${KEEP_SUDO_ALIVE}" == "true" && -z "${SUDO_KEEPALIVE_PID}" ]] && sudo -n true >/dev/null 2>&1; then
    (
      while true; do
        sleep 45
        sudo -n true >/dev/null 2>&1 || exit 0
      done
    ) &
    SUDO_KEEPALIVE_PID="$!"
  fi
}

nix_escape_string() {
  local value="${1:-}"
  value="${value//\\/\\\\}"
  value="${value//\"/\\\"}"
  printf '%s' "$value"
}

nix_eval_expr_raw_safe() {
  local expr="$1"
  run_nix_eval_with_timeout nix eval --impure --raw --expr "$expr"
}

is_locked_password_field() {
  local value="${1:-}"
  [[ "$value" == "!" || "$value" == "*" || "$value" == "!!" || "$value" == \!* || "$value" == \** ]]
}

read_shadow_hash() {
  local account="$1"
  # shellcheck disable=SC2016
  local -a cmd=(awk -F: -v user="$account" '$1 == user { print $2; found = 1; exit } END { if (!found) exit 1 }' /etc/shadow)
  if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
    "${cmd[@]}" 2>/dev/null
    return $?
  fi

  if [[ "${PRECHECK_SHADOW_WITH_SUDO_PROMPT}" == "true" ]]; then
    run_privileged "${cmd[@]}" 2>/dev/null
    return $?
  fi

  if command -v sudo >/dev/null 2>&1; then
    sudo -n "${cmd[@]}" 2>/dev/null
    return $?
  fi
  return 1
}

assert_runtime_account_unlocked() {
  local account="$1"
  local strict="${2:-true}"
  local hash=""

  if ! getent passwd "$account" >/dev/null 2>&1; then
    if [[ "$strict" == "true" ]]; then
      die "Account '${account}' does not exist on this host. Refusing deploy."
    fi
    log "Account '${account}' not present on this host; skipping lock check."
    return 0
  fi

  if ! hash="$(read_shadow_hash "$account" 2>/dev/null || true)"; then
    hash=""
  fi

  if [[ -z "$hash" ]]; then
    log "Could not read password hash state for '${account}' (insufficient privileges or non-shadow auth); skipping lock assertion."
    return 0
  fi

  if is_locked_password_field "$hash"; then
    die "Account '${account}' is locked on the running system. Unlock/reset it before deploy (example: sudo passwd ${account}; sudo usermod -U ${account})."
  fi
}

# snapshot_password_hash: read and store the current shadow hash for an
# account so we can detect if it changed after nixos-rebuild switch.
# Stored in a shell variable named _PWHASH_SNAPSHOT_<sanitised_user>.
# Non-fatal if /etc/shadow is unreadable (non-root context).
snapshot_password_hash() {
  local account="$1"
  local hash=""
  if hash="$(read_shadow_hash "$account" 2>/dev/null || true)" && [[ -n "$hash" ]]; then
    # Sanitise: replace non-alphanumeric chars with underscore for var name.
    local var_name="_PWHASH_SNAPSHOT_${account//[^a-zA-Z0-9]/_}"
    printf -v "$var_name" '%s' "$hash"
  fi
}

# assert_password_unchanged: compare current shadow hash to the snapshot.
# Emits a hard warning (not a fatal error) if the hash changed, so the
# operator knows the deploy unexpectedly modified the login password.
# With users.mutableUsers = true (our default) this should NEVER fire.
assert_password_unchanged() {
  local account="$1"
  local var_name="_PWHASH_SNAPSHOT_${account//[^a-zA-Z0-9]/_}"
  local before="${!var_name:-}"
  [[ -z "$before" ]] && return 0  # no snapshot — skip

  local after=""
  after="$(read_shadow_hash "$account" 2>/dev/null || true)"
  [[ -z "$after" ]] && return 0  # cannot read — skip

  if [[ "$before" != "$after" ]]; then
    log "WARNING: password hash for '${account}' changed during nixos-rebuild switch."
    log "  This should not happen with users.mutableUsers = true."
    log "  If your password stopped working, run: passwd ${account}"
    log "  Check that no NixOS module sets hashedPassword/initialPassword for this user."
  fi
}

ensure_host_facts_access() {
  local facts_file="${REPO_ROOT}/nix/hosts/${HOST_NAME}/facts.nix"
  [[ -e "$facts_file" ]] || return 0

  if [[ -r "$facts_file" && -w "$facts_file" ]]; then
    return 0
  fi

  local target_user target_group
  target_user="${SUDO_USER:-${USER:-$(id -un)}}"
  target_group="$(id -gn "$target_user" 2>/dev/null || id -gn 2>/dev/null || echo users)"

  log "Repairing permissions for '${facts_file}' so flake evaluation can read host facts"
  priv_queue facts-perms "$facts_file" "$target_user" "$target_group"
  priv_flush || true

  [[ -r "$facts_file" ]] || die "facts file is not readable after permission repair: ${facts_file}"
}

assert_target_account_guardrails() {
  local escaped_flake escaped_target escaped_user expr result
  escaped_flake="$(nix_escape_string "$FLAKE_REF")"
  escaped_target="$(nix_escape_string "$NIXOS_TARGET")"
  escaped_user="$(nix_escape_string "$PRIMARY_USER")"

  read -r -d '' expr <<EOF || true
let
  flake = builtins.getFlake "${escaped_flake}";
  cfg = flake.nixosConfigurations."${escaped_target}".config;
  users = cfg.users.users or {};
  primaryName = "${escaped_user}";
  hasPrimary = builtins.hasAttr primaryName users;
  primary = if hasPrimary then builtins.getAttr primaryName users else {};
  hasRoot = builtins.hasAttr "root" users;
  rootUser = if hasRoot then users.root else {};
  hasPassword = u:
    (u ? hashedPassword)
    || (u ? hashedPasswordFile)
    || (u ? initialPassword)
    || (u ? initialHashedPassword)
    || (u ? passwordFile);
  isLocked = u:
    (u ? hashedPassword)
    && (u.hashedPassword != null)
    && (builtins.isString u.hashedPassword)
    && ((builtins.match "^[!*].*" u.hashedPassword) != null);
  mutableUsers = cfg.users.mutableUsers or true;
  initrdEmergencyAccess =
    if cfg ? mySystem && cfg.mySystem ? deployment && cfg.mySystem.deployment ? initrdEmergencyAccess then
      cfg.mySystem.deployment.initrdEmergencyAccess
    else
      false;
in
  if isLocked primary then "primary-hash-locked"
  else if (!mutableUsers && !hasPrimary) then "missing-primary-user"
  else if (!mutableUsers && hasPrimary && !hasPassword primary) then "missing-primary-password"
  else if (initrdEmergencyAccess && hasRoot && isLocked rootUser) then "root-hash-locked"
  else if (initrdEmergencyAccess && hasRoot && !hasPassword rootUser) then "root-missing-password"
  else "ok"
EOF

  local eval_err
  eval_err="$(mktemp)"
  if ! result="$(nix_eval_expr_raw_safe "$expr" 2>"${eval_err}")"; then
    result=""
  fi

  case "$result" in
    ok)
      ;;
    primary-hash-locked)
      rm -f "${eval_err}" >/dev/null 2>&1 || true
      die "Target config declares locked hashedPassword for primary user '${PRIMARY_USER}'. Refusing deploy."
      ;;
    missing-primary-user)
      rm -f "${eval_err}" >/dev/null 2>&1 || true
      die "Target config sets users.mutableUsers=false but does not declare primary user '${PRIMARY_USER}'. Refusing deploy."
      ;;
    missing-primary-password)
      rm -f "${eval_err}" >/dev/null 2>&1 || true
      die "Target config declares primary user '${PRIMARY_USER}' without a password while users.mutableUsers=false. Refusing deploy."
      ;;
    root-hash-locked)
      rm -f "${eval_err}" >/dev/null 2>&1 || true
      die "Target config declares a locked root hashedPassword while initrd emergency access is enabled. Refusing deploy."
      ;;
    root-missing-password)
      rm -f "${eval_err}" >/dev/null 2>&1 || true
      die "Target config enables initrd emergency access but root user is declared without a password directive. Refusing deploy."
      ;;
    *)
      local reason=""
      reason="$(tr '\n' ' ' < "${eval_err}" 2>/dev/null | sed -E 's/[[:space:]]+/ /g; s/^ //; s/ $//')"
      if [[ -n "${reason}" ]]; then
        log "Account guardrail preflight could not fully evaluate target config; continuing with runtime checks (${reason})."
      else
        log "Account guardrail preflight could not fully evaluate target config; continuing with runtime checks."
      fi
      ;;
  esac

  rm -f "${eval_err}" >/dev/null 2>&1 || true
}

extract_host_fs_field() {
  local host_hw_file="$1"
  local field="$2"
  sed -n '/fileSystems\."\/"[[:space:]]*=/,/};/ s/.*'"${field}"'[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p' "${host_hw_file}" | head -n1
}

assert_previous_boot_fsck_clean() {
  [[ "${ALLOW_PREVIOUS_BOOT_FSCK_FAILURE}" == true ]] && return 0
  command -v journalctl >/dev/null 2>&1 || return 0

  local previous_log fsck_unit_log
  previous_log="$(journalctl -b -1 --no-pager 2>/dev/null || true)"
  fsck_unit_log="$(journalctl -b -1 -u systemd-fsck-root.service --no-pager 2>/dev/null || true)"

  if [[ -z "${previous_log}" && "${EUID:-$(id -u)}" -ne 0 ]] && command -v sudo >/dev/null 2>&1; then
    previous_log="$(sudo -n journalctl -b -1 --no-pager 2>/dev/null || true)"
    fsck_unit_log="$(sudo -n journalctl -b -1 -u systemd-fsck-root.service --no-pager 2>/dev/null || true)"
  fi

  [[ -n "${previous_log}${fsck_unit_log}" ]] || return 0

  if echo "${previous_log}${fsck_unit_log}" | grep -Eiq \
    "Failed to start File System Check on|Dependency failed for /sysroot|You are in emergency mode|systemd-fsck.*failed|systemd-fsck.*status=[14]|status=1/FAILURE|status=4|has unrepaired errors, please fix them manually|mounting fs with errors, running e2fsck is recommended|error count since last fsck"; then
    if [[ "${MODE}" == "switch" ]]; then
      die "Previous boot shows root filesystem integrity warnings/failures. Refusing live switch. Run offline fsck first (e2fsck -f /dev/disk/by-uuid/<root-uuid>). Use '--recovery-mode --boot' only as temporary fallback."
    fi
    die "Previous boot recorded root filesystem integrity warnings/failures. Run offline fsck first (for ext4: e2fsck -f /dev/disk/by-uuid/<root-uuid>) or rerun with --allow-prev-fsck-fail to bypass."
  fi
}

assert_host_storage_config() {
  local host_dir="${REPO_ROOT}/nix/hosts/${HOST_NAME}"
  local facts_file="${host_dir}/facts.nix"
  local host_hw_file="${host_dir}/hardware-configuration.nix"
  local disk_layout="none"

  if [[ -f "${facts_file}" ]]; then
    disk_layout="$(sed -n 's/^[[:space:]]*layout[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p' "${facts_file}" | head -n1)"
    [[ -n "${disk_layout}" ]] || disk_layout="none"
  fi

  if [[ "${disk_layout}" == "none" && ! -f "${host_hw_file}" ]]; then
    die "Host '${HOST_NAME}' uses disk layout 'none' but '${host_hw_file}' is missing. Re-run discovery with HOST_HARDWARE_CONFIG_SOURCE=<path> if your hardware config lives outside /etc/nixos, or set --phase0-disko with a disko layout."
  fi

  if [[ "${disk_layout}" == "none" ]]; then
    local host_root_device host_root_fstype
    host_root_device="$(extract_host_fs_field "${host_hw_file}" "device")"
    host_root_fstype="$(extract_host_fs_field "${host_hw_file}" "fsType")"
    [[ -n "${host_root_device}" ]] || die "Host hardware config is missing fileSystems.\"/\".device in '${host_hw_file}'."

    if [[ "${host_root_device}" == /dev/disk/by-uuid/* && ! -e "${host_root_device}" ]]; then
      die "Host root device '${host_root_device}' from '${host_hw_file}' does not exist on this machine. Regenerate/copy hardware-configuration.nix from the running system."
    fi

    local runtime_root_source runtime_root_uuid runtime_root_uuid_path runtime_root_fstype
    runtime_root_source="$(findmnt -no SOURCE / 2>/dev/null || true)"
    runtime_root_uuid=""
    runtime_root_uuid_path=""
    if [[ -n "${runtime_root_source}" ]] && command -v blkid >/dev/null 2>&1; then
      local runtime_root_real
      runtime_root_real="$(readlink -f "${runtime_root_source}" 2>/dev/null || echo "${runtime_root_source}")"
      if [[ -b "${runtime_root_real}" ]]; then
        # Try blkid without sudo first; fall back to sudo -n for non-root callers.
        runtime_root_uuid="$(blkid -s UUID -o value "${runtime_root_real}" 2>/dev/null \
          || sudo -n blkid -s UUID -o value "${runtime_root_real}" 2>/dev/null \
          || true)"
        [[ -n "${runtime_root_uuid}" ]] && runtime_root_uuid_path="/dev/disk/by-uuid/${runtime_root_uuid}"
      fi
    fi
    runtime_root_fstype="$(findmnt -no FSTYPE / 2>/dev/null || true)"

    # Resolve the host's by-uuid symlink to a canonical device path.
    # This covers the case where blkid is unavailable or requires root:
    # if /dev/disk/by-uuid/<uuid> → /dev/nvme0n1p2 and findmnt reports
    # /dev/nvme0n1p2 as the running root, the deploy is safe even if blkid
    # could not derive runtime_root_uuid_path (NIX-ISSUE: fix-duplicate-flatpaks).
    local host_root_via_symlink=""
    if [[ "${host_root_device}" == /dev/disk/by-uuid/* && -L "${host_root_device}" ]]; then
      host_root_via_symlink="$(readlink -f "${host_root_device}" 2>/dev/null || true)"
    fi

    if [[ -n "${runtime_root_source}" \
        && "${host_root_device}" != "${runtime_root_source}" \
        && "${host_root_device}" != "${runtime_root_uuid_path}" \
        && ( -z "${host_root_via_symlink}" || "${host_root_via_symlink}" != "${runtime_root_source}" ) ]]; then
      die "Host hardware root device '${host_root_device}' does not match running root '${runtime_root_source}'. Refusing deploy to avoid unbootable generation."
    fi

    if [[ -n "${host_root_fstype}" && -n "${runtime_root_fstype}" && "${host_root_fstype}" != "${runtime_root_fstype}" ]]; then
      die "Host hardware root fsType '${host_root_fstype}' does not match running root fsType '${runtime_root_fstype}'. Refusing deploy."
    fi
  fi
}

assert_bootloader_preflight() {
  [[ "${RUN_PHASE0_DISKO}" == true ]] && return 0

  local systemd_boot_enabled grub_enabled
  if ! systemd_boot_enabled="$(nix_eval_bool_safe "${FLAKE_REF}#nixosConfigurations.\"${NIXOS_TARGET}\".config.boot.loader.systemd-boot.enable" 2>/dev/null)"; then
    log "Bootloader preflight: unable to evaluate systemd-boot enable flag; skipping strict bootloader assertion."
    return 0
  fi

  if ! grub_enabled="$(nix_eval_bool_safe "${FLAKE_REF}#nixosConfigurations.\"${NIXOS_TARGET}\".config.boot.loader.grub.enable" 2>/dev/null)"; then
    log "Bootloader preflight: unable to evaluate grub enable flag; skipping strict bootloader assertion."
    return 0
  fi

  if [[ "${systemd_boot_enabled}" != "true" && "${grub_enabled}" != "true" ]]; then
    die "Target '${NIXOS_TARGET}' does not enable a supported bootloader (systemd-boot/grub). Refusing deploy."
  fi

  [[ "${systemd_boot_enabled}" == "true" ]] || return 0

  local bootctl_cmd=""
  if command -v bootctl >/dev/null 2>&1; then
    bootctl_cmd="$(command -v bootctl)"
  elif [[ -x /run/current-system/sw/bin/bootctl ]]; then
    bootctl_cmd="/run/current-system/sw/bin/bootctl"
  fi

  local strict_bootloader_checks=true
  if [[ -z "${bootctl_cmd}" ]]; then
    log "Bootloader preflight: systemd-boot target detected but 'bootctl' is unavailable in this runtime; skipping strict bootloader checks."
    strict_bootloader_checks=false
  elif [[ ! -d /sys/firmware/efi ]]; then
    log "Bootloader preflight: host runtime does not expose EFI firmware; skipping strict bootloader checks."
    strict_bootloader_checks=false
  else
    local bootctl_status_ok=false
    if "${bootctl_cmd}" status >/dev/null 2>&1; then
      bootctl_status_ok=true
    elif command -v sudo >/dev/null 2>&1 && sudo -n "${bootctl_cmd}" status >/dev/null 2>&1; then
      bootctl_status_ok=true
    fi

    if [[ "${bootctl_status_ok}" != "true" ]]; then
      log "Bootloader preflight: bootctl status failed in current runtime (including sudo -n fallback); skipping strict bootloader checks."
      strict_bootloader_checks=false
    fi
  fi

  [[ "${strict_bootloader_checks}" == "true" ]] || return 0

  local esp_mount esp_min_free_mb esp_free_mb
  esp_mount="$(nix_eval_raw_safe "${FLAKE_REF}#nixosConfigurations.\"${NIXOS_TARGET}\".config.boot.loader.efi.efiSysMountPoint" 2>/dev/null || echo /boot)"
  [[ -n "${esp_mount}" ]] || esp_mount="/boot"
  esp_min_free_mb="${BOOT_ESP_MIN_FREE_MB:-$(nix_eval_raw_safe "${FLAKE_REF}#nixosConfigurations.\"${NIXOS_TARGET}\".config.mySystem.deployment.bootloaderEspMinFreeMb" 2>/dev/null || echo 128)}"
  [[ "${esp_min_free_mb}" =~ ^[0-9]+$ ]] || esp_min_free_mb=128

  if ! findmnt "${esp_mount}" >/dev/null 2>&1; then
    die "Configured EFI mount '${esp_mount}' is not mounted on this host."
  fi

  esp_free_mb="$(df -Pm "${esp_mount}" 2>/dev/null | awk 'NR==2 {print $4}')"
  [[ "${esp_free_mb}" =~ ^[0-9]+$ ]] || die "Unable to determine free space for EFI mount '${esp_mount}'."

  if (( esp_free_mb < esp_min_free_mb )); then
    die "EFI partition low on space: ${esp_free_mb}MB free on '${esp_mount}' (minimum ${esp_min_free_mb}MB required)."
  fi
}

assert_target_boot_mode() {
  [[ "${MODE}" == "build" ]] && return 0
  [[ "${ALLOW_HEADLESS_TARGET:-false}" == "true" ]] && return 0
  command -v systemctl >/dev/null 2>&1 || return 0

  if ! systemctl is-active --quiet display-manager 2>/dev/null; then
    return 0
  fi

  local target_default_unit
  if ! target_default_unit="$(nix_eval_raw_safe "${FLAKE_REF}#nixosConfigurations.\"${NIXOS_TARGET}\".config.systemd.defaultUnit" 2>/dev/null)"; then
    if [[ "${MODE}" == "switch" && "${AUTO_GUI_SWITCH_FALLBACK}" == true ]]; then
      MODE="boot"
      log "Unable to evaluate target default unit for '${NIXOS_TARGET}' in graphical context. Auto-fallback: mode set to 'boot'."
      return 0
    fi
    die "Unable to evaluate target default unit for '${NIXOS_TARGET}'. Refusing deploy on a graphical host."
  fi

  if [[ -z "${target_default_unit}" ]]; then
    if [[ "${MODE}" == "switch" && "${AUTO_GUI_SWITCH_FALLBACK}" == true ]]; then
      MODE="boot"
      log "Target '${NIXOS_TARGET}' default unit resolved empty in graphical context. Auto-fallback: mode set to 'boot'."
      return 0
    fi
    die "Target '${NIXOS_TARGET}' default unit resolved empty. Refusing deploy on a graphical host."
  fi

  if [[ "${target_default_unit}" != "graphical.target" ]]; then
    die "Target '${NIXOS_TARGET}' default unit is '${target_default_unit}' while this host is currently graphical. Refusing deploy to avoid headless login regression. Set ALLOW_HEADLESS_TARGET=true to override."
  fi
}

assert_targets_exist() {
  local nixos_target="${1:?missing nixos target}"
  local hm_target="${2:?missing home target}"
  local available_nixos available_home
  local eval_err reason

  available_nixos="$(list_configuration_names "nixosConfigurations" || true)"
  # Attribute-name discovery is the existence check. Evaluating an entire
  # NixOS configuration here can exceed the evaluation timeout; treating that
  # timeout as "not found" contradicts the already discovered name list.
  if [[ " ${available_nixos} " != *" ${nixos_target} "* ]]; then
    die "NixOS target '${nixos_target}' not found in flake. Available nixosConfigurations: ${available_nixos:-<unavailable>}."
  fi

  eval_err="$(mktemp)"
  if ! nix_eval_raw_safe "${FLAKE_REF}#nixosConfigurations.\"${nixos_target}\".config.system.stateVersion" >/dev/null 2>"${eval_err}"; then
    reason="$(tr '\n' ' ' < "${eval_err}" 2>/dev/null | sed -E 's/[[:space:]]+/ /g; s/^ //; s/ $//')"
    rm -f "${eval_err}" >/dev/null 2>&1 || true
    die "NixOS target '${nixos_target}' exists but failed to evaluate. ${reason:-Check target module syntax/import errors.}"
  fi
  rm -f "${eval_err}" >/dev/null 2>&1 || true

  [[ "${SKIP_HOME_SWITCH}" == false ]] || return 0

  available_home="$(list_configuration_names "homeConfigurations" || true)"
  if ! has_configuration_name "homeConfigurations" "${hm_target}"; then
    die "Home target '${hm_target}' not found in flake. Available homeConfigurations: ${available_home:-<unavailable>}."
  fi

  eval_err="$(mktemp)"
  if ! run_nix_eval_with_timeout \
    nix eval --json \
    "${FLAKE_REF}#homeConfigurations.\"${hm_target}\".activationPackage.type" \
    >/dev/null 2>"${eval_err}"; then
    reason="$(tr '\n' ' ' < "${eval_err}" 2>/dev/null | sed -E 's/[[:space:]]+/ /g; s/^ //; s/ $//')"
    rm -f "${eval_err}" >/dev/null 2>&1 || true
    die "Home target '${hm_target}' exists but failed to evaluate. ${reason:-Check Home Manager module syntax/import errors.}"
  fi
  rm -f "${eval_err}" >/dev/null 2>&1 || true
}

assert_safe_switch_context() {
  [[ "${MODE}" == "switch" ]] || return 0
  [[ "${ALLOW_GUI_SWITCH}" == "true" ]] && return 0

  if [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]]; then
    if [[ "${AUTO_GUI_SWITCH_FALLBACK}" == true ]]; then
      MODE="boot"
      log "Graphical session detected. Auto-fallback: switching deploy mode to 'boot' to avoid live-switch black screen. Reboot required to apply."
      return 0
    fi
    die "Refusing live switch from a graphical session. Re-run from a TTY (Ctrl+Alt+F3) or use --boot. Set ALLOW_GUI_SWITCH=true to override."
  fi
}

home_build() {
  local hm_target="$1"
  nix --extra-experimental-features 'nix-command flakes' eval --json \
    "${FLAKE_REF}#homeConfigurations.\"${hm_target}\".activationPackage.type" \
    >/dev/null
}

verify_home_manager_cli_post_switch() {
  # Surface actionable guidance after activation so operators understand whether
  # the CLI is now available or still only accessible via nix run.
  if command -v home-manager >/dev/null 2>&1; then
    log "home-manager CLI available in PATH: $(command -v home-manager)"
    return 0
  fi

  if [[ "${PREFER_NIX_RUN_HOME_MANAGER}" == "true" ]] && command -v nix >/dev/null 2>&1; then
    if nix --extra-experimental-features "nix-command flakes" run --accept-flake-config "${HOME_MANAGER_NIX_RUN_REF}" -- --version >/dev/null 2>&1; then
      log "home-manager CLI is not in PATH yet. You can run it via: nix run --accept-flake-config ${HOME_MANAGER_NIX_RUN_REF} -- <args>"
      return 0
    fi
  fi

  log "home-manager CLI remains unavailable after activation. Ensure programs.home-manager.enable is set or install home-manager into your user profile."
  return 0
}

home_switch() {
  local hm_target="$1"
  if command -v home-manager >/dev/null 2>&1; then
    home-manager switch -b "${HOME_MANAGER_BACKUP_EXTENSION}" --flake "${FLAKE_REF}#${hm_target}"
    verify_home_manager_cli_post_switch
    return
  fi

  if [[ "${REQUIRE_HOME_MANAGER_CLI}" == "true" ]]; then
    die "home-manager CLI is required but not found in PATH. Install it or re-run without --require-home-manager-cli."
  fi

  if [[ "${PREFER_NIX_RUN_HOME_MANAGER}" == "true" ]] && command -v nix >/dev/null 2>&1; then
    if nix --extra-experimental-features "nix-command flakes" run --accept-flake-config "${HOME_MANAGER_NIX_RUN_REF}" -- switch -b "${HOME_MANAGER_BACKUP_EXTENSION}" --flake "${FLAKE_REF}#${hm_target}"; then
      verify_home_manager_cli_post_switch
      return
    fi
    log "nix run Home Manager switch fallback failed (${HOME_MANAGER_NIX_RUN_REF}); using activationPackage fallback."
  fi

  local out_link
  out_link="/tmp/home-activation-${hm_target//[^a-zA-Z0-9_.-]/_}-$$"
  nix --extra-experimental-features "nix-command flakes" build --out-link "$out_link" "${FLAKE_REF}#homeConfigurations.\"${hm_target}\".activationPackage"
  # home-manager CLI may be unavailable on fresh systems; mirror `-b <ext>` by
  # exporting HOME_MANAGER_BACKUP_EXT for direct activationPackage execution.
  HOME_MANAGER_BACKUP_EXT="${HOME_MANAGER_BACKUP_EXTENSION}" "${out_link}/activate"
  verify_home_manager_cli_post_switch
}

# persist_home_git_credentials_declarative: project git identity into
# host-scoped Home Manager options so git credentials remain declarative.
persist_home_git_credentials_declarative() {
  local host_dir="${REPO_ROOT}/nix/hosts/${HOST_NAME}"
  [[ -d "$host_dir" ]] || return 0

  local git_name="${GIT_USER_NAME:-${GIT_AUTHOR_NAME:-}}"
  local git_email="${GIT_USER_EMAIL:-${GIT_AUTHOR_EMAIL:-}}"
  local git_helper="${GIT_CREDENTIAL_HELPER:-}"

  if command -v git >/dev/null 2>&1; then
    if [[ "${EUID:-$(id -u)}" -eq 0 && -n "${PRIMARY_USER:-}" ]]; then
      git_name="${git_name:-$(sudo -u "$PRIMARY_USER" git config --global user.name 2>/dev/null || true)}"
      git_email="${git_email:-$(sudo -u "$PRIMARY_USER" git config --global user.email 2>/dev/null || true)}"
      git_helper="${git_helper:-$(sudo -u "$PRIMARY_USER" git config --global credential.helper 2>/dev/null || true)}"
    else
      git_name="${git_name:-$(git config --global user.name 2>/dev/null || true)}"
      git_email="${git_email:-$(git config --global user.email 2>/dev/null || true)}"
      git_helper="${git_helper:-$(git config --global credential.helper 2>/dev/null || true)}"
    fi

    if [[ -n "${REPO_ROOT:-}" && -d "${REPO_ROOT}/.git" ]]; then
      if [[ "${EUID:-$(id -u)}" -eq 0 && -n "${PRIMARY_USER:-}" ]]; then
        git_name="${git_name:-$(sudo -u "$PRIMARY_USER" git -C "$REPO_ROOT" config --get user.name 2>/dev/null || true)}"
        git_email="${git_email:-$(sudo -u "$PRIMARY_USER" git -C "$REPO_ROOT" config --get user.email 2>/dev/null || true)}"
        git_helper="${git_helper:-$(sudo -u "$PRIMARY_USER" git -C "$REPO_ROOT" config --get credential.helper 2>/dev/null || true)}"
      else
        git_name="${git_name:-$(git -C "$REPO_ROOT" config --get user.name 2>/dev/null || true)}"
        git_email="${git_email:-$(git -C "$REPO_ROOT" config --get user.email 2>/dev/null || true)}"
        git_helper="${git_helper:-$(git -C "$REPO_ROOT" config --get credential.helper 2>/dev/null || true)}"
      fi
    fi
  fi

  # Guard against projecting unavailable credential helpers (for example
  # manager-core on Linux without Git Credential Manager installed).
  if [[ -n "$git_helper" ]]; then
    local helper_cmd helper_name helper_is_available=1
    helper_cmd="${git_helper%% *}"
    helper_name="${helper_cmd#git-credential-}"
    if [[ "$helper_cmd" == "manager-core" || "$helper_cmd" == "manager" ]]; then
      if ! command -v "git-credential-${helper_cmd}" >/dev/null 2>&1; then
        helper_is_available=0
      fi
    elif [[ "$helper_cmd" != "!"* && "$helper_cmd" != /* ]]; then
      if ! git "credential-${helper_name}" -h >/dev/null 2>&1; then
        helper_is_available=0
      fi
    fi

    if [[ "$helper_is_available" -ne 1 ]]; then
      git_helper="cache --timeout=28800"
      log "Git credential helper unavailable; using declarative fallback: ${git_helper}"
    fi
  fi

  if [[ -z "$git_name" || -z "$git_email" ]]; then
    # Non-critical: git identity is optional for the deploy to succeed.
    # Only surface the hint in verbose mode to avoid noisy output.
    [[ "${VERBOSE_MODE:-false}" == "true" ]] && \
      log "Declarative git identity not updated (set GIT_USER_NAME/GIT_USER_EMAIL or git config --global user.name/user.email)."
    return 0
  fi

  local escaped_helper target helper_block=""
  escaped_helper="$(nix_escape_string "$git_helper")"

  # Write user.name/email directly to ~/.gitconfig (mutable — survives switches)
  # rather than via home-manager's programs.git.settings which overwrites the
  # git config on every switch and prevents post-switch `git config` changes.
  # Use --file ~/.gitconfig (not --global) to bypass XDG ~/.config/git/config
  # which is home-manager-managed and read-only after a switch.
  local user_home="${HOME:-/home/${PRIMARY_USER:-}}"
  if [[ "${EUID:-$(id -u)}" -eq 0 && -n "${PRIMARY_USER:-}" ]]; then
    user_home="$(getent passwd "$PRIMARY_USER" | cut -d: -f6)"
  fi
  local gitconfig_path="${user_home}/.gitconfig"
  local git_file_cmd="git --git-dir=/dev/null config --file ${gitconfig_path}"
  if [[ "${EUID:-$(id -u)}" -eq 0 && -n "${PRIMARY_USER:-}" ]]; then
    git_file_cmd="sudo -u ${PRIMARY_USER} git --git-dir=/dev/null config --file ${gitconfig_path}"
  fi
  if [[ -n "$git_name" ]]; then
    $git_file_cmd user.name "$git_name" || true
  fi
  if [[ -n "$git_email" ]]; then
    $git_file_cmd user.email "$git_email" || true
  fi

  if [[ -n "$git_helper" ]]; then
    helper_block=$'    settings = {
      credential.helper = lib.mkDefault "'"${escaped_helper}"'";
    };
'
  fi

  target="${host_dir}/home-deploy-options.nix"

  cat > "$target" <<EOF
{ lib, ... }:
{
  # Git identity (user.name, user.email) is written directly to ~/.gitconfig
  # by nixos-quick-deploy.sh so it remains mutable after every switch.
  # Only enable git and optionally set the credential helper here.
  programs.git = {
    enable = lib.mkDefault true;
${helper_block}  };
}
EOF

  if [[ "${RESTORE_GENERATED_REPO_FILES}" == "true" ]]; then
    log "Projected declarative git identity for this run: ${target} (will be restored on exit)"
  else
    log "Updated declarative git identity: ${target}"
    [[ -n "$git_name" ]] && log "Git identity written to ~/.gitconfig: ${git_name} <${git_email}>"
  fi
}

ensure_new_host_scaffold() {
  [[ "$HOST_NAME" =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]] || die "Invalid hostname: ${HOST_NAME}"
  local host_dir="${REPO_ROOT}/nix/hosts/${HOST_NAME}"
  local example_dir="${REPO_ROOT}/nix/hosts/_example"
  local hardware_source="${HOST_HARDWARE_CONFIG_SOURCE:-/etc/nixos/hardware-configuration.nix}"
  local hardware_target="${host_dir}/hardware-configuration.nix"

  [[ ! -e "${host_dir}/default.nix" && -f "${example_dir}/default.nix.sample" ]] || return 0
  local scaffold_owner=""
  if [[ "${EUID}" -eq 0 ]]; then
    scaffold_owner="${SUDO_USER:-}"
  fi
  if [[ ! -d "$host_dir" ]]; then
    mkdir -p -- "$host_dir"
    if [[ -n "$scaffold_owner" ]]; then chown -- "$scaffold_owner" "$host_dir"; fi
  fi
  if [[ ! -e "${host_dir}/home.nix" && -f "${example_dir}/home.nix.sample" ]]; then
    cp -- "${example_dir}/home.nix.sample" "${host_dir}/home.nix"
    if [[ -n "$scaffold_owner" ]]; then chown -- "$scaffold_owner" "${host_dir}/home.nix"; fi
  fi
  if [[ ! -e "$hardware_target" && -f "$hardware_source" ]]; then
    if [[ -r "$hardware_source" ]]; then
      cp -- "$hardware_source" "$hardware_target"
      if [[ -n "$scaffold_owner" ]]; then chown -- "$scaffold_owner" "$hardware_target"; fi
    else
      priv_queue hwconf-copy "$hardware_source" "$hardware_target" "${SUDO_USER:-$(id -un)}"
      priv_flush
    fi
  fi
  cp -- "${example_dir}/default.nix.sample" "${host_dir}/default.nix"
  if [[ -n "$scaffold_owner" ]]; then chown -- "$scaffold_owner" "${host_dir}/default.nix"; fi
}

run_discovery_step() {
  ensure_new_host_scaffold
  if should_skip_discovery_by_cache; then
    log "Skipping hardware discovery (cache hit, TTL ${DISCOVERY_CACHE_TTL_SECONDS}s)"
    return 0
  fi

  log "Discovering hardware facts for host '${HOST_NAME}' profile '${PROFILE}'"

  local facts_file previous_facts tmp_facts
  facts_file="${REPO_ROOT}/nix/hosts/${HOST_NAME}/facts.nix"
  previous_facts=""
  if [[ -f "${facts_file}" ]]; then
    previous_facts="$(mktemp)"
    cp "${facts_file}" "${previous_facts}"
  fi

  # AI stack discovery env — honour caller-supplied overrides or fall through
  # to the defaults in discover-system-facts.sh (auto from profile + RAM).
  local_ai_env=(
    ${AI_STACK_ENABLED_OVERRIDE:+AI_STACK_ENABLED_OVERRIDE="${AI_STACK_ENABLED_OVERRIDE}"}
    ${AI_BACKEND_OVERRIDE:+AI_BACKEND_OVERRIDE="${AI_BACKEND_OVERRIDE}"}
    ${AI_MODELS_OVERRIDE:+AI_MODELS_OVERRIDE="${AI_MODELS_OVERRIDE}"}
    ${AI_UI_ENABLED_OVERRIDE:+AI_UI_ENABLED_OVERRIDE="${AI_UI_ENABLED_OVERRIDE}"}
    ${AI_VECTOR_DB_ENABLED_OVERRIDE:+AI_VECTOR_DB_ENABLED_OVERRIDE="${AI_VECTOR_DB_ENABLED_OVERRIDE}"}
  )

  if [[ "${RECOVERY_MODE}" == true ]]; then
    log "Recovery mode enabled: forcing rootFsckMode=skip, initrdEmergencyAccess=true, earlyKmsPolicy=off"
    HOSTNAME_OVERRIDE="${HOST_NAME}" \
    PRIMARY_USER_OVERRIDE="${PRIMARY_USER}" \
    PROFILE_OVERRIDE="${PROFILE}" \
    ROOT_FSCK_MODE_OVERRIDE="skip" \
    INITRD_EMERGENCY_ACCESS_OVERRIDE="true" \
    EARLY_KMS_POLICY_OVERRIDE="off" \
    env "${local_ai_env[@]}" \
    "${REPO_ROOT}/scripts/governance/discover-system-facts.sh"
  else
    HOSTNAME_OVERRIDE="${HOST_NAME}" \
    PRIMARY_USER_OVERRIDE="${PRIMARY_USER}" \
    PROFILE_OVERRIDE="${PROFILE}" \
    env "${local_ai_env[@]}" \
    "${REPO_ROOT}/scripts/governance/discover-system-facts.sh"
  fi

  if [[ -n "${previous_facts}" && -f "${previous_facts}" && -f "${facts_file}" ]]; then
    tmp_facts="$(mktemp)"
    if python3 - "${previous_facts}" "${facts_file}" "${tmp_facts}" <<'PYEOF'
import re
import sys
from pathlib import Path

old_path, new_path, out_path = sys.argv[1:4]
old_content = Path(old_path).read_text()
new_content = Path(new_path).read_text()


def extract_aistack_block(text: str) -> str:
    marker = "aiStack = {"
    start = text.find(marker)
    if start == -1:
        return ""
    brace_depth = 0
    started = False
    end = None
    for idx in range(start, len(text)):
        ch = text[idx]
        if ch == "{":
            brace_depth += 1
            started = True
        elif ch == "}":
            brace_depth -= 1
            if started and brace_depth == 0:
                semi_idx = text.find(";", idx)
                if semi_idx != -1:
                    end = semi_idx + 1
                    break
    return text[start:end] if end else ""


ai_block = extract_aistack_block(old_content)
if not ai_block:
    Path(out_path).write_text(new_content)
    raise SystemExit(0)

if "aiStack = {" in new_content:
    replacement_pattern = re.compile(r"(?ms)^([ \t]*)aiStack = \{.*?^\1\};")
    match = replacement_pattern.search(new_content)
    if match:
        indent = match.group(1)
        indented_block = "\n".join(
            f"{indent}{line}" if line.strip() else line
            for line in ai_block.splitlines()
        )
        updated = new_content[:match.start()] + indented_block + new_content[match.end():]
    else:
        updated = new_content
else:
    closing = re.search(r"(?ms)^  \};\s*\n\}\s*$", new_content)
    if closing:
        indented_block = "\n".join(
            f"    {line}" if line.strip() else line
            for line in ai_block.splitlines()
        )
        updated = new_content[:closing.start()] + indented_block + "\n" + new_content[closing.start():]
    else:
        updated = new_content

Path(out_path).write_text(updated)
PYEOF
    then
      mv "${tmp_facts}" "${facts_file}"
      log "Preserved existing AI stack selections in facts.nix after hardware discovery"
    else
      rm -f "${tmp_facts}"
      log_warn "Could not preserve AI stack selections after hardware discovery"
    fi
    rm -f "${previous_facts}"
  fi

  mark_discovery_cache
}

bootstrap_preflight_tools_if_needed() {
  [[ "${NIXOS_QUICK_DEPLOY_BOOTSTRAPPED:-}" != 1 ]] || return 0
  local arg tool package script_abs
  for arg in "$@"; do
    case "$arg" in
      --help|-h|--version|-V|version|--self-check|--list-phases|--run-privileged-helper)
        return 0
        ;;
    esac
  done
  command -v nix >/dev/null 2>&1 || return 0

  local -a missing=()
  for tool in git jq curl python3 lspci lsusb dmidecode age-keygen sops; do
    if ! command -v "$tool" >/dev/null 2>&1; then
      case "$tool" in
        lspci) package=pciutils ;;
        lsusb) package=usbutils ;;
        age-keygen) package=age ;;
        *) package="$tool" ;;
      esac
      missing+=("nixpkgs#${package}")
    fi
  done
  if (( ${#missing[@]} > 0 )); then
    script_abs="$(readlink -f -- "$0")" || die "Cannot resolve deployment script path."
    export NIXOS_QUICK_DEPLOY_BOOTSTRAPPED=1
    exec nix --extra-experimental-features "nix-command flakes" shell "${missing[@]}" --command bash "$script_abs" "$@"
  fi
}

bootstrap_preflight_tools_if_needed "$@"

setup_ui

while [[ $# -gt 0 ]]; do
  case "$1" in
    --host)
      HOST_NAME="${2:?missing value for --host}"
      HOST_EXPLICIT=true
      shift 2
      ;;
    --user)
      PRIMARY_USER="${2:?missing value for --user}"
      shift 2
      ;;
    --profile)
      PROFILE="${2:?missing value for --profile}"
      shift 2
      ;;
    --nixos-target)
      NIXOS_TARGET_OVERRIDE="${2:?missing value for --nixos-target}"
      shift 2
      ;;
    --home-target)
      HM_TARGET_OVERRIDE="${2:?missing value for --home-target}"
      shift 2
      ;;
    --flake-ref)
      FLAKE_REF="${2:?missing value for --flake-ref}"
      shift 2
      ;;
    --update-lock)
      UPDATE_FLAKE_LOCK=true
      shift
      ;;
    --boot)
      MODE="boot"
      shift
      ;;
    --recovery-mode)
      RECOVERY_MODE=true
      shift
      ;;
    --allow-prev-fsck-fail)
      ALLOW_PREVIOUS_BOOT_FSCK_FAILURE=true
      shift
      ;;
    --phase0-disko)
      RUN_PHASE0_DISKO=true
      shift
      ;;
    --enroll-secureboot-keys)
      RUN_SECUREBOOT_ENROLL=true
      shift
      ;;
    --build-only)
      MODE="build"
      shift
      ;;
    --allow-gui-switch)
      ALLOW_GUI_SWITCH=true
      shift
      ;;
    --no-gui-fallback)
      AUTO_GUI_SWITCH_FALLBACK=false
      shift
      ;;
    --skip-system-switch)
      SKIP_SYSTEM_SWITCH=true
      shift
      ;;
    --skip-home-switch)
      SKIP_HOME_SWITCH=true
      shift
      ;;
    --skip-health-check)
      RUN_HEALTH_CHECK=false
      shift
      ;;
    --require-home-manager-cli)
      REQUIRE_HOME_MANAGER_CLI=true
      shift
      ;;
    --skip-discovery)
      RUN_DISCOVERY=false
      shift
      ;;
    --skip-flatpak-sync)
      RUN_FLATPAK_SYNC=false
      shift
      ;;
    --skip-readiness-check)
      RUN_READINESS_ANALYSIS=false
      shift
      ;;
    --skip-model-selection)
      SKIP_MODEL_SELECTION=true
      shift
      ;;
    --skip-model-download)
      SKIP_MODEL_DOWNLOAD=true
      shift
      ;;
    --download-models)
      SKIP_MODEL_DOWNLOAD=false
      shift
      ;;
    --skip-ai-secrets-bootstrap)
      RUN_AI_SECRETS_BOOTSTRAP=false
      shift
      ;;
    --ai-secrets-bootstrap)
      RUN_AI_SECRETS_BOOTSTRAP=true
      shift
      ;;
    --force-ai-secrets-bootstrap)
      FORCE_AI_SECRETS_BOOTSTRAP=true
      shift
      ;;
    --analyze-only)
      ANALYZE_ONLY=true
      shift
      ;;
    --skip-pre-deploy-dry-run)
      ENFORCE_PRE_DEPLOY_DRY_RUN=false
      shift
      ;;
    --skip-pre-deploy-home-dry-run)
      ENFORCE_PRE_DEPLOY_HOME_DRY_RUN=false
      shift
      ;;
    --preflight-only)
      PRE_DEPLOY_PREFLIGHT_ONLY=true
      shift
      ;;
    --self-check)
      SELF_CHECK_ONLY=true
      shift
      ;;
    --enable-preflight-auto-remediation)
      ENABLE_PREFLIGHT_AUTO_REMEDIATION=true
      shift
      ;;
    --preflight-loop-max-passes)
      PRE_DEPLOY_LOOP_MAX_PASSES="${2:?missing value for --preflight-loop-max-passes}"
      shift 2
      ;;
    --preflight-loop-retry-seconds)
      PRE_DEPLOY_LOOP_RETRY_SECONDS="${2:?missing value for --preflight-loop-retry-seconds}"
      shift 2
      ;;
    --skip-roadmap-verification)
      SKIP_ROADMAP_VERIFICATION=true
      shift
      ;;
    --list-phases)
      list_phases
      exit 0
      ;;
    --version|-V|version)
      print_version
      exit 0
      ;;
    --restore-generated-files)
      RESTORE_GENERATED_REPO_FILES=true
      shift
      ;;
    --persist-generated-files)
      RESTORE_GENERATED_REPO_FILES=false
      shift
      ;;
    --post-flight-mode)
      POST_FLIGHT_MODE="${2:?missing value for --post-flight-mode}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      die "Unknown argument: $1"
      ;;
  esac
done

case "$PROFILE" in
  ai-dev|gaming|minimal) ;;
  *) die "Unsupported profile '${PROFILE}'. Expected ai-dev|gaming|minimal." ;;
esac

case "${RESTORE_GENERATED_REPO_FILES}" in
  auto)
    if [[ "${ANALYZE_ONLY}" == true ]]; then
      RESTORE_GENERATED_REPO_FILES=true
    else
      RESTORE_GENERATED_REPO_FILES=false
    fi
    ;;
  true|false) ;;
  *)
    die "Invalid RESTORE_GENERATED_REPO_FILES='${RESTORE_GENERATED_REPO_FILES}'. Expected: auto|true|false."
    ;;
esac

case "${POST_FLIGHT_MODE}" in
  declarative|inline|both) ;;
  *) die "Invalid POST_FLIGHT_MODE='${POST_FLIGHT_MODE}'. Expected: declarative|inline|both." ;;
esac
case "${POST_FLIGHT_HEALTH_POLICY}" in
  strict|warn) ;;
  *) die "Invalid POST_FLIGHT_HEALTH_POLICY='${POST_FLIGHT_HEALTH_POLICY}'. Expected: strict|warn." ;;
esac
case "${STATEFUL_DOWNGRADE_POLICY}" in
  strict|warn) ;;
  *) die "Invalid STATEFUL_DOWNGRADE_POLICY='${STATEFUL_DOWNGRADE_POLICY}'. Expected: strict|warn." ;;
esac

if [[ "${SELF_CHECK_ONLY}" == true ]]; then
  run_script_runtime_contract_check
  log "Self-check complete."
  exit 0
fi

if [[ "${PRE_DEPLOY_PREFLIGHT_ONLY}" == true ]]; then
  RUN_DISCOVERY=false
  RUN_HEALTH_CHECK=false
  RUN_FLATPAK_SYNC=false
  RUN_AI_SECRETS_BOOTSTRAP=false
fi

trap cleanup_on_exit EXIT
trap 'on_unexpected_error "$?" "${LINENO}" "${BASH_COMMAND}"' ERR

assert_non_root_entrypoint
prime_sudo_session

if [[ "${RECOVERY_MODE}" == true ]]; then
  ALLOW_PREVIOUS_BOOT_FSCK_FAILURE=true
  if [[ "$MODE" == "switch" ]]; then
    log "Recovery mode is active with switch mode (no reboot required). If switch hangs on your hardware, rerun with --boot."
  fi
fi

if [[ "${MODE}" != "build" ]]; then
  # Deploy-source guard: refuse to switch/boot from a non-main, stale, or build-dirty checkout.
  bash "${REPO_ROOT}/scripts/governance/check-deploy-source.sh" "${REPO_ROOT}" || exit $?
fi

require_command nix
require_command nixos-rebuild
enable_flakes_runtime
load_service_endpoints
ensure_flake_visible_to_nix "${FLAKE_REF}"
resolve_host_from_flake_if_needed
snapshot_generated_repo_files
if [[ "${PRE_DEPLOY_PREFLIGHT_ONLY}" != true ]]; then
  persist_home_git_credentials_declarative
fi
run_timed_step "Roadmap Verification" run_roadmap_completion_verification
run_timed_step "Readiness Analysis" run_readiness_analysis

if [[ "${ANALYZE_ONLY}" == true ]]; then
  log "Readiness analysis complete (--analyze-only)."
  exit 0
fi

# ── Phase 1: Model Selection Prompt ────────────────────────────────────────
# Presents available models, shows current state, lets user choose.
# Downloads are triggered here (pre-rebuild) if models changed.
# This ensures models exist on disk BEFORE nixos-rebuild builds the config.
# ---------------------------------------------------------------------------

# Model metadata SSOT: config/model-catalog.yaml (hf_repo/tier/size/specs/desc/sha256 fields).
# Arrays keep the "repo|file|size|specs|desc" shape used by the menu code below.
declare -A MODEL_CATALOG_CHAT=()
declare -A MODEL_CATALOG_EMBED=()
declare -A MODEL_CATALOG_SHA256=()   # key (chat or embed) -> sha256 when the catalog pins one
declare -a MODEL_CATALOG_ORDER_CHAT=() MODEL_CATALOG_ORDER_EMBED=()
declare -A MODEL_CATALOG_TIER=()

load_model_catalog() {
  local catalog="${MODEL_CATALOG_FILE:-${SCRIPT_DIR}/config/model-catalog.yaml}"
  local exporter="${SCRIPT_DIR}/scripts/data/model-catalog-export.py"
  local kind key tier repo file size specs desc sha rows
  [[ -r "$catalog" && -r "$exporter" ]] || { log_warn "Model catalog unavailable ($catalog)"; return 1; }
  rows="$(python3 "$exporter" "$catalog")" || { log_warn "Model catalog export failed"; return 1; }
  MODEL_CATALOG_CHAT=(); MODEL_CATALOG_EMBED=(); MODEL_CATALOG_SHA256=(); MODEL_CATALOG_TIER=()
  MODEL_CATALOG_ORDER_CHAT=(); MODEL_CATALOG_ORDER_EMBED=()
  while IFS='|' read -r kind key tier repo file size specs desc sha; do
    [[ -n "$key" ]] || continue
    if [[ "$kind" == "embed" ]]; then
      MODEL_CATALOG_EMBED["$key"]="${repo}|${file}|${size}|${specs}|${desc}"
      MODEL_CATALOG_ORDER_EMBED+=("$key")
    else
      MODEL_CATALOG_CHAT["$key"]="${repo}|${file}|${size}|${specs}|${desc}"
      MODEL_CATALOG_ORDER_CHAT+=("$key")
    fi
    MODEL_CATALOG_TIER["$kind:$key"]="$tier"
    [[ -n "$sha" ]] && MODEL_CATALOG_SHA256["$kind:$key"]="$sha"
  done <<<"$rows"
  (( ${#MODEL_CATALOG_CHAT[@]} > 0 ))
}

# Print chat keys of one tier (nano|micro|small|medium|large), or embed keys for "embed".
# Download one HuggingFace file with resume (-C -) into a stable partial path,
# token via a 0600 curl config (never argv/logs), sha256 check when the catalog has one.
# rc: 0 ok, 1 transfer failed (partial kept for resume), 2 sha256 mismatch (partial discarded).
hf_fetch_model() {
  local repo="$1" file="$2" part="$3" max_time="$4" expect_sha="$5" token="$6"
  local cfg="" rc=0 actual_sha
  local -a cfg_args=()
  if [[ -n "$token" ]]; then
    [[ "$token" =~ ^[A-Za-z0-9._-]+$ ]] || { log_warn "  HF token has unexpected characters; ignoring it"; token=""; }
  fi
  if [[ -n "$token" ]]; then
    cfg="$(mktemp "${part}.curlcfg.XXXXXX")" || return 1
    chmod 0600 "$cfg"
    printf 'header = "Authorization: Bearer %s"\n' "$token" > "$cfg"
    cfg_args=(-K "$cfg")
  fi
  curl -fL "${cfg_args[@]}" -C - --retry 5 --retry-delay 10 --connect-timeout 30 --max-time "$max_time" \
      -o "$part" "https://huggingface.co/${repo}/resolve/main/${file}" 2>&1 || rc=$?
  [[ -n "$cfg" ]] && rm -f "$cfg"
  (( rc == 0 )) || return 1
  if [[ -n "$expect_sha" ]]; then
    actual_sha="$(sha256sum "$part" | awk '{print $1}')"
    if [[ "$actual_sha" != "$expect_sha" ]]; then
      log_warn "  sha256 mismatch for ${file} (expected ${expect_sha:0:16}..., got ${actual_sha:0:16}...); discarding download"
      rm -f "$part"
      return 2
    fi
    log "  sha256 verified against model catalog"
  fi
  return 0
}

catalog_keys_for_tier() {
  local tier="$1" key
  if [[ "$tier" == "embed" ]]; then
    for key in "${MODEL_CATALOG_ORDER_EMBED[@]}"; do printf '%s\n' "$key"; done
    return 0
  fi
  for key in "${MODEL_CATALOG_ORDER_CHAT[@]}"; do
    [[ "${MODEL_CATALOG_TIER[chat:$key]:-}" == "$tier" ]] && printf '%s\n' "$key"
  done
  return 0
}

extract_attr_from_facts() {
  local facts_file="$1"
  local scope="$2"
  local attr="$3"

  python3 - "$facts_file" "$scope" "$attr" <<'PYEOF'
import re
import sys
from pathlib import Path

facts_path, scope, attr = sys.argv[1:4]
content = Path(facts_path).read_text(encoding="utf-8")

flat_match = re.search(rf'{re.escape(scope)}\.{re.escape(attr)}\s*=\s*"([^"]+)"', content)
if flat_match:
    print(flat_match.group(1))
    raise SystemExit(0)

nested_match = re.search(
    rf'{re.escape(scope)}\s*=\s*\{{.*?{re.escape(attr)}\s*=\s*"([^"]+)"',
    content,
    re.DOTALL,
)
if nested_match:
    print(nested_match.group(1))
PYEOF
}

embed_model_store_path() {
  local embed_file="$1"
  printf '/var/lib/llama-cpp/models/embed-%s\n' "$embed_file"
}

prompt_model_selection() {
  section "Phase 1: Model Selection"
  log "Selecting AI models for this deployment..."

  if ! load_model_catalog; then
    log_warn "Model catalog (config/model-catalog.yaml) could not be loaded — skipping model selection"
    return 0
  fi

  local facts_file="${REPO_ROOT}/nix/hosts/${HOST_NAME}/facts.nix"
  [[ -f "$facts_file" ]] || return 0

  # ── Detect current models from facts.nix ──────────────────────────────────
  local current_chat_key=""
  local current_embed_key=""

  # Try activeModel first (Phase 20.2 catalog-style config)
  local active_chat_model=""
  local active_embed_model=""
  active_chat_model="$(extract_attr_from_facts "$facts_file" "llamaCpp" "activeModel" 2>/dev/null || true)"
  active_embed_model="$(extract_attr_from_facts "$facts_file" "embeddingServer" "activeModel" 2>/dev/null || true)"

  if [[ -n "$active_chat_model" ]]; then
    current_chat_key="$active_chat_model"
  fi
  if [[ -n "$active_embed_model" ]]; then
    current_embed_key="$active_embed_model"
  fi

  # Fallback: detect from huggingFaceRepo
  if [[ -z "$current_chat_key" ]]; then
    local current_chat_repo
    current_chat_repo="$(extract_attr_from_facts "$facts_file" "llamaCpp" "huggingFaceRepo" 2>/dev/null || true)"
    if [[ -n "$current_chat_repo" ]]; then
      for key in "${!MODEL_CATALOG_CHAT[@]}"; do
        local repo="${MODEL_CATALOG_CHAT[$key]%%|*}"
        if [[ "$repo" == "$current_chat_repo" ]]; then
          current_chat_key="$key"
          break
        fi
      done
    fi
  fi
  if [[ -z "$current_embed_key" ]]; then
    local current_embed_repo
    current_embed_repo="$(extract_attr_from_facts "$facts_file" "embeddingServer" "huggingFaceRepo" 2>/dev/null || true)"
    if [[ -n "$current_embed_repo" ]]; then
      for key in "${!MODEL_CATALOG_EMBED[@]}"; do
        local repo="${MODEL_CATALOG_EMBED[$key]%%|*}"
        if [[ "$repo" == "$current_embed_repo" ]]; then
          current_embed_key="$key"
          break
        fi
      done
    fi
  fi

  # Detect which models are actually on disk
  local disk_chat=""
  local disk_embed=""
  if [[ -f "/var/lib/llama-cpp/models/model.gguf" ]]; then
    disk_chat="model.gguf ($(du -h /var/lib/llama-cpp/models/model.gguf 2>/dev/null | cut -f1))"
  fi
  for f in /var/lib/llama-cpp/models/*.gguf; do
    [[ -f "$f" ]] || continue
    [[ "$f" == *"embed"* ]] && continue
    [[ "$f" == *"model.gguf" ]] && continue
    disk_chat="$(basename "$f") ($(du -h "$f" 2>/dev/null | cut -f1))"
  done
  for f in /var/lib/llama-cpp/models/*embed*.gguf /var/lib/llama-cpp/models/embed*.gguf; do
    [[ -f "$f" ]] || continue
    disk_embed="$(basename "$f") ($(du -h "$f" 2>/dev/null | cut -f1))"
  done

  # ── Show current state ────────────────────────────────────────────────────
  echo ""
  log "╔════════════════════════════════════════════════════════════════════════╗"
  log "║                         CURRENT MODEL STATE                            ║"
  log "╚════════════════════════════════════════════════════════════════════════╝"
  log ""
  log "  Chat Model:      ${current_chat_key:-none selected} ${disk_chat:+(on disk: $disk_chat)}"
  log "  Embedding Model: ${current_embed_key:-none selected} ${disk_embed:+(on disk: $disk_embed)}"
  echo ""

  # ── Show available models ─────────────────────────────────────────────────
  log "╔════════════════════════════════════════════════════════════════════════╗"
  log "║                      AVAILABLE CHAT MODELS                             ║"
  log "╚════════════════════════════════════════════════════════════════════════╝"
  log ""
  log "┌─ NANO tier (<1GB RAM) ────────────────────────────────────────────────┐"
  log "│  For: Embedded devices, Raspberry Pi 4, routing, classification       │"
  log "└────────────────────────────────────────────────────────────────────────┘"
  for key in $(catalog_keys_for_tier nano); do
    local info="${MODEL_CATALOG_CHAT[$key]}"
    local repo="${info%%|*}"; info="${info#*|}"
    local file="${info%%|*}"; info="${info#*|}"
    local size="${info%%|*}"; info="${info#*|}"
    local specs="${info%%|*}"; info="${info#*|}"
    local desc="$info"
    local marker=""
    [[ "$key" == "$current_chat_key" ]] && marker=" ← CURRENT"
    log "  [$key] $desc ($size, $specs)$marker"
  done
  log ""
  log "┌─ MICRO tier (2-4GB RAM) ──────────────────────────────────────────────┐"
  log "│  For: Raspberry Pi 5, SBC, budget systems                             │"
  log "└────────────────────────────────────────────────────────────────────────┘"
  for key in $(catalog_keys_for_tier micro); do
    local info="${MODEL_CATALOG_CHAT[$key]}"
    local repo="${info%%|*}"; info="${info#*|}"
    local file="${info%%|*}"; info="${info#*|}"
    local size="${info%%|*}"; info="${info#*|}"
    local specs="${info%%|*}"; info="${info#*|}"
    local desc="$info"
    local marker=""
    [[ "$key" == "$current_chat_key" ]] && marker=" ← CURRENT"
    log "  [$key] $desc ($size, $specs)$marker"
  done
  log ""
  log "┌─ SMALL tier (8-16GB RAM) ─────────────────────────────────────────────┐"
  log "│  For: Laptops, desktops with 8-16GB RAM                               │"
  log "└────────────────────────────────────────────────────────────────────────┘"
  for key in $(catalog_keys_for_tier small); do
    local info="${MODEL_CATALOG_CHAT[$key]}"
    local repo="${info%%|*}"; info="${info#*|}"
    local file="${info%%|*}"; info="${info#*|}"
    local size="${info%%|*}"; info="${info#*|}"
    local specs="${info%%|*}"; info="${info#*|}"
    local desc="$info"
    local marker=""
    [[ "$key" == "$current_chat_key" ]] && marker=" ← CURRENT"
    log "  [$key] $desc ($size, $specs)$marker"
  done
  log ""
  log "┌─ MEDIUM tier (16-24GB RAM) ───────────────────────────────────────────┐"
  log "│  For: Workstations, gaming PCs with 16-24GB RAM                       │"
  log "└────────────────────────────────────────────────────────────────────────┘"
  for key in $(catalog_keys_for_tier medium); do
    local info="${MODEL_CATALOG_CHAT[$key]}"
    local repo="${info%%|*}"; info="${info#*|}"
    local file="${info%%|*}"; info="${info#*|}"
    local size="${info%%|*}"; info="${info#*|}"
    local specs="${info%%|*}"; info="${info#*|}"
    local desc="$info"
    local marker=""
    [[ "$key" == "$current_chat_key" ]] && marker=" ← CURRENT"
    log "  [$key] $desc ($size, $specs)$marker"
  done
  log ""
  log "┌─ LARGE tier (32GB+ RAM) ──────────────────────────────────────────────┐"
  log "│  For: High-end workstations, servers with 32GB+ RAM                   │"
  log "└────────────────────────────────────────────────────────────────────────┘"
  for key in $(catalog_keys_for_tier large); do
    local info="${MODEL_CATALOG_CHAT[$key]}"
    local repo="${info%%|*}"; info="${info#*|}"
    local file="${info%%|*}"; info="${info#*|}"
    local size="${info%%|*}"; info="${info#*|}"
    local specs="${info%%|*}"; info="${info#*|}"
    local desc="$info"
    local marker=""
    [[ "$key" == "$current_chat_key" ]] && marker=" ← CURRENT"
    log "  [$key] $desc ($size, $specs)$marker"
  done
  echo ""

  log "╔════════════════════════════════════════════════════════════════════════╗"
  log "║                    AVAILABLE EMBEDDING MODELS                          ║"
  log "╠════════════════════════════════════════════════════════════════════════╣"
  log "║  For: RAG (Retrieval Augmented Generation), semantic search, vectors  ║"
  log "╚════════════════════════════════════════════════════════════════════════╝"
  log ""
  for key in $(catalog_keys_for_tier embed); do
    local info="${MODEL_CATALOG_EMBED[$key]}"
    local repo="${info%%|*}"; info="${info#*|}"
    local file="${info%%|*}"; info="${info#*|}"
    local size="${info%%|*}"; info="${info#*|}"
    local specs="${info%%|*}"; info="${info#*|}"
    local desc="$info"
    local marker=""
    [[ "$key" == "$current_embed_key" ]] && marker=" ← CURRENT"
    log "  [$key] $desc ($size, $specs)$marker"
  done
  echo ""

  # ── Ask user for selection ───────────────────────────────────────────────
  local new_chat_key=""
  local new_embed_key=""

  # Chat model selection
  echo -n "Chat model key [${current_chat_key:-none}]: "
  read -r new_chat_key || new_chat_key=""
  new_chat_key="${new_chat_key:-$current_chat_key}"
  if [[ -z "$new_chat_key" ]]; then
    log "No chat model selected — keeping current (${current_chat_key:-none})"
    new_chat_key="$current_chat_key"
  elif [[ ! -v "MODEL_CATALOG_CHAT[$new_chat_key]" ]]; then
    log_warn "Unknown chat model key '$new_chat_key' — keeping current (${current_chat_key:-none})"
    new_chat_key="$current_chat_key"
  fi

  # Embedding model selection
  echo -n "Embedding model key [${current_embed_key:-none}]: "
  read -r new_embed_key || new_embed_key=""
  new_embed_key="${new_embed_key:-$current_embed_key}"
  if [[ -z "$new_embed_key" ]]; then
    log "No embedding model selected — keeping current (${current_embed_key:-none})"
    new_embed_key="$current_embed_key"
  elif [[ ! -v "MODEL_CATALOG_EMBED[$new_embed_key]" ]]; then
    log_warn "Unknown embedding model key '$new_embed_key' — keeping current (${current_embed_key:-none})"
    new_embed_key="$current_embed_key"
  fi

  # ── Compare and decide what to download ──────────────────────────────────
  local download_chat=false
  local download_embed=false
  local chat_file="" chat_dest="" embed_file="" embed_dest="" embed_alt=""

  if [[ -n "$new_chat_key" && "$new_chat_key" != "none" && "$new_chat_key" != "null" ]]; then
    local chat_info="${MODEL_CATALOG_CHAT[$new_chat_key]:-}"
    if [[ -n "$chat_info" ]]; then
      chat_file="${chat_info#*|}"; chat_file="${chat_file%%|*}"
      chat_dest="/var/lib/llama-cpp/models/$chat_file"
    else
      log "  Chat model key unresolved — leaving current on-disk model unchanged"
    fi
  elif [[ "$new_chat_key" != "$current_chat_key" ]]; then
    log "  Chat model removed from config"
  fi

  if [[ -n "$new_embed_key" && "$new_embed_key" != "none" && "$new_embed_key" != "null" ]]; then
    local embed_info="${MODEL_CATALOG_EMBED[$new_embed_key]:-}"
    if [[ -n "$embed_info" ]]; then
      embed_file="${embed_info#*|}"; embed_file="${embed_file%%|*}"
      embed_dest="$(embed_model_store_path "$embed_file")"
      embed_alt="/var/lib/llama-cpp/models/$embed_file"
    else
      log "  Embedding model key unresolved — leaving current on-disk model unchanged"
    fi
  elif [[ "$new_embed_key" != "$current_embed_key" ]]; then
    log "  Embedding model removed from config"
  fi

  # Check on-disk model presence with at most ONE sudo invocation (timestamp_timeout=0 friendly;
  # never redirect stderr so any sudo password prompt stays visible).
  local chat_on_disk=false embed_on_disk=false
  [[ -n "$chat_dest" && -s "$chat_dest" ]] && chat_on_disk=true
  [[ -n "$embed_dest" && ( -s "$embed_dest" || -s "$embed_alt" ) ]] && embed_on_disk=true
  if [[ ( -n "$chat_dest" && "$chat_on_disk" == false ) || ( -n "$embed_dest" && "$embed_on_disk" == false ) ]]; then
    local probe_out=""
    probe_out="$(run_privileged sh -c '
      c=0; e=0
      [ -n "$1" ] && [ -s "$1" ] && c=1
      if [ -n "$2" ] && { [ -s "$2" ] || { [ -n "$3" ] && [ -s "$3" ]; }; }; then e=1; fi
      printf "%s %s\n" "$c" "$e"
    ' _ "$chat_dest" "$embed_dest" "$embed_alt" || true)"
    local p_chat p_embed
    read -r p_chat p_embed <<< "$probe_out"
    [[ "${p_chat:-0}" == "1" ]] && chat_on_disk=true
    [[ "${p_embed:-0}" == "1" ]] && embed_on_disk=true
  fi

  if [[ -n "$chat_dest" ]]; then
    if [[ "$chat_on_disk" == true ]]; then
      log "  Chat model already on disk at $chat_file — skipping download"
    else
      download_chat=true
      if [[ "$new_chat_key" != "$current_chat_key" ]]; then
        log "→ Chat model changed: ${current_chat_key:-none} → $new_chat_key — will download"
      else
        log "  Chat model file missing — will download"
      fi
    fi
  fi

  if [[ -n "$embed_dest" ]]; then
    if [[ "$embed_on_disk" == true ]]; then
      log "  Embedding model already on disk at $(basename "$embed_dest") — skipping download"
    else
      download_embed=true
      if [[ "$new_embed_key" != "$current_embed_key" ]]; then
        log "→ Embedding model changed: ${current_embed_key:-none} → $new_embed_key — will download"
      else
        log "  Embedding model file missing — will download"
      fi
    fi
  fi

  echo ""
  log "=== SELECTION SUMMARY ==="
  log "  Chat model:      $new_chat_key (download: $download_chat)"
  log "  Embedding model: $new_embed_key (download: $download_embed)"

  # ── HuggingFace authentication check ─────────────────────────────────────
  # If downloads are required, ensure we have a HuggingFace token.
  # Some models (e.g., Gemma 4) are gated and require authentication.
  if [[ "${SKIP_MODEL_DOWNLOAD}" == true ]]; then
    log "Skipping Phase 1 model download (default; pass --download-models to enable)"
  elif [[ "$download_chat" == true || "$download_embed" == true ]]; then
    local hf_token="${HF_TOKEN:-}"
    local hf_token_file="${HOME}/.cache/huggingface/token"

    # Check for existing token
    if [[ -z "$hf_token" && -f "$hf_token_file" ]]; then
      hf_token="$(tr -d '[:space:]' < "$hf_token_file" 2>/dev/null)"
    fi

    if [[ -z "$hf_token" ]]; then
      echo ""
      log "=== HUGGINGFACE AUTHENTICATION ==="
      log "Some models require HuggingFace authentication to download."
      log "To get a token:"
      log "  1. Create account at https://huggingface.co/join"
      log "  2. Accept model license (e.g., visit model page and agree to terms)"
      log "  3. Create token at https://huggingface.co/settings/tokens"
      echo ""
      echo -n "Enter your HuggingFace token (or press Enter to skip; input hidden): "
      read -rs hf_token_input
      echo ""
      if [[ -n "$hf_token_input" ]]; then
        # Validate token format (should start with hf_)
        if [[ "$hf_token_input" =~ ^hf_ ]]; then
          # Save token for future use
          mkdir -p "${HOME}/.cache/huggingface"
          echo "$hf_token_input" > "$hf_token_file"
          chmod 600 "$hf_token_file"
          export HF_TOKEN="$hf_token_input"
          log "  Token saved to $hf_token_file"
        else
          log_warn "Token doesn't appear to be a HuggingFace token (should start with 'hf_')"
          log_warn "Proceeding anyway — downloads may fail if models require authentication"
          export HF_TOKEN="$hf_token_input"
        fi
      else
        log_warn "No token provided — downloads may fail for gated models"
        log_warn "You can set HF_TOKEN env var or run 'huggingface-cli login' later"
      fi
    else
      log "  HuggingFace token detected — authenticated downloads enabled"
    fi
  fi

  # ── Write the selections to facts.nix ─────────────────────────────────────
  if [[ "$new_chat_key" != "$current_chat_key" || "$new_embed_key" != "$current_embed_key" ]]; then
    log "Updating facts.nix with new model selections..."
    local tmp_facts
    tmp_facts="$(mktemp)"

    # Use Python to safely update facts.nix while preserving host-specific
    # overrides such as llamaCpp.extraArgs.
    python3 - "$facts_file" "$tmp_facts" "$new_chat_key" "$new_embed_key" <<'PYEOF'
import sys, re

facts_path = sys.argv[1]
tmp_path = sys.argv[2]
chat_key = sys.argv[3]
embed_key = sys.argv[4]

with open(facts_path) as f:
    content = f.read()

def update_flat_attr(block: str, scope: str, attr: str, value: str) -> str:
    pattern = re.compile(rf'({re.escape(scope)}\.{re.escape(attr)}\s*=\s*")[^"]*(";)')
    if pattern.search(block):
        return pattern.sub(rf'\1{value}\2', block, count=1)
    return block

def update_nested_attr(block: str, scope: str, attr: str, value: str) -> str:
    pattern = re.compile(
        rf'({re.escape(scope)}\s*=\s*\{{.*?{re.escape(attr)}\s*=\s*")[^"]*(")',
        re.DOTALL,
    )
    if pattern.search(block):
        return pattern.sub(rf'\1{value}\2', block, count=1)
    return block

def extract_block(text: str, marker: str) -> tuple[int, int] | tuple[None, None]:
    start = text.find(marker)
    if start == -1:
        return None, None
    depth = 0
    started = False
    for idx in range(start, len(text)):
        ch = text[idx]
        if ch == "{":
            depth += 1
            started = True
        elif ch == "}":
            depth -= 1
            if started and depth == 0:
                semi = text.find(";", idx)
                if semi != -1:
                    return start, semi + 1
                break
    return None, None

start, end = extract_block(content, "aiStack = {")
if start is not None and end is not None:
    ai_block = content[start:end]
    if chat_key and chat_key != "none":
        updated_block = update_flat_attr(ai_block, "llamaCpp", "activeModel", chat_key)
        if updated_block == ai_block:
            updated_block = update_nested_attr(ai_block, "llamaCpp", "activeModel", chat_key)
        ai_block = updated_block
    if embed_key and embed_key != "none":
        updated_block = update_flat_attr(ai_block, "embeddingServer", "activeModel", embed_key)
        if updated_block == ai_block:
            updated_block = update_nested_attr(ai_block, "embeddingServer", "activeModel", embed_key)
        ai_block = updated_block
    content = content[:start] + ai_block + content[end:]
else:
    aiblock = '    # ── AI Stack model configuration (Phase 20.2) ──────────────────────\n'
    aiblock += '    # Switch models by changing activeModel to any key from the catalog.\n'
    aiblock += '    aiStack = {\n'
    aiblock += '      llamaCpp = {\n'
    if chat_key and chat_key != "none":
        aiblock += f'        activeModel = "{chat_key}";\n'
        aiblock += '        trackLatest = true;\n'
    aiblock += '      };\n'
    aiblock += '      embeddingServer = {\n'
    if embed_key and embed_key != "none":
        aiblock += f'        activeModel = "{embed_key}";\n'
    aiblock += '      };\n'
    aiblock += '    };\n'

    end_pattern = r'(\s*\};\s*\n\}\s*)$'
    match = re.search(end_pattern, content)
    if match:
        insert_pos = match.start()
        content = content[:insert_pos] + '\n' + aiblock + content[insert_pos:]
    else:
        content = content.rstrip()
        if content.endswith('}'):
            content = content[:-1] + aiblock + '}\n'

with open(tmp_path, 'w') as f:
    f.write(content)
PYEOF

    if [[ -f "$tmp_facts" ]]; then
      mv "$tmp_facts" "$facts_file"
      log "facts.nix updated with new model selections"
    else
      log_warn "Failed to update facts.nix — keeping previous model config"
    fi
  fi

  # ── HuggingFace Cache Detection Functions ────────────────────────────────
  # Check if model exists in HuggingFace cache to avoid re-downloading
  check_hf_cache() {
    local repo="$1"
    local file="$2"
    local cache_dir="${HOME}/.cache/huggingface/hub"

    # Real HuggingFace hub cache uses models--{owner}--{repo}/snapshots/{hash}/{file}
    # where snapshot entries are symlinks into ../../blobs/<sha256>. Support legacy
    # underscore layout too and follow symlinks with `find -L`.
    local candidate_dir cached_file
    for candidate_dir in "models--${repo//\//--}" "models--${repo//\//_}"; do
      if [[ -d "$cache_dir/$candidate_dir/snapshots" ]]; then
        cached_file="$(find -L "$cache_dir/$candidate_dir/snapshots" -name "$file" -type f -size +0c 2>/dev/null | head -1 || true)"
        if [[ -n "$cached_file" && -s "$cached_file" ]]; then
          echo "$cached_file"
          return 0
        fi
      fi
    done

    # Fallback: search anywhere under ~/.cache/huggingface for exact filename.
    if [[ -d "${HOME}/.cache/huggingface" ]]; then
      cached_file="$(find -L "${HOME}/.cache/huggingface" -name "$file" -type f -size +0c 2>/dev/null | head -1 || true)"
      if [[ -n "$cached_file" && -s "$cached_file" ]]; then
        echo "$cached_file"
        return 0
      fi
    fi

    return 1
  }

  copy_from_hf_cache() {
    local cached_file="$1"
    local dest="$2"
    local meta_ref="${3:-}"
    local human_sz
    human_sz="$(du -hL "$cached_file" 2>/dev/null | cut -f1 || echo unknown)"

    log "  Found in HuggingFace cache ($human_sz), copying instead of re-downloading..."
    if priv_queue install-model "$cached_file" "$dest" "$meta_ref" copy; then
      log "  Model queued for install from cache: ${human_sz}"
      return 0
    fi
    log_warn "  Failed to queue cache copy, will download instead"
    return 1
  }

  # ── Download models BEFORE rebuild (Phase 1) ─────────────────────────────
  # Models are downloaded immediately after user selection so they're available
  # for the rebuild. This is the PRIMARY download point - post-switch only
  # verifies models are present, it does not re-download.
  # NOTE: /var/lib/llama-cpp/models is root-owned, so we download to /tmp first
  # then use run_privileged to move files into place.
  if [[ "${SKIP_MODEL_DOWNLOAD}" == true ]]; then
    log "Skipping Phase 1 model download (default; pass --download-models to enable)"
  elif [[ "$download_chat" == true || "$download_embed" == true ]]; then
    log "Model download: preparing selected models before rebuild..."
    local dl_tmp_dir="/var/tmp"
    [[ -d "$dl_tmp_dir" && -w "$dl_tmp_dir" ]] || dl_tmp_dir="${HOME}/.cache/nixos-quick-deploy-tmp"
    mkdir -p "$dl_tmp_dir"

    # HuggingFace authentication: check for token in standard locations
    # Priority: HF_TOKEN env > ~/.cache/huggingface/token file
    local hf_token="${HF_TOKEN:-}"
    local hf_token_file="${HOME}/.cache/huggingface/token"
    if [[ -z "$hf_token" && -f "$hf_token_file" ]]; then
      hf_token="$(cat "$hf_token_file" 2>/dev/null | tr -d '[:space:]')"
    fi
    if [[ -n "$hf_token" ]]; then
      log "  HuggingFace token detected — using authenticated downloads"
    fi

    if [[ "$download_chat" == true && -n "$new_chat_key" ]]; then
      local chat_info="${MODEL_CATALOG_CHAT[$new_chat_key]}"
      local chat_repo="${chat_info%%|*}"; chat_info="${chat_info#*|}"
      local chat_file="${chat_info%%|*}"
      local chat_dest="/var/lib/llama-cpp/models/$chat_file"

      # Check HuggingFace cache first
      local cached_model
      if cached_model=$(check_hf_cache "$chat_repo" "$chat_file"); then
        log "Chat model $chat_file found in HuggingFace cache"
        copy_from_hf_cache "$cached_model" "$chat_dest" "${chat_repo}:${chat_file}:cached" || true
      else
        # Model not in cache, download to disk-backed /var/tmp (never RAM-capped /tmp tmpfs)
        log "Downloading chat model: $chat_repo / $chat_file"
        local tmp_model
        tmp_model="${dl_tmp_dir}/.dl-$(printf '%s' "${chat_repo}/${chat_file}" | sha256sum | cut -c1-16).part"
        if hf_fetch_model "${chat_repo}" "${chat_file}" "$tmp_model" 7200 "${MODEL_CATALOG_SHA256[chat:${new_chat_key}]:-}" "$hf_token"; then
          local sz
          sz="$(stat -c%s "$tmp_model" 2>/dev/null || echo 0)"
          if [[ "$sz" -gt 10485760 ]]; then
            local actual_sha human_sz
            actual_sha="$(sha256sum "$tmp_model" | awk '{print $1}')"
            human_sz="$(du -h "$tmp_model" | cut -f1)"
            priv_queue install-model "$tmp_model" "$chat_dest" "${chat_repo}:${chat_file}:${actual_sha}" move
            log "  Chat model downloaded: ${human_sz} (sha256: ${actual_sha:0:16}...)"
          else
            rm -f "$tmp_model"
            log_warn "  Chat model download produced a small file ($sz bytes) — likely corrupt"
          fi
        else
          : # keep partial so the next run resumes (curl -C -)
          if [[ -z "$hf_token" ]]; then
            log_warn "  Chat model download failed — may require HuggingFace authentication"
            log_warn "  To authenticate: huggingface-cli login  OR  export HF_TOKEN=hf_..."
          else
            log_warn "  Chat model download failed (network error or invalid token)"
          fi
        fi
      fi
    fi

    if [[ "$download_embed" == true && -n "$new_embed_key" ]]; then
      local embed_info="${MODEL_CATALOG_EMBED[$new_embed_key]}"
      local embed_repo="${embed_info%%|*}"; embed_info="${embed_info#*|}"
      local embed_file="${embed_info%%|*}"
      local embed_dest=""
      embed_dest="$(embed_model_store_path "$embed_file")"

      # Check HuggingFace cache first
      local cached_model
      if cached_model=$(check_hf_cache "$embed_repo" "$embed_file"); then
        log "Embedding model $embed_file found in HuggingFace cache"
        copy_from_hf_cache "$cached_model" "$embed_dest" "${embed_repo}:${embed_file}:cached" || true
      else
        # Model not in cache, download to disk-backed /var/tmp
        log "Downloading embedding model: $embed_repo / $embed_file"
        local tmp_model
        tmp_model="${dl_tmp_dir}/.dl-$(printf '%s' "${embed_repo}/${embed_file}" | sha256sum | cut -c1-16).part"
        if hf_fetch_model "${embed_repo}" "${embed_file}" "$tmp_model" 3600 "${MODEL_CATALOG_SHA256[embed:${new_embed_key}]:-}" "$hf_token"; then
          local sz
          sz="$(stat -c%s "$tmp_model" 2>/dev/null || echo 0)"
          if [[ "$sz" -gt 1048576 ]]; then
            local actual_sha human_sz
            actual_sha="$(sha256sum "$tmp_model" | awk '{print $1}')"
            human_sz="$(du -h "$tmp_model" | cut -f1)"
            priv_queue install-model "$tmp_model" "$embed_dest" "${embed_repo}:${embed_file}:${actual_sha}" move
            log "  Embedding model downloaded: ${human_sz} (sha256: ${actual_sha:0:16}...)"
          else
            rm -f "$tmp_model"
            log_warn "  Embedding model download produced a small file ($sz bytes)"
          fi
        else
          : # keep partial so the next run resumes (curl -C -)
          if [[ -z "$hf_token" ]]; then
            log_warn "  Embedding model download failed — may require HuggingFace authentication"
            log_warn "  To authenticate: huggingface-cli login  OR  export HF_TOKEN=hf_..."
          else
            log_warn "  Embedding model download failed (network error or invalid token)"
          fi
        fi
      fi
    fi
    # Single root invocation installs every queued model (S5: one sudo prompt, not one per file)
    priv_flush || log_warn "  Model install step failed (privileged batch); models may be missing"
  else
    log "Model download: no downloads needed (selected models already on disk or unchanged)"
  fi
}

run_phase1_model_selection() {
  ensure_host_facts_access
  if [[ "${SKIP_MODEL_SELECTION}" == true ]]; then
    log "Skipping model selection; keeping current facts.nix model choices"
    return 0
  fi
  prompt_model_selection
}

resolve_deploy_targets() {
  NIXOS_TARGET="${NIXOS_TARGET_OVERRIDE:-${HOST_NAME}-${PROFILE}}"
  HM_TARGET="${HM_TARGET_OVERRIDE:-${PRIMARY_USER}-${HOST_NAME}}"

  if [[ -z "${HM_TARGET_OVERRIDE}" ]] && ! has_configuration_name "homeConfigurations" "${HM_TARGET}"; then
    HM_TARGET="${PRIMARY_USER}"
  fi

  assert_targets_exist "${NIXOS_TARGET}" "${HM_TARGET}"
  log "NixOS target: ${NIXOS_TARGET}"
  log "Home target: ${HM_TARGET}"
}

run_ai_secrets_bootstrap_phase() {
  if [[ "${RUN_AI_SECRETS_BOOTSTRAP}" == true || "${FORCE_AI_SECRETS_BOOTSTRAP}" == true ]]; then
    bootstrap_ai_stack_secrets_if_needed
  else
    AI_SECRETS_BOOTSTRAP_STATUS="skipped:cli-disabled"
  fi
  log "AI secrets bootstrap status: ${AI_SECRETS_BOOTSTRAP_STATUS}"
}

# Must precede model selection: a fresh host has no facts.nix until discovery runs.
run_host_discovery_phase() {
  if [[ "${RUN_DISCOVERY}" == true ]]; then
    run_timed_step "Hardware Discovery" run_discovery_step
  else
    ensure_new_host_scaffold
  fi
}

run_preflight_phase() {
  section "Preflight Validation"
  prepare_filtered_flake_projection
  ensure_host_facts_access
  assert_host_storage_config
  assert_previous_boot_fsck_clean
  PRIMARY_USER_NEEDS_PASSWORD=false
  if ! getent passwd "$PRIMARY_USER" >/dev/null && [[ "$MODE" == switch && "$SKIP_SYSTEM_SWITCH" == false ]]; then
    is_interactive_tty || die "Initial password setup for ${PRIMARY_USER} requires an interactive switch."
    PRIMARY_USER_NEEDS_PASSWORD=true
  fi
  assert_runtime_account_unlocked "${PRIMARY_USER}" false
  # Snapshot current password hash so we can detect accidental changes post-switch.
  snapshot_password_hash "${PRIMARY_USER}"
  resolve_deploy_targets
  run_ai_secrets_bootstrap_phase
  run_timed_step "Preflight Validation Loop" run_pre_deploy_validation_loop
}

run_pre_deploy_guardrails() {
  assert_target_account_guardrails
  assert_bootloader_preflight
  assert_target_boot_mode
  assert_safe_switch_context
}

run_phase0_disko_if_requested() {
  [[ "${RUN_PHASE0_DISKO}" == true ]] || return 0
  if [[ "${DISKO_CONFIRM:-}" != "YES" ]]; then
    die "--phase0-disko is destructive. Re-run with DISKO_CONFIRM=YES to proceed."
  fi

  local disk_layout
  disk_layout="$(nix_eval_raw_safe "${FLAKE_REF}#nixosConfigurations.\"${NIXOS_TARGET}\".config.mySystem.disk.layout" 2>/dev/null || echo none)"
  if [[ "${disk_layout}" == "none" ]]; then
    die "--phase0-disko requested but mySystem.disk.layout is 'none' for ${NIXOS_TARGET}."
  fi

  log "Running Phase 0 disko apply for layout '${disk_layout}' on target '${NIXOS_TARGET}'"
  run_privileged nix run github:nix-community/disko -- --mode disko "${FLAKE_REF}#${NIXOS_TARGET}"
  log "Phase 0 disko apply complete"
}

run_secureboot_enrollment_if_requested() {
  [[ "${RUN_SECUREBOOT_ENROLL}" == true ]] || return 0

  local secureboot_enabled
  secureboot_enabled="$(nix_eval_raw_safe "${FLAKE_REF}#nixosConfigurations.\"${NIXOS_TARGET}\".config.mySystem.secureboot.enable" 2>/dev/null || echo false)"
  if [[ "${secureboot_enabled}" != "true" ]]; then
    die "--enroll-secureboot-keys requested but mySystem.secureboot.enable is not true for ${NIXOS_TARGET}."
  fi

  if [[ "${SECUREBOOT_ENROLL_CONFIRM:-}" != "YES" ]]; then
    die "--enroll-secureboot-keys requires SECUREBOOT_ENROLL_CONFIRM=YES."
  fi

  require_command sbctl
  log "Running sbctl key enrollment"
  run_privileged sbctl enroll-keys -m
  log "sbctl key enrollment complete"
}

run_optional_pre_deploy_steps() {
  run_phase0_disko_if_requested
  run_secureboot_enrollment_if_requested
}

snapshot_pre_switch_generations() {
  SYSTEM_GENERATION_BEFORE="$(current_system_generation)"
  HOME_GENERATION_BEFORE="$(current_home_generation)"
}

run_build_mode_workflow() {
  section "Build Mode"
  log "Running dry build"
  if [[ "${SKIP_SYSTEM_SWITCH}" == false ]]; then
    run_privileged nixos-rebuild dry-build --flake "${FLAKE_REF}#${NIXOS_TARGET}"
  else
    log "Skipping system dry-build"
  fi
  if [[ "${SKIP_HOME_SWITCH}" == false ]]; then
    home_build "${HM_TARGET}"
  else
    log "Skipping Home Manager build"
  fi
  log "Dry build complete"
}

# ---- Pre-rebuild model SHA256 recording -------------------------------------
# Records SHA256 hashes of models ALREADY ON DISK into facts.nix before
# nixos-rebuild, ensuring declarative integrity checks. This function does
# NOT perform network operations or download models - downloads are handled
# by Phase 1 (prompt_model_selection) or fallback systemd services post-switch.
#
# facts.nix (generated by discover-system-facts.sh) always writes sha256 = null.
# This function:
#   1. Reads model paths + HuggingFace info from facts.nix
#   2. Validates existing files and their metadata
#   3. Computes sha256sum of each file already on disk
#   4. Patches facts.nix with the actual sha256 values
#   5. Re-validates facts.nix with nix-instantiate
pre_rebuild_model_download() {
  [[ "${SKIP_SYSTEM_SWITCH}" == false ]] || return 0
  local facts_file="${REPO_ROOT}/nix/hosts/${HOST_NAME}/facts.nix"
  [[ -f "$facts_file" ]] || return 0

  # Parse model info from the generated facts.nix lines
  local chat_model_file chat_hf_repo chat_hf_file
  local chat_sha256 embed_sha256
  local embed_model_file embed_hf_repo embed_hf_file
  chat_model_file="$(grep -oP '(?<=llamaCpp\.model\s{0,30}=\s{0,5}")[^"]+' "$facts_file" | head -1 || true)"
  chat_hf_repo="$(grep -oP '(?<=llamaCpp\.huggingFaceRepo\s{0,30}=\s{0,5}")[^"]+' "$facts_file" | head -1 || true)"
  chat_hf_file="$(grep -oP '(?<=llamaCpp\.huggingFaceFile\s{0,30}=\s{0,5}")[^"]+' "$facts_file" | head -1 || true)"
  chat_sha256="$(grep -oP '(?<=llamaCpp\.sha256\s{0,30}=\s{0,5}")[^"]+' "$facts_file" | head -1 || true)"
  embed_model_file="$(grep -oP '(?<=embeddingServer\.model\s{0,30}=\s{0,5}")[^"]+' "$facts_file" | head -1 || true)"
  embed_hf_repo="$(grep -oP '(?<=embeddingServer\.huggingFaceRepo\s{0,30}=\s{0,5}")[^"]+' "$facts_file" | head -1 || true)"
  embed_hf_file="$(grep -oP '(?<=embeddingServer\.huggingFaceFile\s{0,30}=\s{0,5}")[^"]+' "$facts_file" | head -1 || true)"
  embed_sha256="$(grep -oP '(?<=embeddingServer\.sha256\s{0,30}=\s{0,5}")[^"]+' "$facts_file" | head -1 || true)"

  # Ensure model metadata for pre-rebuild.
  # IMPORTANT: pre-rebuild is non-network and non-destructive by design.
  # It must never download or replace model files.
  _ensure_model_matches() {
    local model_path="$1" hf_repo="$2" hf_file="$3" expected_sha="$4"
    [[ -n "$model_path" ]] || return 0
    [[ -n "$hf_repo" && -n "$hf_file" ]] || {
      log "  WARNING: no HuggingFace info — cannot validate model source: ${model_path}"
      return 0
    }
    local meta_path="${model_path}.source-meta"
    local desired_ref="${hf_repo}:${hf_file}:${expected_sha:-null}"
    local needs_download=true

    if run_privileged test -f "$model_path"; then
      local current_ref=""
      if run_privileged test -f "$meta_path"; then
        current_ref="$(run_privileged cat "$meta_path" 2>/dev/null || true)"
      fi

      if [[ "$current_ref" == "$desired_ref" ]]; then
        needs_download=false
      elif [[ -n "$expected_sha" ]]; then
        local existing_sha
        existing_sha="$(run_privileged sha256sum "$model_path" | awk '{print $1}')"
        if [[ "$existing_sha" == "$expected_sha" ]]; then
          run_privileged sh -c "printf '%s\n' '$desired_ref' > '$meta_path'"
          run_privileged chmod 0644 "$meta_path"
          needs_download=false
        fi
      elif [[ "$(basename "$model_path")" == "$hf_file" ]]; then
        # No pinned sha yet: if filename already matches requested source,
        # treat as converged and stamp metadata to avoid redundant downloads.
        run_privileged sh -c "printf '%s\n' '$desired_ref' > '$meta_path'"
        run_privileged chmod 0644 "$meta_path"
        needs_download=false
      fi

      if [[ "$needs_download" == true ]]; then
        log "  Model file exists but metadata/hash differs; skipping pre-rebuild replacement for ${model_path}"
        log "  Runtime fetch unit will reconcile on switch if replacement is required."
      fi
      return 0
    fi

    log "  Model file missing; skipping pre-rebuild download for ${model_path}"
    log "  Runtime fetch unit will download on switch if required."
    return 0
  }

  # Compute sha256 from file and patch the key in facts.nix.
  _record_sha256_in_facts() {
    local model_path="$1" sed_key="$2" hf_repo="$3" hf_file="$4"
    [[ -n "$model_path" ]] || return 0
    run_privileged test -f "$model_path" || return 0
    local current_pinned
    current_pinned="$(grep -oP "(?<=${sed_key}\\.sha256\\s{0,30}=\\s{0,5}\")[^\"]+" "$facts_file" | head -1 || true)"
    if [[ "${current_pinned}" =~ ^[a-fA-F0-9]{64}$ ]]; then
      log "  SHA256 already pinned (${sed_key}); skipping recompute."
      return 0
    fi
    local sha
    log "  Computing SHA256: $(basename "$model_path")"
    sha="$(run_privileged sha256sum "$model_path" | awk '{print $1}')"
    [[ -n "$sha" ]] || return 0
    # Always update this key so model changes cannot leave stale hashes.
    sed -i -E "s#(${sed_key}\\.sha256[[:space:]]*=[[:space:]]*)(null|\"[a-fA-F0-9]{64}\");#\\1\"${sha}\";#" "$facts_file"
    if [[ -n "$hf_repo" && -n "$hf_file" ]]; then
      local meta_path="${model_path}.source-meta"
      run_privileged sh -c "printf '%s\n' '${hf_repo}:${hf_file}:${sha}' > '$meta_path'"
      run_privileged chmod 0644 "$meta_path"
    fi
    log "  SHA256 recorded (${sed_key}): ${sha}"
  }

  log "Pre-rebuild: checking model files..."

  _ensure_model_matches "$chat_model_file"  "$chat_hf_repo"  "$chat_hf_file" "$chat_sha256"
  _ensure_model_matches "$embed_model_file" "$embed_hf_repo" "$embed_hf_file" "$embed_sha256"

  _record_sha256_in_facts "$chat_model_file"  "llamaCpp"        "$chat_hf_repo"  "$chat_hf_file"
  _record_sha256_in_facts "$embed_model_file" "embeddingServer" "$embed_hf_repo" "$embed_hf_file"

  # Re-validate facts.nix after patching
  if command -v nix-instantiate >/dev/null 2>&1; then
    if ! nix-instantiate --parse "$facts_file" >/dev/null 2>&1; then
      log "  WARNING: facts.nix parse error after SHA256 patch — reverting to null"
      sed -i -E 's|(llamaCpp\.sha256[[:space:]]*=[[:space:]]*)\"[a-f0-9]{64}\";|\1null;|' "$facts_file"
      sed -i -E 's|(embeddingServer\.sha256[[:space:]]*=[[:space:]]*)\"[a-f0-9]{64}\";|\1null;|' "$facts_file"
    fi
  fi
  log "Pre-rebuild: model check complete."
}

# ── Post-switch model verification (fallback download if Phase 1 failed) ──
# Models should already be downloaded during Phase 1 (prompt_model_selection).
# This function verifies models are present and falls back to systemd services
# only if Phase 1 download failed or was skipped.
#
# Primary download: Phase 1 (prompt_model_selection) - before rebuild
# Fallback download: systemd services (llama-cpp-model-fetch) - post-switch
verify_or_download_ai_models() {
  if [[ "${SKIP_MODEL_DOWNLOAD}" == true ]]; then
    log "Skipping post-switch model verification/download (--skip-model-download)"
    return 0
  fi
  section "Model Verification"

  # Extract actual model paths from the Nix-generated systemd units.
  # These are the definitive paths — not hardcoded defaults.
  local chat_model_path=""
  local chat_meta_path=""
  local embed_model_path=""
  local embed_meta_path=""

  # Prefer the actual runtime units after switch, then fall back to fetch
  # units, then finally to the legacy default paths.
  if systemctl show llama-cpp.service -p ExecStart 2>/dev/null | grep -qo '/var/lib/llama-cpp'; then
    chat_model_path="$(systemctl show llama-cpp.service -p ExecStart 2>/dev/null | grep -oP '/var/lib/llama-cpp/models/\S+\.gguf' | head -1 || true)"
  fi
  if [[ -z "$chat_model_path" ]] && systemctl show llama-cpp-model-fetch.service -p ExecStart 2>/dev/null | grep -qo '/var/lib/llama-cpp'; then
    chat_model_path="$(systemctl show llama-cpp-model-fetch.service -p ExecStart 2>/dev/null | grep -oP '/var/lib/llama-cpp/models/\S+\.gguf' | head -1 || true)"
  fi

  if systemctl show llama-cpp-embed.service -p ExecStart 2>/dev/null | grep -qo '/var/lib/llama-cpp'; then
    embed_model_path="$(systemctl show llama-cpp-embed.service -p ExecStart 2>/dev/null | grep -oP '/var/lib/llama-cpp/models/\S+\.gguf' | head -1 || true)"
  fi
  if [[ -z "$embed_model_path" ]] && systemctl show llama-cpp-embed-model-fetch.service -p ExecStart 2>/dev/null | grep -qo '/var/lib/llama-cpp'; then
    embed_model_path="$(systemctl show llama-cpp-embed-model-fetch.service -p ExecStart 2>/dev/null | grep -oP '/var/lib/llama-cpp/models/\S+\.gguf' | head -1 || true)"
  fi

  # Fallback to default paths only if extraction failed everywhere.
  [[ -z "$chat_model_path" ]] && chat_model_path="/var/lib/llama-cpp/models/model.gguf"
  [[ -z "$embed_model_path" ]] && embed_model_path="/var/lib/llama-cpp/models/embed.gguf"
  chat_meta_path="${chat_model_path}.source-meta"
  embed_meta_path="${embed_model_path}.source-meta"

  log "Model verification: chat model target = $chat_model_path"
  log "Model verification: embedding model target = $embed_model_path"

  # Preserve valid .source-meta stamps written by Phase 1 or llama-cpp-model-fetch
  # so subsequent switches never re-download already-converged models.

  # Also remove old model files at default paths that may be from a different config
  # (e.g. old Qwen3 model.gguf when new config uses gemma4-e4b at a different path)
  local old_default_model="/var/lib/llama-cpp/models/model.gguf"
  if [[ -f "$old_default_model" && "$chat_model_path" != "$old_default_model" ]]; then
    log "Model verification: removing old model at $old_default_model (config changed to $chat_model_path)"
    run_privileged rm -f "$old_default_model" "${old_default_model}.source-meta"
  fi
  local old_default_embed="/var/lib/llama-cpp/models/embed.gguf"
  if [[ -f "$old_default_embed" && "$embed_model_path" != "$old_default_embed" ]]; then
    log "Model verification: removing old embedding model at $old_default_embed (config changed to $embed_model_path)"
    run_privileged rm -f "$old_default_embed" "${old_default_embed}.source-meta"
  fi

  local chat_model_present=false
  local embed_model_present=false

  # Check if models are already present at the TARGET paths (valid size > 10MB).
  # The llama-cpp state dir is owned by a DynamicUser so direct access may be
  # permission-denied; fall back to sudo -n stat, and if that also fails, infer
  # presence from the service being active (it won't start without the model).
  _model_sz() {
    local path="$1"
    local sz
    sz="$(stat -Lc%s "$path" 2>/dev/null)" && { echo "$sz"; return; }
    sz="$(sudo -n stat -Lc%s "$path" 2>/dev/null)" && { echo "$sz"; return; }
    echo 0
  }
  _model_du() {
    local path="$1"
    du -hL "$path" 2>/dev/null | cut -f1 \
      || sudo -n du -hL "$path" 2>/dev/null | cut -f1 \
      || echo "?"
  }

  if [[ -f "$chat_model_path" ]] || sudo -n test -f "$chat_model_path" 2>/dev/null; then
    local chat_sz
    chat_sz="$(_model_sz "$chat_model_path")"
    if [[ "$chat_sz" -gt 10485760 ]]; then
      chat_model_present=true
      log "Model verification: chat model present ($(_model_du "$chat_model_path"))"
    fi
  elif systemctl is-active --quiet llama-cpp.service 2>/dev/null; then
    chat_model_present=true
    log "Model verification: chat model inferred present (llama-cpp.service is active)"
  fi

  if [[ -f "$embed_model_path" ]] || sudo -n test -f "$embed_model_path" 2>/dev/null; then
    local embed_sz
    embed_sz="$(_model_sz "$embed_model_path")"
    if [[ "$embed_sz" -gt 10485760 ]]; then
      embed_model_present=true
      log "Model verification: embedding model present ($(_model_du "$embed_model_path"))"
    fi
  elif systemctl is-active --quiet llama-cpp-embed.service 2>/dev/null; then
    embed_model_present=true
    log "Model verification: embedding model inferred present (llama-cpp-embed.service is active)"
  fi

  if [[ "$chat_model_present" == true && "$embed_model_present" == true ]]; then
    log "Model verification: both models present (Phase 1 download successful)"
    return 0
  fi

  # Only proceed if at least one fetch service exists
  if ! systemctl list-unit-files llama-cpp-model-fetch.service >/dev/null 2>&1 && \
     ! systemctl list-unit-files llama-cpp-embed-model-fetch.service >/dev/null 2>&1; then
    log "Model verification: no model fetch services configured (fallback unavailable)"
    if [[ "$chat_model_present" != true ]]; then
      log_warn "Model download: chat model missing and no fetch service to download it"
    fi
    if [[ "$embed_model_present" != true ]]; then
      log_warn "Model download: embedding model missing and no fetch service to download it"
    fi
    return 0
  fi

  log "Model verification: Phase 1 download incomplete — triggering fallback via systemd..."

  # Trigger chat model fetch (requires privilege; prefer sudo -n, else plain systemctl)
  if [[ "$chat_model_present" != true ]]; then
    sudo -n systemctl reset-failed llama-cpp-model-fetch.service 2>/dev/null \
      || systemctl reset-failed llama-cpp-model-fetch.service 2>/dev/null || true
    log "Model download: starting llama-cpp-model-fetch..."
    if ! sudo -n systemctl start llama-cpp-model-fetch 2>/dev/null \
       && ! systemctl start llama-cpp-model-fetch 2>/dev/null; then
      log_warn "Model download: failed to trigger chat model fetch"
    fi
  fi

  # Trigger embedding model fetch (requires privilege; prefer sudo -n, else plain systemctl)
  if [[ "$embed_model_present" != true ]]; then
    sudo -n systemctl reset-failed llama-cpp-embed-model-fetch.service 2>/dev/null \
      || systemctl reset-failed llama-cpp-embed-model-fetch.service 2>/dev/null || true
    log "Model download: starting llama-cpp-embed-model-fetch..."
    if ! sudo -n systemctl start llama-cpp-embed-model-fetch 2>/dev/null \
       && ! systemctl start llama-cpp-embed-model-fetch 2>/dev/null; then
      log_warn "Model download: failed to trigger embedding model fetch"
    fi
  fi

  # Wait for downloads to complete (timeout: 30 min for large models)
  local timeout=1800
  local elapsed=0
  local interval=10
  local waiting_chat="$([[ "$chat_model_present" != true ]] && echo true || echo false)"
  local waiting_embed="$([[ "$embed_model_present" != true ]] && echo true || echo false)"

  # Track previous sizes for speed calculation
  local prev_chat_size=0
  local prev_embed_size=0
  local progress_interval=10  # Log progress every 10 seconds
  local last_progress_log=0

  while [[ $elapsed -lt $timeout ]]; do
    local all_done=true

    if [[ "$waiting_chat" == true ]]; then
      local chat_state
      chat_state="$(systemctl is-active llama-cpp-model-fetch.service 2>/dev/null || echo "unknown")"
      if [[ "$chat_state" == "activating" || "$chat_state" == "active" ]]; then
        all_done=false
        # Show progress with file size and speed
        if (( elapsed - last_progress_log >= progress_interval )); then
          local current_size=0
          local speed_mb=""
          if [[ -f "$chat_model_path" ]]; then
            current_size=$(stat -Lc%s "$chat_model_path" 2>/dev/null || echo 0)
            local size_mb=$((current_size / 1048576))
            if [[ $prev_chat_size -gt 0 ]]; then
              local delta=$((current_size - prev_chat_size))
              local speed=$((delta / progress_interval / 1048576))
              speed_mb=" @ ~${speed} MB/s"
            fi
            log "Model download: chat model downloading... ${size_mb} MB downloaded (${elapsed}s)${speed_mb}"
            prev_chat_size=$current_size
          else
            log "Model download: chat model starting download... (${elapsed}s)"
          fi
          last_progress_log=$elapsed
        fi
      elif [[ "$chat_state" == "failed" ]]; then
        log_warn "Model download: chat model fetch failed"
        journalctl -u llama-cpp-model-fetch --no-pager -n 5 2>/dev/null || true
        waiting_chat=false
      elif [[ "$chat_state" == "inactive" || "$chat_state" == "dead" ]]; then
        # Service completed — verify model file appeared
        if [[ -f "$chat_model_path" ]]; then
          local sz
          sz="$(stat -Lc%s "$chat_model_path" 2>/dev/null || echo 0)"
          if [[ "$sz" -gt 10485760 ]]; then
            waiting_chat=false
            log "Model download: chat model downloaded successfully ($(du -hL "$chat_model_path" 2>/dev/null | cut -f1))"
          else
            log_warn "Model download: chat model file too small ($sz bytes) — download may have failed"
            waiting_chat=false
          fi
        else
          log_warn "Model download: chat model fetch completed but file not found"
          waiting_chat=false
        fi
      fi
    fi

    if [[ "$waiting_embed" == true ]]; then
      local embed_state
      embed_state="$(systemctl is-active llama-cpp-embed-model-fetch.service 2>/dev/null || echo "unknown")"
      if [[ "$embed_state" == "activating" || "$embed_state" == "active" ]]; then
        all_done=false
        # Show progress with file size and speed
        if (( elapsed - last_progress_log >= progress_interval )) || [[ "$waiting_chat" != true ]]; then
          local current_size=0
          local speed_mb=""
          if [[ -f "$embed_model_path" ]]; then
            current_size=$(stat -Lc%s "$embed_model_path" 2>/dev/null || echo 0)
            local size_mb=$((current_size / 1048576))
            if [[ $prev_embed_size -gt 0 ]]; then
              local delta=$((current_size - prev_embed_size))
              local speed=$((delta / progress_interval / 1048576))
              speed_mb=" @ ~${speed} MB/s"
            fi
            log "Model download: embedding model downloading... ${size_mb} MB (${elapsed}s)${speed_mb}"
            prev_embed_size=$current_size
          else
            log "Model download: embedding model starting download... (${elapsed}s)"
          fi
          # Only update last_progress_log if chat wasn't just logged
          [[ "$waiting_chat" != true ]] && last_progress_log=$elapsed
        fi
      elif [[ "$embed_state" == "failed" ]]; then
        log_warn "Model download: embedding model fetch failed"
        journalctl -u llama-cpp-embed-model-fetch --no-pager -n 5 2>/dev/null || true
        waiting_embed=false
      elif [[ "$embed_state" == "inactive" || "$embed_state" == "dead" ]]; then
        if [[ -f "$embed_model_path" ]]; then
          local sz
          sz="$(stat -Lc%s "$embed_model_path" 2>/dev/null || echo 0)"
          if [[ "$sz" -gt 10485760 ]]; then
            waiting_embed=false
            log "Model download: embedding model downloaded successfully ($(du -hL "$embed_model_path" 2>/dev/null | cut -f1))"
          else
            log_warn "Model download: embedding model file too small ($sz bytes)"
            waiting_embed=false
          fi
        else
          log_warn "Model download: embedding model fetch completed but file not found"
          waiting_embed=false
        fi
      fi
    fi

    if [[ "$all_done" == true ]]; then
      break
    fi

    sleep "$interval"
    elapsed=$((elapsed + interval))
  done

  if [[ $elapsed -ge $timeout ]]; then
    log_warn "Model download: timed out after ${timeout}s — downloads may still be in progress"
    log "  Monitor: journalctl -u llama-cpp-model-fetch -f"
    log "  Monitor: journalctl -u llama-cpp-embed-model-fetch -f"
  else
    log "Model download: complete (${elapsed}s)"
  fi

  # Final verification
  if [[ -f "$chat_model_path" ]]; then
    log "Model download: chat model ready at $chat_model_path ($(du -hL "$chat_model_path" 2>/dev/null | cut -f1))"
    if ! systemctl is-active --quiet llama-cpp.service 2>/dev/null; then
      log "Starting llama-cpp.service now that chat model is present"
      run_privileged systemctl start --no-block llama-cpp.service || true
    fi
  elif [[ "$chat_model_present" != true ]]; then
    log_warn "Model download: chat model file still missing after download attempt"
  fi
  if [[ -f "$embed_model_path" ]]; then
    log "Model download: embedding model ready at $embed_model_path ($(du -hL "$embed_model_path" 2>/dev/null | cut -f1))"
    if ! systemctl is-active --quiet llama-cpp-embed.service 2>/dev/null; then
      log "Starting llama-cpp-embed.service now that embedding model is present"
      run_privileged systemctl start --no-block llama-cpp-embed.service || true
    fi
  elif [[ "$embed_model_present" != true ]]; then
    log_warn "Model download: embedding model file still missing after download attempt"
  fi
}

run_boot_mode_workflow() {
  section "Boot Staging"
  log "Staging next boot generation"
  if [[ "${SKIP_SYSTEM_SWITCH}" == false ]]; then
    priv_flush || true
    priv_queue nixos-rebuild boot "${FLAKE_REF}#${NIXOS_TARGET}"
    priv_flush
  else
    log "Skipping system boot staging (--skip-system-switch)"
  fi

  if [[ "${SKIP_HOME_SWITCH}" == false ]]; then
    log "Applying Home Manager configuration in boot mode"
    home_switch "${HM_TARGET}"
  else
    log "Skipping Home Manager switch (--skip-home-switch)"
  fi

  run_flatpak_sync_if_enabled "boot mode, system scope"
  log "Skipping deprecated npm global AI tooling sync (declarative-only mode)."
  log "Boot generation staged. Reboot to apply system-level changes (desktop, users, passwords, services)."
}

run_switch_mode_workflow() {
  # Check that the repository checkout is up-to-date before rebuilding
  # (prevents deploying stale code after GitHub merges without local pulls)
  section "Pre-switch checkout freshness check"
  bash "${REPO_ROOT}/scripts/governance/check-checkout-fresh.sh" || {
    die "Checkout is behind origin — pull and retry"
  }

  if [[ "${SKIP_SYSTEM_SWITCH}" == false ]]; then
    section "System Switch"
    log "Switching system configuration"
    # Free any blocked AI stack ports before rebuild (prevents systemd service failures)
    free_blocked_ai_ports
    pause_activation_memory_relief_units
    priv_queue nixos-rebuild switch "${FLAKE_REF}#${NIXOS_TARGET}"
    run_timed_step "System Switch" priv_flush
    resume_activation_memory_relief_units
    if [[ "${PRIMARY_USER_NEEDS_PASSWORD:-false}" == true ]]; then
      run_privileged passwd -- "$PRIMARY_USER" || die "Initial password setup failed for ${PRIMARY_USER}."
    fi
  else
    log "Skipping system switch (--skip-system-switch)"
  fi

  if [[ "${SKIP_HOME_SWITCH}" == false ]]; then
    section "Home Switch"
    log "Switching Home Manager configuration"
    run_timed_step "Home Switch" home_switch "${HM_TARGET}"
  else
    log "Skipping Home Manager switch (--skip-home-switch)"
  fi
}

run_post_switch_validations() {
  assert_runtime_account_unlocked "${PRIMARY_USER}" true
  # Verify the switch did not unexpectedly reset the login password.
  assert_password_unchanged "${PRIMARY_USER}"
  assert_post_switch_desktop_outcomes

  SYSTEM_GENERATION_AFTER="$(current_system_generation)"
  HOME_GENERATION_AFTER="$(current_home_generation)"

  if [[ "${SKIP_SYSTEM_SWITCH}" == false && -n "${SYSTEM_GENERATION_BEFORE}" && -n "${SYSTEM_GENERATION_AFTER}" && "${SYSTEM_GENERATION_BEFORE}" == "${SYSTEM_GENERATION_AFTER}" ]]; then
    log "System generation link unchanged after switch (${SYSTEM_GENERATION_AFTER}); this is expected when there are no system-level config changes."
  fi

  if [[ "${SKIP_HOME_SWITCH}" == false && -n "${HOME_GENERATION_BEFORE}" && -n "${HOME_GENERATION_AFTER}" && "${HOME_GENERATION_BEFORE}" == "${HOME_GENERATION_AFTER}" ]]; then
    log "Home Manager generation link unchanged after switch (${HOME_GENERATION_AFTER}); this is expected when there are no Home Manager config changes."
  fi

  # Seed initial MCP source integrity baseline on fresh hosts so
  # ai-mcp-integrity-check.service does not fail after first deploy.
  if [[ "${SKIP_SYSTEM_SWITCH}" == false && ! -f /var/lib/nixos-ai-stack/mcp-source-baseline.sha256 && -f "${REPO_ROOT}/scripts/security/update-mcp-integrity-baseline.sh" ]]; then
    log "Initializing MCP source integrity baseline on fresh host"
    run_privileged bash "${REPO_ROOT}/scripts/security/update-mcp-integrity-baseline.sh" || log_warn "MCP integrity baseline initialization failed (non-fatal)"
  fi

  restart_repo_backed_ai_services_if_needed
}

run_flatpak_sync_if_enabled() {
  local scope_label="$1"
  [[ "${RUN_FLATPAK_SYNC}" == true ]] || return 0
  [[ -x "${REPO_ROOT}/scripts/data/sync-flatpak-profile.sh" ]] || return 0

  log "Syncing Flatpak apps for profile '${PROFILE}' (${scope_label})"
  if "${REPO_ROOT}/scripts/data/sync-flatpak-profile.sh" --flake-ref "${FLAKE_REF}" --target "${NIXOS_TARGET}" --scope system; then
    log "Flatpak profile sync complete"
  else
    die "Flatpak profile sync failed; declarative app state is not converged."
  fi
}

wait_for_ai_service_http() {
  local service_name="$1"
  local health_url="$2"
  local timeout="${3:-180}"
  local interval="${4:-5}"
  local elapsed=0

  log "  Waiting for ${service_name}..."
  while ! curl -sf --connect-timeout 2 --max-time 5 "${health_url}" >/dev/null 2>&1; do
    sleep "${interval}"
    elapsed=$((elapsed + interval))
    if (( elapsed >= timeout )); then
      log "  WARNING: ${service_name} not ready after ${timeout}s"
      return 1
    fi
  done
  log "  ${service_name} is ready"
}

ai_service_health_targets() {
  printf '%s\t%s\n' "llama-cpp-embed.service" "${EMBEDDINGS_URL%/}/health"
  printf '%s\t%s\n' "ai-aidb.service" "${AIDB_URL%/}/health"
  printf '%s\t%s\n' "ai-hybrid-coordinator.service" "${HYBRID_URL%/}/health"
  printf '%s\t%s\n' "ai-switchboard.service" "${SWITCHBOARD_URL%/}/health"
  printf '%s\t%s\n' "llama-cpp.service" "${LLAMA_URL%/}/health"
}

wait_for_ai_services() {
  log "Waiting for AI services to be ready..."
  load_service_endpoints

  local service_name health_url
  while IFS=$'\t' read -r service_name health_url; do
    [[ -n "${service_name}" && -n "${health_url}" ]] || continue
    if systemd_unit_enabled_or_running "${service_name}"; then
      wait_for_ai_service_http "${service_name}" "${health_url}" 180 5 || true
    fi
  done < <(ai_service_health_targets)

  log "AI services ready check complete"
}

run_general_postflight_checks() {
  log "Skipping deprecated npm global AI tooling sync (declarative-only mode)."
  log "Skipping imperative runtime orchestration in deploy-clean (declarative modules own lifecycle)."

  if [[ "${RUN_HEALTH_CHECK}" == true && -x "${REPO_ROOT}/scripts/health/system-health-check.sh" ]]; then
    section "Post-flight Health"
    run_required_postflight_check \
      "Running post-deploy health check" \
      "Post-deploy health check passed" \
      "Post-deploy health check reported issues" \
      run_timed_step "System Health Check" "${REPO_ROOT}/scripts/health/system-health-check.sh" --detailed
  fi

  if [[ -x "${REPO_ROOT}/scripts/compare-installed-vs-intended.sh" ]]; then
    run_nonfatal_postflight_check \
      "Running installed-vs-intended package comparison" \
      "Installed-vs-intended comparison passed" \
      "Installed-vs-intended comparison reported gaps (non-critical)" \
      "${REPO_ROOT}/scripts/compare-installed-vs-intended.sh" --host "${HOST_NAME}" --profile "${PROFILE}" --flake-ref "${FLAKE_REF}"
  fi
}

run_ai_postflight_checks() {
  wait_for_ai_services
  verify_repo_backed_ai_services_are_live_if_needed

  if [[ "${RUN_HEALTH_CHECK}" == true && -x "${REPO_ROOT}/scripts/testing/check-mcp-health.sh" ]]; then
    run_required_postflight_check \
      "Running AI stack MCP health check" \
      "AI MCP health check passed" \
      "AI MCP health check reported issues — check 'scripts/testing/check-mcp-health.sh --optional' for details" \
      "${REPO_ROOT}/scripts/testing/check-mcp-health.sh" --optional
  fi
}

# ---- Embedding dimension migration (post-deploy) ----------------------------
# Detects a vector-dimension mismatch between the deployed config and the live
# pgvector table.  Drops document_embeddings, restarts AIDB (which recreates
# the table at the new dimension), then re-indexes agent instructions.
# Idempotent: no-op when dimensions already match or table doesn't exist yet.
run_embedding_migration_if_needed() {
  [[ "$RUN_HEALTH_CHECK" == true ]] || return 0

  # Only run when the embedding server is deployed for this host
  if ! systemctl is-active --quiet llama-cpp-embed.service 2>/dev/null &&
     ! systemctl is-activating --quiet llama-cpp-embed.service 2>/dev/null; then
    return 0
  fi

  # Get target dimension from deployed NixOS config
  local target_dim
  target_dim="$(nix eval --raw --impure \
    "${FLAKE_REF}#nixosConfigurations.\"${NIXOS_TARGET}\".config.mySystem.aiStack.embeddingDimensions" \
    2>/dev/null || echo "")"
  if [[ -z "$target_dim" || ! "$target_dim" =~ ^[0-9]+$ ]]; then
    return 0
  fi

  # Query current vector column typmod from pgvector
  # vector(N) stores typmod = N + 4; typmod -1 means unconstrained
  local current_typmod current_dim
  current_typmod="$(sudo -u postgres psql -d aidb -At \
    -c "SELECT a.atttypmod FROM pg_attribute a
        JOIN pg_class c ON a.attrelid = c.oid
        WHERE c.relname = 'document_embeddings'
          AND a.attname = 'embedding'
          AND c.relkind = 'r';" \
    2>/dev/null | tr -d '[:space:]' || echo "")"

  if [[ -z "$current_typmod" ]]; then
    return 0  # table doesn't exist yet; AIDB will create it at target_dim on first start
  fi

  if [[ "$current_typmod" == "-1" ]]; then
    current_dim="unconstrained"
  else
    current_dim=$(( current_typmod - 4 ))
  fi

  if [[ "$current_dim" == "$target_dim" ]]; then
    log "Embedding dimension OK: ${target_dim}-dim vectors (no migration needed)"
    return 0
  fi

  log "EMBEDDING MIGRATION: dimension mismatch (table=${current_dim}-dim, config=${target_dim}-dim)"
  log "  Vectors cannot be resized in-place — dropping document_embeddings..."
  if ! sudo -u postgres psql -d aidb \
       -c "DROP TABLE IF EXISTS document_embeddings CASCADE;" 2>/dev/null; then
    log "  WARNING: DROP TABLE failed — run manually:"
    log "    sudo -u postgres psql -d aidb -c 'DROP TABLE document_embeddings CASCADE;'"
    return 1
  fi

  log "  Restarting AIDB to recreate table at ${target_dim} dims..."
  run_privileged systemctl restart ai-aidb.service 2>/dev/null || true

  # Wait for AIDB /health to come back
  local aidb_port="8002" waited=0 max_wait=90
  while [[ $waited -lt $max_wait ]]; do
    if curl -fsS --max-time 3 "http://127.0.0.1:${aidb_port}/health" >/dev/null 2>&1; then
      log "  AIDB healthy — document_embeddings recreated at ${target_dim} dims"
      break
    fi
    sleep 3; waited=$(( waited + 3 ))
  done
  if [[ $waited -ge $max_wait ]]; then
    log "  WARNING: AIDB did not respond within ${max_wait}s"
    log "    Check: journalctl -u ai-aidb.service -n 30 --no-pager"
    return 1
  fi

  # Re-index agent instructions into the new embedding space
  if [[ -x "${REPO_ROOT}/scripts/data/import-agent-instructions.sh" ]]; then
    log "  Re-indexing agent instructions (new ${target_dim}-dim embedding space)..."
    if "${REPO_ROOT}/scripts/data/import-agent-instructions.sh" 2>/dev/null; then
      log "  Re-indexing complete"
    else
      log "  WARNING: Re-indexing failed — run manually: bash scripts/data/import-agent-instructions.sh"
    fi
  fi
}

# ---- Command Center Dashboard post-flight ------------------------------------
# Confirm the dashboard API is reachable and reports a healthy/degraded probe result.
# Non-fatal: a down dashboard never aborts a successful deploy.
check_dashboard_postflight() {
  [[ "${RUN_HEALTH_CHECK}" == true ]] || return 0

  local endpoints_file="${REPO_ROOT}/config/service-endpoints.sh"
  local dashboard_api_url="${DASHBOARD_API_URL:-}"
  if [[ -z "${dashboard_api_url}" && -f "${endpoints_file}" ]]; then
    # shellcheck source=config/service-endpoints.sh
    source "${endpoints_file}"
    dashboard_api_url="${DASHBOARD_API_URL}"
  fi

  local probe_url="${dashboard_api_url%/}/api/health"
  local status
  if status="$(curl -fsS --max-time 15 --connect-timeout 3 "${probe_url}" 2>/dev/null \
      | python3 -c 'import sys,json; d=json.load(sys.stdin); print(d.get("status","unknown"))' 2>/dev/null)"; then
    log "Dashboard OK — ${dashboard_api_url%/} (status: ${status})"
  else
    log "WARNING: Dashboard did not respond at ${probe_url}"
    log "  Check: journalctl -u command-center-dashboard-api.service -n 20 --no-pager"
    log "  Rerun: scripts/testing/check-mcp-health.sh --optional"
  fi
}

restart_prometheus_after_nftables_update_if_needed() {
  # After nixos-rebuild switch the nftables ai_localhost_isolation table is
  # updated but Prometheus may have cached a "no route to host" error from before
  # the prometheus GID was added to the loopback filter. A restart clears that.
  if systemctl is-active prometheus.service &>/dev/null; then
    log "Restarting prometheus (nftables GID allowlist updated)..."
    sudo systemctl restart prometheus.service 2>/dev/null || true
  fi
}

run_dashboard_runtime_postflight() {
  check_dashboard_postflight
  restart_prometheus_after_nftables_update_if_needed
}

run_switch_postflight() {
  if [[ "${SKIP_SYSTEM_SWITCH}" == false ]]; then
    verify_or_download_ai_models
  fi

  run_flatpak_sync_if_enabled "system scope"
  run_general_postflight_checks
  run_ai_postflight_checks
  run_embedding_migration_if_needed
  run_dashboard_runtime_postflight
  run_postflight_convergence
}

print_completion_summary() {
  print_completion_test_results
  section "Completion Summary"
  print_deploy_completion_summary
  if [[ "${SKIP_MODEL_DOWNLOAD}" == true ]]; then
    log "Models: GGUF downloads were deferred. Open http://127.0.0.1:${DASHBOARD_PORT:-8889} (AI Command Center -> Models)"
    log "        for a RAM-matched recommendation, 1-click download, hot-swap and rollback."
  fi
  log "Clean deployment complete"
}

main() {
  run_host_discovery_phase
  run_phase1_model_selection
  run_preflight_phase

  if [[ "${PRE_DEPLOY_PREFLIGHT_ONLY}" == true ]]; then
    log "Preflight-only validation loop complete. No deploy actions were executed."
    return 0
  fi

  run_pre_deploy_guardrails
  guard_stateful_service_downgrades
  run_optional_pre_deploy_steps
  snapshot_pre_switch_generations

  case "${MODE}" in
    build)
      run_build_mode_workflow
      return 0
      ;;
    boot|switch)
      pre_rebuild_model_download
      ;;
    *)
      die "Unsupported deploy mode '${MODE}'. Expected build|boot|switch."
      ;;
  esac

  if [[ "${MODE}" == "boot" ]]; then
    run_boot_mode_workflow
    return 0
  fi

  run_switch_mode_workflow
  run_post_switch_validations
  run_switch_postflight
  print_completion_summary
}

main "$@"
