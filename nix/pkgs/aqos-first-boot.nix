{
  writeShellApplication,
  curl,
  coreutils,
  util-linux,
  gawk,
  systemd,
  sbctl,
}:
writeShellApplication {
  name = "aqos-first-boot";
  runtimeInputs = [curl coreutils util-linux gawk systemd sbctl];
  text = ''
    # One-time first-login welcome: network check, optional TPM2 LUKS enrollment,
    # optional Secure Boot keys, RAM-matched GGUF model pull, System Ready banner.
    # AQOS_FIRST_BOOT_ASSUME=yes|no answers every prompt (non-interactive use).
    ASSUME="''${AQOS_FIRST_BOOT_ASSUME:-}"
    STATE_DIR="''${XDG_STATE_HOME:-$HOME/.local/state}/aqos"
    MARKER="$STATE_DIR/first-boot.done"
    MODEL_DIR="''${AQOS_MODEL_DIR:-/var/lib/llama-cpp/models}"

    if [[ "''${1:-}" == "--force" ]]; then rm -f "$MARKER"; fi
    if [[ -e "$MARKER" ]]; then echo "[aqos-first-boot] already completed ($MARKER); use --force to rerun."; exit 0; fi

    confirm() { # confirm "question" -> 0 if yes
      local ans
      case "$ASSUME" in yes) return 0 ;; no) return 1 ;; *) ;; esac
      [[ -t 0 ]] || return 1
      read -r -p "$1 [y/N]: " ans
      [[ "$ans" =~ ^[Yy] ]]
    }
    step() { printf '\n== %s ==\n' "$1"; }
    SUMMARY=()

    step "Network"
    if curl -fsS --max-time 8 -o /dev/null https://cache.nixos.org/nix-cache-info; then
      SUMMARY+=("network: online"); ONLINE=1
    else
      SUMMARY+=("network: OFFLINE (model pull skipped)"); ONLINE=0
      echo "No network. Connect (COSMIC Settings > Network) and rerun: aqos-first-boot --force"
    fi

    step "TPM2 disk unlock (optional)"
    LUKS_DEV="$(lsblk -rno PATH,FSTYPE | awk '$2 == "crypto_LUKS" {print $1; exit}')"
    if [[ -z "$LUKS_DEV" ]]; then
      SUMMARY+=("tpm2: no LUKS volume")
    elif [[ ! -e /dev/tpmrm0 ]]; then
      SUMMARY+=("tpm2: no TPM2 device")
    elif confirm "Enroll TPM2 auto-unlock for $LUKS_DEV (PCR 7)?"; then
      if sudo systemd-cryptenroll --tpm2-device=auto --tpm2-pcrs=7 "$LUKS_DEV"; then
        SUMMARY+=("tpm2: enrolled")
      else
        SUMMARY+=("tpm2: enrollment FAILED")
      fi
    else
      SUMMARY+=("tpm2: skipped")
    fi

    step "Secure Boot (optional)"
    if [[ ! -d /sys/firmware/efi ]]; then
      SUMMARY+=("secure-boot: BIOS boot, n/a")
    else
      sudo sbctl status || true
      if confirm "Create Secure Boot keys with sbctl?"; then
        if sudo sbctl create-keys; then SUMMARY+=("secure-boot: keys created (enable signing in your host config, then sbctl enroll-keys -m)"); else SUMMARY+=("secure-boot: key creation FAILED"); fi
      else
        SUMMARY+=("secure-boot: skipped")
      fi
    fi

    step "Local model"
    RAM_GB="$(awk '/^MemTotal:/ {printf "%d", ($2 / 1048576) + 0.5}' /proc/meminfo)"
    if (( RAM_GB >= 28 )); then
      M_URL="https://huggingface.co/unsloth/Qwen3.6-35B-A3B-GGUF/resolve/main/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
    elif (( RAM_GB >= 12 )); then
      M_URL="https://huggingface.co/unsloth/Qwen3-8B-GGUF/resolve/main/Qwen3-8B-Q4_K_M.gguf"
    else
      M_URL="https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/main/Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
    fi
    M_URL="''${AQOS_MODEL_URL:-$M_URL}"
    M_FILE="''${M_URL##*/}"
    echo "RAM ''${RAM_GB} GB -> $M_FILE"
    if [[ "$ONLINE" -ne 1 ]]; then
      SUMMARY+=("model: skipped (offline)")
    elif confirm "Download $M_FILE to $MODEL_DIR (resumable)?"; then
      sudo install -d -m 0755 "$MODEL_DIR"
      if sudo curl -fL -C - --retry 3 -o "$MODEL_DIR/$M_FILE" "$M_URL"; then
        SUMMARY+=("model: $M_FILE")
      else
        SUMMARY+=("model: download FAILED (rerun to resume)")
      fi
    else
      SUMMARY+=("model: skipped")
    fi

    step "System check"
    if command -v aq-live-oracle >/dev/null 2>&1; then
      aq-live-oracle || SUMMARY+=("oracle: reported problems")
    else
      echo "aq-live-oracle not on PATH; skipping live check."
      SUMMARY+=("oracle: unavailable")
    fi

    mkdir -p "$STATE_DIR"
    date -u +%Y-%m-%dT%H:%M:%SZ > "$MARKER"
    echo
    echo "=============== AQ-OS: System Ready ==============="
    printf '  %s\n' "''${SUMMARY[@]}"
    echo "====================================================="
    if [[ -t 0 && -z "$ASSUME" ]]; then read -r -p "Press Enter to close..." _; fi
  '';
}
