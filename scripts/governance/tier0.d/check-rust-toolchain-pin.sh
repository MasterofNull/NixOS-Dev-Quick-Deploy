#!/usr/bin/env bash
# check-rust-toolchain-pin.sh — CI and local must lint with the same rustc.
# Compares rust-toolchain.toml and every dtolnay/rust-toolchain `toolchain:` in
# .github/workflows against the rustc of the flake's `rust` devShell, and fails
# a workflow that runs cargo with neither a pinned toolchain step nor nix develop.
# Root cause: RUST-TOOLCHAIN-SKEW-LOCAL-VS-CI (CI floated on `stable`).
# Test hooks: REPO_ROOT, FLAKE_RUSTC_VERSION (skip the nix call).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${REPO_ROOT:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"
NAME="[tier0.d/check-rust-toolchain-pin]"

[[ -f "$REPO_ROOT/Cargo.toml" ]] || { echo "$NAME SKIP: no Cargo.toml"; exit 0; }

if [[ ! -f "$REPO_ROOT/rust-toolchain.toml" ]]; then
    echo "$NAME FAIL: rust-toolchain.toml missing" >&2
    exit 1
fi
toml_ver="$(sed -n '/^channel/{s/^channel *= *"\([^"]*\)".*/\1/p;q}' "$REPO_ROOT/rust-toolchain.toml")"
if [[ -z "$toml_ver" ]]; then
    echo "$NAME FAIL: rust-toolchain.toml has no channel" >&2
    exit 1
fi

flake_ver="${FLAKE_RUSTC_VERSION:-}"
if [[ -z "$flake_ver" ]]; then
    if command -v nix >/dev/null 2>&1; then
        sys="$(uname -m)-linux"
        err="$(mktemp)"
        # rustc version of the `rust` devShell, evaluated without realizing it.
        if ! flake_ver="$(cd "$REPO_ROOT" && timeout 120 nix eval --raw ".#devShells.${sys}.rust.nativeBuildInputs" \
            --apply 'l: (builtins.head (builtins.filter (p: (p.pname or "") == "rustc-wrapper" || (p.pname or "") == "rustc") l)).version' 2>"$err")" \
            || [[ -z "$flake_ver" ]]; then
            echo "$NAME FAIL: nix is present but evaluating the flake rust devShell failed:" >&2
            cat "$err" >&2
            rm -f "$err"
            exit 1
        fi
        rm -f "$err"
    else
        echo "$NAME WARN: nix is not installed; comparing CI against rust-toolchain.toml only" >&2
        flake_ver="$toml_ver"
    fi
fi

rc=0
if [[ "$toml_ver" != "$flake_ver" ]]; then
    echo "$NAME FAIL: rust-toolchain.toml channel $toml_ver != flake rustc $flake_ver" >&2
    rc=1
fi

python3 -I - "$REPO_ROOT" "$flake_ver" <<'PY' || rc=1
import glob, os, re, sys
import yaml

root, want = sys.argv[1], sys.argv[2]
name = "[tier0.d/check-rust-toolchain-pin]"
bad = 0
checked = 0
for wf in sorted(glob.glob(os.path.join(root, ".github/workflows/*.y*ml"))):
    doc = yaml.safe_load(open(wf, encoding="utf-8")) or {}
    for jname, job in (doc.get("jobs") or {}).items():
        steps = (job or {}).get("steps") or []
        runs = "\n".join(str(s.get("run", "")) for s in steps if isinstance(s, dict))
        uses_cargo = re.search(r"(^|[\s;&|(])cargo\s", runs) is not None
        via_nix = "nix develop" in runs
        pins = [s for s in steps if isinstance(s, dict) and str(s.get("uses", "")).startswith("dtolnay/rust-toolchain@")]
        for s in pins:
            checked += 1
            got = str((s.get("with") or {}).get("toolchain", ""))
            if got != want:
                print(f"{name} FAIL: {os.path.basename(wf)} job {jname} toolchain '{got or '<unset, floats>'}' != flake rustc {want}", file=sys.stderr)
                bad = 1
        if uses_cargo and not pins and not via_nix:
            print(f"{name} FAIL: {os.path.basename(wf)} job {jname} runs cargo without a pinned dtolnay/rust-toolchain step or nix develop", file=sys.stderr)
            bad = 1
        elif uses_cargo and not pins:
            checked += 1
if checked == 0:
    print(f"{name} FAIL: no workflow job pins a Rust toolchain", file=sys.stderr)
    bad = 1
sys.exit(bad)
PY

[[ $rc -eq 0 ]] && echo "$NAME PASS: CI, rust-toolchain.toml and flake all at rustc $flake_ver"
exit $rc
