#!/usr/bin/env bash
# tier0 log_failed_qa_rows prints each failed check's reason from aq-qa's progress
# JSONL, even when the rendered table row truncates the description.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
log() { printf '[tier0] %s\n' "$*"; }
eval "$(sed -n '/^log_failed_qa_rows() {/,/^}/p;/^qa_failed_ids() {/,/^}/p' "$ROOT/scripts/governance/tier0-validation-gate.sh")"
cat > "$TMP/p.jsonl" <<'J'
{"state":"running","check_id":"0.10.48","detail":null}
{"state":"fail","check_id":"0.10.48","detail":"fixture timed out after 90s"}
{"state":"fail","check_id":"0.2.1:aidb","detail":"port 8002 not bound"}
{"state":"pass","check_id":"0.10.49","detail":null}
J
rows=$'  │       │ 0.10.48                      │ delegation worktree          │   ✗    │\n  │ L2    │ 0.2.1:aidb                   │ port 8002 (aidb) bound       │   ✗    │'
out="$(REPO_ROOT="$TMP" AQ_QA_PROGRESS_JSONL="$TMP/p.jsonl" log_failed_qa_rows "$rows" 30)"
grep -q "↳ fixture timed out after 90s" <<< "$out" || { echo "FAIL: 0.10.48 detail missing"; echo "$out"; exit 1; }
grep -q "↳ port 8002 not bound" <<< "$out" || { echo "FAIL: 0.2.1:aidb detail missing"; echo "$out"; exit 1; }
out2="$(REPO_ROOT="$TMP" AQ_QA_PROGRESS_JSONL="$TMP/missing.jsonl" log_failed_qa_rows "$rows" 30)"
grep -q "0.10.48" <<< "$out2" && ! grep -q "↳" <<< "$out2" || { echo "FAIL: missing progress file must still print rows"; exit 1; }
ids="$(qa_failed_ids "$rows")"
[[ "$ids" == "0.10.48,0.2.1:aidb" ]] || { echo "FAIL: failing ids must be named for the FAIL line, got '$ids'"; exit 1; }
ids2="$(qa_failed_ids $'FAIL 0.10.71 aq-baseline (verify fail)\n3 passed')"
[[ "$ids2" == "0.10.71" ]] || { echo "FAIL: machine-mode FAIL rows must be named, got '$ids2'"; exit 1; }
# Only the id column counts: decimals/versions/IPs in descriptions are not check ids.
ids3="$(qa_failed_ids $'  │ L5    │ 0.10.71                      │ aq-baseline [age 1.25d, v3.4.5, 127.0.0.1] │   ✗    │\nFAIL 0.1.3:ai-mcp-integrity-check.timer took 2.15s')"
[[ "$ids3" == "0.10.71,0.1.3:ai-mcp-integrity-check.timer" ]] || { echo "FAIL: only id-column tokens may be named, got '$ids3'"; exit 1; }
# >30 live-service failures must not truncate a layer-5 regression off the 30 cap.
many=""; for i in $(seq 1 35); do many+="  │ L2    │ 0.2.1:svc$i │ port bound │   ✗    │"$'\n'; done
many+="  │ L5    │ 0.10.71                      │ aq-baseline │   ✗    │"
ids4="$(qa_failed_ids "$many")"
[[ "$ids4" == 0.10.71,* ]] && [[ "$(tr ',' '\n' <<< "$ids4" | wc -l)" -eq 30 ]] || { echo "FAIL: non-live failures must come first within the 30 cap, got '$ids4'"; exit 1; }
grep -qE 'fail "QA phase 0 failed: \$\(qa_failed_ids' "$ROOT/scripts/governance/tier0-validation-gate.sh" || { echo "FAIL: phase-0 failure must carry ids"; exit 1; }
echo "PASS: tier0 failed QA rows carry their reason from progress JSONL"
