#!/usr/bin/env bash
# tier0.d/check-pin-manifest.sh - every hand-pinned upstream version must be listed in nix/pins/nvfetcher.toml.
# Offline and read-only. Discovery: nix/pkgs files that pair a version/rev/tag literal with a fetcher,
# plus the overlay, the llama.cpp pin file, and the VSIX pins in nix/home/base.nix.
set -euo pipefail
REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT"
tag="[tier0.d/check-pin-manifest]"
MANIFEST="nix/pins/nvfetcher.toml"

if [[ ! -f "$MANIFEST" ]]; then
  echo "$tag FAIL: $MANIFEST missing" >&2
  exit 1
fi

pinned=()
while IFS= read -r f; do
  pinned+=("$f")
done < <(
  { grep -rlE '^[[:space:]]*(version|rev|tag)[[:space:]]*=[[:space:]]*"' nix/pkgs --include='*.nix' | xargs -r grep -lE 'fetchFromGitHub|fetchurl|fetchgit|fetchTree'
    printf '%s\n' nix/overlays/security-fixes.nix nix/pins/llama-cpp.json nix/home/base.nix
  } | sort -u
)

# Multi-pin files: each pin needs its own section, not just a path mention.
sections=(openssh pgvector openai-chatgpt continue-vsix max-ss-cyberpunk-theme llama-cpp)

missing=()
for f in "${pinned[@]}"; do
  grep -qF "# pin: $f" "$MANIFEST" || missing+=("$f")
done
for s in "${sections[@]}"; do
  grep -qE "^\[$s\][[:space:]]*$" "$MANIFEST" || missing+=("section [$s]")
done

if ((${#missing[@]})); then
  printf '%s FAIL: hand pin not in %s: %s\n' "$tag" "$MANIFEST" "${missing[*]}" >&2
  exit 1
fi

# No pin without an update plan (owner 2026-12-18): every nvfetcher section and every registry
# pinned_version names a live update mechanism. A past manual review-by date only WARNs (Rule 19).
python3 -I - "$MANIFEST" "${PIN_REGISTRY:-config/agent-capability-intake-candidates.json}" <<'PY' || exit 1
import datetime, json, re, sys
from pathlib import Path
manifest, registry = Path(sys.argv[1]), Path(sys.argv[2])
tag, fails, warns, today = "[tier0.d/check-pin-manifest]", [], [], datetime.date.today()
plan_re = re.compile(r"^(nixpkgs-flake-lock|nvfetcher:([a-z0-9-]+)|in-repo|manual review-by: (\d{4}-\d{2}-\d{2}) .+)$")
def review_by(where, text):
    m = re.match(r"manual review-by: (\d{4}-\d{2}-\d{2}) \S", text)
    if not m:
        return False
    if datetime.date.fromisoformat(m.group(1)) < today:
        warns.append(f"{where}: review-by {m.group(1)} is past")
    return True
sections, block = [], []
for line in manifest.read_text(encoding="utf-8").splitlines():
    m = re.match(r"^\[([a-z0-9-]+)\]\s*$", line)
    if m:
        sections.append(m.group(1))
        plan = next((b.split("# update:", 1)[1].strip() for b in block if b.startswith("# update:")), None)
        if plan is None:
            fails.append(f"nvfetcher [{m.group(1)}] has no '# update:' line")
        elif plan.endswith(".yml"):
            if not Path(".github/workflows", plan).is_file():
                fails.append(f"nvfetcher [{m.group(1)}] update workflow .github/workflows/{plan} missing")
        elif not review_by(f"nvfetcher [{m.group(1)}]", plan):
            fails.append(f"nvfetcher [{m.group(1)}] update plan not recognized: {plan!r}")
        block = []
    elif line.startswith("#") or not line.strip():
        block.append(line)
    else:
        block = []
for c in json.loads(registry.read_text(encoding="utf-8"))["candidates"]:
    if not c.get("pinned_version"):
        continue
    plan = c.get("update_plan", "")
    m = plan_re.match(plan)
    if not m:
        fails.append(f"registry {c['id']} pins {c['pinned_version']!r} without a valid update_plan")
    elif m.group(2) and m.group(2) not in sections:
        fails.append(f"registry {c['id']} update_plan names missing nvfetcher section [{m.group(2)}]")
    elif m.group(3):
        review_by(f"registry {c['id']}", plan)
for w in warns:
    print(f"{tag} WARN: {w}", file=sys.stderr)
if fails:
    print(f"{tag} FAIL: pin without update plan: " + "; ".join(fails), file=sys.stderr)
    sys.exit(1)
PY
echo "$tag PASS: ${#pinned[@]} pin files and ${#sections[@]} multi-pin sections covered by $MANIFEST; every pin has an update plan"
