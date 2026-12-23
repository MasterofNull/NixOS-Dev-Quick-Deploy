#!/usr/bin/env bash
# Execute bounded post-deploy convergence tasks and emit telemetry snapshots.
set -euo pipefail

REPO_ROOT="${POST_DEPLOY_REPO_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
DATA_DIR="${POST_DEPLOY_DATA_DIR:-/var/lib/ai-stack}"
HYBRID_URL="${HYBRID_URL:-http://127.0.0.1:8003}"
NPM_OUT_DIR="${POST_DEPLOY_NPM_OUT_DIR:-${DATA_DIR}/security/npm}"
AQ_REPORT_OUT="${POST_DEPLOY_AQ_REPORT_OUT:-${DATA_DIR}/hybrid/telemetry/latest-aq-report.json}"
CONVERGE_SUMMARY_OUT="${POST_DEPLOY_SUMMARY_OUT:-${DATA_DIR}/hybrid/telemetry/post-deploy-converge-latest.json}"
AI_TOOLING_SNAPSHOT_OUT="${POST_DEPLOY_AI_TOOLING_SNAPSHOT_OUT:-${DATA_DIR}/hybrid/telemetry/ai-tooling-prime-latest.json}"
HINT_FEEDBACK_SYNC_OUT="${POST_DEPLOY_HINT_FEEDBACK_SYNC_OUT:-${DATA_DIR}/hybrid/telemetry/hint-feedback-sync-latest.json}"
AUTO_REMEDIATE_SUMMARY_OUT="${POST_DEPLOY_AUTO_REMEDIATE_OUT:-${DATA_DIR}/hybrid/telemetry/aq-auto-remediation-latest.json}"
LEARNING_PROCESS_OUT="${POST_DEPLOY_LEARNING_PROCESS_OUT:-${DATA_DIR}/hybrid/telemetry/learning-process-latest.json}"
LEARNING_EXPORT_OUT="${POST_DEPLOY_LEARNING_EXPORT_OUT:-${DATA_DIR}/hybrid/telemetry/learning-export-latest.json}"
AQ_QA_PHASE0_OUT="${POST_DEPLOY_AQ_QA_PHASE0_OUT:-${DATA_DIR}/hybrid/telemetry/aq-qa-phase0-latest.json}"
FOCUSED_CI_OUT="${POST_DEPLOY_FOCUSED_CI_OUT:-${DATA_DIR}/hybrid/telemetry/latest-focused-ci.json}"
AGENT_INSTRUCTIONS_IMPORT_OUT="${POST_DEPLOY_AGENT_INSTRUCTIONS_IMPORT_OUT:-${DATA_DIR}/hybrid/telemetry/agent-instructions-import-latest.txt}"
RAG_PREWARM_OUT="${POST_DEPLOY_RAG_PREWARM_OUT:-${DATA_DIR}/hybrid/telemetry/rag-prewarm-latest.json}"
HINT_FEEDBACK_LOG_PATH="${HINT_FEEDBACK_LOG_PATH:-/var/log/nixos-ai-stack/hint-feedback.jsonl}"
HYBRID_API_KEY_FILE="${HYBRID_API_KEY_FILE:-}"
AUTO_REMEDIATE_ENABLE="${POST_DEPLOY_AUTO_REMEDIATE_ENABLE:-true}"
INTENT_BOUNDED_ENABLE="${POST_DEPLOY_INTENT_BOUNDED_ENABLE:-true}"
INTENT_BOUNDED_TARGET_COVERAGE_PCT="${POST_DEPLOY_INTENT_BOUNDED_TARGET_COVERAGE_PCT:-65}"
INTENT_BOUNDED_RUNS_PER_PASS="${POST_DEPLOY_INTENT_BOUNDED_RUNS_PER_PASS:-8}"
INTENT_BOUNDED_MAX_TOTAL_RUNS="${POST_DEPLOY_INTENT_BOUNDED_MAX_TOTAL_RUNS:-24}"
INTENT_BOUNDED_MAX_PASSES="${POST_DEPLOY_INTENT_BOUNDED_MAX_PASSES:-4}"
INTENT_BOUNDED_SLEEP_SECONDS="${POST_DEPLOY_INTENT_BOUNDED_SLEEP_SECONDS:-2}"
INTENT_BOUNDED_TIMEOUT_SECONDS="${POST_DEPLOY_INTENT_BOUNDED_TIMEOUT_SECONDS:-180}"
HINT_BOUNDED_ENABLE="${POST_DEPLOY_HINT_BOUNDED_ENABLE:-true}"
HINT_BOUNDED_TARGET_ADOPTION_PCT="${POST_DEPLOY_HINT_BOUNDED_TARGET_ADOPTION_PCT:-70}"
HINT_BOUNDED_RUNS_PER_PASS="${POST_DEPLOY_HINT_BOUNDED_RUNS_PER_PASS:-3}"
HINT_BOUNDED_MAX_TOTAL_RUNS="${POST_DEPLOY_HINT_BOUNDED_MAX_TOTAL_RUNS:-9}"
HINT_BOUNDED_MAX_PASSES="${POST_DEPLOY_HINT_BOUNDED_MAX_PASSES:-5}"
HINT_BOUNDED_POLL_MAX_SECONDS="${POST_DEPLOY_HINT_BOUNDED_POLL_MAX_SECONDS:-90}"
HINT_BOUNDED_SLEEP_SECONDS="${POST_DEPLOY_HINT_BOUNDED_SLEEP_SECONDS:-2}"
HINT_BOUNDED_TIMEOUT_SECONDS="${POST_DEPLOY_HINT_BOUNDED_TIMEOUT_SECONDS:-420}"
HINT_BOUNDED_WORKSPACE="${POST_DEPLOY_HINT_BOUNDED_WORKSPACE:-${DATA_DIR}/hybrid/remediation}"
HINT_BOUNDED_FILE="${POST_DEPLOY_HINT_BOUNDED_FILE:-hint-remediation/notes.md}"
HYBRID_HEALTH_RETRIES="${POST_DEPLOY_HYBRID_HEALTH_RETRIES:-12}"
HYBRID_HEALTH_RETRY_SECONDS="${POST_DEPLOY_HYBRID_HEALTH_RETRY_SECONDS:-5}"
ROUTING_SEED_TIMEOUT_SECONDS="${POST_DEPLOY_ROUTING_SEED_TIMEOUT_SECONDS:-120}"
QDRANT_REBUILD_TIMEOUT_SECONDS="${POST_DEPLOY_QDRANT_REBUILD_TIMEOUT_SECONDS:-900}"
QDRANT_REBUILD_MODE="${POST_DEPLOY_QDRANT_REBUILD_MODE:-auto}" # auto|always|never
AQ_REPORT_TIMEOUT_SECONDS="${POST_DEPLOY_AQ_REPORT_TIMEOUT_SECONDS:-120}"
# Every aq-report call otherwise nests a full `aq-qa 0` (~75s, ~1GB RSS); converge
# refreshes the report 3x plus bounded-script calls, which blew step timeouts and
# MemoryMax. Exported so the bounded remediation children inherit it.
export AQ_REPORT_CONTINUE_EDITOR_MAX_AGE_SECONDS="${AQ_REPORT_CONTINUE_EDITOR_MAX_AGE_SECONDS:-1800}"
BASH_TIMEOUT_BIN="${POST_DEPLOY_TIMEOUT_BIN:-timeout}"
BASH_BIN="${POST_DEPLOY_BASH_BIN:-bash}"
PYTHON_BIN="${POST_DEPLOY_PYTHON_BIN:-python3}"

