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
  { rg -l '^\s*(version|rev|tag)\s*=\s*"' nix/pkgs --glob '*.nix' | xargs -r rg -l 'fetchFromGitHub|fetchurl|fetchgit|fetchTree'
    printf '%s\n' nix/overlays/security-fixes.nix nix/pins/llama-cpp.json nix/home/base.nix
  } | sort -u
)

# Multi-pin files: each pin needs its own section, not just a path mention.
sections=(openssh pgvector openai-chatgpt continue-vsix max-ss-cyberpunk-theme llama-cpp)

missing=()
for f in "${pinned[@]}"; do
  rg -qF "# pin: $f" "$MANIFEST" || missing+=("$f")
done
for s in "${sections[@]}"; do
  rg -q "^\[$s\]\s*$" "$MANIFEST" || missing+=("section [$s]")
done

if ((${#missing[@]})); then
  printf '%s FAIL: hand pin not in %s: %s\n' "$tag" "$MANIFEST" "${missing[*]}" >&2
  exit 1
fi
echo "$tag PASS: ${#pinned[@]} pin files and ${#sections[@]} multi-pin sections covered by $MANIFEST"
