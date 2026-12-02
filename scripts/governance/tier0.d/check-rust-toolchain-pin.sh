#!/usr/bin/env bash
# check-rust-toolchain-pin.sh — CI and local must lint with the same rustc.
# Compares rust-toolchain.toml and every dtolnay/rust-toolchain `toolchain:` in
# .github/workflows against the rustc of the flake's `rust` devShell.
# Root cause: RUST-TOOLCHAIN-SKEW-LOCAL-VS-CI (CI floated on `stable`).
# Test hooks: REPO_ROOT, FLAKE_RUSTC_VERSION (skip the nix call).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${REPO_ROOT:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"
NAME="[tier0.d/check-rust-toolchain-pin]"

[[ -f "$REPO_ROOT/Cargo.toml" ]] || { echo "$NAME SKIP: no Cargo.toml"; exit 0; }

toml_ver="$(sed -n 's/^channel *= *"\([^"]*\)".*/\1/p' "$REPO_ROOT/rust-toolchain.toml" 2>/dev/null | head -1)"
if [[ -z "$toml_ver" ]]; then
    echo "$NAME FAIL: rust-toolchain.toml missing or has no channel" >&2
    exit 1
fi

flake_ver="${FLAKE_RUSTC_VERSION:-}"
if [[ -z "$flake_ver" ]]; then
    if command -v nix >/dev/null 2>&1; then
        flake_ver="$(cd "$REPO_ROOT" && timeout 240 nix develop .#rust -c rustc --version 2>/dev/null | awk '/^rustc /{print $2}')" || flake_ver=""
    fi
    if [[ -z "$flake_ver" ]]; then
        echo "$NAME WARN: flake rustc version unavailable (no nix); compared CI vs rust-toolchain.toml only" >&2
        flake_ver="$toml_ver"
    fi
fi

rc=0
if [[ "$toml_ver" != "$flake_ver" ]]; then
    echo "$NAME FAIL: rust-toolchain.toml channel $toml_ver != flake rustc $flake_ver" >&2
    rc=1
fi

found=0
for wf in "$REPO_ROOT"/.github/workflows/*.yml; do
    grep -q 'dtolnay/rust-toolchain' "$wf" || continue
    # One line per dtolnay step: "<line>\t<toolchain value>"; empty value means it floats.
    while IFS=$'\t' read -r line ver; do
        found=1
        if [[ "$ver" != "$flake_ver" ]]; then
            echo "$NAME FAIL: $(basename "$wf"):$line toolchain '${ver:-<unset, floats>}' != flake rustc $flake_ver" >&2
            rc=1
        fi
    done < <(awk '
        /uses:[[:space:]]*dtolnay\/rust-toolchain/ { if (step) print line "\t" ver; step=1; line=NR; ver=""; next }
        step && /toolchain:[[:space:]]*/ { v=$0; sub(/.*toolchain:[[:space:]]*/, "", v); gsub(/["\047 \r]/, "", v); ver=v }
        step && /^[[:space:]]*- / { print line "\t" ver; step=0 }
        END { if (step) print line "\t" ver }
    ' "$wf")
done

[[ $found -eq 1 ]] || echo "$NAME WARN: no dtolnay/rust-toolchain step found in workflows" >&2
[[ $rc -eq 0 ]] && echo "$NAME PASS: CI, rust-toolchain.toml and flake all at rustc $flake_ver"
exit $rc