log() {
  printf '[post-deploy-converge] %s\n' "$*"
}

run_step() {
  local name="$1"
  shift
  local rc=0
  "$@" || rc=$?
  if (( rc == 0 )); then
    log "step=${name} status=ok"
    STEP_RESULTS+=("${name}:ok")
    return 0
  fi
  # rc 124 = run_with_timeout expiry
  log "step=${name} status=warn rc=${rc}"
  STEP_RESULTS+=("${name}:warn")
  return 1
}

run_with_timeout() {
  local timeout_secs="$1"
  shift
  if command -v "${BASH_TIMEOUT_BIN}" >/dev/null 2>&1 && [[ "${timeout_secs}" =~ ^[0-9]+$ ]] && (( timeout_secs > 0 )); then
    # --kill-after: a step that ignores SIGTERM must not outlive its budget.
    "${BASH_TIMEOUT_BIN}" --kill-after=15s "${timeout_secs}" "$@"
  else
    "$@"
  fi
}

refresh_aq_report_snapshot() {
  run_with_timeout "${AQ_REPORT_TIMEOUT_SECONDS}" \
    "${PYTHON_BIN}" "${REPO_ROOT}/scripts/ai/aq-report" --since=7d --format=json > "${AQ_REPORT_OUT}.tmp" \
    && mv -f "${AQ_REPORT_OUT}.tmp" "${AQ_REPORT_OUT}"
}

