#!/usr/bin/env bash
# ktest boot must FAIL when BOOT_SUCCESS is followed by a fatal marker: the generated init prints
# BOOT_SUCCESS before exec'ing /bin/sh, so the success marker alone is not proof of a healthy boot.
# KTEST overrides the script under test (to prove fail-before against an older copy).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
KTEST="${KTEST:-$ROOT/scripts/kernel/ktest}"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT

mkdir -p "$TMP/bin" "$TMP/kernel/linux/arch/x86/boot"
: >"$TMP/kernel/linux/arch/x86/boot/bzImage"
cat >"$TMP/bin/qemu-system-x86_64" <<'Q'
#!/usr/bin/env bash
printf '%b' "${FAKE_QEMU_OUTPUT:-}"
exit "${FAKE_QEMU_RC:-0}"
Q
chmod +x "$TMP/bin/qemu-system-x86_64"

run_boot() { # output rc
    FAKE_QEMU_OUTPUT="$1" FAKE_QEMU_RC="$2" PATH="$TMP/bin:$PATH" KERNEL_DIR="$TMP/kernel" \
        bash "$KTEST" boot 2>&1 || true
}
expect() { # label pattern output
    grep -q -- "$2" <<<"$3" || { echo "FAIL: $1; wanted /$2/, got:" >&2; echo "$3" >&2; exit 1; }
}

out="$(run_boot 'BOOT_SUCCESS\n' 0)"
expect "clean boot passes" '✓ boot' "$out"
out="$(run_boot 'BOOT_SUCCESS\n' 124)"
expect "timeout kill after BOOT_SUCCESS passes" '✓ boot' "$out"
out="$(run_boot 'BOOT_SUCCESS\nKernel panic - not syncing: oops\n---[ end Kernel panic - not syncing ]---\n' 0)"
expect "BOOT_SUCCESS then panic fails" '✗ boot: Kernel panic' "$out"
out="$(run_boot 'BOOT_SUCCESS\nBUG: unable to handle page fault\n' 124)"
expect "BOOT_SUCCESS then BUG fails" '✗ boot: Kernel BUG' "$out"
out="$(run_boot 'BOOT_SUCCESS\nOops: 0002 [#1] SMP\n' 0)"
expect "BOOT_SUCCESS then Oops fails" '✗ boot: Kernel Oops' "$out"
out="$(run_boot 'no marker\n' 0)"
expect "no BOOT_SUCCESS fails" '✗ boot: Boot did not complete' "$out"
echo "PASS: ktest boot rejects fatal markers after BOOT_SUCCESS"
