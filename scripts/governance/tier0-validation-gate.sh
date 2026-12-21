#!/usr/bin/env bash
# Tier 0 Validation Gate — Enforce AGENTS.md workflow contract
# Usage: ./scripts/governance/tier0-validation-gate.sh [--pre-commit|--pre-deploy|--maintenance] [--ci] [--staged-isolated] [--tap]
#
# Stage ownership (evidence: docs/harness-first/evidence/2026-11-06-gate-placement.md):
#   --pre-commit  deterministic, offline, bounded, relevant to the staged change. QA phase 0 (live stack state)
#                 is NOT run here; doc/receipt-only commits also skip the code-regression suites.
#   --pre-deploy / --maintenance / --ci  also run QA phase 0 (HARD for live-service classes, except under --ci
#                 where host-only checks are demoted to SKIP by harness_qa host_mode).

set -euo pipefail

for _arg in "$@"; do
  case "$_arg" in
    --help|-h)
      sed -n '2,9p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
      printf '\nOptions:\n  --pre-commit (default) | --pre-deploy | --maintenance   gate mode\n  --ci  --tap  --staged-isolated  --no-checkout          modifiers\n  -h, --help                                              print this help and exit without running the gate\n'
      exit 0
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "${REPO_ROOT}"
# Agent launchers export PYTHONPATH pointing at the main checkout. Inherited here, it
# makes a worktree gate import (and pass) main's code instead of the code under test.
# Keep only immutable Nix store entries (dev-shell packages).
if [[ -n "${PYTHONPATH:-}" ]]; then
  _kept_pythonpath=""
  IFS=: read -ra _pythonpath_entries <<<"${PYTHONPATH}"
  for _entry in "${_pythonpath_entries[@]}"; do
    [[ "${_entry}" == /nix/store/* ]] && _kept_pythonpath="${_kept_pythonpath:+${_kept_pythonpath}:}${_entry}"
  done
  if [[ -n "${_kept_pythonpath}" ]]; then export PYTHONPATH="${_kept_pythonpath}"; else unset PYTHONPATH; fi
fi
# shellcheck source=lib/clean-git-env.sh
source "${SCRIPT_DIR}/lib/clean-git-env.sh"
# shellcheck source=lib/qa-admission.sh
source "${SCRIPT_DIR}/lib/qa-admission.sh"

# Parse args: --pre-commit | --pre-deploy set MODE; --tap enables TAP output;
# --staged-isolated opts into validating the STAGED INDEX in a clean temp
# worktree instead of the live (possibly dirty, possibly mid-edit-by-another-
# slice) working tree. --tap and --staged-isolated may appear in any position
# and do not override MODE.
MODE="--pre-commit"
TAP_MODE=0
CI_MODE=0
STAGED_ISOLATED=0
NO_CHECKOUT="${TIER0_NO_CHECKOUT:-0}"
TAP_JSON_FILE="${TIER0_TAP_JSON:-}"
for arg in "$@"; do
  case "$arg" in
    --pre-commit|--pre-deploy|--maintenance) MODE="$arg" ;;
    --ci) CI_MODE=1 ;;
    --tap) TAP_MODE=1 ;;
    --staged-isolated) STAGED_ISOLATED=1 ;;
    --no-checkout) NO_CHECKOUT=1 ;;
  esac
done

# Preserve the original repo root before any isolation swap re-points
# REPO_ROOT/SCRIPT_DIR at a temp worktree — cleanup must run git commands
# from here, never from inside the worktree it is about to remove.
ORIG_REPO_ROOT="${REPO_ROOT}"
ISOLATION_TMPDIR=""
ISOLATION_PATCH=""

log() {
  printf '[tier0] %s\n' "$*"
}

# Gate checkout serialization — prevent multi-agent validation races and hangs
CHECKOUT_GATE="tier0"
CHECKOUT_ACQUIRED=0
GATE_CHECKOUT_BIN=""

if [[ -x "${ORIG_REPO_ROOT}/scripts/ai/aq-gate-checkout" ]]; then
  GATE_CHECKOUT_BIN="${ORIG_REPO_ROOT}/scripts/ai/aq-gate-checkout"
elif [[ -x "${SCRIPT_DIR}/aq-gate-checkout" ]]; then
  GATE_CHECKOUT_BIN="${SCRIPT_DIR}/aq-gate-checkout"
elif command -v aq-gate-checkout >/dev/null 2>&1; then
  GATE_CHECKOUT_BIN="$(command -v aq-gate-checkout)"
fi

cleanup_isolation() {
  if [[ -n "${ISOLATION_TMPDIR}" ]]; then
    git -C "${ORIG_REPO_ROOT}" worktree remove --force "${ISOLATION_TMPDIR}" >/dev/null 2>&1 \
      || rm -rf "${ISOLATION_TMPDIR}" 2>/dev/null || true
    [[ -n "${ISOLATION_PATCH}" ]] && rm -f "${ISOLATION_PATCH}" 2>/dev/null || true
  fi
}

release_gate_checkout() {
  if [[ "${CHECKOUT_ACQUIRED}" -eq 1 && -n "${GATE_CHECKOUT_BIN}" ]]; then
    "${GATE_CHECKOUT_BIN}" release --gate "${CHECKOUT_GATE}" --pid "$$" >/dev/null 2>&1 || true
    CHECKOUT_ACQUIRED=0
  fi
}

cleanup_tier0() {
  cleanup_isolation
  release_gate_checkout
}
trap cleanup_tier0 EXIT INT TERM

if [[ "${NO_CHECKOUT}" -ne 1 && -n "${GATE_CHECKOUT_BIN}" ]]; then
  CHECKOUT_AGENT="${TIER0_CHECKOUT_AGENT:-${AQ_AGENT_NAME:-${AGENT_NAME:-}}}"
  CHECKOUT_WAIT="${TIER0_CHECKOUT_WAIT:-300}"
  AGENT_FLAG=()
  [[ -n "${CHECKOUT_AGENT}" ]] && AGENT_FLAG=(--agent "${CHECKOUT_AGENT}")
  log "Acquiring ${CHECKOUT_GATE} gate checkout (agent: ${CHECKOUT_AGENT:-auto}, wait: ${CHECKOUT_WAIT}s)..."
  if ! "${GATE_CHECKOUT_BIN}" acquire --gate "${CHECKOUT_GATE}" "${AGENT_FLAG[@]}" --pid "$$" --wait "${CHECKOUT_WAIT}"; then
    log "ERROR: Could not acquire '${CHECKOUT_GATE}' gate checkout. Aborting to prevent racing."
    exit 2
  fi
  CHECKOUT_ACQUIRED=1
fi

pass_count=0
fail_count=0
tap_index=0
declare -a _tap_results=()  # accumulate "ok|not ok|skip:description" entries

# Failing to learn what changed must never read as "nothing changed": the per-language gates pass on an empty
# list. A missing base ref (no origin/main: shallow or fresh clone) widens the scan to every tracked file;
# a git error that leaves even that unknowable stops the whole run (callers read this through process
# substitution, so a return code would be lost).
collect_changed_files() {
  local out
  if [[ "$MODE" == "--pre-commit" ]]; then
    if out="$(git diff --cached --name-only --diff-filter=ACM 2>/dev/null)"; then
      [[ -n "$out" ]] && printf '%s\n' "$out"
      return 0
    fi
    printf '[tier0] WARN: cannot read the staged diff; scanning every tracked file\n' >&2
  elif git rev-parse --verify --quiet origin/main >/dev/null 2>&1; then
    local committed worktree
    if committed="$(git diff --name-only --diff-filter=ACM origin/main...HEAD 2>/dev/null)" \
       && worktree="$(git diff --name-only --diff-filter=ACM 2>/dev/null)"; then
      printf '%s\n%s\n' "$committed" "$worktree" | awk 'NF && !seen[$0]++'
      return 0
    fi
    printf '[tier0] WARN: git diff against origin/main failed; scanning every tracked file\n' >&2
  else
    printf '[tier0] WARN: no origin/main to diff against; scanning every tracked file\n' >&2
  fi
  if out="$(git ls-files 2>/dev/null)"; then
    printf '%s\n' "$out"
    return 0
  fi
  printf '[tier0] ERROR: cannot determine changed files (git ls-files failed); aborting\n' >&2
  kill -TERM "$$"
  return 1
}



path_accepts_write() {
  local target="$1"
  local dir
  local probe
  dir="$(dirname "${target}")"
  mkdir -p "${dir}" 2>/dev/null || return 1
  probe="${dir}/.tier0-write-probe.$$"
  if (: > "${probe}") 2>/dev/null; then
    rm -f "${probe}" 2>/dev/null || true
    return 0
  fi
  rm -f "${probe}" 2>/dev/null || true
  return 1
}

pass() {
  ((pass_count++)) || true
  ((tap_index++)) || true
  printf '[tier0] PASS: %s\n' "$*"
  [[ $TAP_MODE -eq 1 ]] && printf 'ok %d - %s\n' "$tap_index" "$*"
  _tap_results+=("ok:${tap_index}:$*")
}

fail() {
  ((fail_count++)) || true
  ((tap_index++)) || true
  printf '[tier0] FAIL: %s\n' "$*" >&2
  [[ $TAP_MODE -eq 1 ]] && printf 'not ok %d - %s\n' "$tap_index" "$*"
  _tap_results+=("not_ok:${tap_index}:$*")
}

log_failed_qa_rows() {
  local output="$1"
  local max_rows="${2:-30}"
  local failed_rows

  # Non-live-service failures first: with 30+ host-only rows failing the real regression used to be
  # truncated off the end of the list (nondeterministic-looking CI failures, incident 38aff77a4f).
  local live_re='(^|[^0-9.])0\.(1\.[123]|2\.[1-5]|3\.[123]|4\.[123]|6\.[12]|7\.4|8\.1|10\.22)([^0-9]|$)'
  local all_rows total
  all_rows=$(echo "$output" | sed 's/\x1b\[[0-9;]*m//g' | grep '✗' || true)
  total=$(printf '%s\n' "${all_rows}" | grep -c '✗' || true)
  failed_rows=$( { printf '%s\n' "${all_rows}" | grep -vE "${live_re}" || true; printf '%s\n' "${all_rows}" | grep -E "${live_re}" || true; } | grep '✗' | head -n "${max_rows}" || true)
  if [[ -n "${failed_rows}" ]]; then
    log "QA failed rows (first ${max_rows} of ${total}; non-live-service first):"
    # The table truncates descriptions, so the failure reason is taken from aq-qa's
    # progress JSONL (last "fail" record per check_id) instead of the rendered row.
    local progress="${AQ_QA_PROGRESS_JSONL:-${AQ_QA_PROGRESS_DIR:-${REPO_ROOT}/.agent/qa}/latest-progress.jsonl}"
    local -A qa_detail=()
    local cid det
    if [[ -r "${progress}" ]]; then
      while IFS=$'\t' read -r cid det; do
        [[ -n "${cid}" ]] && qa_detail["${cid}"]="${det}"
      done < <(python3 - "${progress}" <<'PY' 2>/dev/null || true
import json, sys
last = {}
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    try:
        rec = json.loads(line)
    except ValueError:
        continue
    if isinstance(rec, dict) and rec.get("check_id"):
        last[rec["check_id"]] = rec
for cid, rec in last.items():
    if rec.get("state") == "fail":
        detail = " ".join(str(rec.get("detail") or "").split())[:240]
        print(f"{cid}\t{detail}")
PY
)
    fi
    while IFS= read -r row; do
      [[ -z "${row}" ]] && continue
      log "  ${row}"
      cid=$(grep -oE '[0-9]+(\.[0-9]+)+(:[A-Za-z0-9_-]+)?' <<< "${row}" | head -n1 || true)
      if [[ -n "${cid}" && -n "${qa_detail[${cid}]:-}" ]]; then
        log "      ↳ ${qa_detail[${cid}]}"
      fi
    done <<< "${failed_rows}"
  else
    log "QA output tail:"
    echo "$output" | tail -10 | while IFS= read -r row; do
      [[ -n "${row}" ]] && log "  ${row}"
    done
  fi
}

# Failing check ids (comma list) from aq-qa table/plain output, so the FAIL line itself names them:
# CI log viewers collapse the multi-line "QA failed rows" block above it.
qa_failed_ids() {
  # Only the check-id column counts: the first id token of a table row (after the ✗ row's leading cells) or the
  # token after "FAIL " in machine mode; dotted numbers in descriptions (1.25, IPs, versions) are not ids.
  # Non-live-service failures first, same as log_failed_qa_rows, so the 30 cap cannot drop a real regression.
  local live_re='(^|[^0-9.])0\.(1\.[123]|2\.[1-5]|3\.[123]|4\.[123]|6\.[12]|7\.4|8\.1|10\.22)([^0-9]|$)'
  local ids
  ids=$(printf '%s\n' "$1" | sed 's/\x1b\[[0-9;]*m//g' | grep -E '✗|^FAIL ' \
    | awk 'match($0, /[0-9]+(\.[0-9]+)+(:[A-Za-z0-9._-]+)?/) { id = substr($0, RSTART, RLENGTH); if (!seen[id]++) print id }' || true)
  { printf '%s\n' "${ids}" | grep -vE "${live_re}" || true; printf '%s\n' "${ids}" | grep -E "${live_re}" || true; } \
    | grep -v '^$' | head -n 30 | paste -sd, - || true
}

skip() {
  ((tap_index++)) || true
  printf '[tier0] SKIP: %s\n' "$*"
  [[ $TAP_MODE -eq 1 ]] && printf 'ok %d - # SKIP %s\n' "$tap_index" "$*"
  _tap_results+=("skip:${tap_index}:$*")
}

# --- Staged-index isolation (opt-in via --staged-isolated) -----------------
#
# Problem: every gate below either scans changed files returned by
# collect_changed_files() (which reads file *content* off the live working
# tree, not the staged blob) or shells out to a sub-script/grep that scans
# the live working tree wholesale (repo-structure-lint.sh, aq-qa,
# run-focused-ci-checks.sh, verify-flake-first-roadmap-completion.sh, the
# gate_llama_payload_ssot grep over ai-stack/). All of those sub-scripts
# self-locate their own root via their own ${BASH_SOURCE[0]} and cd there
# (verified by inspection — this is a repo-wide convention, not something
# introduced here). That means an unrelated in-flight edit anywhere in the
# tree (a different slice mid-edit) can flip an unrelated gate here, because
# the sub-scripts always read the live dirty tree regardless of what this
# commit actually stages.
#
# Fix: materialize a clean git worktree of HEAD, apply the *staged* diff
# (index vs HEAD — exactly what `git commit` would record) on top of it via
# `git apply --index`, then re-point REPO_ROOT/SCRIPT_DIR at that worktree
# before running any gate. Every downstream sub-script self-locates into the
# worktree automatically because it derives its own root the same way this
# script does — no other file needs to change. Working-tree-only edits
# elsewhere (unstaged, or staged in a different index entirely — there is
# only one index per worktree) are structurally invisible to the snapshot.
#
# Fail-closed: because --staged-isolated is explicit, any failure while
# building or hydrating that snapshot exits nonzero. It must never silently
# validate the live tree under a different isolation contract.
ISOLATION_OPERATIONAL_INPUTS=(
  ".agent/collaboration/PULSE.log"
  ".agent/collaboration/RESUME.json"
  ".agents/improvement/candidates.json"
  ".agents/delegation/registry.jsonl"
  ".claude/settings.json"
)
ISOLATION_OPERATIONAL_MAX_BYTES=$((4 * 1024 * 1024))
ISOLATION_OPERATIONAL_COPY_ATTEMPTS=2

copy_isolation_operational_input() {
  local relative_path="$1"
  local destination_root="$2"
  local source="${ORIG_REPO_ROOT}/${relative_path}"
  local destination="${destination_root}/${relative_path}"
  local attempt size_before size_after hash_before hash_copy hash_after temp

  if [[ ! -f "${source}" || -L "${source}" ]]; then
    log "ERROR: --staged-isolated operational input is missing, non-regular, or a symlink: ${relative_path}"
    return 1
  fi

  for ((attempt = 1; attempt <= ISOLATION_OPERATIONAL_COPY_ATTEMPTS; attempt++)); do
    if [[ ! -f "${source}" || -L "${source}" ]]; then
      log "ERROR: --staged-isolated operational input changed type during copy: ${relative_path}"
      return 1
    fi
    size_before="$(stat -c '%s' -- "${source}" 2>/dev/null)" || return 1
    if (( size_before > ISOLATION_OPERATIONAL_MAX_BYTES )); then
      log "ERROR: --staged-isolated operational input exceeds ${ISOLATION_OPERATIONAL_MAX_BYTES} bytes: ${relative_path}"
      return 1
    fi
    hash_before="$(sha256sum -- "${source}" 2>/dev/null | awk '{print $1}')" || return 1

    mkdir -p "$(dirname "${destination}")" || return 1
    temp="${destination}.tmp.$$.${attempt}"
    if ! head -c "${size_before}" -- "${source}" > "${temp}"; then
      rm -f "${temp}" 2>/dev/null || true
      continue
    fi
    chmod 0600 "${temp}" || {
      rm -f "${temp}" 2>/dev/null || true
      return 1
    }
    hash_copy="$(sha256sum -- "${temp}" 2>/dev/null | awk '{print $1}')" || {
      rm -f "${temp}" 2>/dev/null || true
      continue
    }
    if [[ ! -f "${source}" || -L "${source}" ]]; then
      rm -f "${temp}" 2>/dev/null || true
      return 1
    fi
    size_after="$(stat -c '%s' -- "${source}" 2>/dev/null)" || {
      rm -f "${temp}" 2>/dev/null || true
      continue
    }
    hash_after="$(sha256sum -- "${source}" 2>/dev/null | awk '{print $1}')" || {
      rm -f "${temp}" 2>/dev/null || true
      continue
    }
    if [[ "${size_before}" == "${size_after}" && "${hash_before}" == "${hash_copy}" && "${hash_before}" == "${hash_after}" ]]; then
      mv -f -- "${temp}" "${destination}" || return 1
      chmod 0600 "${destination}" || return 1
      return 0
    fi
    rm -f "${temp}" 2>/dev/null || true
  done

  log "ERROR: --staged-isolated operational input was unstable after ${ISOLATION_OPERATIONAL_COPY_ATTEMPTS} attempts: ${relative_path}"
  return 1
}

hydrate_isolation_operational_inputs() {
  local destination_root="$1"
  local relative_path staged_path qa_dir

  for relative_path in "${ISOLATION_OPERATIONAL_INPUTS[@]}"; do
    staged_path="$(git -C "${ORIG_REPO_ROOT}" diff --cached --name-only --diff-filter=ACMRD -- "${relative_path}" 2>/dev/null)" || return 1
    if [[ -n "${staged_path}" ]]; then
      log "ERROR: --staged-isolated refuses staged operational input: ${relative_path}"
      return 1
    fi
    if ! git -C "${destination_root}" check-ignore -q -- "${relative_path}" && ! git -C "${destination_root}" ls-files --error-unmatch -- "${relative_path}" >/dev/null 2>&1; then
      log "ERROR: --staged-isolated operational input is neither ignored nor tracked by the snapshot: ${relative_path}"
      return 1
    fi
    copy_isolation_operational_input "${relative_path}" "${destination_root}" || return 1
  done

  qa_dir="${destination_root}/.agent/qa"
  if [[ -e "${qa_dir}" && ( ! -d "${qa_dir}" || -L "${qa_dir}" ) ]]; then
    log "ERROR: --staged-isolated QA lock path is not a safe directory"
    return 1
  fi
  mkdir -p "${qa_dir}" || return 1
  chmod 0700 "${qa_dir}" || return 1
}

setup_staged_isolation() {
  if [[ "${MODE}" != "--pre-commit" ]]; then
    log "ERROR: --staged-isolated only supports --pre-commit (staged-index) mode"
    return 1
  fi

  local tmpdir patchfile
  tmpdir="$(mktemp -d "${TMPDIR:-/tmp}/tier0-staged-isolation.XXXXXX" 2>/dev/null)" || {
    log "ERROR: --staged-isolated: mktemp failed"
    return 1
  }
  patchfile="${tmpdir}.patch"
  # `git worktree add` wants to create its own target directory.
  rmdir "${tmpdir}" 2>/dev/null || true

  # git 2.54 can exit nonzero ("BUG: builtin/worktree.c: How come '' becomes empty
  # after sanitization?") after creating a usable worktree, so verify the result
  # itself: a checked-out worktree at exactly HEAD, not just a directory.
  local head_sha
  head_sha="$(git rev-parse HEAD)"
  git worktree add --detach --quiet "${tmpdir}" HEAD >/dev/null 2>&1 || true
  if [[ "$(git -C "${tmpdir}" rev-parse --is-inside-work-tree 2>/dev/null)" != "true" ]] \
     || [[ "$(git -C "${tmpdir}" rev-parse HEAD 2>/dev/null)" != "${head_sha}" ]]; then
    log "ERROR: --staged-isolated: git worktree add failed (no worktree at HEAD)"
    rm -rf "${tmpdir}" 2>/dev/null || true
    return 1
  fi
  ISOLATION_TMPDIR="${tmpdir}"
  ISOLATION_PATCH="${patchfile}"

  if ! git diff --cached --binary > "${patchfile}" 2>/dev/null; then
    log "ERROR: --staged-isolated: failed to capture staged diff"
    return 1
  fi

  if [[ -s "${patchfile}" ]]; then
    if ! git -C "${tmpdir}" apply --index "${patchfile}" 2>/dev/null; then
      log "ERROR: --staged-isolated: failed to apply staged diff onto clean HEAD checkout"
      return 1
    fi
  fi

  hydrate_isolation_operational_inputs "${tmpdir}" || return 1
  REPO_ROOT="${tmpdir}"
  SCRIPT_DIR="${tmpdir}/scripts/governance"
  cd "${REPO_ROOT}"
  log "Staged-isolated mode: validating clean HEAD+staged-index snapshot at ${REPO_ROOT}"
  log "  (unstaged/in-flight edits elsewhere in the working tree are invisible to this run)"
  return 0
}



if [[ ${STAGED_ISOLATED} -eq 1 ]]; then
  if ! setup_staged_isolation; then
    log "ERROR: explicit staged isolation could not be established"
    exit 1
  fi
fi

# Gate 1: Python syntax validation
gate_python_syntax() {
  log "Checking Python syntax..."
  local files=()
  while IFS= read -r f; do
    [[ "$f" == *.py ]] && files+=("$f")
  done < <(collect_changed_files)
  
  if [[ ${#files[@]} -eq 0 ]]; then
    pass "No Python changes detected"
    return 0
  fi
  
  if python3 -m py_compile "${files[@]}" 2>/dev/null; then
    pass "Python syntax valid (${#files[@]} files)"
  else
    fail "Python syntax errors detected"
    return 1
  fi
}

# Gate 1b: Python types + lint (basedpyright, ruff) on staged files, against config/python-check-baseline.json.
# Only --pre-commit: CI runs the whole tree through config/ci-checks.json (python-type-gate).
gate_python_types() {
  if [[ "$MODE" != "--pre-commit" ]]; then
    pass "Python type gate runs in --pre-commit and CI (python-type-gate)"
    return 0
  fi
  local out
  if out="$(python3 scripts/governance/check-python-types.py --staged 2>&1)"; then
    pass "Python type/lint gate: ${out##*$'\n'}"
  else
    printf '%s\n' "$out" >&2
    fail "Python type/lint gate: new diagnostics over baseline"
    return 1
  fi
}

# Gate 2: Bash syntax validation
gate_bash_syntax() {
  log "Checking Bash syntax..."
  local files=()
  while IFS= read -r f; do
    [[ "$f" == *.sh ]] && files+=("$f")
  done < <(collect_changed_files)
  
  if [[ ${#files[@]} -eq 0 ]]; then
    pass "No Bash changes detected"
    return 0
  fi
  
  local failed=0
  for f in "${files[@]}"; do
    if ! bash -n "$f" 2>/dev/null; then
      fail "Bash syntax error in $f"
      failed=1
    fi
  done
  
  if [[ $failed -eq 0 ]]; then
    pass "Bash syntax valid (${#files[@]} files)"
  fi
  return $failed
}

# Gate 3: Nix syntax validation
gate_nix_syntax() {
  log "Checking Nix syntax..."
  local files=()
  while IFS= read -r f; do
    [[ "$f" == *.nix ]] && files+=("$f")
  done < <(collect_changed_files)
  
  if [[ ${#files[@]} -eq 0 ]]; then
    pass "No Nix changes detected"
    return 0
  fi
  
  if nix-instantiate --parse "${files[@]}" >/dev/null 2>&1; then
    pass "Nix syntax valid (${#files[@]} files)"
  else
    fail "Nix syntax errors detected"
    return 1
  fi
}

# Gate 4: JSON syntax validation
gate_json_syntax() {
  log "Checking JSON syntax..."
  local files=()
  while IFS= read -r f; do
    [[ "$f" == *.json ]] && [[ "$f" != package-lock.json ]] && files+=("$f")
  done < <(collect_changed_files)

  if [[ ${#files[@]} -eq 0 ]]; then
    pass "No JSON changes detected"
    return 0
  fi

  local failed=0
  for f in "${files[@]}"; do
    if ! python3 -c "import json; json.load(open('$f'))" 2>/dev/null; then
      fail "JSON syntax error in $f"
      failed=1
    fi
  done

  if [[ $failed -eq 0 ]]; then
    pass "JSON syntax valid (${#files[@]} files)"
  fi
  return $failed
}

# Gate 4a: AQ-OS install-plan schema contract
gate_aqos_install_plan_schema() {
  local changed=0 f
  while IFS= read -r f; do
    case "$f" in
      config/schemas/aqos-install-plan-v1.schema.json|scripts/testing/test-aqos-install-plan-schema.py|scripts/governance/tier0-validation-gate.sh)
        changed=1
        ;;
    esac
  done < <(collect_changed_files)

  if [[ $changed -eq 0 ]]; then
    pass "AQ-OS install-plan schema (not changed)"
    return 0
  fi

  log "Checking AQ-OS install-plan schema contract..."
  if clean_git_env_run python3 scripts/testing/test-aqos-install-plan-schema.py; then
    pass "AQ-OS install-plan schema contract valid"
  else
    fail "AQ-OS install-plan schema contract failed"
    return 1
  fi
}

# Gate 4b: AQ-OS AI-fit policy + model catalog contract
gate_aqos_ai_fit_policy() {
  local changed=0 f
  while IFS= read -r f; do
    case "$f" in
      config/schemas/aqos-ai-fit-policy-v1.schema.json|config/aqos-ai-fit-policy-catalog-v1.json|scripts/ai/lib/ai_fit.py|scripts/testing/test-ai-fit.py|scripts/governance/tier0-validation-gate.sh)
        changed=1
        ;;
    esac
  done < <(collect_changed_files)

  if [[ $changed -eq 0 ]]; then
    pass "AQ-OS AI-fit policy (not changed)"
    return 0
  fi

  log "Checking AQ-OS AI-fit policy contract..."
  if clean_git_env_run python3 scripts/testing/test-ai-fit.py; then
    pass "AQ-OS AI-fit policy contract valid"
  else
    fail "AQ-OS AI-fit policy contract failed"
    return 1
  fi
}

# Gate 4c: AQ-OS installer module catalog contract
gate_aqos_module_catalog() {
  local changed=0 f
  while IFS= read -r f; do
    case "$f" in
      config/schemas/aqos-module-catalog-v1.schema.json|config/aqos-module-catalog-v1.json|scripts/ai/lib/module_catalog.py|scripts/testing/test-module-catalog.py|scripts/governance/tier0-validation-gate.sh)
        changed=1
        ;;
      nix/modules/hardware/default.nix|nix/modules/roles/default.nix|nix/modules/profiles/*.nix)
        changed=1
        ;;
    esac
  done < <(collect_changed_files)

  if [[ $changed -eq 0 ]]; then
    pass "AQ-OS module catalog (not changed)"
    return 0
  fi

  log "Checking AQ-OS module catalog contract..."
  if clean_git_env_run python3 scripts/testing/test-module-catalog.py; then
    pass "AQ-OS module catalog contract valid"
  else
    fail "AQ-OS module catalog contract failed"
    return 1
  fi
}

gate_aqos_install_resolver() {
  local changed=0 f
  while IFS= read -r f; do
    case "$f" in
      scripts/ai/aqos-install-resolve|scripts/ai/lib/aqos_install_resolver.py|scripts/testing/test-aqos-install-resolver.py|config/schemas/aqos-install-plan-v1.schema.json|config/aqos-module-catalog-v1.json|config/aqos-ai-fit-policy-catalog-v1.json|config/aqos-mysystem-fieldset-v1.json|scripts/governance/tier0-validation-gate.sh)
        changed=1
        ;;
    esac
  done < <(collect_changed_files)

  if [[ $changed -eq 0 ]]; then
    pass "AQ-OS install resolver (not changed)"
    return 0
  fi
  log "Checking AQ-OS install resolver contract..."
  if clean_git_env_run python3 scripts/testing/test-aqos-install-resolver.py; then
    pass "AQ-OS install resolver contract valid"
  else
    fail "AQ-OS install resolver contract failed"
    return 1
  fi
}

gate_aqos_mysystem_fieldset() {
  local changed=0 f
  while IFS= read -r f; do
    case "$f" in
      config/aqos-mysystem-fieldset-v1.json|config/aqos-module-catalog-v1.json|nix/modules/core/options.nix|nix/modules/roles/cpp-dev.nix|nix/modules/roles/kernel-dev.nix|scripts/ai/lib/aqos_install_resolver.py|scripts/testing/test-aqos-mysystem-fieldset.py|docs/architecture/aqos-installer-fieldset.md|scripts/governance/tier0-validation-gate.sh)
        changed=1
        ;;
    esac
  done < <(collect_changed_files)
  if [[ $changed -eq 0 ]]; then
    pass "AQ-OS mySystem field set (not changed)"
    return 0
  fi
  log "Checking AQ-OS mySystem field-set contract..."
  if clean_git_env_run python3 scripts/testing/test-aqos-mysystem-fieldset.py; then
    pass "AQ-OS mySystem field-set contract valid"
  else
    fail "AQ-OS mySystem field-set contract failed"
    return 1
  fi
}

gate_aqos_install_execution_verifier() {
  local changed=0 f
  while IFS= read -r f; do
    case "$f" in
      scripts/ai/aqos-install-verify|scripts/ai/lib/aqos_install_execution.py|scripts/ai/lib/aqos_install_resolver.py|scripts/testing/test-aqos-install-execution.py|config/schemas/aqos-install-plan-v1.schema.json|config/aqos-module-catalog-v1.json|config/aqos-ai-fit-policy-catalog-v1.json|config/aqos-mysystem-fieldset-v1.json|scripts/governance/tier0-validation-gate.sh)
        changed=1
        ;;
    esac
  done < <(collect_changed_files)
  if [[ $changed -eq 0 ]]; then
    pass "AQ-OS install execution verifier (not changed)"
    return 0
  fi
  log "Checking inert AQ-OS install execution verifier..."
  if clean_git_env_run python3 scripts/testing/test-aqos-install-execution.py; then
    pass "AQ-OS install execution verifier valid"
  else
    fail "AQ-OS install execution verifier failed"
    return 1
  fi
}

gate_aqos_golden_profile() {
  local changed=0 f
  while IFS= read -r f; do
    case "$f" in
      nix/modules/profiles/aqos-workstation.nix|nix/data/profile-system-packages.nix|nix/modules/core/options.nix|flake.nix|scripts/testing/test-aqos-golden-profile.py|scripts/governance/tier0-validation-gate.sh)
        changed=1
        ;;
    esac
  done < <(collect_changed_files)
  if [[ $changed -eq 0 ]]; then
    pass "AQ-OS golden profile (not changed)"
    return 0
  fi
  log "Checking AQ-OS Workstation golden profile contract..."
  if clean_git_env_run python3 scripts/testing/test-aqos-golden-profile.py; then
    pass "AQ-OS golden profile contract valid"
  else
    fail "AQ-OS golden profile contract failed"
    return 1
  fi
}

# Gate 5: YAML syntax validation
gate_yaml_syntax() {
  log "Checking YAML syntax..."
  local files=()
  while IFS= read -r f; do
    [[ "$f" == *.yaml || "$f" == *.yml ]] && files+=("$f")
  done < <(collect_changed_files)

  if [[ ${#files[@]} -eq 0 ]]; then
    pass "No YAML changes detected"
    return 0
  fi

  if ! python3 -c "import yaml" 2>/dev/null; then
    log "SKIP: PyYAML not available — YAML syntax check skipped"
    pass "YAML syntax (skipped — PyYAML not installed)"
    return 0
  fi

  local failed=0
  for f in "${files[@]}"; do
    if ! python3 -c "
import yaml, sys
try:
    list(yaml.safe_load_all(open('$f')))
except yaml.YAMLError as e:
    print(str(e), file=sys.stderr); sys.exit(1)
" 2>/dev/null; then
      fail "YAML syntax error in $f"
      failed=1
    fi
  done

  if [[ $failed -eq 0 ]]; then
    pass "YAML syntax valid (${#files[@]} files)"
  fi
  return $failed
}

# Gate 6: TOML syntax validation
gate_toml_syntax() {
  log "Checking TOML syntax..."
  local files=()
  while IFS= read -r f; do
    [[ "$f" == *.toml ]] && files+=("$f")
  done < <(collect_changed_files)

  if [[ ${#files[@]} -eq 0 ]]; then
    pass "No TOML changes detected"
    return 0
  fi

  if ! python3 -c "import tomllib" 2>/dev/null && ! python3 -c "import tomli" 2>/dev/null; then
    log "SKIP: tomllib/tomli not available — TOML syntax check skipped"
    pass "TOML syntax (skipped — no parser available)"
    return 0
  fi

  local failed=0
  for f in "${files[@]}"; do
    if ! python3 -c "
import sys
try:
    import tomllib
except ImportError:
    import tomli as tomllib
try:
    tomllib.load(open('$f', 'rb'))
except Exception as e:
    print(str(e), file=sys.stderr); sys.exit(1)
" 2>/dev/null; then
      fail "TOML syntax error in $f"
      failed=1
    fi
  done

  if [[ $failed -eq 0 ]]; then
    pass "TOML syntax valid (${#files[@]} files)"
  fi
  return $failed
}

# Gate 7: JavaScript syntax validation (.js files; inline HTML scripts handled by focused-ci)
gate_js_syntax() {
  log "Checking JavaScript syntax..."
  local files=()
  while IFS= read -r f; do
    [[ "$f" == *.js ]] && files+=("$f")
  done < <(collect_changed_files)

  if [[ ${#files[@]} -eq 0 ]]; then
    pass "No JS changes detected"
    return 0
  fi

  if ! command -v node &>/dev/null; then
    log "SKIP: node not in PATH — JS syntax check skipped"
    pass "JS syntax (skipped — node not available)"
    return 0
  fi

  local failed=0
  for f in "${files[@]}"; do
    if ! node --check "$f" 2>/dev/null; then
      fail "JS syntax error in $f"
      failed=1
    fi
  done

  if [[ $failed -eq 0 ]]; then
    pass "JS syntax valid (${#files[@]} files)"
  fi
  return $failed
}

# Gate 8: TypeScript syntax validation
gate_ts_syntax() {
  log "Checking TypeScript syntax..."
  local files=()
  while IFS= read -r f; do
    [[ "$f" == *.ts ]] && [[ "$f" != *.d.ts ]] && files+=("$f")
  done < <(collect_changed_files)

  if [[ ${#files[@]} -eq 0 ]]; then
    pass "No TS changes detected"
    return 0
  fi

  if ! command -v tsc &>/dev/null; then
    log "SKIP: tsc not in PATH — TypeScript syntax check skipped"
    pass "TS syntax (skipped — tsc not available)"
    return 0
  fi

  if tsc --noEmit --strict false --skipLibCheck --target ES2020 \
       --moduleResolution node "${files[@]}" 2>/dev/null; then
    pass "TS syntax valid (${#files[@]} files)"
  else
    fail "TypeScript syntax errors detected"
    return 1
  fi
}

# Gate 9: SQL syntax validation
gate_sql_syntax() {
  log "Checking SQL syntax..."
  local files=()
  while IFS= read -r f; do
    [[ "$f" == *.sql ]] && files+=("$f")
  done < <(collect_changed_files)

  if [[ ${#files[@]} -eq 0 ]]; then
    pass "No SQL changes detected"
    return 0
  fi

  if ! python3 -c "import sqlparse" 2>/dev/null; then
    log "SKIP: sqlparse not available — SQL syntax check skipped"
    pass "SQL syntax (skipped — sqlparse not installed)"
    return 0
  fi

  local failed=0
  for f in "${files[@]}"; do
    if ! python3 -c "
import sqlparse, sys
stmts = sqlparse.parse(open('$f').read())
print(f'Parsed {len(stmts)} statement(s) OK')
" 2>/dev/null; then
      fail "SQL parse error in $f"
      failed=1
    fi
  done

  if [[ $failed -eq 0 ]]; then
    pass "SQL syntax valid (${#files[@]} files)"
  fi
  return $failed
}

# Gate 10: Repo structure validation
gate_repo_structure() {
  log "Checking repo structure..."
  # Exit status decides; matching "PASS" in output would be satisfied by a staged file named PASS.md.
  if "${SCRIPT_DIR}/repo-structure-lint.sh" --staged >/dev/null 2>&1; then
    pass "Repo structure valid"
  else
    fail "Repo structure violations detected"
    return 1
  fi
}

# Gate 11: Script header standards
gate_script_headers() {
  log "Checking script header standards..."
  # --pre-commit checks only the staged scripts (pre-push re-checks the pushed range; --ci, --pre-deploy and
  # --maintenance scan the whole tree). A whole-tree scan on every commit cost ~28 s for no added detection.
  local header_args=(--all)
  if [[ "${MODE}" == "--pre-commit" && "${CI_MODE}" != "1" ]]; then
    header_args=(--changed --base HEAD --head "$(git write-tree 2>/dev/null || echo HEAD)")
  fi
  if bash "${SCRIPT_DIR}/check-script-header-standards.sh" "${header_args[@]}" >/dev/null 2>&1; then
    pass "Script header standards valid"
  else
    fail "Script header standards failed"
    return 1
  fi
}

# Gate 12: Config directory governance
gate_config_dir_lint() {
  skip_unless_staged "Config directory governance" '^config/|config-directory-lint' && return 0
  log "Checking config directory governance..."
  if bash "${SCRIPT_DIR}/config-directory-lint.sh" >/dev/null 2>&1; then
    pass "Config directory governance valid"
  else
    fail "Config directory governance failed"
    return 1
  fi
}

# Print each "[focused-ci] FAIL" line with up to 3 lines of context before it, so a real failure is not mistaken for load.
print_focused_ci_failures() {
  awk '{ buf[NR] = $0 }
       /\[focused-ci\] FAIL/ { s = NR - 3; if (s < 1) s = 1; if (s <= last) s = last + 1
                                for (i = s; i <= NR; i++) print "[tier0]   " buf[i]; last = NR }' "$1" >&2
}

# Gate 13: Path-aware focused CI checks
gate_focused_ci_checks() {
  log "Running focused CI-sensitive checks..."
  # Phase 94.3: write focused-CI diagnostic artifact so validation_health in
  # aq-report reflects the latest gate result.  Primary path is the shared
  # telemetry dir (available after nixos-rebuild activates tmpfiles.d rule);
  # fall back to ~/.cache so the artifact is written immediately without root.
  local _ci_primary="/var/lib/ai-stack/hybrid/telemetry/latest-focused-ci.json"
  local _ci_fallback="${HOME}/.cache/nixos-ai-stack/latest-focused-ci.json"
  local _ci_artifact=""
  if path_accepts_write "${_ci_primary}"; then
    _ci_artifact="${_ci_primary}"
  else
    mkdir -p "$(dirname "${_ci_fallback}")"
    _ci_artifact="${_ci_fallback}"
  fi
  local _ci_out
  _ci_out="$(mktemp)"
  if FOCUSED_CI_JSON="${_ci_artifact}" bash "${SCRIPT_DIR}/run-focused-ci-checks.sh" "${MODE}" >"${_ci_out}" 2>&1; then
    rm -f "${_ci_out}"
    pass "Focused CI-sensitive checks passed"
  else
    print_focused_ci_failures "${_ci_out}"
    rm -f "${_ci_out}"
    fail "Focused CI-sensitive checks failed"
    return 1
  fi
}

# Gate 7: Roadmap verification
gate_roadmap_verification() {
  log "Running roadmap verification..."
  local output
  output=$(clean_git_env_run "${REPO_ROOT}/scripts/testing/verify-flake-first-roadmap-completion.sh" 2>&1)
  if grep -q "Summary:.*pass, 0 fail" <<<"$output"; then
    local passes
    passes=$(echo "$output" | grep -oP '\d+(?= pass)' | head -1)
    pass "Roadmap verification (${passes} checks)"
  else
    log "Debug output: $(echo "$output" | tail -3)"
    fail "Roadmap verification failed"
    return 1
  fi
}

# Gate 8: QA phase 0
gate_qa_phase0() {
  # QA phase 0 probes live stack state (units, ports, inference, HTTP). It owns nothing a staged diff can
  # break that the gates above and CI do not also check, and it flaked under load (0.16.2, 0.10.54).
  # Owners: --pre-deploy (aq-deploy-current runs aq-qa 0 after the switch), --maintenance and the
  # ai-stack-health-monitor timer (every 15 min), and CI (--ci, host-only checks demoted to SKIP).
  if [[ "${MODE}" == "--pre-commit" && "${CI_MODE}" != "1" ]]; then
    skip "QA phase 0 (live stack state) not run at --pre-commit; owned by --pre-deploy, --maintenance, ai-stack-health-monitor and CI"
    return 0
  fi
  log "Running QA phase 0..."
  local output
  local passes
  local qa_timeout="${TIER0_AQ_QA_TIMEOUT_SECONDS:-600}"
  local continue_local_timeout="${TIER0_AQ_QA_CONTINUE_LOCAL_MAX_TIME_SECONDS:-45}"
  local flagship_help_timeout="${TIER0_AQ_QA_FLAGSHIP_HELP_TIMEOUT_SECONDS:-45}"
  local status=0
  # Admission control: queue behind other gate runs machine-wide instead of
  # timing out under parallel load (an admission timeout is not a QA failure).
  if ! qa_admission_acquire; then
    fail "QA phase 0 admission timeout/unavailable (see [tier0] message above); QA did not run"
    return 1
  fi
  output=$(
    # Tier0 already runs focused CI-sensitive checks separately; skip the
    # aq-report-backed subchecks here so phase-0 remains a bounded health gate
    # instead of recursively launching another aq-qa/report loop.
    AQ_CONFINE_REQUIRE_CONTEXT="$([[ "${MODE}" == "--pre-deploy" || "${MODE}" == "--maintenance" ]] && echo 1 || echo 0)" \
    AQ_QA_SKIP_REPORT_BACKED_CHECKS=1 \
    AQ_QA_CONTINUE_LOCAL_MAX_TIME="${continue_local_timeout}" \
    AQ_FLAGSHIP_HELP_TIMEOUT_SECONDS="${flagship_help_timeout}" \
    clean_git_env_run timeout --foreground "${qa_timeout}" "${REPO_ROOT}/scripts/ai/aq-qa" 0 2>&1
  ) || status=$?
  qa_admission_release
  if [[ "${status}" -eq 124 ]]; then
    log_failed_qa_rows "$output" 30
    fail "QA phase 0 timed out [$(qa_failed_ids "$output")] after ${qa_timeout}s (continue-local=${continue_local_timeout}s, flagship-help=${flagship_help_timeout}s)"
    return 1
  fi
  passes=$(echo "$output" | grep -oE '[0-9]+ passed' | head -1 | awk '{print $1}')
  # Anchor the zero: an unanchored "0 failed" also matched "10/20/30 failed" and let a red QA run pass.
  if grep -qE "[0-9]+ passed[^0-9]+0 failed" <<<"$output"; then
    pass "QA phase 0 (${passes:-unknown} checks)"
    return 0
  fi

  # Check if all failures are documented xfails in config/qa-xfail.yaml.
  # Xfail = runtime-blocked pre-existing failure requiring privileged ops.
  # These count as SKIP (not PASS) — still visible but don't block commit.
  local xfail_config="${REPO_ROOT}/config/qa-xfail.yaml"
  if [[ -f "${xfail_config}" ]]; then
    # Parse failing check IDs from the existing output (strip ANSI, find ✗ lines)
    local failing_ids xfail_ids non_xfail fid
    # aq-qa renders failures as a table row (id column precedes the ✗ column) — match ✗ ROWS
    # then extract the id (WR-8: the prior `✗\s+\K<id>` never matched, so xfails were never
    # excused; qa-xfail.yaml was empty so it went unnoticed).
    failing_ids=$(echo "${output}" | sed 's/\x1b\[[0-9;]*m//g' | grep '✗' | \
      grep -oP '[0-9]+\.[0-9]+(?:\.[0-9]+)?(?::[a-z_-]+)?' | sort -u)
    xfail_ids=$(grep -oP '\bid:\s+"\K[^"]+' "${xfail_config}" | sort -u)
    non_xfail=""
    while IFS= read -r fid; do
      [[ -z "${fid}" ]] && continue
      if ! grep -qxF "${fid}" <<<"${xfail_ids}"; then
        non_xfail="${non_xfail} ${fid}"
      fi
    done <<< "${failing_ids}"

    non_xfail=$(echo "${non_xfail}" | tr -d '[:space:]')
    if [[ -z "${non_xfail}" && -n "${failing_ids}" ]]; then
      local xfail_list
      xfail_list=$(echo "${failing_ids}" | tr '\n' ',' | sed 's/,$//')
      pass "QA phase 0 (${passes:-unknown} checks; xfail[runtime-blocked]: ${xfail_list})"
      log "  WARN: ${xfail_list} require privileged runtime ops — see config/qa-xfail.yaml"
      return 0
    fi
  fi

  # Gate hygiene (Rule 19 / WR-5 + gate corollary): two non-blocking failure classes,
  # both WARN (never block) in --pre-commit, both stay HARD in --pre-deploy/--maintenance
  # (the enforced/scheduled path). Neither lapse may force the gaming-vs-bypass choice.
  #   FRESHNESS_CLASS_IDS    — checks that fail purely on elapsed time (time-expiry), not on a
  #                            code regression in THIS change.
  #   LIVE_SERVICE_CLASS_IDS — checks that probe LIVE external/service/network runtime STATE
  #                            (systemd unit/timer active, port bound, AppArmor deployed-profile +
  #                            runtime enforcement, inference-server /health, external agent CLI/lane
  #                            reachability) — a momentarily down/warming/cold-loading/quota-limited
  #                            live dependency is an environmental signal, never a regression the
  #                            staged diff introduced (gate corollary). STATIC checks (schema,
  #                            contract/config correctness, file-structure, SSOT/canon-drift,
  #                            secret-scan, package-count, etc.) must NEVER be added here — only a
  #                            check whose failure mode is "is this live dependency up/reachable
  #                            right now", not "did this diff break something".
  # Adding a check = append its base ID below. Per-instance ids like "0.1.1:llama-cpp" or
  # "0.1.3:ai-mcp-integrity-check.timer" match by "<base-id>:" prefix — list the base id only.
  if [[ "${MODE}" == "--pre-commit" ]]; then
    local FRESHNESS_CLASS_IDS="0.10.5"
    # 0.1.x systemd service/unit/timer state; 0.2.x port-bound + live datastore reachability;
    # 0.3.x AppArmor deployed-profile presence + live runtime enforcement; 0.4.x inference-server
    # /health; 0.6.x external agent CLI/lane live-state; 0.7.4 AIDB live vector-search reachability;
    # 0.10.22 local-model LOCAL_TOK_PER_SEC calibration vs LIVE measured throughput — fails when the
    # resident model warms/cold-loads/drifts-to-swap (a live-perf environmental signal: "is the model
    # fast right now"), never a regression a docs/code diff introduced. The calibration-constant drift
    # it also catches is maintenance, surfaced HARD on --pre-deploy/--maintenance, not a commit blocker.
    # 0.16.2 Security Center live metadata — a live HTTP probe of the publisher endpoint.
    # 0.8.1 ai_coordinator_delegate 24h success rate — a rolling LIVE telemetry window ("are delegations
    # succeeding right now"). Drops below its floor when a provider/lane is quota-limited or down (e.g.
    # remote-reviewer/Luna quota exhaustion), never because a staged diff broke delegation; the same
    # 0.10.22 live-perf logic applies. Delegation health stays HARD on --pre-deploy/--maintenance.
    local LIVE_SERVICE_CLASS_IDS="0.1.1 0.1.2 0.1.3 0.2.1 0.2.2 0.2.3 0.2.4 0.2.5 0.3.1 0.3.2 0.3.3 0.4.1 0.4.2 0.4.3 0.6.1 0.6.2 0.7.4 0.8.1 0.10.22 0.16.2"
    local fresh_failing nonclass_failing ffid base_id fresh_list live_list warn_summary
    # aq-qa renders failures as a table row (`│ <id> │ <desc> │ ✗ │`) — the id column
    # precedes the ✗ column, so match ✗ ROWS then extract the id token (NOT id-after-✗).
    fresh_failing=$(echo "${output}" | sed 's/\x1b\[[0-9;]*m//g' | grep '✗' | \
      grep -oP '[0-9]+\.[0-9]+(?:\.[0-9]+)?(?::[a-z_-]+)?' | sort -u)
    nonclass_failing=""
    fresh_list=""
    live_list=""
    while IFS= read -r ffid; do
      [[ -z "${ffid}" ]] && continue
      if grep -qxF "${ffid}" <<<"${xfail_ids:-}"; then continue; fi
      base_id="${ffid%%:*}"
      if grep -qxF "${base_id}" < <(echo "${FRESHNESS_CLASS_IDS}" | tr ' ' '\n'); then
        fresh_list="${fresh_list},${ffid}"
      elif grep -qxF "${base_id}" < <(echo "${LIVE_SERVICE_CLASS_IDS}" | tr ' ' '\n'); then
        live_list="${live_list},${ffid}"
      else
        nonclass_failing="${nonclass_failing} ${ffid}"
      fi
    done <<< "${fresh_failing}"
    nonclass_failing=$(echo "${nonclass_failing}" | tr -d '[:space:]')
    fresh_list="${fresh_list#,}"
    live_list="${live_list#,}"
    if [[ -z "${nonclass_failing}" && ( -n "${fresh_list}" || -n "${live_list}" ) ]]; then
      warn_summary=""
      [[ -n "${fresh_list}" ]] && warn_summary="freshness-class WARN: ${fresh_list}"
      if [[ -n "${live_list}" ]]; then
        [[ -n "${warn_summary}" ]] && warn_summary="${warn_summary}; "
        warn_summary="${warn_summary}live-service-class WARN: ${live_list}"
      fi
      pass "QA phase 0 (${passes:-unknown} checks; ${warn_summary})"
      [[ -n "${fresh_list}" ]] && log "  WARN: ${fresh_list} freshness-class (time-expiry) — maintenance-due, NOT a regression; enforced in --pre-deploy. See .agent/WORKAROUND-REGISTER.md (Rule 19 gate hygiene)."
      [[ -n "${live_list}" ]] && log "  WARN: ${live_list} live-service-class (external/runtime state) — momentarily down/warming/cold-loading/quota-limited, NOT a regression THIS staged change introduced; enforced in --pre-deploy/--maintenance. See .agent/WORKAROUND-REGISTER.md (Rule 19 gate corollary)."
      return 0
    fi
  fi

  log_failed_qa_rows "$output" 30
  fail "QA phase 0 failed: $(qa_failed_ids "$output")"
  return 1
}

# Pre-deploy only gates
gate_deploy_batch_size() {
  log "Checking deploy batch size..."
  local commit_count
  commit_count=$(git rev-list --count HEAD "^origin/main" 2>/dev/null || echo "0")
  
  if [[ "$commit_count" -ge 3 ]]; then
    pass "Deploy batch size adequate (${commit_count} commits)"
  else
    log "WARN: Only ${commit_count} commits staged (recommend 3-5 before deploy)"
    pass "Deploy batch size (advisory)"
  fi
}

gate_unattended_sudo_readiness() {
  log "Checking unattended sudo readiness..."
  if bash "${SCRIPT_DIR}/check-unattended-sudo-readiness.sh" >/dev/null 2>&1; then
    pass "Unattended sudo readiness valid"
  else
    fail "Unattended sudo readiness failed"
    return 1
  fi
}

gate_env_contract() {
  log "Checking env var contract..."
  local contract="${REPO_ROOT}/config/env-contract.yaml"
  if [[ ! -f "$contract" ]]; then
    log "WARN: config/env-contract.yaml not found — skipping env contract gate"
    pass "Env contract gate (skipped: contract file absent)"
    return 0
  fi
  # Guard: without PyYAML we cannot parse the contract. Do NOT misreport this as a
  # syntax error (the file may be perfectly valid — the parser is simply absent,
  # which can happen transiently across rebuilds). Skip gracefully, matching
  # gate_yaml_syntax. Root fix is provisioning PyYAML in the system python.
  if ! python3 -c "import yaml" 2>/dev/null; then
    log "SKIP: PyYAML not available — env contract var check skipped (file not parsed)"
    pass "Env contract gate (skipped — PyYAML not installed)"
    return 0
  fi
  # Validate contract file is valid YAML
  if ! python3 -c "import yaml; yaml.safe_load(open('$contract'))" 2>/dev/null; then
    fail "Env contract YAML syntax invalid: $contract"
    return 1
  fi
  local changed_files
  changed_files=$(collect_changed_files)
  if [[ -z "$changed_files" ]]; then
    pass "Env contract gate (no changed files)"
    return 0
  fi
  # Collect all canonical and alias names from the contract
  local known_vars
  known_vars=$(python3 - "$contract" <<'PY'
import yaml, sys
data = yaml.safe_load(open(sys.argv[1]))
names = set()
for v in data.get("variables", []):
    names.add(v["canonical"])
    for alias in v.get("aliases", []):
        names.add(alias)
print("\n".join(sorted(names)))
PY
)
  # Check new .py and .sh files for env var names not in contract
  # We only flag os.environ.get("NEW_VAR") patterns and ${NEW_VAR:-} / export NEW_VAR patterns
  local violations=()
  while IFS= read -r f; do
    [[ -f "$f" ]] || continue
    case "$f" in
      *.py|*.sh) ;;
      *) continue ;;
    esac
    # Skip the contract itself, service-endpoints, and governance scripts
    case "$f" in
      config/env-contract.yaml|config/service-endpoints.sh) continue ;;
      scripts/governance/*) continue ;;
    esac
    # Extract candidate var names from the file using an external helper
    local candidates
    candidates=$(python3 "${REPO_ROOT}/scripts/governance/_check_env_contract.py" \
      "$f" "$known_vars" 2>/dev/null || true)
    if [[ -n "$candidates" ]]; then
      while IFS= read -r var; do
        violations+=("$f: unknown env var '$var' (add to config/env-contract.yaml)")
      done <<<"$candidates"
    fi
  done <<<"$changed_files"
  if [[ "${#violations[@]}" -gt 0 ]]; then
    for v in "${violations[@]}"; do
      log "WARN: $v"
    done
    log "WARN: ${#violations[@]} undocumented env var(s) detected in changed files"
    log "WARN: Add them to config/env-contract.yaml or use an existing canonical name"
    # Warn only (not hard fail) during initial rollout period
    pass "Env contract gate (advisory: ${#violations[@]} undocumented vars — add to contract)"
  else
    pass "Env contract gate (all env vars in changed files are documented)"
  fi
}

gate_cross_surface_contract() {
  log "Checking cross-surface docs/dashboard contract..."
  if python3 "${SCRIPT_DIR}/check-cross-surface-contract.py" --mode="${MODE}"; then
    pass "Cross-surface docs/dashboard contract satisfied"
  else
    fail "Cross-surface docs/dashboard contract failed"
    return 1
  fi
}

# Phase 171 — build_llama_payload SSOT compliance
# Detects inline raw payload dicts that bypass build_llama_payload(), risking
# silent enable_thinking omission on Qwen3-35B (thinking tokens fill entire context).
# Excludes: the function definition itself, test fixtures, remote-API callers,
# embedding endpoint (uses /v1/embeddings with a different schema).
gate_llama_payload_ssot() {
  log "Checking build_llama_payload SSOT compliance..."
  local violations
  # Require "messages": (dict key with colon) to avoid false positives on
  # string lists like ["task", "messages", "max_tokens"] in manifest files.
  violations=$(grep -rn \
    '"messages"\s*:' \
    ai-stack/ --include="*.py" \
    | grep -v "build_llama_payload\|#\|test_\|\.pyc\|embeddings\|embed_url\|embed-url\|8081\|remote\|claude\|gemini\|openai\|anthropic\|def \|\"\"\"" \
    | grep '"max_tokens"\|"model"' \
    2>/dev/null || true)
  if [[ -n "$violations" ]]; then
    fail "build_llama_payload SSOT: raw llama.cpp payload found (use build_llama_payload()):"
    printf '%s\n' "$violations" >&2
    return 1
  else
    pass "build_llama_payload SSOT compliant — no raw payload construction"
  fi
}

# Gate: B3-C1 canon-compiler determinism (read-only schema-to-docs/client
# generator). Runs the offline test suite, which proves zero side-effect
# imports, fail-closed validation, and byte-for-byte identical output across
# repeated in-process and fresh-subprocess invocations. Additive-only: does
# not touch any other gate's behavior.
gate_canon_compiler_determinism() {
  skip_unless_staged "Canon-compiler determinism" '^canon/|canon-compile|aq-canon|test-aq-canon-compiler|^(CLAUDE|AGENTS)\.md$|^\.agent/[^/]*\.md$' && return 0
  log "Checking canon-compiler determinism..."
  local test_script="${REPO_ROOT}/scripts/testing/test-aq-canon-compiler.py"
  if [[ ! -f "${test_script}" ]]; then
    pass "Canon-compiler determinism (skipped — test suite absent)"
    return 0
  fi
  if clean_git_env_run python3 "${test_script}" >/dev/null 2>&1; then
    pass "Canon-compiler determinism (offline suite passed)"
  else
    fail "Canon-compiler determinism check failed"
    return 1
  fi
}

# Gate: VF-7 evidence-collector suite (unwrapped evidence recorder — see
# scripts/governance/aq-evidence-collector.py). Runs the offline offline test
# suite, which proves digest hashing/immutability, secret redaction, and
# append-only+flock ledger writes on a temp ledger only — never touches the
# real .agents/events/a2a-events.jsonl. Additive-only, alongside
# gate_canon_compiler_determinism: does not touch any other gate's behavior.
gate_evidence_collector() {
  log "Checking VF-7 evidence-collector suite..."
  local test_script="${REPO_ROOT}/scripts/testing/test-aq-evidence-collector.py"
  if [[ ! -f "${test_script}" ]]; then
    fail "Evidence-collector suite missing (required)"
    return 1
  fi
  if clean_git_env_run python3 "${test_script}" >/dev/null 2>&1; then
    pass "Evidence-collector suite (offline suite passed)"
  else
    fail "Evidence-collector suite failed"
    return 1
  fi
}

# Gate: local-agent harness regression suites (context-assembler, read-file
# gate, re-read/no-action/edit-feedback interventions, write_region,
# tool-call GBNF grammar, llm-cassette record/replay, agent-loop hard
# bounds, local shell sandbox, local-inference L2B, Tier0 gate contract, and
# external-MCP candidate policy). These live under scripts/testing/ as standalone
# `python3 <file>.py` runners (unittest.main() / custom async main() with
# sys.exit(0|1) / pytest.main() self-invocation) — pytest.ini only discovers
# ai-stack/, so none of these were ever exercised by the normal gate before
# this check existed (Codex review finding #10,
# .agent/collaboration/codex-review-local-agent-batch-20260821.md). Run each
# standalone (its own asyncio.run(), no pytest-asyncio plugin dependency) so
# a regression in any one of them fails tier0 the same way gate_evidence_collector
# and gate_canon_compiler_determinism already do. Additive-only: does not
# touch any other gate's behavior.
gate_agent_harness_regression_suites() {
  log "Checking local-agent harness regression suites..."
  local suite_dir="${REPO_ROOT}/scripts/testing"
  # A missing suite is a coverage regression, not an optional capability. Keep this
  # manifest explicit so adding a local-agent safeguard requires adding it here too.
  # Each suite has an independent cap: one hung regression must not turn tier0 into
  # an unbounded wait or hide which suite stalled.
  local suite_timeout_seconds="${TIER0_SUITE_TIMEOUT_SECONDS:-180}"
  # Doc/receipt-only staged changes cannot regress these code suites; CI (manifest-tests tests-* groups) runs
  # every one of them on every PR. TIER0_STAGED_NONCODE_ONLY is computed once at start-up.
  if [[ "${TIER0_STAGED_NONCODE_ONLY:-0}" == "1" ]]; then
    skip "Harness regression suites not run: only doc/receipt paths staged (CI manifest-tests owns them)"
    return 0
  fi
  local suites=(
    "test-context-assembler.py"
    "test-read-file-gate.py"
    "test-reread-intervention.py"
    "test-noaction-intervention.py"
    "test-edit-feedback.py"
    "test-write-region.py"
    "test-tool-call-grammar.py"
    "test-llm-cassette.py"
    "test-agent-loop-bounds.py"
    "test-local-shell-sandbox.py"
    "test-local-inference-l2b.py"
    "test-local-model-promotion-contract.py"
    "test-local-agent-capability-reachability.py"
    "test-local-skill-projection.py"
    "test-llama-apparmor-contract.py"
    "test-commit-review-disposition-hook.py"
    "test-tier0-agent-harness-regression-gate.py"
    "test-enabled-external-mcp-candidates.py"
  )
  local any_failed=0
  local suite test_script output_file status
  if [[ ${#suites[@]} -eq 0 ]]; then
    fail "Harness regression suite manifest is empty"
    return 1
  fi
  for suite in "${suites[@]}"; do
    test_script="${suite_dir}/${suite}"
    if [[ ! -f "${test_script}" ]]; then
      fail "Harness regression suite missing (required): ${suite}"
      any_failed=1
      continue
    fi
    output_file="$(mktemp)"
    if AQ_TEST_FORCE_STUB=1 clean_git_env_run timeout "${suite_timeout_seconds}s" python3 "${test_script}" >"${output_file}" 2>&1; then
      pass "Harness regression suite: ${suite}"
    else
      status=$?
      if [[ ${status} -eq 124 ]]; then
        fail "Harness regression suite timed out after ${suite_timeout_seconds}s: ${suite}"
      else
        fail "Harness regression suite failed (exit ${status}): ${suite}"
      fi
      log "Harness regression diagnostics for ${suite} (last 40 lines):"
      tail -40 "${output_file}" >&2 || true
      any_failed=1
    fi
    unlink "${output_file}" || true
  done
  [[ ${any_failed} -eq 0 ]]
}

TIER0_STAGED_NONCODE_ONLY=0
export TIER0_CI="${CI_MODE}"
if [[ "${MODE}" == "--pre-commit" && "${CI_MODE}" != "1" ]]; then
  _staged_all="$(git diff --cached --name-only --diff-filter=ACMRD 2>/dev/null || true)"
  _staged_exec="$(git diff --cached --raw --diff-filter=ACMRD 2>/dev/null | awk '$1 ~ /^:100755$/ || $2 == "100755" { print $NF }' || true)"
  if [[ -n "${_staged_all}" ]] \
    && ! grep -qvE '^(docs/|\.agent/|\.agents/|[^/]+\.md$)' <<<"${_staged_all}" \
    && ! grep -qE '\.(py|sh|nix|yml|yaml)$|(^|/)scripts/' <<<"${_staged_all}" \
    && [[ -z "${_staged_exec}" ]]; then
    TIER0_STAGED_NONCODE_ONLY=1
  fi
fi
export TIER0_STAGED_NONCODE_ONLY

# True (and logs a SKIP) when a --pre-commit run has no staged path matching REGEX, so a gate that only reads
# those paths is not re-run for unrelated commits. Always false for --ci/--pre-deploy/--maintenance.
skip_unless_staged() {
  local name="$1" regex="$2"
  [[ "${MODE}" == "--pre-commit" && "${CI_MODE}" != "1" ]] || return 1
  if grep -qE "${regex}" < <(git diff --cached --name-only --diff-filter=ACMRD 2>/dev/null); then
    return 1
  fi
  skip "${name} not run: nothing it reads is staged (runs in --ci/--pre-deploy/--maintenance and CI)"
  return 0
}

run_timed() {
  local started="$SECONDS"
  "$@" || true
  log "timing: $1 $((SECONDS - started))s"
}

log "=== Tier 0 Validation Gate ==="
log "Mode: ${MODE}"
log ""

[[ $TAP_MODE -eq 1 ]] && printf 'TAP version 14\n'

# Always-run gates
run_timed gate_python_syntax
run_timed gate_python_types
run_timed gate_bash_syntax
run_timed gate_nix_syntax
run_timed gate_json_syntax
run_timed gate_aqos_install_plan_schema
run_timed gate_aqos_ai_fit_policy
run_timed gate_aqos_module_catalog
run_timed gate_aqos_install_resolver
run_timed gate_aqos_mysystem_fieldset
run_timed gate_aqos_install_execution_verifier
run_timed gate_aqos_golden_profile
run_timed gate_yaml_syntax
run_timed gate_toml_syntax
run_timed gate_js_syntax
run_timed gate_ts_syntax
run_timed gate_sql_syntax
run_timed gate_repo_structure
run_timed gate_script_headers
run_timed gate_config_dir_lint
run_timed gate_focused_ci_checks
run_timed gate_roadmap_verification
run_timed gate_qa_phase0
run_timed gate_env_contract
run_timed gate_cross_surface_contract
run_timed gate_llama_payload_ssot
run_timed gate_canon_compiler_determinism
run_timed gate_evidence_collector
run_timed gate_agent_harness_regression_suites

# Pre-deploy gates
if [[ "$MODE" == "--pre-deploy" ]]; then
  gate_deploy_batch_size || true
  gate_unattended_sudo_readiness || true
fi

# tier0.d/ extension checks — drop executable scripts here to add new gates
# without editing this file. Each script receives MODE as $1 and must exit 0
# (pass) or exit 1 (fail). stdout line prefix "[tier0.d/<name>]" is recommended.
TIER0D="${SCRIPT_DIR}/tier0.d"
if [[ -d "$TIER0D" ]]; then
  shopt -s nullglob
  for ext_check in "${TIER0D}"/*.sh "${TIER0D}"/*.py; do
    check_name="$(basename "$ext_check")"
    check_name="${check_name%.*}"
    ext_runner=bash
    [[ "$ext_check" == *.py ]] && ext_runner=python3
    log "Running tier0.d extension: ${check_name}..."
    if "$ext_runner" "$ext_check" "${MODE}" 2>&1; then
      pass "tier0.d/${check_name}"
    else
      fail "tier0.d/${check_name}"
    fi
  done
  shopt -u nullglob
fi

log ""
log "=== Summary ==="
log "Passed: ${pass_count}"
log "Failed: ${fail_count}"

# Emit TAP plan line now that we know the total count
if [[ $TAP_MODE -eq 1 ]]; then
  printf '1..%d\n' "$tap_index"
fi

# Emit machine-readable JSON results if TIER0_TAP_JSON is set
if [[ -n "$TAP_JSON_FILE" ]]; then
  python3 - "$TAP_JSON_FILE" "${_tap_results[@]+"${_tap_results[@]}"}" <<'PY'
import json, sys, datetime
out_file = sys.argv[1]
entries = sys.argv[2:]
results = []
for e in entries:
    parts = e.split(":", 2)
    if len(parts) == 3:
        status, idx, desc = parts
        results.append({"index": int(idx), "status": status, "description": desc})
data = {
    "generated_at": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
    "total": len(results),
    "passed": sum(1 for r in results if r["status"] == "ok"),
    "failed": sum(1 for r in results if r["status"] == "not_ok"),
    "skipped": sum(1 for r in results if r["status"] == "skip"),
    "checks": results,
}
with open(out_file, "w") as f:
    json.dump(data, f, indent=2)
print(f"[tier0] JSON results written to {out_file}")
PY
fi

if [[ ${fail_count} -gt 0 ]]; then
  log ""
  log "BLOCKED: ${fail_count} validation gate(s) failed"
  log "Do NOT commit or deploy until all gates pass"
  exit 1
fi

log ""
log "OK: All Tier 0 gates passed"
exit 0