probe_hints_feedback_endpoint() {
  local endpoint="${HYBRID_URL%/}/hints/feedback"
  local payload response curl_args=()
  payload='{"hint_id":"health_probe_hint_feedback","helpful":true,"score":0.1,"comment":"post_deploy_probe","agent":"post-deploy-converge","task_id":"post-deploy-probe"}'
  curl_args=(--fail --silent --show-error --max-time 6 --connect-timeout 3 -H "Content-Type: application/json")
  if [[ -n "${HYBRID_API_KEY_FILE}" && -r "${HYBRID_API_KEY_FILE}" ]]; then
    local key
    key="$(tr -d '\r\n' < "${HYBRID_API_KEY_FILE}")"
    if [[ -n "${key}" ]]; then
      curl_args+=(-H "X-API-Key: ${key}")
    fi
  fi
  response="$(curl "${curl_args[@]}" -X POST "${endpoint}" -d "${payload}")"
  printf '%s' "${response}" | jq -e '.status == "recorded"' >/dev/null
}

run_hybrid_post_json() {
  local endpoint="$1"
  local payload="$2"
  local output_path="$3"
  local curl_args=()
  curl_args=(--fail --silent --show-error --max-time 20 --connect-timeout 3 -H "Content-Type: application/json")
  if [[ -n "${HYBRID_API_KEY_FILE}" && -r "${HYBRID_API_KEY_FILE}" ]]; then
    local key
    key="$(tr -d '\r\n' < "${HYBRID_API_KEY_FILE}")"
    if [[ -n "${key}" ]]; then
      curl_args+=(-H "X-API-Key: ${key}")
    fi
  fi
  curl "${curl_args[@]}" -X POST "${HYBRID_URL%/}${endpoint}" -d "${payload}" | tee "${output_path}" >/dev/null
}

run_learning_process() {
  run_hybrid_post_json "/learning/process" '{}' "${LEARNING_PROCESS_OUT}"
}

run_learning_export() {
  run_hybrid_post_json "/learning/export" '{}' "${LEARNING_EXPORT_OUT}"
}

run_phase0_qa() {
  [[ -x "${REPO_ROOT}/scripts/ai/aq-qa" ]] || return 0
  # The unit sees the repo read-only and has no user namespaces, the same class as the dashboard
  # unit: host-only probes report as explicit skips; authoritative run is `aq-qa 0` from the owner shell.
  AQ_QA_DASHBOARD_SAFE=1 run_with_timeout "${AQ_REPORT_TIMEOUT_SECONDS}" \
    "${BASH_BIN}" "${REPO_ROOT}/scripts/ai/aq-qa" 0 --json > "${AQ_QA_PHASE0_OUT}"
}

run_focused_ci() {
  local ci_gate="${REPO_ROOT}/scripts/governance/run-focused-ci-checks.sh"
  [[ -x "${ci_gate}" ]] || return 0
  local _out="${FOCUSED_CI_OUT}"
  if [[ ! -w "${_out}" ]]; then
    # Primary telemetry path not yet writable (pre-nixos-rebuild); use home cache.
    _out="${HOME}/.cache/nixos-ai-stack/latest-focused-ci.json"
    mkdir -p "$(dirname "${_out}")"
  fi
  run_with_timeout "${AQ_REPORT_TIMEOUT_SECONDS}" \
    env FOCUSED_CI_JSON="${_out}" "${BASH_BIN}" "${ci_gate}" --pre-commit
}

run_agent_instructions_import() {
  [[ -x "${REPO_ROOT}/scripts/data/import-agent-instructions.sh" ]] || return 0
  run_with_timeout "${AQ_REPORT_TIMEOUT_SECONDS}" \
    "${BASH_BIN}" "${REPO_ROOT}/scripts/data/import-agent-instructions.sh" > "${AGENT_INSTRUCTIONS_IMPORT_OUT}"
}

declare -a STEP_RESULTS=()
START_TS="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"

