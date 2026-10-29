#!/usr/bin/env bash
# tier0.d: every tier0.d gate must be proven able to FAIL (config/gate-canaries.json).
# A gate that cannot fail is fake. Each script in tier0.d needs either a canary (a script that
# builds a fixture, introduces the known-bad condition and exits 0 only if the gate failed for the
# right reason) or a specific written exemption. Fails on: missing entry, entry for a missing
# check/canary, blank or generic exemption reason, any canary failing. Canaries run in parallel.
# Canary exit 77 = SKIP (required tool absent); reported loudly, not counted as proof.
# Env (tests): GATE_CANARY_REPO overrides the repo root; GATE_CANARY_MANIFEST the manifest path.
set -euo pipefail
REPO="${GATE_CANARY_REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)}"
export GATE_CANARY_REPO="$REPO"
export GATE_CANARY_MANIFEST="${GATE_CANARY_MANIFEST:-$REPO/config/gate-canaries.json}"
exec python3 - <<'PY'
import json, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TAG = "[tier0.d/check-gate-canaries]"
repo = Path(os.environ["GATE_CANARY_REPO"])
manifest = Path(os.environ["GATE_CANARY_MANIFEST"])
GENERIC = {"n/a", "na", "none", "todo", "tbd", "exempt", "skip", "skipped", "not applicable",
           "cannot test", "can't test", "hard to test", "later", "wip", "reason", "unknown"}
MIN_REASON = 30
TIMEOUT = 120
GIT_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
            "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_PREFIX",
            "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES")

def fail(msg): print(f"{TAG} FAIL: {msg}", file=sys.stderr)

problems = []
try:
    doc = json.loads(manifest.read_text(encoding="utf-8"))
    entries = doc["entries"]
    assert isinstance(entries, list)
except (OSError, ValueError, KeyError, AssertionError) as exc:
    fail(f"cannot load {manifest}: {exc}"); sys.exit(1)

tier0 = repo / "scripts" / "governance" / "tier0.d"
scripts = sorted(p.name for p in tier0.iterdir() if p.is_file() and p.name != "README.md")
by_check = {}
for e in entries:
    name = e.get("check") if isinstance(e, dict) else None
    if not name:
        problems.append(f"manifest entry without a 'check' name: {e!r}"); continue
    if name in by_check: problems.append(f"duplicate manifest entry for {name}")
    by_check[name] = e

for s in scripts:
    if s not in by_check: problems.append(f"{s} has no entry in {manifest.name} (add a canary or a specific exemption)")
for name in by_check:
    if name not in scripts: problems.append(f"entry names missing check {name} (not in scripts/governance/tier0.d/)")

canaries = {}
for name, e in by_check.items():
    has_c, has_x = "canary" in e, "exempt" in e
    if has_c == has_x:
        problems.append(f"{name}: entry needs exactly one of 'canary' or 'exempt'"); continue
    if has_x:
        r = e["exempt"]
        r = r.strip() if isinstance(r, str) else ""
        if len(r) < MIN_REASON or r.lower().rstrip(".") in GENERIC:
            problems.append(f"{name}: exemption reason is blank or generic (need a specific reason, >= {MIN_REASON} chars): {r!r}")
    else:
        p = repo / str(e["canary"])
        if not p.is_file(): problems.append(f"{name}: canary {e['canary']} does not exist")
        else: canaries[name] = p

def run(item):
    name, path = item
    cmd = ["python3", str(path)] if path.suffix == ".py" else ["bash", str(path)]
    env = {k: v for k, v in os.environ.items() if k not in GIT_VARS}
    try:
        r = subprocess.run(cmd, cwd=repo, env=env, capture_output=True, text=True, timeout=TIMEOUT)
        return name, r.returncode, (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return name, 124, f"canary timed out after {TIMEOUT}s"

passed = skipped = 0
with ThreadPoolExecutor(max_workers=min(8, max(1, len(canaries)))) as pool:
    for name, rc, out in pool.map(run, sorted(canaries.items())):
        if rc == 0:
            passed += 1
            if os.environ.get("GATE_CANARY_VERBOSE"): print(out)
        elif rc == 77:
            skipped += 1; print(f"{TAG} WARN: canary for {name} SKIPPED (not counted as proof): {out[-200:]}", file=sys.stderr)
        else: problems.append(f"canary for {name} failed (exit {rc}): {out[-600:]}")

if problems:
    for p in problems: fail(p)
    print(f"{TAG} FAIL: {len(problems)} problem(s); a gate without a passing canary cannot be trusted", file=sys.stderr)
    sys.exit(1)
exempt = len(by_check) - len(canaries)
print(f"{TAG} PASS: {len(scripts)} gates; {passed} canaried and proven to fail, {skipped} skipped, {exempt} exempt with reasons")
PY
