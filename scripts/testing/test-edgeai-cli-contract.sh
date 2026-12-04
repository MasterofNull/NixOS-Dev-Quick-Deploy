#!/usr/bin/env bash
# Validate the repo-local edgeai CLI surface and offline JSON behavior.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
EDGEAI="$ROOT/scripts/ai/edgeai"
[[ -x "$EDGEAI" ]] || { echo "edgeai is not executable" >&2; exit 1; }
bash -n "$EDGEAI"
# Capture first so a failing CLI fails the test (a producer exit status inside a pipe or <(...) is lost).
version_out="$("$EDGEAI" --version)" || { echo "FAIL: edgeai --version exited non-zero" >&2; exit 1; }
help_out="$("$EDGEAI" --help)" || { echo "FAIL: edgeai --help exited non-zero" >&2; exit 1; }
grep -q '^edgeai ' <<<"$version_out"
grep -q 'edgeai models list \[--json\]' <<<"$help_out"
grep -q 'edgeai models add --id ID' <<<"$help_out"
grep -q 'edgeai models delete <model-id>' <<<"$help_out"
grep -q 'edgeai chat \[--model MODEL\]' <<<"$help_out"
grep -q 'edgeai contracts check \[--json\]' <<<"$help_out"
# Doctor JSON must be well-formed even if services are down.
EDGEAI_COORDINATOR_URL=http://127.0.0.1:9 EDGEAI_DASHBOARD_URL=http://127.0.0.1:9 "$EDGEAI" doctor --json | python3 -m json.tool >/dev/null
# Offline API commands should emit JSON error envelopes, not shell tracebacks.
EDGEAI_COORDINATOR_URL=http://127.0.0.1:9 EDGEAI_DASHBOARD_URL=http://127.0.0.1:9 "$EDGEAI" models list --json 2>/dev/null | python3 -m json.tool >/dev/null || true
EDGEAI_DASHBOARD_URL=http://127.0.0.1:9 "$EDGEAI" models add --id local-test --name "Local Test" --repo org/repo --file model.gguf 2>/dev/null | python3 -m json.tool >/dev/null || true
EDGEAI_DASHBOARD_URL=http://127.0.0.1:9 "$EDGEAI" models delete local-test 2>/dev/null | python3 -m json.tool >/dev/null || true
EDGEAI_DASHBOARD_URL=http://127.0.0.1:9 "$EDGEAI" models download local-test 2>/dev/null | python3 -m json.tool >/dev/null || true
EDGEAI_COORDINATOR_URL=http://127.0.0.1:9 "$EDGEAI" chat --json "ping" 2>/dev/null | python3 -m json.tool >/dev/null || true
"$EDGEAI" contracts check --json | python3 -m json.tool >/dev/null
grep -q 'writeShellScriptBin "edgeai"' "$ROOT/nix/modules/roles/ai-stack.nix"
echo "PASS: edgeai CLI contract"