mkdir -p "${NPM_OUT_DIR}" "$(dirname "${AQ_REPORT_OUT}")"
mkdir -p "$(dirname "${CONVERGE_SUMMARY_OUT}")"
mkdir -p "$(dirname "${AI_TOOLING_SNAPSHOT_OUT}")"
mkdir -p "$(dirname "${HINT_FEEDBACK_SYNC_OUT}")"
mkdir -p "$(dirname "${AUTO_REMEDIATE_SUMMARY_OUT}")"
mkdir -p "$(dirname "${LEARNING_PROCESS_OUT}")"
mkdir -p "$(dirname "${LEARNING_EXPORT_OUT}")"
mkdir -p "$(dirname "${AQ_QA_PHASE0_OUT}")"
mkdir -p "$(dirname "${AGENT_INSTRUCTIONS_IMPORT_OUT}")"
mkdir -p "$(dirname "${RAG_PREWARM_OUT}")"

if [[ -x "${REPO_ROOT}/scripts/data/seed-routing-traffic.sh" ]]; then
  ready=false
  for ((i=1; i<=HYBRID_HEALTH_RETRIES; i++)); do
    if curl -fsS --max-time 5 --connect-timeout 3 "${HYBRID_URL%/}/health" >/dev/null 2>&1; then
      ready=true
      break
    fi
    sleep "${HYBRID_HEALTH_RETRY_SECONDS}"
  done
  if [[ "${ready}" == true ]]; then
    run_step "routing_seed" run_with_timeout "${ROUTING_SEED_TIMEOUT_SECONDS}" \
      "${BASH_BIN}" "${REPO_ROOT}/scripts/data/seed-routing-traffic.sh" || true
  else
    log "Hybrid health unavailable after retries; skipping routing seed."
    STEP_RESULTS+=("routing_seed:skip")
  fi
fi

if [[ -x "${REPO_ROOT}/scripts/data/seed-tool-audit-traffic.sh" ]]; then
  run_step "tool_audit_seed" run_with_timeout "${ROUTING_SEED_TIMEOUT_SECONDS}" \
    "${BASH_BIN}" "${REPO_ROOT}/scripts/data/seed-tool-audit-traffic.sh" || true
fi

if [[ -x "${REPO_ROOT}/scripts/security/npm-security-monitor.sh" ]]; then
  run_step "npm_security_report" env NPM_SECURITY_RESPONSE_MODE=report \
    "${BASH_BIN}" "${REPO_ROOT}/scripts/security/npm-security-monitor.sh" \
      --repo-root "${REPO_ROOT}" \
      --output-dir "${NPM_OUT_DIR}" || true
fi

if [[ -x "${REPO_ROOT}/scripts/data/rebuild-qdrant-collections.sh" ]]; then
  case "${QDRANT_REBUILD_MODE}" in
    never)
      log "Skipping full Qdrant rebuild (POST_DEPLOY_QDRANT_REBUILD_MODE=never)"
      STEP_RESULTS+=("qdrant_rebuild:skip")
      ;;
    always)
      run_step "qdrant_rebuild" run_with_timeout "${QDRANT_REBUILD_TIMEOUT_SECONDS}" \
        "${BASH_BIN}" "${REPO_ROOT}/scripts/data/rebuild-qdrant-collections.sh" || true
      ;;
    auto|*)
      # Auto mode: keep deploy-convergence fast by default.
      # Full collection rebuild remains available via mode=always.
      log "Skipping full Qdrant rebuild in auto mode (set POST_DEPLOY_QDRANT_REBUILD_MODE=always to force)."
      STEP_RESULTS+=("qdrant_rebuild:skip")
      ;;
  esac
fi

if [[ -x "${REPO_ROOT}/scripts/data/sync-hint-feedback-db.py" ]]; then
  run_step "hint_feedback_sync" run_with_timeout "${AQ_REPORT_TIMEOUT_SECONDS}" \
    "${PYTHON_BIN}" "${REPO_ROOT}/scripts/data/sync-hint-feedback-db.py" \
      --feedback-log "${HINT_FEEDBACK_LOG_PATH}" \
      --summary-out "${HINT_FEEDBACK_SYNC_OUT}" || true
fi

if curl -fsS --max-time 5 --connect-timeout 3 "${HYBRID_URL%/}/health" >/dev/null 2>&1; then
  run_step "learning_process" run_learning_process || true
  run_step "learning_export" run_learning_export || true
fi

if [[ -x "${REPO_ROOT}/scripts/ai/aq-report" ]]; then
  run_step "aq_report_refresh" refresh_aq_report_snapshot || true
fi

if [[ -x "${REPO_ROOT}/scripts/ai/aq-rag-prewarm" && -f "${AQ_REPORT_OUT}" ]]; then
  run_step "rag_targeted_prewarm" run_with_timeout "${AQ_REPORT_TIMEOUT_SECONDS}" \
    "${BASH_BIN}" "${REPO_ROOT}/scripts/ai/aq-rag-prewarm" \
      --from-report "${AQ_REPORT_OUT}" \
      --max-prompts 2 \
      --json > "${RAG_PREWARM_OUT}" || true
  run_step "aq_report_refresh_post_prewarm" refresh_aq_report_snapshot || true
fi

if [[ -x "${REPO_ROOT}/scripts/data/import-agent-instructions.sh" ]]; then
  run_step "agent_instructions_import" run_agent_instructions_import || true
fi

if [[ -x "${REPO_ROOT}/scripts/automation/prime-ai-tooling-defaults.sh" ]]; then
  run_step "ai_tooling_prime" \
    env POST_DEPLOY_AI_TOOLING_SNAPSHOT_OUT="${AI_TOOLING_SNAPSHOT_OUT}" \
      "${BASH_BIN}" "${REPO_ROOT}/scripts/automation/prime-ai-tooling-defaults.sh" || true
fi

if [[ -x "${REPO_ROOT}/scripts/ai/aq-auto-remediate.py" ]]; then
  if [[ "${AUTO_REMEDIATE_ENABLE,,}" == "true" || "${AUTO_REMEDIATE_ENABLE}" == "1" ]]; then
    run_step "aq_auto_remediation" run_with_timeout "${AQ_REPORT_TIMEOUT_SECONDS}" \
      "${PYTHON_BIN}" "${REPO_ROOT}/scripts/ai/aq-auto-remediate.py" \
        --report-json "${AQ_REPORT_OUT}" \
        --summary-out "${AUTO_REMEDIATE_SUMMARY_OUT}" || true
  else
    log "Skipping aq auto-remediation (POST_DEPLOY_AUTO_REMEDIATE_ENABLE=${AUTO_REMEDIATE_ENABLE})"
    STEP_RESULTS+=("aq_auto_remediation:skip")
  fi
fi

if [[ -x "${REPO_ROOT}/scripts/automation/run-intent-remediation-bounded.sh" ]]; then
  if [[ "${INTENT_BOUNDED_ENABLE,,}" == "true" || "${INTENT_BOUNDED_ENABLE}" == "1" ]]; then
    run_step "intent_remediation_bounded" run_with_timeout "${INTENT_BOUNDED_TIMEOUT_SECONDS}" \
      env \
        INTENT_REMEDIATION_TARGET_COVERAGE_PCT="${INTENT_BOUNDED_TARGET_COVERAGE_PCT}" \
        INTENT_REMEDIATION_RUNS_PER_PASS="${INTENT_BOUNDED_RUNS_PER_PASS}" \
        INTENT_REMEDIATION_MAX_TOTAL_RUNS="${INTENT_BOUNDED_MAX_TOTAL_RUNS}" \
        INTENT_REMEDIATION_MAX_PASSES="${INTENT_BOUNDED_MAX_PASSES}" \
        INTENT_REMEDIATION_SLEEP_SECONDS="${INTENT_BOUNDED_SLEEP_SECONDS}" \
        INTENT_REMEDIATION_REPORT_JSON="${AQ_REPORT_OUT}" \
        "${BASH_BIN}" "${REPO_ROOT}/scripts/automation/run-intent-remediation-bounded.sh" || true
  else
    log "Skipping bounded intent remediation (POST_DEPLOY_INTENT_BOUNDED_ENABLE=${INTENT_BOUNDED_ENABLE})"
    STEP_RESULTS+=("intent_remediation_bounded:skip")
  fi
fi

if [[ -x "${REPO_ROOT}/scripts/automation/run-hint-adoption-remediation-bounded.sh" ]]; then
  if [[ "${HINT_BOUNDED_ENABLE,,}" == "true" || "${HINT_BOUNDED_ENABLE}" == "1" ]]; then
    run_step "hint_adoption_remediation_bounded" run_with_timeout "${HINT_BOUNDED_TIMEOUT_SECONDS}" \
      env \
        HINT_REMEDIATION_TARGET_ADOPTION_PCT="${HINT_BOUNDED_TARGET_ADOPTION_PCT}" \
        HINT_REMEDIATION_RUNS_PER_PASS="${HINT_BOUNDED_RUNS_PER_PASS}" \
        HINT_REMEDIATION_MAX_TOTAL_RUNS="${HINT_BOUNDED_MAX_TOTAL_RUNS}" \
        HINT_REMEDIATION_MAX_PASSES="${HINT_BOUNDED_MAX_PASSES}" \
        HINT_REMEDIATION_POLL_MAX_SECONDS="${HINT_BOUNDED_POLL_MAX_SECONDS}" \
        HINT_REMEDIATION_SLEEP_SECONDS="${HINT_BOUNDED_SLEEP_SECONDS}" \
        HINT_REMEDIATION_WORKSPACE="${HINT_BOUNDED_WORKSPACE}" \
        HINT_REMEDIATION_FILE="${HINT_BOUNDED_FILE}" \
        "${BASH_BIN}" "${REPO_ROOT}/scripts/automation/run-hint-adoption-remediation-bounded.sh" || true
  else
    log "Skipping bounded hint remediation (POST_DEPLOY_HINT_BOUNDED_ENABLE=${HINT_BOUNDED_ENABLE})"
    STEP_RESULTS+=("hint_adoption_remediation_bounded:skip")
  fi
fi

if [[ -x "${REPO_ROOT}/scripts/ai/aq-report" ]]; then
  run_step "aq_report_refresh_post_bounded" refresh_aq_report_snapshot || true
fi

if [[ -x "${REPO_ROOT}/scripts/testing/check-aq-report-runtime-sections.sh" ]]; then
  run_step "aq_report_runtime_sections" \
    "${BASH_BIN}" "${REPO_ROOT}/scripts/testing/check-aq-report-runtime-sections.sh" || true
fi

if [[ -x "${REPO_ROOT}/scripts/ai/aq-qa" ]]; then
  run_step "aq_qa_phase0" run_phase0_qa || true
fi

run_step "focused_ci_artifact" run_focused_ci || true

run_step "hints_feedback_endpoint_probe" probe_hints_feedback_endpoint || true

# Kill processes a step leaked into this unit's cgroup (e.g. bwrap sandboxes
# orphaned by a nested timeout). They ignore SIGTERM, so without this systemd
# waits TimeoutStopSec after the script exits and marks the run Result=timeout.
# Only runs inside the converge unit's own cgroup, never an interactive session.
reap_leaked_cgroup_procs() {
  local cg cg_dir pid leaked=0
  local -a pids=()
  [[ -n "${INVOCATION_ID:-}" ]] || return 0
  cg="$(sed -n 's/^0:://p' /proc/self/cgroup 2>/dev/null || true)"
  [[ "${cg}" == */ai-post-deploy-converge.service ]] || return 0
  cg_dir="/sys/fs/cgroup${cg}"
  [[ -r "${cg_dir}/cgroup.procs" ]] || return 0
  # mapfile is a builtin: the snapshot contains no helper process of our own.
  mapfile -t pids < "${cg_dir}/cgroup.procs" || return 0
  for pid in "${pids[@]}"; do
    [[ -n "${pid}" && "${pid}" != "$$" && "${pid}" != "${BASHPID}" ]] || continue
    if kill -KILL "${pid}" 2>/dev/null; then
      log "leaked_proc pid=${pid}"
      leaked=$((leaked + 1))
    fi
  done
  log "cgroup_reap leaked=${leaked}"
  (( leaked == 0 ))
}
run_step "cgroup_reap_leaked" reap_leaked_cgroup_procs || true

END_TS="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
{
  printf '{\n'
  printf '  "started_at": "%s",\n' "${START_TS}"
  printf '  "finished_at": "%s",\n' "${END_TS}"
  printf '  "steps": [\n'
  for idx in "${!STEP_RESULTS[@]}"; do
    step="${STEP_RESULTS[$idx]%:*}"
    status="${STEP_RESULTS[$idx]#*:}"
    comma=","
    if [[ "${idx}" -eq "$(( ${#STEP_RESULTS[@]} - 1 ))" ]]; then
      comma=""
    fi
    printf '    {"step":"%s","status":"%s"}%s\n' "${step}" "${status}" "${comma}"
  done
  printf '  ]\n'
  printf '}\n'
} > "${CONVERGE_SUMMARY_OUT}" || true

log "Convergence pass complete."
