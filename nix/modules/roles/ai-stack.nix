{
  lib,
  config,
  pkgs,
  ...
}:
# ---------------------------------------------------------------------------
# AI Stack role — native NixOS service implementation.
#
# Activated when: mySystem.roles.aiStack.enable = true
#
# Runtime
# ───────
# llamacpp
#   • llama-server on :8080 (OpenAI-compatible API, GPU-accelerated)
#   • Open WebUI on :3000 (wired to llama-server via OPENAI_API_BASE_URLS)
#   • Qdrant vector DB on :6333 (when vectorDb.enable)
#   • No daemon overhead — llama.cpp serves models directly from GGUF files.
#
# GPU Acceleration (via ai-stack-hardware.nix abstraction)
# ─────────────────────────────────────────────────────────
#   • acceleration = "auto"   — auto-detect: AMD → vulkan, NVIDIA → cuda
#   • acceleration = "vulkan" — Vulkan compute (AMD APU/iGPU, Intel Arc)
#   • acceleration = "cuda"   — NVIDIA CUDA
#   • acceleration = "metal"  — Apple Silicon (macOS only)
#   • acceleration = "rocm"   — AMD ROCm/HIP (deprecated → remaps to vulkan)
#   • acceleration = "cpu"    — CPU-only inference
#
# Container Portability
# ─────────────────────
# This module uses the hardware abstraction layer (nix/lib/ai-stack-hardware.nix)
# which reads portable profiles from config/ai-stack-hardware-profiles.json.
# The same profiles can be used for Docker/Podman container deployments.
# ---------------------------------------------------------------------------
let
  cfg = config.mySystem;
  ports = cfg.ports;
  ai = cfg.aiStack;

  roleEnabled = cfg.roles.aiStack.enable;
  listenAddr =
    if ai.listenOnLan
    then "0.0.0.0"
    else "127.0.0.1";
  llama = ai.llamaCpp;
  swb = ai.switchboard;
  dataDir = "/var/lib/llama-cpp";
  # Phase 11.3 model safety check, packaged into the store: system services must never execute out of the repo checkout.
  verifyModelSafety = pkgs.writeShellApplication {
    name = "aq-verify-model-safety";
    runtimeInputs = with pkgs; [coreutils gnugrep gnused curl];
    text = builtins.readFile ../../../scripts/testing/verify-model-safety.sh;
  };
  trustedModelPaths = ''
    trusted_model_path() {
      local owner mode
      [ ! -L "$1" ] && read -r owner mode < <(stat -c '%u %a' -- "$1") &&
        [ "$owner" = 0 ] && (( (8#$mode & 0022) == 0 ))
    }

    ensure_model_directory() {
      local dir="$1" create="$2"
      if [ "$dir" != / ]; then
        ensure_model_directory "$(dirname -- "$dir")" "$create" || return 1
      fi
      if [ "$create" = yes ] && [ ! -e "$dir" ] && [ ! -L "$dir" ]; then
        if mkdir -m 0750 -- "$dir"; then
          chgrp llama -- "$dir" || return 1
        fi
      fi
      if [ ! -d "$dir" ] || ! trusted_model_path "$dir"; then
        echo "Model directory must be root-owned, without symlinks or group/other write permission: $dir" >&2
        return 1
      fi
    }

    check_model_directory() {
      local dir="$1"
      if [[ "$dir" != /* ]] || [ "$dir" != "$(realpath -ms -- "$dir")" ]; then
        echo "Model directory must be an absolute, normalized path: $dir" >&2
        return 1
      fi
      ensure_model_directory "$dir" "$2"
    }

    trusted_model_file() {
      [ -f "$1" ] && trusted_model_path "$1"
    }

    publish_verified_model() (
      set -e
      local stage="$1" model="$2" repo="$3" receipt_dir
      local -a repo_args=()
      if [ -n "$repo" ]; then
        repo_args=(--hf-repo "$repo")
      fi
      receipt_dir="$(mktemp -d "$STATE_DIRECTORY/.receipt-XXXXXX")" || exit 1
      trap 'rm -f -- "$receipt_dir/provenance.json"; rmdir -- "$receipt_dir"' EXIT
      ${verifyModelSafety}/bin/aq-verify-model-safety \
        "''${repo_args[@]}" --provenance-dir "$receipt_dir" --published-path "$model" "$stage" || exit 1
      chown root:llama "$stage" || exit 1
      chmod 0640 "$stage" || exit 1
      mv -fT -- "$stage" "$model" || exit 1
      mv -fT -- "$receipt_dir/provenance.json" "$STATE_DIRECTORY/provenance.json"
    )

    model_file_sha256() {
      ${pkgs.coreutils}/bin/sha256sum -- "$1" | ${pkgs.gawk}/bin/awk '{print $1}'
    }

    retain_existing_model() {
      local model="$1" meta="$2" desired="$3" filename="$4" pin="$5" repo="$6"
      local current="" actual
      [ -f "$model" ] && [ ! -L "$model" ] || return 1
      if trusted_model_file "$meta"; then
        current="$(cat -- "$meta")" || return 1
      fi

      actual="$(model_file_sha256 "$model")" || return 1
      if [ -n "$pin" ] && [ "$actual" != "$pin" ]; then
        return 1
      fi
      if [ "$current" != "$desired" ]; then
        if [ -n "$pin" ]; then
          # Pinned sha256 already verified above ($actual == $pin); refresh metadata in place.
          :
        elif [ -n "$current" ]; then
          # Unpinned model: accept existing file when source-meta matches repo:filename:*
          # (nixos-quick-deploy.sh stamps repo:file:<actual_sha> or repo:file:cached,
          # while unpinned desired_ref is repo:file:).
          case "$current" in
            "''${repo}:''${filename}:"*) ;;
            *) return 1 ;;
          esac
        else
          [ "$(basename -- "$model")" = "$filename" ] || return 1
        fi
      fi

      if trusted_model_file "$model" && trusted_model_file "$meta" &&
         [ "$current" = "$desired" ] &&
         ${pkgs.jq}/bin/jq -e --arg path "$model" --arg sha "$actual" \
           '.model_path == $path and .sha256 == $sha' "$STATE_DIRECTORY/provenance.json" >/dev/null 2>&1; then
        return 0
      fi

      # Verify and publish a private inode. A legacy writer may still hold the original open.
      (
        local tmp
        tmp="$(mktemp "$(dirname -- "$model")/.fetch-existing-XXXXXX")" || exit 1
        trap 'rm -f -- "$tmp"' EXIT
        cp --reflink=auto -- "$model" "$tmp" &&
          [ "$(model_file_sha256 "$tmp")" = "$actual" ] &&
          publish_verified_model "$tmp" "$model" "$repo" &&
          write_model_source_meta "$meta" "$desired"
      )
    }

    write_model_source_meta() (
      local meta_tmp
      meta_tmp="$(mktemp "$(dirname -- "$1")/.source-meta-XXXXXX")" || return 1
      trap 'rm -f -- "$meta_tmp"' EXIT
      printf '%s\n' "$2" > "$meta_tmp" && mv -fT -- "$meta_tmp" "$1"
    )
  '';
  # Single resolved llama-cpp derivation shared by all daemons and system PATH.
  llamaPkg = pkgs.llama-cpp;
  llamaPkgTag = builtins.baseNameOf (toString llamaPkg);
  llamaKvCacheRoot = "/var/lib/llama-cpp/kv-cache";
  llamaKvCacheDir = "${llamaKvCacheRoot}/${llamaPkgTag}";
  llamaHasCacheReuse = lib.versionAtLeast llamaPkg.version "12503";
  # Wave 4D: zero-VRAM n-gram speculative decoding (--spec-type ngram-mod)
  # verified supported in live llama-server --help (b12503+ / b13409).
  llamaHasNgramMod = lib.versionAtLeast llamaPkg.version "12503";
  # Respect explicit specType (e.g. "draft-mtp" for Qwen3.6 baked blk.40.nextn.*
  # MTP weights or future sidecar MTP models); fall back to zero-VRAM ngram-mod
  # only when specType is unset.
  effectiveLlamaSpecType =
    if llama.specType != ""
    then llama.specType
    else if llamaHasNgramMod
    then "ngram-mod"
    else "";
  # Top 10 #7 / FE-9 (SARIA): persistent NVMe KV slot-save (--slot-save-path PATH)
  # verified supported in live llama-server --help (b12503+ / b13409).
  llamaHasSlotSavePath = lib.versionAtLeast llamaPkg.version "12503";
  mutableOptimizerDir = cfg.deployment.mutableSpaces.aiStackOptimizerDir;
  mutableLogDir = cfg.deployment.mutableSpaces.aiStackLogDir;
  mutableRsiDir = cfg.deployment.mutableSpaces.aiStackRsiDir;
  mutableFrontierDir = cfg.deployment.mutableSpaces.aiStackFrontierDir;
  promptEvalPython = pkgs.python3.withPackages (ps:
    with ps; [
      pyyaml
    ]);
  worldModelPython = pkgs.python3.withPackages (ps:
    with ps; [
      httpx
      psycopg
      redis
    ]);
  monitorPython = pkgs.python3.withPackages (ps:
    with ps; [
      asyncpg
      httpx
      pydantic
      pyyaml
    ]);
  gapAutoRemediatePath = lib.makeBinPath [
    pkgs.bash
    pkgs.bc
    pkgs.coreutils
    pkgs.curl
    pkgs.findutils
    pkgs.gawk
    pkgs.gnugrep
    pkgs.gnused
    pkgs.jq
    pkgs.postgresql
    pkgs.systemd
  ];

  hasOpenWebui = lib.versionAtLeast lib.version "24.11";
  hasQdrant = lib.versionAtLeast lib.version "24.11";

  # HuggingFace download: resolved repo/file from options (fall back to model basename).
  hfRepo = llama.huggingFaceRepo;
  hfFile =
    if llama.huggingFaceFile != null
    then llama.huggingFaceFile
    else baseNameOf llama.model;
  hasAutoDownload = hfRepo != null;
  # Use empty string when sha256 is null to avoid coercion errors in shell scripts.
  hfSha256 =
    if llama.sha256 != null
    then llama.sha256
    else "";
  hfSha256Valid = llama.sha256 != null && builtins.match "^[a-fA-F0-9]{64}$" llama.sha256 != null;

  # Resolve GPU acceleration mode.
  # "auto" detects AMD → vulkan, NVIDIA → cuda, otherwise cpu.
  # ROCm is a promotion-gated backend — it is NEVER selected by "auto".
  # It must be explicitly set (acceleration = "rocm") AFTER passing all 6 stages
  # of scripts/governance/rocm-promotion-gate.sh for this hardware class.
  # Backend eligibility per hardware class: config/hardware-capability-matrix.json
  # Portable profiles: config/ai-stack-hardware-profiles.json
  resolvedAccel = let
    explicit = ai.acceleration;
    autoDetected =
      if cfg.hardware.gpuVendor == "amd" || cfg.hardware.igpuVendor == "amd"
      then "vulkan" # Stable default for AMD APUs/iGPUs and generic AMD hosts
      else if cfg.hardware.gpuVendor == "nvidia"
      then "cuda"
      else if cfg.hardware.gpuVendor == "intel" || cfg.hardware.igpuVendor == "intel"
      then "vulkan" # Intel Arc/integrated via ANV
      else "cpu";
  in
    if explicit == "auto"
    then autoDetected
    else explicit;

  rocmTargetFromOverride =
    if ai.rocmGfxOverride == null
    then null
    else let
      match = builtins.match "^([0-9]+)\\.([0-9]+)\\.([0-9]+)$" ai.rocmGfxOverride;
    in
      if match == null
      then null
      else "gfx${builtins.elemAt match 0}${builtins.elemAt match 1}${builtins.elemAt match 2}";

  rocmGpuTargets =
    lib.optional
    (cfg.hardware.rocmGpuTarget != null || rocmTargetFromOverride != null)
    (
      if cfg.hardware.rocmGpuTarget != null
      then cfg.hardware.rocmGpuTarget
      else rocmTargetFromOverride
    );

  hasGpuLayersArg =
    lib.any (
      arg:
        lib.hasPrefix "--n-gpu-layers" arg || lib.hasPrefix "--gpu-layers" arg
    )
    llama.extraArgs;

  # GPU layer offloading: emit --n-gpu-layers from llama.gpuLayers (default 99)
  # when GPU acceleration is active and extraArgs does not already specify it.
  accelArgs = lib.optionals (resolvedAccel != "cpu" && !hasGpuLayersArg) [
    "--n-gpu-layers"
    (toString (
      if llama.gpuLayers != null
      then llama.gpuLayers
      else 99
    ))
  ];

  # MoE routed-expert CPU placement: keep routed MoE experts in system RAM while
  # attention, router, shared-expert, and KV tensors stay in VRAM.
  moeArgs =
    if lib.hasPrefix "moe_" llama.modelArchitecture && llama.cpuMoeLayers != null
    then
      if llama.cpuMoeLayers == "all"
      then ["--cpu-moe"]
      else ["--n-cpu-moe" (toString llama.cpuMoeLayers)]
    else [];

  llamaArgs = accelArgs ++ moeArgs ++ llama.extraArgs;

  # Vulkan environment for Mesa RADV/ANV on AMD/Intel GPUs.
  # Required for ggml-vulkan to find the ICD loader.
  # Portable config: config/ai-stack-hardware-profiles.json
  vulkanEnv = let
    # Select ICD based on GPU vendor
    gpuVendor =
      if cfg.hardware.gpuVendor != "none"
      then cfg.hardware.gpuVendor
      else cfg.hardware.igpuVendor;
    icdPath =
      if gpuVendor == "amd"
      then "/run/opengl-driver/share/vulkan/icd.d/radeon_icd.x86_64.json"
      else if gpuVendor == "intel"
      then "/run/opengl-driver/share/vulkan/icd.d/intel_icd.x86_64.json"
      else "/run/opengl-driver/share/vulkan/icd.d/radeon_icd.x86_64.json";
  in
    {
      VK_ICD_FILENAMES = icdPath;
      VK_DRIVER_FILES = icdPath;
    }
    // lib.optionalAttrs (ai.vulkanVisibleDevices != null) {
      GGML_VK_VISIBLE_DEVICES = ai.vulkanVisibleDevices;
    };

  # Combined GPU environment based on resolved acceleration mode.
  # Vulkan: AMD/Intel via Mesa RADV/ANV
  # ROCm: Native AMD HIP/ROCm
  # CUDA: handled by nixpkgs (no special env needed)
  # CPU: no GPU env needed
  rocmEnv = lib.optionalAttrs (ai.rocmGfxOverride != null) {
    HSA_OVERRIDE_GFX_VERSION = ai.rocmGfxOverride;
  };

  gpuEnv =
    if resolvedAccel == "vulkan"
    then vulkanEnv
    else if resolvedAccel == "rocm"
    then rocmEnv
    else {}; # cuda/cpu need no special GPU env

  # Convert env attrset to "KEY=VALUE" strings for systemd Environment=.
  gpuEnvList = lib.mapAttrsToList (k: v: "${k}=${v}") gpuEnv;

  # Keep the executable identity aligned with the ai-llama-cpp AppArmor
  # attachment.  Renaming or copying this binary would bypass path-based
  # confinement and is therefore forbidden by the contract test.
  llamaServerExec = "${pkgs.llama-cpp}/bin/llama-server";

  embed = ai.embeddingServer;
  embedHasGpuLayersArg =
    lib.any (
      arg:
        lib.hasPrefix "--n-gpu-layers" arg || lib.hasPrefix "--gpu-layers" arg
    )
    embed.extraArgs;
  sr = ai.smallResident;
  srModelPin = builtins.hashString "sha256" (builtins.toJSON [sr.sha256 sr.huggingFaceRepo sr.huggingFaceFile]);

  # Embedding server HF download vars (same pattern as chat model).
  embedHfRepo = embed.huggingFaceRepo;
  embedHfFile =
    if embed.huggingFaceFile != null
    then embed.huggingFaceFile
    else baseNameOf embed.model;
  hasEmbedAutoDownload = embedHfRepo != null;
  # Use empty string when sha256 is null to avoid coercion errors in shell scripts.
  embedHfSha256 =
    if embed.sha256 != null
    then embed.sha256
    else "";
  embedHfSha256Valid = embed.sha256 != null && builtins.match "^[a-fA-F0-9]{64}$" embed.sha256 != null;

  # Large native context windows on modern chat models materially increase
  # local latency and KV pressure on 24-32 GB laptops. Cap the inherited
  # context window by RAM tier unless the user explicitly overrides ctxSize.
  adaptiveChatCtxCap =
    if cfg.hardware.systemRamGb <= 24
    then 8192
    else if cfg.hardware.systemRamGb <= 32
    then 16384
    else if cfg.hardware.systemRamGb <= 48
    then 32768
    else 65536;

  aiHarnessCliWrappers = pkgs.symlinkJoin {
    name = "ai-harness-cli-wrappers";
    paths = [
      (pkgs.writeShellScriptBin "aqd" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aqd" "$@"
      '')
      (pkgs.writeShellScriptBin "edgeai" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/edgeai" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-hints" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-hints" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-session-zero" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-session-zero" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-report" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-report" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-qa" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-qa" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-chat" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-chat" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-top" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-top" "$@"
      '')
      # aq-tui-dashboard has hard deps (rich + pgrep/ps) — pin a python-with-rich and put
      # procps on PATH so the live ops matrix runs regardless of the caller's environment.
      (pkgs.writeShellScriptBin "aq-tui-dashboard" ''
        export PATH="${pkgs.procps}/bin:$PATH"
        exec ${pkgs.python3.withPackages (ps: [ps.rich])}/bin/python3 "${cfg.mcpServers.repoPath}/scripts/ai/aq-tui-dashboard" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-agent-send" ''
        exec ${pkgs.python3}/bin/python3 "${cfg.mcpServers.repoPath}/scripts/ai/aq-agent-send" "$@"
      '')
      # agrep/als/acat/asum provided by pkgs/agentic-tools.nix (no duplicate buildEnv collision)
      (pkgs.writeShellScriptBin "aq-report-agent" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-report-agent" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-git-status-agent" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-git-status-agent" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-commit-agent" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-commit-agent" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-throttler" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-throttler" "$@"
      '')
      (pkgs.writeShellScriptBin "harness-rpc" ''
        exec "${pkgs.nodejs}/bin/node" "${cfg.mcpServers.repoPath}/scripts/ai/harness-rpc.js" "$@"
      '')
      (pkgs.writeShellScriptBin "project-init" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aqd" workflows project-init "$@"
      '')
      (pkgs.writeShellScriptBin "workflow-primer" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aqd" workflows primer "$@"
      '')
      (pkgs.writeShellScriptBin "workflow-brownfield" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aqd" workflows brownfield "$@"
      '')
      (pkgs.writeShellScriptBin "workflow-retrofit" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aqd" workflows retrofit "$@"
      '')
      (pkgs.writeShellScriptBin "aq-prime" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-prime" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-setup" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-setup" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-mine" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-mine" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-slice-helper" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-slice-helper" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-memory" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-memory" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-gaps" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-gaps" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-patterns" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-patterns" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-optimizer" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-optimizer" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-prompt-eval" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-prompt-eval" "$@"
      '')
      # --- Context & onboarding ---
      (pkgs.writeShellScriptBin "aq-context-bootstrap" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-context-bootstrap" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-feedback-loop" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-feedback-loop" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-operational-perspective" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-operational-perspective" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-introspection-validate" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-introspection-validate" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-context-card" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-context-card" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-context-manage" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-context-manage" "$@"
      '')
      # --- Runtime diagnosis & remediation ---
      (pkgs.writeShellScriptBin "aq-runtime" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-runtime" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-runtime-diagnose" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-runtime-diagnose" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-runtime-plan" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-runtime-plan" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-runtime-act" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-runtime-act" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-runtime-remediate" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-runtime-remediate" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-llama-debug" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-llama-debug" "$@"
      '')
      # --- Capability management ---
      (pkgs.writeShellScriptBin "aq-capability-gap" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-capability-gap" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-capability-plan" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-capability-plan" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-capability-remediate" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-capability-remediate" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-capability-promote" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-capability-promote" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-capability-stub" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-capability-stub" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-capability-catalog-append" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-capability-catalog-append" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-capability-patch-prep" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-capability-patch-prep" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-capability-patch-apply" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-capability-patch-apply" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-tempest" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-tempest" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-local-surface-scan" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-local-surface-scan" "$@"
      '')
      # --- Knowledge & indexing ---
      (pkgs.writeShellScriptBin "aq-index" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-index" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-gap-import" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-gap-import" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-gap-auto-remediate" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-gap-auto-remediate" "$@"
      '')
      # --- Cache & RAG ---
      (pkgs.writeShellScriptBin "aq-cache-warm" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-cache-warm" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-cache-prewarm" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-cache-prewarm" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-rag-prewarm" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-rag-prewarm" "$@"
      '')
      # --- Autonomous & self-improvement ---
      # aq-autonomous-improve provided by nix/modules/services/autonomous-improvement.nix
      (pkgs.writeShellScriptBin "aq-meta-optimize" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-meta-optimize" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-system-act" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-system-act" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-autoresearch" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-autoresearch" "$@"
      '')
      # --- Workflow & collaboration ---
      (pkgs.writeShellScriptBin "aq-workflow" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-workflow" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-collaborate" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-collaborate" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-federated-learning" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-federated-learning" "$@"
      '')
      # --- Monitoring & feedback ---
      (pkgs.writeShellScriptBin "aq-llm-monitor" ''
        export PATH="${monitorPython}/bin:$PATH"
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-llm-monitor" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-rate" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-rate" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-prsi-review" ''
        exec "${pkgs.python3}/bin/python3" "${cfg.mcpServers.repoPath}/scripts/ai/aq-prsi-review" "$@"
      '')
      # --- Session lifecycle & attention queue ---
      (pkgs.writeShellScriptBin "aq-session-start" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-session-start" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-resume" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-resume" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-alerts" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-alerts" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-approve" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-approve" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-reject" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-reject" "$@"
      '')
      # --- Knowledge & skill discovery ---
      (pkgs.writeShellScriptBin "aq-insights" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-insights" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-commit-facts" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-commit-facts" "$@"
      '')
      (pkgs.writeShellScriptBin "aq-skill-suggest" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-skill-suggest" "$@"
      '')
      # --- System intelligence ---
      (pkgs.writeShellScriptBin "aq-system-state" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-system-state" "$@"
      '')
      # --- Governance & integrity ---
      (pkgs.writeShellScriptBin "aq-integrity-scan" ''
        exec "${cfg.mcpServers.repoPath}/scripts/ai/aq-integrity-scan" "$@"
      '')
    ];
  };

  # Open WebUI environment — wired to llama-server (OpenAI-compatible API).
  openWebuiEnv =
    {
      OPENAI_API_BASE_URLS = "http://127.0.0.1:${toString (
        if swb.enable
        then swb.port
        else llama.port
      )}";
      OPENAI_API_KEYS = "dummy"; # llama-server ignores the value
      OLLAMA_BASE_URL = ""; # disable built-in Ollama probe
      WEBUI_AUTH = lib.mkDefault "false";
      ENABLE_SIGNUP = lib.mkDefault "false";
    }
    // lib.optionalAttrs embed.enable {
      # NOTE: VECTOR_DB / QDRANT_URI intentionally omitted — the NixOS
      # open-webui package does not bundle qdrant_client and crashes on import.
      # Open WebUI uses its built-in chromadb for RAG vector storage.
      # Qdrant itself runs on :6333 for the AIDB MCP server.
      # Wire Open WebUI to the dedicated embedding server.
      RAG_EMBEDDING_ENGINE = "openai";
      RAG_OPENAI_API_BASE_URL = "http://127.0.0.1:${toString embed.port}/v1";
      RAG_OPENAI_API_KEY = "dummy";
      EMBEDDING_MODEL_API_BASE_URL = "http://127.0.0.1:${toString embed.port}/v1";
    };

  # ── Phase 20.2: Model catalog defaults ─────────────────────────────────
  # Pre-populated model entries for easy swapping via activeModel key.
  # Update SHA256 hashes after downloading: sha256sum model.gguf
  defaultModelCatalog = {
    # ── Chat models ──────────────────────────────────────────────────────
    "gemma4-e4b" = {
      name = "Gemma 4 E4B Instruct";
      repo = "bartowski/google_gemma-4-E4B-it-GGUF";
      file = "google_gemma-4-E4B-it-Q4_K_M.gguf";
      sha256 = null; # Set after first download
      params = "4.5B active / 8B total";
      contextSize = 131072;
      ramEstimate = "~5.2 GB Q4";
      type = "dense";
      recommended = true;
    };
    "gemma4-e2b" = {
      name = "Gemma 4 E2B Instruct";
      repo = "bartowski/google_gemma-4-E2B-it-GGUF";
      file = "google_gemma-4-E2B-it-Q4_K_M.gguf";
      sha256 = null;
      params = "2.3B active / 5.1B total";
      contextSize = 131072;
      ramEstimate = "~2.5 GB Q4";
      type = "dense";
      recommended = false;
    };
    "qwen3-4b" = {
      name = "Qwen3 4B Instruct 2507";
      repo = "unsloth/Qwen3-4B-Instruct-2507-GGUF";
      file = "Qwen3-4B-Instruct-2507-Q4_K_M.gguf";
      sha256 = null;
      params = "4B";
      contextSize = 262144;
      ramEstimate = "~2.5 GB Q4";
      type = "dense";
      recommended = false;
    };
    "qwen3-8b" = {
      name = "Qwen3 8B Instruct";
      repo = "unsloth/Qwen3-8B-Instruct-GGUF";
      file = "Qwen3-8B-Instruct-Q4_K_M.gguf";
      sha256 = null;
      params = "8B";
      contextSize = 40960;
      ramEstimate = "~5 GB Q4";
      type = "dense";
      recommended = false;
    };
    "qwen3.5-4b" = {
      name = "Qwen3.5 4B Instruct";
      repo = "unsloth/Qwen3.5-4B-GGUF";
      file = "Qwen3.5-4B-UD-Q4_K_XL.gguf";
      sha256 = null;
      params = "4B";
      contextSize = 262144;
      ramEstimate = "~2.7 GB Q4_K_XL";
      type = "dense";
      recommended = false;
    };
    "qwen3.5-9b" = {
      name = "Qwen3.5 9B Instruct";
      repo = "unsloth/Qwen3.5-9B-GGUF";
      file = "Qwen3.5-9B-UD-Q4_K_XL.gguf";
      sha256 = null;
      params = "9B";
      contextSize = 262144;
      ramEstimate = "~5.6 GB Q4_K_XL";
      type = "dense";
      recommended = false;
    };
    "gpt-oss-20b" = {
      name = "GPT-OSS 20B (MoE)";
      repo = "unsloth/gpt-oss-20b-GGUF";
      file = "gpt-oss-20b-UD-Q4_K_XL.gguf";
      sha256 = null;
      params = "21B (3.6B active MoE)";
      contextSize = 131072;
      ramEstimate = "~11.1 GB Q4_K_XL";
      type = "moe";
      recommended = false;
    };
    "gemma4-26b-a4b" = {
      name = "Gemma 4 26B A4B Instruct (MoE)";
      repo = "unsloth/gemma-4-26B-A4B-it-GGUF";
      file = "gemma-4-26B-A4B-it-UD-Q4_K_XL.gguf";
      sha256 = null;
      params = "26B (4B active MoE)";
      contextSize = 262144;
      ramEstimate = "~15.8 GB Q4_K_XL";
      type = "moe";
      recommended = false;
    };
    "qwen3-coder-30b-a3b" = {
      name = "Qwen3 Coder 30B A3B Instruct (MoE)";
      repo = "unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF";
      file = "Qwen3-Coder-30B-A3B-Instruct-UD-Q4_K_XL.gguf";
      sha256 = null;
      params = "30B (3B active MoE)";
      contextSize = 262144;
      ramEstimate = "~16.5 GB Q4_K_XL";
      type = "moe";
      recommended = false;
    };
    "glm-4.7-flash" = {
      name = "GLM-4.7-Flash (MoE)";
      repo = "unsloth/GLM-4.7-Flash-GGUF";
      file = "GLM-4.7-Flash-UD-Q4_K_XL.gguf";
      sha256 = null;
      params = "30B (3B active MoE)";
      contextSize = 200000;
      ramEstimate = "~16.3 GB Q4_K_XL";
      type = "moe";
      recommended = false;
    };
    "nemotron-3-nano-30b" = {
      name = "Nemotron-3-Nano 30B A3B (MoE)";
      repo = "unsloth/Nemotron-3-Nano-30B-A3B-GGUF";
      file = "Nemotron-3-Nano-30B-A3B-UD-Q4_K_XL.gguf";
      sha256 = null;
      params = "30B (3B active MoE)";
      contextSize = 262144;
      ramEstimate = "~21.3 GB Q4_K_XL";
      type = "moe";
      recommended = false;
    };
    "qwen3.6-35b" = {
      name = "Qwen3.6 35B A3B Instruct";
      repo = "unsloth/Qwen3.6-35B-A3B-GGUF";
      file = "Qwen3.6-35B-A3B-UD-Q4_K_M.gguf";
      sha256 = null;
      params = "35B (3B active MoE)";
      contextSize = 262144;
      ramEstimate = "~22.1 GB Q4";
      type = "moe";
      recommended = false;
    };
    "qwen3.6-35b-mtp" = {
      name = "Qwen3.6 35B A3B MTP Instruct";
      repo = "unsloth/Qwen3.6-35B-A3B-MTP-GGUF";
      file = "Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf";
      # Verified against the HF x-linked-etag on 2026-10-09 (22853663008 bytes).
      sha256 = "55983c5a75a1ab969824077b3bb3de4146e82a9234072b48ad4e8f92ad3fe9f1";
      params = "35B (3B active MoE) + MTP heads";
      contextSize = 262144;
      ramEstimate = "~22.5 GB Q4_K_XL";
      type = "moe";
      recommended = false;
    };
    "qwen3.6-35b-mtp-q5" = {
      name = "Qwen3.6 35B A3B MTP (Q5_K_S)";
      repo = "unsloth/Qwen3.6-35B-A3B-MTP-GGUF";
      file = "Qwen3.6-35B-A3B-UD-Q5_K_S.gguf";
      sha256 = null;
      params = "35B (3B active MoE) + MTP heads";
      contextSize = 262144;
      ramEstimate = "~24.5 GB Q5_K_S";
      type = "moe";
      recommended = false;
    };
    "phi4-mini" = {
      name = "Phi-4 Mini Instruct";
      repo = "unsloth/phi-4-mini-instruct-GGUF";
      file = "phi-4-mini-instruct-Q4_K_M.gguf";
      sha256 = null;
      params = "3.8B";
      contextSize = 131072;
      ramEstimate = "~2.5 GB Q4";
      type = "dense";
      recommended = false;
    };
    "smollm2-360m" = {
      name = "SmolLM2 360M Instruct";
      repo = "bartowski/SmolLM2-360M-Instruct-GGUF";
      file = "SmolLM2-360M-Instruct-Q4_K_M.gguf";
      sha256 = null;
      params = "360M";
      contextSize = 8192;
      ramEstimate = "~0.4 GB Q4";
      type = "dense";
      recommended = false;
    };
    "qwen2.5-0.5b" = {
      name = "Qwen 2.5 0.5B Instruct";
      repo = "Qwen/Qwen2.5-0.5B-Instruct-GGUF";
      file = "qwen2.5-0.5b-instruct-q4_k_m.gguf";
      sha256 = null;
      params = "500M";
      contextSize = 32768;
      ramEstimate = "~0.5 GB Q4";
      type = "dense";
      recommended = false;
    };
    "qwen2.5-1.5b" = {
      name = "Qwen 2.5 1.5B Instruct";
      repo = "Qwen/Qwen2.5-1.5B-Instruct-GGUF";
      file = "qwen2.5-1.5b-instruct-q4_k_m.gguf";
      sha256 = null;
      params = "1.5B";
      contextSize = 32768;
      ramEstimate = "~1.5 GB Q4";
      type = "dense";
      recommended = false;
    };
    "llama-3.2-3b" = {
      name = "Llama 3.2 3B Instruct";
      repo = "bartowski/Llama-3.2-3B-Instruct-GGUF";
      file = "Llama-3.2-3B-Instruct-Q4_K_M.gguf";
      sha256 = null;
      params = "3B";
      contextSize = 131072;
      ramEstimate = "~2.5 GB Q4";
      type = "dense";
      recommended = false;
    };
    "gemma3-4b" = {
      name = "Gemma 3 4B Instruct";
      repo = "bartowski/gemma-3-4b-it-GGUF";
      file = "gemma-3-4b-it-Q4_K_M.gguf";
      sha256 = null;
      params = "4B";
      contextSize = 128000;
      ramEstimate = "~3.5 GB Q4";
      type = "dense";
      recommended = false;
    };
    "qwen2.5-coder-7b" = {
      name = "Qwen 2.5 Coder 7B Instruct";
      repo = "Qwen/Qwen2.5-Coder-7B-Instruct-GGUF";
      file = "qwen2.5-coder-7b-instruct-q4_k_m.gguf";
      sha256 = null;
      params = "7B";
      contextSize = 131072;
      ramEstimate = "~5 GB Q4";
      type = "dense";
      recommended = false;
    };
    "deepseek-r1-distill-7b" = {
      name = "DeepSeek R1 Distill Qwen 7B";
      repo = "bartowski/DeepSeek-R1-Distill-Qwen-7B-GGUF";
      file = "DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf";
      sha256 = null;
      params = "7B";
      contextSize = 32768;
      ramEstimate = "~5 GB Q4";
      type = "dense";
      recommended = false;
    };
    "qwen2.5-coder-14b" = {
      name = "Qwen 2.5 Coder 14B Instruct";
      repo = "Qwen/Qwen2.5-Coder-14B-Instruct-GGUF";
      file = "qwen2.5-coder-14b-instruct-q4_k_m.gguf";
      sha256 = null;
      params = "14B";
      contextSize = 131072;
      ramEstimate = "~9 GB Q4";
      type = "dense";
      recommended = false;
    };
    "deepseek-r1-distill-14b" = {
      name = "DeepSeek R1 Distill Qwen 14B";
      repo = "bartowski/DeepSeek-R1-Distill-Qwen-14B-GGUF";
      file = "DeepSeek-R1-Distill-Qwen-14B-Q4_K_M.gguf";
      sha256 = null;
      params = "14B";
      contextSize = 32768;
      ramEstimate = "~9 GB Q4";
      type = "dense";
      recommended = false;
    };
    "phi-4" = {
      name = "Phi-4";
      repo = "bartowski/phi-4-GGUF";
      file = "phi-4-Q4_K_M.gguf";
      sha256 = null;
      params = "14B";
      contextSize = 16384;
      ramEstimate = "~9 GB Q4";
      type = "dense";
      recommended = false;
    };
    "gemma3-12b" = {
      name = "Gemma 3 12B Instruct";
      repo = "bartowski/gemma-3-12b-it-GGUF";
      file = "gemma-3-12b-it-Q4_K_M.gguf";
      sha256 = null;
      params = "12B";
      contextSize = 128000;
      ramEstimate = "~8 GB Q4";
      type = "dense";
      recommended = false;
    };
    "qwen2.5-coder-32b" = {
      name = "Qwen 2.5 Coder 32B Instruct";
      repo = "Qwen/Qwen2.5-Coder-32B-Instruct-GGUF";
      file = "qwen2.5-coder-32b-instruct-q4_k_m.gguf";
      sha256 = null;
      params = "32B";
      contextSize = 131072;
      ramEstimate = "~20 GB Q4";
      type = "dense";
      recommended = false;
    };
    "deepseek-r1-distill-32b" = {
      name = "DeepSeek R1 Distill Qwen 32B";
      repo = "bartowski/DeepSeek-R1-Distill-Qwen-32B-GGUF";
      file = "DeepSeek-R1-Distill-Qwen-32B-Q4_K_M.gguf";
      sha256 = null;
      params = "32B";
      contextSize = 32768;
      ramEstimate = "~20 GB Q4";
      type = "dense";
      recommended = false;
    };
    "llama-3.3-70b-iq2" = {
      name = "Llama 3.3 70B Instruct IQ2_M";
      repo = "bartowski/Llama-3.3-70B-Instruct-GGUF";
      file = "Llama-3.3-70B-Instruct-IQ2_M.gguf";
      sha256 = null;
      params = "70B";
      contextSize = 131072;
      ramEstimate = "~24 GB IQ2";
      type = "dense";
      recommended = false;
    };
    # ── Embedding models ─────────────────────────────────────────────────
    "bge-m3" = {
      name = "BGE-M3";
      repo = "gpustack/bge-m3-GGUF";
      file = "bge-m3-Q8_0.gguf";
      # Verified 2026-12-03: matches HF LFS oid and the sha256sum of the live on-disk file.
      sha256 = "950f4a8e5e19477a6d3c26d2f162233c20002c601f75e4b002e3239997821167";
      dimensions = 1024;
      maxTokens = 8192;
      ramEstimate = "~0.6 GB Q8";
      pooling = "cls";
      recommended = true;
    };
    "qwen3-embed-0.6b" = {
      name = "Qwen3 Embedding 0.6B";
      repo = "Qwen/Qwen3-Embedding-0.6B-GGUF";
      file = "Qwen3-Embedding-0.6B-Q8_0.gguf";
      sha256 = null;
      dimensions = 1024;
      maxTokens = 32768;
      ramEstimate = "~0.6 GB Q8";
      pooling = "last";
      recommended = false;
    };
    "qwen3-embed-4b" = {
      name = "Qwen3 Embedding 4B";
      repo = "Qwen/Qwen3-Embedding-4B-GGUF";
      file = "Qwen3-Embedding-4B-Q4_K_M.gguf";
      sha256 = null;
      dimensions = 2560;
      maxTokens = 32768;
      ramEstimate = "~2.3 GB Q4";
      pooling = "last";
      recommended = false;
    };
    "jina-v3" = {
      name = "Jina Embeddings v3";
      repo = "jinaai/jina-embeddings-v3-GGUF";
      file = "jina-embeddings-v3-Q8_0.gguf";
      sha256 = null;
      dimensions = 1024;
      maxTokens = 8192;
      ramEstimate = "~0.8 GB Q8";
      pooling = "mean";
      recommended = false;
    };
    "nomic-embed" = {
      name = "Nomic Embed v1.5";
      repo = "nomic-ai/nomic-embed-text-v1.5-GGUF";
      file = "nomic-embed-text-v1.5.Q8_0.gguf";
      sha256 = null;
      dimensions = 768;
      maxTokens = 8192;
      ramEstimate = "~0.5 GB Q8";
      pooling = "mean";
      recommended = false;
    };
    "all-minilm" = {
      name = "all-MiniLM-L6-v2";
      repo = "sentence-transformers/all-MiniLM-L6-v2";
      file = "all-MiniLM-L6-v2";
      sha256 = null;
      dimensions = 384;
      maxTokens = 512;
      ramEstimate = "~0.1 GB";
      pooling = "mean";
      recommended = false;
    };
    "bge-small-aqdecide" = {
      name = "BGE-Small v1.5 (aq-decide System 1)";
      repo = "CompendiumLabs/bge-small-en-v1.5-gguf";
      file = "bge-small-en-v1.5-q8_0.gguf";
      sha256 = "ec38e8da142596baa913124ae50550de284b6916bf59577ef2f0cb9660c2f514";
      dimensions = 384;
      maxTokens = 512;
      ramEstimate = "~0.04 GB Q8";
      pooling = "cls";
      recommended = false;
    };
  };
in {
  imports = [
    ../services/sota-factory-toolchain.nix
    ../services/ai-sandbox.nix
    ../services/nats.nix
    ../services/openclaw.nix
    ../services/artex.nix
    ../services/temporal.nix
    ../services/container-runtime.nix
    ../services/litellm.nix
    ../services/factory-runner.nix
    ../services/game-dev-cell.nix
    ../services/compute-fabric.nix
  ];
  config = lib.mkMerge [
    (lib.mkIf (roleEnabled && ai.models != []) {
      warnings = [
        "mySystem.aiStack.models is deprecated and ignored for llama.cpp. Set mySystem.aiStack.llamaCpp.model to a GGUF path instead."
      ];
    })

    # ── Phase 20.2: Active model resolution from catalog ────────────────
    # When activeModel is set, resolve it from the model catalog and override
    # the explicit model/huggingFaceRepo/huggingFaceFile/sha256 options.
    (lib.mkIf (roleEnabled && ai.llamaCpp.activeModel != null) {
      mySystem.aiStack.llamaCpp = let
        catalog = ai.llamaCpp.modelCatalog // defaultModelCatalog;
        key = ai.llamaCpp.activeModel;
        entry = catalog.${key} or null;
      in
        lib.mkIf (entry != null) {
          huggingFaceRepo = entry.repo;
          huggingFaceFile = entry.file;
          sha256 = entry.sha256;
          model = "/var/lib/llama-cpp/models/${entry.file}";
          ctxSize = lib.mkOverride 1100 (lib.min entry.contextSize adaptiveChatCtxCap);
        };
      warnings = let
        catalog = ai.llamaCpp.modelCatalog // defaultModelCatalog;
        entry = catalog.${ai.llamaCpp.activeModel} or null;
      in
        lib.optional (entry == null)
        "mySystem.aiStack.llamaCpp.activeModel = \"${ai.llamaCpp.activeModel}\" not found in model catalog. Available: ${lib.concatStringsSep ", " (lib.attrNames (ai.llamaCpp.modelCatalog // defaultModelCatalog))}";
    })

    # ── Phase 20.2: Active embedding model resolution from catalog ──────
    (lib.mkIf (roleEnabled && ai.embeddingServer.activeModel != null) {
      mySystem.aiStack.embeddingServer = let
        catalog = ai.embeddingServer.modelCatalog // defaultModelCatalog;
        key = ai.embeddingServer.activeModel;
        entry = catalog.${key} or null;
      in
        lib.mkIf (entry != null) {
          huggingFaceRepo = entry.repo;
          huggingFaceFile = entry.file;
          sha256 = entry.sha256;
          model = "/var/lib/llama-cpp/models/embed-${entry.file}";
          pooling = entry.pooling;
        };
      mySystem.aiStack.embeddingDimensions = let
        catalog = ai.embeddingServer.modelCatalog // defaultModelCatalog;
        entry = catalog.${ai.embeddingServer.activeModel} or null;
      in
        lib.mkIf (entry != null) entry.dimensions;
    })

    # NOTE: Default catalog entries are provided via defaultModelCatalog in the
    # active model resolution above (lines using `ai.*.modelCatalog // defaultModelCatalog`).
    # User overrides in ai.*.modelCatalog take precedence; the defaultModelCatalog
    # serves as a fallback without needing explicit population here.

    # ── Symlink model path — enables runtime model swapping without rebuild ──
    # When llamaCpp.useSymlink = true, the llama-server always loads from the
    # stable symlink path. The activation script seeds the symlink on first apply.
    # Subsequent swaps are performed by aq-model-switch (no rebuild required).
    # Rule 13: ~/.lean-ctx/config.toml is a mutable hand/lean-ctx-written file, so
    # shell_security is re-asserted each activation. Cause: lean-ctx 3.12.4's
    # default allowlist blocks harness tools (aq-pin-watch, systemctl status, ...).
    (lib.mkIf (cfg.leanCtx.shellSecurity != null) {
      system.activationScripts.leanCtxShellSecurity = {
        deps = ["users"];
        text = ''
          LCX_USER_HOME=${lib.escapeShellArg config.users.users.${cfg.primaryUser}.home}
          LCX_HOME="$LCX_USER_HOME/.lean-ctx"
          if [ -d "$LCX_USER_HOME" ]; then
            # Runs as the user: root must never touch a user-controlled path
            # (symlink -> privileged file). Editor also refuses symlinks/foreign uid.
            ${pkgs.util-linux}/bin/runuser -u ${lib.escapeShellArg cfg.primaryUser} -- \
              ${pkgs.coreutils}/bin/mkdir -p "$LCX_HOME" || true
            ${pkgs.util-linux}/bin/runuser -u ${lib.escapeShellArg cfg.primaryUser} -- \
              ${pkgs.python3}/bin/python3 ${../../../scripts/deploy/lean-ctx-set-shell-security.py} \
              "$LCX_HOME/config.toml" ${cfg.leanCtx.shellSecurity} || true
          fi
        '';
      };
    })

    (lib.mkIf (roleEnabled && llama.useSymlink) {
      mySystem.aiStack.llamaCpp.model = lib.mkForce "${dataDir}/models/active.gguf";
      # Rule 14: something resets /var/lib/llama-cpp to 0700 (root cause open,
      # issues-backlog llama-cpp-state-dir-mode-reset-0700) despite the 0750 tmpfiles
      # rules; members of the llama group (owner, QA gates) must be able to read models.
      system.activationScripts.llamaCppStateDirMode = {
        deps = ["users"];
        text = ''
          for d in ${dataDir} ${dataDir}/models; do
            [ -d "$d" ] && chmod 0750 "$d" || true
          done
        '';
      };

      system.activationScripts.llamaCppActiveSymlink = let
        catalog = llama.modelCatalog // defaultModelCatalog;
        key = llama.activeModel;
        entry = catalog.${key} or null;
        targetFile =
          if entry != null
          then "${dataDir}/models/${entry.file}"
          else "";
      in
        lib.mkIf (entry != null) {
          text = ''
            symlink="${dataDir}/models/active.gguf"
            target="${targetFile}"
            # Only seed symlink if it does not already point somewhere (first apply).
            if [ ! -e "$symlink" ] && [ -f "$target" ]; then
              ln -sf "$target" "$symlink"
              chown -h llama:llama "$symlink" 2>/dev/null || true
              echo "llamaCppActiveSymlink: seeded $symlink -> $target"
            elif [ ! -e "$symlink" ] && [ ! -f "$target" ]; then
              echo "llamaCppActiveSymlink: target not yet downloaded ($target); symlink deferred"
            fi
          '';
          deps = [];
        };
    })

    # ── Symlink embed model path — runtime embedding model swapping ──────────
    (lib.mkIf (roleEnabled && ai.embeddingServer.enable && ai.embeddingServer.useSymlink) {
      mySystem.aiStack.embeddingServer.model = lib.mkForce "${dataDir}/models/active-embed.gguf";
      system.activationScripts.llamaCppEmbedActiveSymlink = let
        catalog = ai.embeddingServer.modelCatalog // defaultModelCatalog;
        key = ai.embeddingServer.activeModel;
        entry = catalog.${key} or null;
        targetFile =
          if entry != null
          then "${dataDir}/models/embed-${entry.file}"
          else "";
      in
        lib.mkIf (entry != null) {
          text = ''
            symlink="${dataDir}/models/active-embed.gguf"
            target="${targetFile}"
            if [ ! -e "$symlink" ] && [ -f "$target" ]; then
              ln -sf "$target" "$symlink"
              chown -h llama:llama "$symlink" 2>/dev/null || true
              echo "llamaCppEmbedActiveSymlink: seeded $symlink -> $target"
            elif [ ! -e "$symlink" ] && [ ! -f "$target" ]; then
              echo "llamaCppEmbedActiveSymlink: target not yet downloaded ($target); symlink deferred"
            fi
          '';
          deps = [];
        };
    })

    (lib.mkIf roleEnabled {
      assertions = [
        {
          assertion = !llama.enable || config.security.apparmor.enable;
          message = "AI stack: llama.cpp requires security.apparmor.enable = true so ai-llama-cpp cannot start unconfined.";
        }
        {
          # sha256 = null is allowed (skips verification; set after first deploy).
          # sha256 = "..." must be 64 hex chars if provided.
          assertion = !hasAutoDownload || llama.sha256 == null || hfSha256Valid;
          message = "mySystem.aiStack.llamaCpp.sha256 must be 64 hex characters when set.";
        }
        {
          # sha256 = null is allowed (skips verification; set after first deploy).
          # sha256 = "..." must be 64 hex chars if provided.
          assertion = !hasEmbedAutoDownload || embed.sha256 == null || embedHfSha256Valid;
          message = "mySystem.aiStack.embeddingServer.sha256 must be 64 hex characters when set.";
        }
        # Phase 11.3.3 — Model allowlist enforcement
        {
          assertion = cfg.aiStack.modelAllowlist == [] || builtins.elem hfRepo cfg.aiStack.modelAllowlist;
          message = "mySystem.aiStack.llamaCpp.huggingFaceRepo \"${hfRepo}\" is not in mySystem.aiStack.modelAllowlist. Add to allowlist or change model repo.";
        }
        {
          assertion = cfg.aiStack.modelAllowlist == [] || builtins.elem embedHfRepo cfg.aiStack.modelAllowlist;
          message = "mySystem.aiStack.embeddingServer.huggingFaceRepo \"${embedHfRepo}\" is not in mySystem.aiStack.modelAllowlist. Add to allowlist or change model repo.";
        }
        {
          # One shared embedding instance (owner 2026-12-03): the dedicated aq-decide process is a second copy.
          assertion = !(cfg.aiStack.aqDecide.embedder.enable && embed.enable);
          message = "mySystem.aiStack.aqDecide.embedder.enable must be false while mySystem.aiStack.embeddingServer.enable is true: one shared embedding instance serves RAG, switchboard and aq-decide.";
        }
        {
          assertion = !sr.enable || cfg.aiStack.modelAllowlist == [] || builtins.elem sr.huggingFaceRepo cfg.aiStack.modelAllowlist;
          message = "mySystem.aiStack.smallResident.huggingFaceRepo \"${sr.huggingFaceRepo}\" is not in mySystem.aiStack.modelAllowlist. Add to allowlist or change model repo.";
        }
        {
          assertion = !cfg.aiStack.aqDecide.embedder.enable || cfg.aiStack.modelAllowlist == [] || builtins.elem cfg.aiStack.aqDecide.embedder.huggingFaceRepo cfg.aiStack.modelAllowlist;
          message = "mySystem.aiStack.aqDecide.embedder.huggingFaceRepo \"${cfg.aiStack.aqDecide.embedder.huggingFaceRepo}\" is not in mySystem.aiStack.modelAllowlist. Add to allowlist or change model repo.";
        }
        # Phase 5.2.4 — hard block: AI stack requires at least 12 GB to load any model.
        {
          assertion = cfg.hardware.systemRamGb >= 12;
          message = "AI stack: minimum 12 GB RAM required (mySystem.hardware.systemRamGb = ${toString cfg.hardware.systemRamGb}). Disable mySystem.roles.aiStack.enable or increase RAM.";
        }
        # Phase 16.1.2 — reject invalid hardwareTier values with a descriptive message.
        # The enum type in options.nix enforces this at parse time; this assertion
        # provides a friendlier context-aware message in the AI stack module itself.
        {
          assertion = builtins.elem cfg.hardwareTier ["nano" "micro" "small" "medium" "large"];
          message = "AI stack: mySystem.hardwareTier = \"${cfg.hardwareTier}\" is not valid. Expected one of: nano micro small medium large. Check nix/lib/hardware-tier.nix or override mySystem.hardwareTier in your host config.";
        }
      ];
      # Phase 5.2.4 — advisory warning: 14B/13B models are marginal below 16 GB.
      # Phase 16.2.2 — warn when configured model likely exceeds 70% of system RAM.
      warnings =
        lib.optional (
          cfg.hardware.systemRamGb
          < 16
          && (lib.hasInfix "14b" (lib.toLower llama.model) || lib.hasInfix "13b" (lib.toLower llama.model))
        ) "AI stack: a 14B/13B model is configured but mySystem.hardware.systemRamGb = ${toString cfg.hardware.systemRamGb} (< 16). Consider Qwen2.5-Coder-7B Q4_K_M instead."
        ++ lib.optional (
          cfg.hardware.systemRamGb
          < 24
          && (lib.hasInfix "70b" (lib.toLower llama.model) || lib.hasInfix "65b" (lib.toLower llama.model))
        ) "AI stack: a 70B/65B model requires ~40 GB RAM but mySystem.hardware.systemRamGb = ${toString cfg.hardware.systemRamGb} (< 24). Inference will likely OOM."
        ++ lib.optional (
          cfg.hardware.systemRamGb
          < 12
          && (lib.hasInfix "32b" (lib.toLower llama.model))
        ) "AI stack: a 32B model requires ~20 GB RAM but mySystem.hardware.systemRamGb = ${toString cfg.hardware.systemRamGb} (< 12).";
    })

    # ── OpenCode CLI overlay ────────────────────────────────────────────────────
    # Provides pkgs.opencode (AI coding agent) + pkgs.models-dev from the
    # nix/pkgs/by-name/ staging area (pending nixpkgs 25.11 inclusion).
    #
    # Note: opencode v1.3.0 has a Bun 1.3.3 bundling bug (undici not defined)
    # that failed the build-time smoke test. This is patched in our local
    # package definition to allow successful inclusion in systemPackages.
    (lib.mkIf roleEnabled {
      nixpkgs.overlays = [
        (import ../../lib/overlays/opencode.nix)
        (import ../../lib/overlays/osint-tools.nix)
      ];
    })

    # iGPU offload patch default from host facts: an APU (accelerationClass *-apu-*)
    # or an iGPU with no dGPU. A dGPU+iGPU host keeps upstream device selection.
    (lib.mkIf roleEnabled {
      mySystem.aiStack.llamaCpp.vulkanAllowIgpuOffload = lib.mkDefault (
        (cfg.hardware.gpuVendor == "none" && cfg.hardware.igpuVendor != "none")
        || (cfg.hardware.accelerationClass != null && lib.hasInfix "-apu-" cfg.hardware.accelerationClass)
      );
    })

    # ── Phase 20.1 — llama.cpp version tracking overlay ────────────────────────
    # When trackLatest = true, build llama.cpp from source using the pinned
    # version in nix/pins/llama-cpp.json. This allows tracking upstream releases
    # independently of nixpkgs channel updates.
    # Update the pin with: scripts/ai/update-llama-cpp.sh
    (lib.mkIf (roleEnabled && llama.trackLatest) {
      nixpkgs.overlays = [
        (import ../../lib/overlays/llama-cpp-latest.nix {
          pinFile = ../../pins/llama-cpp.json;
          useFallback = llama.useFallback;
          # GPU acceleration flags based on resolved acceleration mode
          enableVulkan = resolvedAccel == "vulkan";
          enableRocm = resolvedAccel == "rocm"; # Upstream nixpkgs rocmPackages
          enableCuda = resolvedAccel == "cuda";
          vulkanAllowIgpuOffload = llama.vulkanAllowIgpuOffload;
          inherit rocmGpuTargets;
        })
      ];
    })

    # Phase 16.5.1 — aarch64 NEON build of llama.cpp.
    # Inject the overlay only on aarch64-linux; on x86_64 it is a no-op.
    # The overlay patches cmakeFlags to enable NEON and disable Metal/OpenCL.
    # Applied after the version overlay so NEON flags compose correctly.
    (lib.mkIf (roleEnabled && config.nixpkgs.hostPlatform.isAarch64) {
      nixpkgs.overlays = [
        (import ../../lib/overlays/llama-cpp-aarch64.nix)
      ];
    })

    # ── llama.cpp — active when llamaCpp.enable regardless of backend ─────────
    # The llama-server provides an OpenAI-compatible HTTP API on :8080.
    # Model path is controlled by mySystem.aiStack.llamaCpp.model; the unit
    # starts automatically once a GGUF file exists at that path.
    (lib.mkIf (roleEnabled && llama.enable) {
      users.groups.llama = {};
      users.users.llama = {
        isSystemUser = true;
        group = "llama";
        description = "llama.cpp inference server";
        home = "/var/lib/llama-cpp";
        # tmpfiles owns the model tree; systemd owns each writable runtime directory.
        # GPU access requires video/render groups for Vulkan/ROCm/CUDA
        extraGroups = lib.optionals (resolvedAccel == "vulkan" || resolvedAccel == "rocm" || resolvedAccel == "cuda") [
          "video"
          "render"
        ];
      };
      users.users.${cfg.primaryUser}.extraGroups = lib.mkAfter ["llama" "ai-stack"];

      systemd.tmpfiles.rules = [
        "d /var/lib/llama-cpp 0750 root llama -"
        "d /var/lib/llama-cpp/models 0750 root llama -"
        # Top 10 #7 / FE-9 (SARIA): persistent NVMe KV slot-save cache
        "d /var/lib/llama-cpp/kv-cache 0750 llama llama -"
        # Log directory writable by llama service
        "d /var/log/llama-cpp 0750 llama llama -"
        # Phase B: Persistent worktrees for multi-agent isolation
        "d /var/lib/nixos-ai-stack/worktrees 0750 ${cfg.primaryUser} users -"
      ];

      systemd.services.llama-cpp = {
        description = "llama.cpp OpenAI-compatible inference server";
        wantedBy = ["multi-user.target"];
        after = ["network.target"];
        # Always restart daemon cleanly when the pinned/overlaid llama-cpp derivation changes.
        restartTriggers = [llamaPkg];
        # Skip cleanly until the GGUF model is fetched so fresh-host switch does not fail/timeout.
        unitConfig.ConditionPathExists = llama.model;
        partOf = ["ai-stack.target"];
        serviceConfig = {
          Type = "simple";
          User = "llama";
          Group = "llama";
          Restart = "on-failure";
          RestartSec = "5s";
          # P1 (resource audit 2026-08-26): the 24.5GB Q5_K_S model on 27GB RAM runs
          # the system near memory pressure — llama-server was observed with oom_score
          # 733 and part of its RSS swapped. Bias the OOM killer strongly AWAY from the
          # inference server so a desktop/QA memory spike sheds a browser tab or a
          # dashboard worker instead of killing the model mid-load. NOT mlock: locking
          # 24.5GB on 27GB would guarantee a desktop OOM; OOM-protection is the safe lever.
          OOMScoreAdjust = -900;
          ManagedOOMPreference = "omit";
          # Phase 172-B + P1: startup timeout covers full model-load time. Raised
          # 180->300 for the 24.5GB Q5_K_S — a larger GGUF, and first load may page in
          # from disk under memory pressure, exceeding the old 90s/180s (22GB) budget.
          TimeoutStartSec = "300";
          # Create the build-scoped KV slot cache dir (0750 llama:llama) so stale
          # slot files from older llama-cpp builds never break startup.
          ExecStartPre = "${pkgs.coreutils}/bin/install -d -m 0750 ${lib.escapeShellArg llamaKvCacheDir}";
          # Phase 172-B: poll /health until model is loaded and serving.
          # systemd marks the service active only after this probe succeeds,
          # so ai-hybrid-coordinator (after=llama-cpp.service) starts only when
          # the model is genuinely ready for inference.
          # Unbounded on purpose: TimeoutStartSec bounds the whole start including this
          # probe. A fixed internal cap (was 60x2s ~= 120s) undercut it, so loads slowed
          # by memory pressure failed the probe and looped restarts (incident 629a1f1c).
          ExecStartPost = pkgs.writeShellScript "llama-cpp-ready-probe" ''
            until ${pkgs.curl}/bin/curl -sf "http://127.0.0.1:${toString llama.port}/health" >/dev/null 2>&1; do
              ${pkgs.coreutils}/bin/sleep 2
            done
          '';
          StateDirectory = ["llama-cpp/runtime" "llama-cpp/kv-cache"];
          ReadWritePaths = [llamaKvCacheRoot];
          RuntimeDirectory = "llama-cpp";
          # Phase 5.2.2: allow model weights to be locked in RAM (mlockall).
          # Prevents OS from paging out model pages during inference under pressure.
          LimitMEMLOCK = "infinity";
          # Q-06: Protect llama-server model weights from swap-out on 27GB UMA host
          # while keeping --load-mode mmap (required by RADV Renoir iGPU to avoid
          # Vulkan_Host GTT exhaustion). MemoryLow soft-protects 14G of resident
          # model pages from background reclaim; MemorySwapMax=0 stops 3+ GiB swap.
          MemoryAccounting = true;
          MemoryLow = "14G";
          MemorySwapMax = 0;
          # Gemini finding (2026-05-23): soft fd limit defaults to 1024.
          # 35B model + mmap + concurrent connections can exhaust this under load.
          LimitNOFILE = "65535";
          # GPU backend environment for Vulkan/ROCm acceleration.
          Environment = gpuEnvList ++ lib.optional (resolvedAccel == "vulkan") "XDG_CACHE_HOME=/var/lib/llama-cpp/runtime/.cache";
          # Phase 13.1.3 — inference server never needs internet access;
          # model weights are fetched by a separate dedicated download service.
          IPAddressAllow = ["127.0.0.1/8" "::1/128"];
          IPAddressDeny = ["any"];
          RestrictAddressFamilies = ["AF_UNIX" "AF_INET" "AF_INET6"];
          CapabilityBoundingSet = ["CAP_IPC_LOCK"];
          # Security hardening
          PrivateTmp = true;
          NoNewPrivileges = true;
          AppArmorProfile = "ai-llama-cpp";
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          ProtectKernelTunables = true;
          ProtectKernelModules = true;
          ProtectControlGroups = true;
          RestrictNamespaces = true;
          RestrictSUIDSGID = true;
          # GPU access requires /dev access
          PrivateDevices = false;
          # Phase 21.2 — Enable Prometheus metrics endpoint on /metrics.
          # Exposes token throughput, latency histograms, slot utilization, KV cache stats.
          ExecStart = lib.concatStringsSep " " ([
              llamaServerExec
              "--host"
              (lib.escapeShellArg llama.host)
              "--port"
              (toString llama.port)
              "--model"
              (lib.escapeShellArg llama.model)
              "--ctx-size"
              (toString llama.ctxSize)
              "--metrics"
              # Idle slot polling logs at INFO; retain warnings and errors.
              "--log-verbosity"
              "2"
            ]
            ++ (
              if effectiveLlamaSpecType != ""
              then
                [
                  "--spec-type"
                  effectiveLlamaSpecType
                ]
                ++ (lib.optionals (lib.hasPrefix "draft-" effectiveLlamaSpecType) [
                  "--spec-draft-n-max"
                  (toString llama.specDraftNMax)
                  "--spec-draft-n-min"
                  (toString llama.specDraftNMin)
                ])
                ++ (lib.optionals (lib.hasPrefix "draft-" effectiveLlamaSpecType && llama.specDraftModel != null) [
                  "--spec-draft-model"
                  (lib.escapeShellArg llama.specDraftModel)
                ])
              else []
            )
            # Phase 66.1 / Wave 4D: KV cache quantization — halves KV RAM on Renoir APU
            # (--cache-type-k q8_0 --cache-type-v q8_0 by default via options.nix kvCacheType).
            # --flash-attn on is required by llama.cpp when KV cache quantization is enabled.
            ++ (lib.optionals (llama.kvCacheType != "") [
              "--flash-attn"
              "on"
              "--cache-type-k"
              llama.kvCacheType
              "--cache-type-v"
              llama.kvCacheType
            ])
            # Hybrid DeltaNet/SSM models do not support KV-shift --cache-reuse; omit it there.
            ++ (lib.optionals (llamaHasCacheReuse && llama.cacheReuse != null && llama.cacheReuse > 0 && llama.modelArchitecture != "moe_hybrid_ssm") [
              "--cache-reuse"
              (toString llama.cacheReuse)
            ])
            # Top 10 #7 / FE-9 (SARIA): persistent NVMe KV slot-save across restarts/idle,
            # version-keyed by llamaPkg store basename so stale slot files never mismatch.
            ++ (lib.optionals llamaHasSlotSavePath [
              "--slot-save-path"
              llamaKvCacheDir
            ])
            # b12503+ replaced --mmap/--mlock with --load-mode, and its "auto" mode drops
            # mmap when a device reports no mmap support (RADV Renoir iGPU does). The CPU
            # layers then land in a pinned Vulkan_Host buffer larger than GTT, and the
            # model load ends in "device lost". Force mmap, as older builds did by default.
            # Gated on the built package version: the b9222 fallback pin and nixpkgs' llama-cpp
            # reject --load-mode, mmap is their default, and they still take --mlock.
            ++ (
              if lib.versionAtLeast llamaPkg.version "12503"
              then [
                "--load-mode"
                (
                  if llama.mlock
                  then "mmap+mlock"
                  else "mmap"
                )
              ]
              else lib.optionals llama.mlock ["--mlock"]
            )
            ++ (map lib.escapeShellArg llamaArgs));
        };
      };

      # Idle-priority KV-cache prefix warmup & slot persistence after llama-cpp starts.
      # Sends a tiny 1-token DirectRunner micro-grounding + canonical prefix warmup and
      # persists slot 0 to /var/lib/llama-cpp/kv-cache/ouros-system-prefix-<sha8>.bin
      # without contending with interactive workloads.
      systemd.services.llama-cpp-kv-warm = {
        description = "Idle-priority KV-cache prefix warmup and slot persistence for llama.cpp";
        after = ["llama-cpp.service"];
        wants = ["llama-cpp.service"];
        wantedBy = ["llama-cpp.service"];
        environment = {
          LLAMA_URL = "http://${llama.host}:${toString llama.port}";
          LLAMA_PORT = toString llama.port;
          HARNESS_GROUNDING_FILE = "${../../../config/local-agent-grounding-micro.md}";
          PYTHONPATH = "${../../../ai-stack/mcp-servers}";
        };
        serviceConfig = {
          Type = "oneshot";
          RemainAfterExit = false;
          CPUSchedulingPolicy = "idle";
          IOSchedulingClass = "idle";
          Nice = 19;
          DynamicUser = true;
          NoNewPrivileges = true;
          PrivateTmp = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          IPAddressDeny = "any";
          IPAddressAllow = "localhost";
          ExecStart = "${pkgs.python3}/bin/python3 ${../../../scripts/ai/aq-llama-warm} --restore-first --json";
        };
      };

      # Model fetch timer — downloads the GGUF from HuggingFace on a schedule,
      # NOT during boot. Boot must never block on a multi-GB download.
      # The download runs as a timer-triggered oneshot, retries daily.
      # Check progress / errors with: journalctl -u llama-cpp-model-fetch -f
      # Trigger manually: sudo systemctl start llama-cpp-model-fetch
      systemd.services.llama-cpp-model-fetch = {
        description = "llama.cpp model download (scheduled, not blocking boot)";
        after = ["network-online.target" "local-fs.target"];
        wants = ["network-online.target"];
        # NOT wantedBy multi-user.target — runs via timer, not boot
        serviceConfig = {
          Type = "oneshot";
          RemainAfterExit = false;
          User = "root";
          StateDirectory = "aq-model-provenance-main";
          StateDirectoryMode = "0700";
          ExecStart = pkgs.writeShellScript "llama-model-fetch" (''
              set -euo pipefail
              ${trustedModelPaths}
              model=${lib.escapeShellArg llama.model}
              model_dir="$(dirname -- "$model")"
              if [ "$(basename "$model")" = "active.gguf" ] && [ -n "${hfFile}" ]; then
                # The runtime server may load through the stable active.gguf
                # symlink, but fetch/metadata must validate the concrete
                # catalog file. Otherwise the fetch service sees the symlink
                # itself, treats its missing active.gguf.source-meta as drift,
                # and starts a multi-GB replacement download on every deploy.
                model="$model_dir/${hfFile}"
              fi
              model_dir="$(dirname -- "$model")"
              model_meta="$model.source-meta"
              # s1c (END-TO-END-BARE-METAL-PLAN.md) finding: this preamble runs
              # unconditionally (even when hasAutoDownload=false — huggingFaceRepo
              # unset, a manually-placed model, per that option's own documented
              # "null = disable automatic download" mode), but hfRepo above is the
              # raw nullable option value — unlike hfFile/hfSha256 (already
              # normalized to safe strings just above), interpolating it directly
              # previously failed eval ("cannot coerce null to a string") for any
              # aiStack host that doesn't set huggingFaceRepo.
              desired_ref="${
                if hfRepo != null
                then hfRepo
                else ""
              }:${hfFile}:${hfSha256}"

              check_model_directory "$model_dir" yes

              if retain_existing_model "$model" "$model_meta" "$desired_ref" \
                  ${lib.escapeShellArg hfFile} ${lib.escapeShellArg (lib.toLower hfSha256)} ${lib.escapeShellArg (
                if hfRepo != null
                then hfRepo
                else ""
              )}; then
                echo "llama-cpp: model filename matches requested source; metadata recorded ($model)"
                exit 0
              fi
              if [ -f "$model" ]; then
                echo "llama-cpp: existing model could not be retained; checking for a verified replacement"
              fi

            ''
            + (
              if hasAutoDownload
              then ''
                hf_url="https://huggingface.co/${hfRepo}/resolve/main/${hfFile}"
                echo "llama-cpp: downloading model from $hf_url"
                echo "llama-cpp: destination: $model"

                # Key the resumable .part filename to source ref + expected sha256 so changing
                # sources never resumes bytes from a different artifact.
                part_key="$(printf '%s' "$desired_ref:${
                  if hfSha256Valid
                  then hfSha256
                  else "unpinned"
                }" | ${pkgs.coreutils}/bin/sha256sum | ${pkgs.coreutils}/bin/cut -c1-12)"
                tmp="$model.$part_key.part"

                # HuggingFace authentication: check for token in standard locations
                hf_token="''${HF_TOKEN:-}"
                hf_token_file="$HOME/.cache/huggingface/token"
                if [ -z "$hf_token" ] && [ -f "$hf_token_file" ]; then
                  hf_token="$(cat "$hf_token_file" 2>/dev/null | tr -d '[:space:]')"
                fi
                hf_auth_args=()
                if [ -n "$hf_token" ]; then
                  hf_auth_args=(-H "Authorization: Bearer $hf_token")
                  echo "llama-cpp: using HuggingFace authentication"
                fi

                # Use HTTP/1.1 + resume (-C -) + stall detection to avoid HTTP/2 stream
                # resets (curl exit 92) and fixed wall-clock timeouts on large GGUF files.
                ${pkgs.curl}/bin/curl \
                  --http1.1 \
                  --fail \
                  --location \
                  --continue-at - \
                  --retry 10 \
                  --retry-all-errors \
                  --retry-delay 15 \
                  --retry-connrefused \
                  --connect-timeout 30 \
                  --speed-limit 10240 \
                  --speed-time 120 \
                  --silent \
                  --show-error \
                  --output "$tmp" \
                  "''${hf_auth_args[@]}" \
                  "$hf_url"

                sz=$(stat -c%s "$tmp" 2>/dev/null || echo 0)
                if [ "$sz" -lt 1048576 ]; then
                  echo "llama-cpp: download appears corrupt ($sz bytes) — check HF repo/file config" >&2
                  rm -f "$tmp"
                  exit 1
                fi

                actual_sha="$(${pkgs.coreutils}/bin/sha256sum "$tmp" | ${pkgs.gawk}/bin/awk '{print $1}')"
                echo "llama-cpp: sha256 = $actual_sha"
                ${
                  # Only verify if sha256 was provided; if null, print hash for user to record.
                  if hfSha256Valid
                  then ''
                    expected_sha="${hfSha256}"
                    if [ "$actual_sha" != "$expected_sha" ]; then
                      echo "llama-cpp: SHA256 mismatch for downloaded model" >&2
                      echo "expected: $expected_sha" >&2
                      echo "actual:   $actual_sha" >&2
                      rm -f "$tmp"
                      exit 1
                    fi
                    echo "llama-cpp: SHA256 verified"
                  ''
                  else ''
                    echo "llama-cpp: WARNING — no sha256 configured; add the hash above to facts.nix to enable integrity checking"
                  ''
                }

                # Phase 11.3 — Model Weight Integrity: Run safety verification
                # This checks for pickle magic bytes and records provenance metadata.
                echo "llama-cpp: running Phase 11.3 model safety verification..."
                publish_verified_model "$tmp" "$model" ${lib.escapeShellArg hfRepo}
                write_model_source_meta "$model_meta" "$desired_ref"
                trap - EXIT
                echo "llama-cpp: model ready ($sz bytes) at $model"
              ''
              else ''
                echo "llama-cpp: model not found at $model" >&2
                echo "llama-cpp: set mySystem.aiStack.llamaCpp.huggingFaceRepo to enable auto-download" >&2
                echo "llama-cpp: or place the GGUF manually, then: systemctl start llama-cpp" >&2
                # Exit 0 so llama-cpp.service is not blocked on a missing option.
                exit 0
              ''
            ));
        };
      };

      networking.firewall.allowedTCPPorts = lib.mkIf ai.listenOnLan (
        [llama.port]
        ++ lib.optional swb.enable swb.port
        ++ lib.optional (ai.ui.enable && hasOpenWebui) ports.openWebui
        ++ lib.optional (ai.vectorDb.enable && hasQdrant) ports.qdrantHttp
        ++ lib.optional (ai.vectorDb.enable && hasQdrant) ports.qdrantGrpc
      );

      # Phase 3.5 — Suspend/resume recovery for llama-cpp inference server.
      # ROCm GPU state can become invalid after suspend; restart llama-cpp to
      # reinitialize the GPU context cleanly. Uses systemd sleep hooks.
      #
      # --no-block: the restart is synchronous by default, so on the APU a cold
      # GPU re-init (minutes) can exceed the job timeout or transiently fail the
      # readiness probe, latching this oneshot into `failed` even though
      # llama-cpp recovers seconds later (trips QA phase-0 "no AI units failed").
      # This hook's job is to TRIGGER the restart, not to own llama-cpp readiness
      # — llama-cpp.service tracks its own health/restart policy. Fire-and-forget.
      systemd.services.llama-cpp-resume = {
        description = "Restart llama.cpp after system resume";
        wantedBy = ["sleep.target"];
        after = ["sleep.target"];
        serviceConfig = {
          Type = "oneshot";
          # Health-gated: restart only if llama-cpp is not serving ~60s after resume
          # (Vulkan backend usually survives suspend; an unconditional restart killed
          # in-flight delegated tasks). Fallback keeps the --no-block semantics.
          ExecStart = "${pkgs.bash}/bin/bash ${config.mySystem.mcpServers.repoPath}/scripts/ai/aq-llama-resume-gate";
          Environment = [
            "LLAMA_BASE_URL=http://127.0.0.1:${toString llama.port}"
            "RESUME_WAIT_S=60"
            "RESUME_RESTART_CMD=${pkgs.systemd}/bin/systemctl restart --no-block llama-cpp.service"
            "PATH=${lib.makeBinPath [pkgs.curl pkgs.coreutils pkgs.systemd]}"
          ];
        };
      };

      # Keep model files private, but grant explicit read access to the
      # primary desktop user for local desktop clients (e.g. GPT4All).
      systemd.services.ai-local-model-access = {
        description = "Grant primary user ACL access to local llama.cpp models";
        wantedBy = ["multi-user.target"];
        # Model fetch no longer blocks boot — ACLs applied at boot regardless
        serviceConfig = {
          Type = "oneshot";
          RemainAfterExit = true;
          User = "root";
          ExecStart = pkgs.writeShellScript "ai-local-model-access" ''
            set -euo pipefail
            model_root="/var/lib/llama-cpp"
            model_dir="/var/lib/llama-cpp/models"

            if ! id "${cfg.primaryUser}" >/dev/null 2>&1; then
              exit 0
            fi
            if [ ! -d "$model_dir" ]; then
              exit 0
            fi

            ${pkgs.acl}/bin/setfacl -m "u:${cfg.primaryUser}:r-x" "$model_root" "$model_dir"
            ${pkgs.acl}/bin/setfacl -d -m "u:${cfg.primaryUser}:r-x" "$model_dir"
            find "$model_dir" -type f -print0 | xargs -0 -r ${pkgs.acl}/bin/setfacl -m "u:${cfg.primaryUser}:r--"
          '';
        };
      };
    })

    # ── Open WebUI ────────────────────────────────────────────────────────────
    (lib.mkIf (roleEnabled && ai.ui.enable && hasOpenWebui) {
      services.open-webui = {
        enable = true;
        host = listenAddr;
        port = ports.openWebui;
        environment = openWebuiEnv;
      };
    })

    # ── Dedicated embedding server — separate llama.cpp instance on :8081 ──────
    # Serves /v1/embeddings for RAG ingestion (Qdrant) and Open WebUI.
    # Uses a small, fast embedding model (e.g. nomic-embed-text-v1.5 ~274 MB)
    # rather than the larger chat model so inference and embedding don't contend.
    (lib.mkIf (roleEnabled && embed.enable) {
      # Embedding model fetch — scheduled, not blocking boot.
      systemd.services.llama-cpp-embed-model-fetch = {
        description = "llama.cpp embedding model download (scheduled, not blocking boot)";
        after = ["network-online.target" "local-fs.target"];
        wants = ["network-online.target"];
        # NOT wantedBy multi-user.target — runs via timer or manual trigger
        serviceConfig = {
          Type = "oneshot";
          RemainAfterExit = false;
          User = "root";
          StateDirectory = "aq-model-provenance-embed";
          StateDirectoryMode = "0700";
          ExecStart = pkgs.writeShellScript "llama-embed-model-fetch" (''
              set -euo pipefail
              ${trustedModelPaths}
              model=${lib.escapeShellArg embed.model}
              model_dir="$(dirname -- "$model")"
              model_meta="$model.source-meta"
              desired_ref="${
                if embedHfRepo != null
                then embedHfRepo
                else ""
              }:${embedHfFile}:${embedHfSha256}"
              check_model_directory "$model_dir" yes

              if retain_existing_model "$model" "$model_meta" "$desired_ref" \
                  ${lib.escapeShellArg embedHfFile} ${lib.escapeShellArg (lib.toLower embedHfSha256)} ${lib.escapeShellArg (
                if embedHfRepo != null
                then embedHfRepo
                else ""
              )}; then
                echo "llama-cpp-embed: verified model and provenance available at $model"
                exit 0
              fi
              if [ -f "$model" ]; then
                echo "llama-cpp-embed: existing model could not be retained; checking for a verified replacement"
              fi

            ''
            + (
              if hasEmbedAutoDownload
              then ''
                hf_url="https://huggingface.co/${embedHfRepo}/resolve/main/${embedHfFile}"
                echo "llama-cpp-embed: downloading from $hf_url"
                echo "llama-cpp-embed: destination: $model"

                part_key="$(printf '%s' "$desired_ref:${
                  if embedHfSha256Valid
                  then embedHfSha256
                  else "unpinned"
                }" | ${pkgs.coreutils}/bin/sha256sum | ${pkgs.coreutils}/bin/cut -c1-12)"
                tmp="$model.$part_key.part"

                # HuggingFace authentication: check for token in standard locations
                hf_token="''${HF_TOKEN:-}"
                hf_token_file="$HOME/.cache/huggingface/token"
                if [ -z "$hf_token" ] && [ -f "$hf_token_file" ]; then
                  hf_token="$(cat "$hf_token_file" 2>/dev/null | tr -d '[:space:]')"
                fi
                hf_auth_args=()
                if [ -n "$hf_token" ]; then
                  hf_auth_args=(-H "Authorization: Bearer $hf_token")
                  echo "llama-cpp-embed: using HuggingFace authentication"
                fi

                ${pkgs.curl}/bin/curl \
                  --http1.1 \
                  --fail \
                  --location \
                  --continue-at - \
                  --retry 10 \
                  --retry-all-errors \
                  --retry-delay 15 \
                  --retry-connrefused \
                  --connect-timeout 30 \
                  --speed-limit 10240 \
                  --speed-time 120 \
                  --silent \
                  --show-error \
                  --output "$tmp" \
                  "''${hf_auth_args[@]}" \
                  "$hf_url"

                sz=$(stat -c%s "$tmp" 2>/dev/null || echo 0)
                if [ "$sz" -lt 1048576 ]; then
                  echo "llama-cpp-embed: download appears corrupt ($sz bytes)" >&2
                  rm -f "$tmp"
                  exit 1
                fi

                actual_sha="$(${pkgs.coreutils}/bin/sha256sum "$tmp" | ${pkgs.gawk}/bin/awk '{print $1}')"
                echo "llama-cpp-embed: sha256 = $actual_sha"
                ${
                  # Only verify if sha256 was provided; if null, print hash for user to record.
                  if embedHfSha256Valid
                  then ''
                    expected_sha="${embedHfSha256}"
                    if [ "$actual_sha" != "$expected_sha" ]; then
                      echo "llama-cpp-embed: SHA256 mismatch for downloaded model" >&2
                      echo "expected: $expected_sha" >&2
                      echo "actual:   $actual_sha" >&2
                      rm -f "$tmp"
                      exit 1
                    fi
                    echo "llama-cpp-embed: SHA256 verified"
                  ''
                  else ''
                    echo "llama-cpp-embed: WARNING — no sha256 configured; add the hash above to facts.nix to enable integrity checking"
                  ''
                }

                # Phase 11.3 — Model Weight Integrity: Run safety verification
                # This checks for pickle magic bytes and records provenance metadata.
                echo "llama-cpp-embed: running Phase 11.3 model safety verification..."
                publish_verified_model "$tmp" "$model" ${lib.escapeShellArg embedHfRepo}
                write_model_source_meta "$model_meta" "$desired_ref"
                trap - EXIT
                echo "llama-cpp-embed: model ready ($sz bytes) at $model"
              ''
              else ''
                echo "llama-cpp-embed: model not found at $model" >&2
                echo "llama-cpp-embed: set mySystem.aiStack.embeddingServer.huggingFaceRepo to enable auto-download" >&2
                exit 0
              ''
            ));
        };
      };

      # Embedding inference server — llama.cpp with --embedding flag only.
      # Chat completions are intentionally disabled on this instance.
      systemd.services.llama-cpp-embed = {
        description = "llama.cpp embedding server (:${toString embed.port})";
        wantedBy = ["multi-user.target"];
        after = ["network.target"];
        restartTriggers = [llamaPkg];
        # Skip cleanly until the embedding GGUF model is fetched so fresh-host switch does not fail.
        unitConfig.ConditionPathExists = embed.model;
        partOf = ["ai-stack.target"];
        serviceConfig = {
          Type = "simple";
          User = "llama";
          Group = "llama";
          Restart = "on-failure";
          RestartSec = "5s";
          StateDirectory = "llama-cpp/runtime";
          RuntimeDirectory = "llama-cpp-embed";
          LimitMEMLOCK = "infinity";
          # Measured MemoryPeak 825 MB (bge-m3 Q8, parallel 4, 2026-12-03); 1536M is ~1.9x headroom.
          # Keep weights resident and block swap-out (previously drifted to 184 MiB swap).
          MemoryAccounting = true;
          MemoryLow = "768M";
          MemoryMax = "1536M";
          MemorySwapMax = 0;
          # Phase 13.1.3 — embedding server needs no internet access.
          IPAddressAllow = ["127.0.0.1/8" "::1/128"];
          IPAddressDeny = ["any"];
          Environment = gpuEnvList;
          # Security hardening
          PrivateTmp = true;
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          ProtectKernelTunables = true;
          ProtectKernelModules = true;
          ProtectControlGroups = true;
          RestrictNamespaces = true;
          RestrictSUIDSGID = true;
          PrivateDevices = false;
          # Phase 21.2 — Enable Prometheus metrics endpoint on /metrics.
          ExecStart = lib.concatStringsSep " " ([
              llamaServerExec
              "--host"
              (lib.escapeShellArg llama.host)
              "--port"
              (toString embed.port)
              "--model"
              (lib.escapeShellArg embed.model)
              "--embedding" # embedding-only mode; disables chat completions
              "--pooling"
              embed.pooling
              "--ctx-size"
              (toString embed.ctxSize)
              "--metrics"
            ]
            ++ (lib.optionals (!embedHasGpuLayersArg) [
              "--n-gpu-layers"
              (toString embed.gpuLayers)
            ])
            ++ (map lib.escapeShellArg embed.extraArgs));
        };
      };

      networking.firewall.allowedTCPPorts = lib.mkIf ai.listenOnLan [
        embed.port
      ];
    })

    # ── SMALL_RESIDENT tier — CPU-only llama.cpp instance (model_tier.py) ─────
    # Consumer: scripts/ai/lib/dispatch.py DirectRunner routes SMALL_RESIDENT task classes here
    # via LLAMA_SMALL_RESIDENT_URL (fail-open to the main model). Sizing: scripts/ai/lib/model_budget.py.
    # Start order: timer -> fetch (hash-verified) -> service starts.
    (lib.mkIf (roleEnabled && sr.enable) {
      environment.variables = {
        LLAMA_SMALL_RESIDENT_URL = "http://127.0.0.1:${toString sr.port}";
        LLAMA_SMALL_RESIDENT_MAX_TOKENS = toString sr.maxRoutedTokens;
        LLAMA_SMALL_RESIDENT_SLOT_TOKENS = toString (sr.ctxSize / sr.parallel);
      };

      systemd.services.llama-cpp-small-resident-model-fetch = {
        description = "SMALL_RESIDENT GGUF download (sha256-pinned, scheduled, not blocking boot)";
        restartTriggers = [srModelPin];
        after = ["network-online.target" "local-fs.target"];
        wants = ["network-online.target"];
        serviceConfig = {
          Type = "oneshot";
          User = "root";
          StateDirectory = "aq-model-provenance-small-resident";
          StateDirectoryMode = "0700";
          Restart = "no";
          # Start the server only after this unit verified the pinned hash (also covers a replaced file).
          ExecStartPost = "+${pkgs.systemd}/bin/systemctl start --no-block llama-cpp-small-resident.service";
          ExecStart = pkgs.writeShellScript "llama-small-resident-model-fetch" ''
            set -euo pipefail
            ${trustedModelPaths}
            model=${lib.escapeShellArg sr.model}
            want=${lib.toLower sr.sha256}
            model_dir="$(dirname -- "$model")"
            check_model_directory "$model_dir" yes
            model_sha256() {
              ${pkgs.coreutils}/bin/sha256sum -- "$1" | ${pkgs.gawk}/bin/awk '{print $1}'
            }
            if trusted_model_file "$model" && [ "$(model_sha256 "$model")" = "$want" ] &&
               ${pkgs.jq}/bin/jq -e --arg path "$model" --arg sha "$want" \
                 '.model_path == $path and .sha256 == $sha' "$STATE_DIRECTORY/provenance.json" >/dev/null 2>&1; then
              echo "small-resident: model present and hash matches"
              exit 0
            fi
            tmp="$(mktemp "$model_dir/.fetch-small-XXXXXX")"
            trap 'rm -f -- "$tmp"' EXIT
            # A legacy inode may still be writable by an existing open handle.
            # Verify a private copy and publish that inode instead.
            if ! { [ -f "$model" ] && [ ! -L "$model" ] &&
                   cp --reflink=auto -- "$model" "$tmp" && [ "$(model_sha256 "$tmp")" = "$want" ]; }; then
              ${pkgs.curl}/bin/curl --location --retry 5 --retry-delay 10 --retry-connrefused \
                --connect-timeout 30 --max-time 3600 --output "$tmp" \
                "https://huggingface.co/${sr.huggingFaceRepo}/resolve/main/${sr.huggingFaceFile}"
              actual="$(model_sha256 "$tmp")"
              if [ "$actual" != "$want" ]; then
                echo "small-resident: SHA256 mismatch (expected $want, got $actual)" >&2
                exit 1
              fi
            fi
            publish_verified_model "$tmp" "$model" ${lib.escapeShellArg sr.huggingFaceRepo}
            trap - EXIT
            echo "small-resident: model ready at $model"
          '';
        };
      };

      systemd.timers.llama-cpp-small-resident-model-fetch = {
        wantedBy = ["timers.target"];
        # Rearm the short delay even when the fetch oneshot has already exited.
        restartTriggers = [srModelPin];
        timerConfig = {
          OnActiveSec = "2min";
          OnBootSec = "2min";
          OnCalendar = "hourly";
          Unit = "llama-cpp-small-resident-model-fetch.service";
        };
      };

      # AQ_SUSPEND_CONTRACT: llama-cpp-small-resident
      systemd.services.llama-cpp-small-resident = {
        description = "llama.cpp SMALL_RESIDENT tier server (:${toString sr.port}, CPU-only)";
        after = ["network.target"];
        partOf = ["ai-stack.target"];
        restartTriggers = [llamaPkg];
        serviceConfig = {
          Type = "simple";
          User = "llama";
          Group = "llama";
          Restart = "on-failure";
          RestartSec = "5s";
          # Never serve a GGUF that does not match the current pin; a mismatch skips the start (not a failure loop).
          ExecCondition = pkgs.writeShellScript "llama-small-resident-verify" ''
            set -euo pipefail
            ${trustedModelPaths}
            model=${lib.escapeShellArg sr.model}
            check_model_directory "$(dirname -- "$model")" no
            trusted_model_file "$model"
            [ "$(${pkgs.coreutils}/bin/sha256sum -- "$model" | ${pkgs.gawk}/bin/awk '{print $1}')" = "${lib.toLower sr.sha256}" ]
          '';
          TimeoutStartSec = "300";
          StateDirectory = "llama-cpp/runtime";
          RuntimeDirectory = "llama-cpp-small-resident";
          LimitMEMLOCK = "infinity";
          # Keep SMALL_RESIDENT weights resident and prevent swap-out (previously drifted to 220 MiB swap).
          MemoryAccounting = true;
          MemoryLow = "1500M";
          MemoryMax = sr.memoryMax;
          MemorySwapMax = 0;
          IPAddressAllow = ["127.0.0.1/8" "::1/128"];
          IPAddressDeny = ["any"];
          Environment = gpuEnvList;
          PrivateTmp = true;
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          ProtectKernelTunables = true;
          ProtectKernelModules = true;
          ProtectControlGroups = true;
          RestrictNamespaces = true;
          RestrictSUIDSGID = true;
          PrivateDevices = false;
          ExecStart = lib.concatStringsSep " " ([
              llamaServerExec
              "--host"
              "127.0.0.1"
              "--port"
              (toString sr.port)
              "--model"
              (lib.escapeShellArg sr.model)
              "--ctx-size"
              (toString sr.ctxSize)
              "--parallel"
              (toString sr.parallel)
              "--threads"
              (toString sr.threads)
              "--n-gpu-layers"
              (toString sr.gpuLayers)
            ]
            ++ (lib.optionals (sr.kvCacheType != "") [
              "--flash-attn"
              "on"
              "--cache-type-k"
              sr.kvCacheType
              "--cache-type-v"
              sr.kvCacheType
            ])
            ++ [
              "--metrics"
            ]);
        };
      };
    })

    # ── DEC-S2: aq-decide System 1 Decision Engine Infrastructure ──────────
    (lib.mkIf (roleEnabled && ai.aqDecide.enable) {
      systemd.tmpfiles.rules = [
        "d /var/lib/aq-decide 0755 root root -"
        "d /var/lib/aq-decide/state 0700 root root -"
      ];
    })

    (lib.mkIf (roleEnabled && ai.aqDecide.embedder.enable) {
      systemd.services.llama-cpp-aqdecide = {
        description = "aq-decide T1 dedicated llama.cpp embedding server (:${toString ai.aqDecide.embedder.port})";
        wantedBy = ["multi-user.target"];
        after = ["network.target"];
        partOf = ["ai-stack.target"];
        restartTriggers = [llamaPkg];
        serviceConfig = {
          Type = "simple";
          User = "llama";
          Group = "llama";
          Restart = "on-failure";
          RestartSec = "5s";
          StateDirectory = "llama-cpp/runtime";
          RuntimeDirectory = "llama-cpp-aqdecide";
          LimitMEMLOCK = "infinity";
          IPAddressAllow = ["127.0.0.1/8" "::1/128"];
          IPAddressDeny = ["any"];
          Environment = gpuEnvList;
          PrivateTmp = true;
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          ProtectKernelTunables = true;
          ProtectKernelModules = true;
          ProtectControlGroups = true;
          RestrictNamespaces = true;
          RestrictSUIDSGID = true;
          PrivateDevices = false;
          ExecStart = lib.concatStringsSep " " [
            llamaServerExec
            "--host 127.0.0.1"
            "--port ${toString ai.aqDecide.embedder.port}"
            "--model /var/lib/llama-cpp/models/${ai.aqDecide.embedder.huggingFaceFile}"
            "--embedding"
            "--pooling cls"
            "--ctx-size 512"
            "-ub 512"
            "--threads 2"
            "-ngl ${toString ai.aqDecide.embedder.gpuLayers}"
            "--parallel 1"
            "--metrics"
          ];
        };
      };
    })

    # ── Phase 5.1.3 — AI workload kernel tuning ───────────────────────────────
    # NUMA balancing causes periodic memory-page migrations that introduce
    # latency spikes during LLM inference on single-socket AMD APUs/CPUs.
    # Setting to 0 trades potential long-term NUMA locality gains for
    # consistent low-latency inference on the common single-socket topology.
    # vm.nr_overcommit_hugepages: allows transparent hugepage allocation even
    # when the system is under memory pressure (llama.cpp benefits during load).
    (lib.mkIf roleEnabled {
      boot.kernel.sysctl = {
        "kernel.numa_balancing" = lib.mkDefault 0;
        "vm.nr_overcommit_hugepages" = lib.mkDefault 0;
        # Phase 5.2.1 — overcommit: prevents OOM kills during llama.cpp mmap+COW
        # model loading. Mode 1 = always allow; ratio 100 = commit up to RAM+swap.
        "vm.overcommit_memory" = lib.mkDefault 1;
        "vm.overcommit_ratio" = lib.mkDefault 100;
      };
      # Phase 5.1.4 / 16.3.2 — unlock full AMD GPU power management features.
      # Required for LACT manual frequency control and some ROCm tuning
      # workloads, but stability-focused hosts may explicitly disable AMD
      # overdrive. Respect the centralized hardware.amdgpu.overdrive.enable
      # switch so workstation stability overrides are not bypassed here.
      boot.kernelParams =
        lib.mkIf (resolvedAccel == "rocm" && config.hardware.amdgpu.overdrive.enable)
        (lib.mkAfter ["amdgpu.ppfeaturemask=0xffffffff"]);
    })

    # ── Qdrant vector database — shared across backends ───────────────────────
    # ── Phase 5.5.2 + 16.2.1 — Tier-based default model selection ─────────────
    # lib.mkDefault means the user can override with mySystem.aiStack.llamaCpp.model.
    # These defaults assume HF auto-download will place the file at the path below.
    (lib.mkIf (roleEnabled && llama.huggingFaceRepo == null) {
      mySystem.aiStack.llamaCpp.model = lib.mkDefault (
        let
          modelDir = "/var/lib/llama-cpp/models";
          tierModels = {
            nano = "${modelDir}/qwen2.5-0.5b-instruct-q8_0.gguf";
            micro = "${modelDir}/qwen2.5-1.5b-instruct-q8_0.gguf";
            small = "${modelDir}/phi-4-mini-instruct-q4_k_m.gguf";
            medium = "${modelDir}/qwen2.5-coder-7b-instruct-q4_k_m.gguf";
            large = "${modelDir}/qwen2.5-coder-14b-instruct-q4_k_m.gguf";
          };
        in
          tierModels.${cfg.hardwareTier}
      );
    })

    # Phase 16.5.2 — skip Open WebUI on nano/micro tiers (too heavy for ≤2 GB RAM).
    # The llama.cpp HTTP API remains available for direct OpenAI-compatible access.
    # Users can override with: mySystem.aiStack.ui.enable = true;
    (lib.mkIf roleEnabled {
      mySystem.aiStack.ui.enable = lib.mkDefault (
        cfg.hardwareTier != "nano" && cfg.hardwareTier != "micro"
      );
    })

    # ── Phase 12.1.1 — AppArmor profile for llama-cpp inference server ────────
    # Confines the llama-server binary to only the paths it legitimately needs:
    #   - /nix/store/** read      — Nix executables, libraries, data files
    #   - model directory read    — GGUF model files
    #   - log/state directories   — write for logs and runtime state
    #   - loopback network        — serve the API; deny raw/packet sockets
    # Deny rules block writes to home/root and execution of shell interpreters.
    # Note: AppArmor must be enabled (security.apparmor.enable = true in base.nix).
    (lib.mkIf (roleEnabled && llama.enable) {
      security.apparmor.policies."ai-llama-cpp" = {
        state = "enforce";
        profile = ''
          #include <tunables/global>
          # Phase 12.1.1 — llama-cpp inference server confinement
          # Bind both by executable path and systemd's explicit profile name.
          profile ai-llama-cpp ${pkgs.llama-cpp}/bin/llama-server {
            #include <abstractions/base>

            # --- Nix store access (executables, libraries, shared data) ------
            /nix/store/** r,
            /nix/store/**/*.so* mr,
            # ExecStartPost inherits AppArmorProfile=ai-llama-cpp. Allow only
            # the readiness probe's concrete helpers to execute in-profile;
            # do not grant generic /nix/store/** execution authority.
            ${pkgs.coreutils}/bin/coreutils ix,
            ${pkgs.curl}/bin/curl ix,

            # --- Model files (read-only) ------------------------------------
            ${"/var/lib/llama-cpp/models/**"} r,

            # --- Log and state directories (write) --------------------------
            /var/log/llama-cpp/** rw,
            # rwk: mesa_shader_cache/*.tmp SQLite-style locking requires k (file_lock)
            /var/lib/llama-cpp/** rwk,
            /var/lib/llama-cpp/kv-cache/ rw,
            /var/lib/llama-cpp/kv-cache/** rwk,
            /run/llama-cpp/ rw,
            /run/llama-cpp/** rw,

            # --- System paths needed by the runtime -------------------------
            /proc/sys/kernel/osrelease r,
            /proc/meminfo r,
            /proc/cpuinfo r,
            /sys/devices/system/cpu/** r,
            /sys/devices/system/node/** r,
            /sys/bus/pci/devices/** r,

            # --- ROCm/HSA sysfs paths for GPU enumeration --------------------
            /sys/class/kfd/** r,
            /sys/devices/virtual/kfd/** r,
            # PCI device sysfs attributes — read by llama-server at startup for GPU enumeration.
            # vendor/device/class/subsystem IDs are needed alongside uevent for ROCm/Vulkan
            # backend selection. Pattern covers the full PCI hardware tree.
            /sys/devices/pci*/** r,

            # --- Vulkan ICD loader paths -------------------------------------
            # Required for ggml-vulkan to discover and load the RADV driver.
            /run/opengl-driver/** r,
            /run/opengl-driver/share/vulkan/** r,

            # --- Device access -----------------------------------------------
            /dev/null rw,
            /dev/urandom r,
            /dev/random r,
            # The Vulkan loader enumerates /dev/dri before opening render nodes.
            /dev/dri/ r,
            # ROCm GPU access (AMD iGPU / dGPU)
            /dev/kfd rw,
            /dev/dri/card* rw,
            /dev/dri/renderD* rw,

            # --- Network: loopback TCP only ----------------------------------
            network inet stream,
            network inet6 stream,
            deny network raw,
            deny network packet,

            # --- Deny shell execution and home-directory writes -------------
            deny /bin/sh x,
            deny /bin/bash x,
            deny /usr/bin/sh x,
            deny /usr/bin/bash x,
            deny /home/** rwx,
            deny /root/** rwx,
          }
        '';
      };
    })

    # Ensure aq-* scripts are always discoverable in interactive shells.
    # This must not depend on shell-completions, otherwise aq-hints can be missing
    # from PATH when completions are disabled.
    (lib.mkIf roleEnabled {
      environment.systemPackages = [
        # Single SSOT llama-cpp derivation matching llama-cpp/embed/small-resident daemons
        # (replaces un-overlaid Home Manager nixpkgs llama-cpp to prevent PATH drift).
        llamaPkg
        aiHarnessCliWrappers
        (pkgs.callPackage ../../pkgs/agentic-tools.nix {})
        # Rust owned-path scope gate used by tier0.d/check-owned-scope.sh
        (pkgs.callPackage ../../pkgs/harness-contracts.nix {})
        # Phase 164 Stage D: lean-ctx MCP server (62 tools, 10 read modes)
        (pkgs.callPackage ../../pkgs/lean-ctx.nix {})
        # rea MCP server; must be on the system PATH because aq-confine runs it under bwrap --clearenv.
        (pkgs.callPackage ../../pkgs/rea-agents.nix {})
        # OSINT tools (Phase 61 capability activation)
        pkgs.holehe
        pkgs.sherlock
        pkgs.bbot-placeholder
        # Supply-chain scanners admitted for agent use after security-gated intake.
        pkgs.osv-scanner
        pkgs.syft
        pkgs.grype
        # Phase 86: desktop notifications for human-gate alerts
        pkgs.libnotify
        # Sprint 2: zstd CLI required by continuous_learning.py log rotation
        pkgs.zstd
      ];

      # Agent-agnostic environment variables for tool discovery.
      # These work with any AI agent (Claude, GPT, Codex, Qwen, Gemini, Aider, etc.)
      environment.variables = {
        # Canonical paths
        AI_STACK_ROOT = "/opt/nixos-quick-deploy";
        AI_STACK_TOOLS_BIN = "/opt/nixos-quick-deploy/scripts/ai";
        AI_STACK_REPO_PATH = cfg.mcpServers.repoPath;

        # HTTP API endpoints
        AI_STACK_API_BASE = "http://127.0.0.1";
        AI_STACK_HINTS_ENDPOINT = "http://127.0.0.1:8003/hints";
        AI_STACK_HYBRID_ENDPOINT = "http://127.0.0.1:8003";
        AI_STACK_AIDB_ENDPOINT = "http://127.0.0.1:8002";
        AI_STACK_RALPH_ENDPOINT = "http://127.0.0.1:${toString cfg.mcpServers.ralphPort}";
        AI_STACK_WORKFLOW_ORCHESTRATE_ENDPOINT = "http://127.0.0.1:${toString cfg.mcpServers.hybridPort}/workflow/orchestrate";
        AI_STACK_INFERENCE_ENDPOINT = "http://127.0.0.1:${toString llama.port}/v1";
        LOCAL_AGENT_OFFLINE_MODE = "false";
        LOCAL_AGENT_ALLOW_DEGRADED_LOCAL = "true";
        LOCAL_AGENT_REMOTE_PROBE_TIMEOUT_SECONDS = "10";
        LOCAL_AGENT_REMOTE_TIMEOUT_SECONDS = "600";
        AGENT_TIMEOUT = "600";
        # Task profile selects thinking mode + token budget.
        AGENT_MAX_TOKENS = "1024";

        # Tool paths (backwards compatible)
        AQ_HINTS_BIN = "${cfg.mcpServers.repoPath}/scripts/ai/aq-hints";

        # Model path for benchmark/diagnostic scripts running as the primary user.
        # Resolves the DynamicUser=/var/lib/llama-cpp permission boundary:
        # scripts outside the service sandbox read the model via this env var
        # rather than needing direct /var/lib/llama-cpp access.
        BENCHMARK_MODEL_PATH = llama.model;
        LLAMA_CPP_MODEL_PATH = llama.model;
      };

      environment.etc."profile.d/aq-path.sh" = {
        mode = "0644";
        text = ''
          # AI Stack Tool Discovery — works with any AI agent
          export PATH="${cfg.mcpServers.repoPath}/scripts:$PATH"

          # Agent-agnostic tool discovery function
          ai_stack_tools() {
            cat <<'TOOLS'
          Available AI Stack Tools:
            --- Session & onboarding ---
            aqd              - Main workflow CLI (aqd workflows list)
            aq-prime         - Progressive disclosure agent onboarding
            aq-setup         - Prerequisite checker and harness setup wizard
            aq-context-bootstrap - Recommend minimal context for a task
            aq-feedback-loop - Convert agent feedback into a PRD/plan/checkpoint loop
            aq-context-card  - Progressive-disclosure context cards
            aq-context-manage - Context lifecycle management
            workflow-primer  - Read-only session priming
            workflow-brownfield - Existing project improvement
            project-init     - Initialize new AI-enabled projects

            --- Hints & search ---
            aq-hints         - Ranked AI workflow hints
            aq-index         - Vector indexing CLI
            aq-patterns      - Pattern discovery and analysis
            aq-autoresearch  - Auto-research optimization experiments

            --- Capability management ---
            aq-capability-gap       - Classify missing tools/workflows/skills
            aq-capability-plan      - Select next actions from gap analysis
            aq-capability-remediate - Execute capability gap actions
            aq-capability-promote   - Surface promotion guidance for repeated gaps
            aq-capability-stub      - Generate starter catalog entry for unknown capability
            aq-capability-catalog-append - Append validated capability catalog entries
            aq-capability-patch-prep    - Prepare bounded patch artifacts
            aq-capability-patch-apply   - Apply bounded capability patches

            --- Runtime diagnosis ---
            aq-runtime           - Unified runtime dispatcher (diagnose|plan|act|remediate)
            aq-runtime-diagnose  - Generic service/runtime diagnosis
            aq-runtime-plan      - Multi-preset runtime incident planner
            aq-runtime-act       - Plan + select recommended runtime action
            aq-runtime-remediate - Execute next actions from runtime plan
            aq-llama-debug       - llama.cpp runtime diagnosis wrapper

            --- Knowledge & gaps ---
            aq-gaps          - Knowledge gap analysis
            aq-gap-import    - Auto-import knowledge for recurring gaps
            aq-gap-auto-remediate - Auto-remediate top knowledge gaps

            --- Cache & RAG ---
            aq-cache-warm    - Proactive cache warming
            aq-cache-prewarm - Bounded report-driven RAG prewarm
            aq-rag-prewarm   - Bounded local RAG prewarm

            --- Autonomous & self-improvement ---
            aq-optimizer         - Self-optimization loop
            aq-autonomous-improve - Autonomous improvement CLI
            aq-meta-optimize     - Meta-optimization tooling
            aq-system-act        - Unified bounded entrypoint (gaps+runtime)

            --- Workflow & collaboration ---
            aq-workflow      - YAML workflow management CLI
            aq-collaborate   - Multi-agent collaboration
            aq-federated-learning - Federated learning tooling

            --- Data & import ---
            aq-mine          - Conversation mining and AIDB import (claude/chatgpt/gemini/jsonl/directory)

            --- Reporting & feedback ---
            aq-report        - AI stack health and metrics digest
            aq-qa            - AI stack QA workflow
            aq-prompt-eval   - Prompt quality evaluation
            aq-memory        - Agent memory recall and storage
            aq-rate          - Rate an AI response from the terminal
            aq-llm-monitor   - LLM monitoring
            harness-rpc      - Node.js harness RPC bridge

          HTTP Endpoints:
            $AI_STACK_HINTS_ENDPOINT    - Hints API
            $AI_STACK_HYBRID_ENDPOINT   - Hybrid coordinator
            $AI_STACK_AIDB_ENDPOINT     - AIDB API
            $AI_STACK_RALPH_ENDPOINT    - Ralph loop orchestrator
            $AI_STACK_WORKFLOW_ORCHESTRATE_ENDPOINT - Harness loop orchestration
            $AI_STACK_INFERENCE_ENDPOINT - LLM inference

          Example usage:
            aq-prime --help
            aq-hints "how do I configure NixOS services"
            curl -s "$AI_STACK_HINTS_ENDPOINT?query=nix+modules"
            aqd workflows list
          TOOLS
          }
        '';
      };

      # Create /opt/nixos-quick-deploy symlink for canonical tool discovery.
      # This allows project-init scaffolding to use a consistent path that works
      # regardless of where the actual repo is located on the system.
      systemd.tmpfiles.rules = lib.mkAfter [
        "L+ /opt/nixos-quick-deploy - - - - ${cfg.mcpServers.repoPath}"
        # ReadWritePaths of ai-capability-audit must exist before its mount namespace is built.
        "d ${cfg.mcpServers.repoPath}/.agents/reports/capability-audit 0755 ${cfg.primaryUser} users -"
        "d ${cfg.mcpServers.repoPath}/.agents/archive/capability-audit 0755 ${cfg.primaryUser} users -"
        # Runtime state written by services as primaryUser; kept out of the checkout (P1.10).
        # ReadWritePaths of ai-prsi-rsi-dispatch (slot queue state/lock); must exist before its mount namespace is built.
        "d ${cfg.mcpServers.repoPath}/.agents/delegation/scheduler 0755 ${cfg.primaryUser} users -"
        "d ${mutableRsiDir} 0755 ${cfg.primaryUser} users -"
        "d ${mutableFrontierDir} 0755 ${cfg.primaryUser} users -"
        # File-level ReadWritePaths of ai-rsi-sweep must exist before its mount namespace is built (gitignored logs).
        "f ${cfg.mcpServers.repoPath}/.agent/collaboration/a2a-events.jsonl 0644 ${cfg.primaryUser} users -"
        "f ${cfg.mcpServers.repoPath}/.agent/collaboration/a2a-events-fallback.jsonl 0644 ${cfg.primaryUser} users -"
      ];

      # Agent-agnostic discovery manifest at well-known location.
      # Any AI agent can read this to discover available tools and endpoints.
      environment.etc."ai-stack/agent-discovery.json" = {
        mode = "0644";
        source = "${cfg.mcpServers.repoPath}/config/ai-stack-agent-discovery.json";
      };
    })

    # Phase 19.1.4 — shell tab-completions for aq-* tools.
    # Phase 19.3.2 — Continue.dev @aq-hints HTTP context provider (config managed by HM base.nix).
    # Note: ~/.continue/config.json is written by the HM createContinueConfig activation hook
    # in nix/home/base.nix with a version sentinel; do NOT also manage it here with
    # systemd.tmpfiles — that creates a read-only symlink that conflicts with the HM hooks.
    (lib.mkIf (roleEnabled && cfg.aiStack.shellCompletions) {
      environment.etc."profile.d/aq-completions.sh" = {
        mode = "0644";
        source = "${cfg.mcpServers.repoPath}/scripts/ai/aq-completions.sh";
      };
    })

    # Phase 18.4.2 — AI stack MOTD: condensed digest on login when report is stale.
    # Enabled via mySystem.aiStack.motdReport = true (default: false).
    (lib.mkIf (roleEnabled && cfg.aiStack.motdReport) {
      environment.etc."profile.d/ai-report-motd.sh" = {
        mode = "0644";
        text = let
          repoPath = cfg.mcpServers.repoPath;
        in ''
          # AI Stack MOTD — Phase 18.4.2
          # Prints a condensed digest if the last aq-report is >24h old.
          _aq_motd() {
            local stamp_file="/tmp/aq-report-motd-stamp"
            local report_script="${repoPath}/scripts/ai/aq-report"
            [[ -x "$report_script" ]] || return 0
            if [[ -f "$stamp_file" ]]; then
              local age=$(( $(date +%s) - $(stat -c %Y "$stamp_file") ))
              [[ $age -lt 86400 ]] && return 0
            fi
            touch "$stamp_file"
            local out
            out=$("$report_script" --since=7d --format=text 2>/dev/null) || return 0
            # Print only the 5 most informative lines: routing, cache, trend, top gap, first rec
            printf '\n── AI Stack Digest ──\n'
            printf '%s\n' "$out" | grep -E '^\s+(Local:|Hits:|Runs:|  1\.|  1\. )' | head -5
            printf '  Full report: %s --since=7d\n' "${repoPath}/scripts/ai/aq-report"
            printf '────────────────────\n\n'
          }
          _aq_motd
        '';
      };
    })

    # Phase 86 — Alert queue shell hook: warn once at terminal open if human_gate alerts pending.
    (lib.mkIf roleEnabled {
      environment.etc."profile.d/aq-alert-hook.sh" = {
        mode = "0644";
        text = let
          repoPath = cfg.mcpServers.repoPath;
        in ''
          # Phase 86 — attention queue check on terminal open (runs once, not on every prompt)
          _aq_alert_check() {
            local aq_alerts="${repoPath}/scripts/ai/aq-alerts"
            [[ -x "$aq_alerts" ]] || return 0
            local count
            count=$("$aq_alerts" --count 2>/dev/null) || true
            [[ "$count" =~ ^[0-9]+$ ]] || return 0
            (( count == 0 )) && return 0
            printf '\n[aq] %s pending alert(s) require attention — run: aq-alerts\n\n' "$count" >&2
            if command -v notify-send &>/dev/null; then
              notify-send -u normal -t 8000 \
                "AI Stack: $count Alert(s) Pending" \
                "Run 'aq-alerts' to review. Use 'aq-approve <id>' or 'aq-reject <id> --reason ...' to act." \
                2>/dev/null || true
            fi
          }
          _aq_alert_check
        '';
      };
    })

    # Scheduled AI stack health monitor — runs aq-qa 0 every hour and pushes
    # failures to the attention queue so they surface on the next shell prompt.
    (lib.mkIf roleEnabled {
      systemd.services.ai-stack-health-monitor = {
        description = "AI stack health monitor (aq-qa 0 → attention queue)";
        after = ["ai-stack.target" "ai-hybrid-coordinator.service"];
        wants = ["ai-hybrid-coordinator.service"];
        # bwrap: execution-cell checks (0.10.44) need it; it was only in the user
        # profile, so the unit reported skipped-no-bwrap and failed.
        path = [pkgs.bubblewrap pkgs.git];
        serviceConfig = {
          Type = "oneshot";
          User = cfg.primaryUser;
          WorkingDirectory = cfg.mcpServers.repoPath;
          Environment = [
            "REPO_ROOT=${cfg.mcpServers.repoPath}"
            # Harness subprocess timeout: max(2.5 * measured_wall_time, 300s).
            # Phase 0 with all checks running measured 282s (2026-10-08); 2.5 * 282 = 705s.
            "HARNESS_TIMEOUT_S=705"
          ];
          # System cliPython (core/base.nix), the interpreter interactive phase 0
          # uses; the monitor prepends its bin to PATH so every check's child
          # python3 gets the same module set (jsonschema/cryptography/pytest/
          # fastapi/rich). A narrower env here failed 14 checks on import.
          ExecStart = let
            script = "${cfg.mcpServers.repoPath}/scripts/health/ai-stack-health-monitor.py";
          in "/run/current-system/sw/bin/python3 ${script}";
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          # Attention queue lives in .agents/attention/ inside the repo; aq-qa
          # phase 0 takes its evidence lock in the shared telemetry dir and provider-probe lock in .agent/qa/.
          ReadWritePaths = [
            "${cfg.mcpServers.repoPath}/.agents"
            "${cfg.mcpServers.repoPath}/.agent"
            "${cfg.mcpServers.dataDir}/hybrid/telemetry"
          ];
          PrivateTmp = true;
          # TimeoutStartSec: must exceed harness subprocess timeout + margin for cleanup.
          # The subprocess timeout is 705s. Allow another 60s for cleanup within the hourly period.
          TimeoutStartSec = "765";
          # MemoryMax: measured MemoryPeak 1.2G with all checks running (2026-11-26); 2048M ~1.7x headroom, a kill would silence the alert pipeline.
          MemoryMax = "2048M";
          # Delegate cgroup v2 subtree to primaryUser so 0.10.44 execution-cell-adapter can attach instead of failing with cgroup-attach-failed.
          Delegate = true;
          DelegateSubgroup = "monitor";
        };
      };

      systemd.timers.ai-stack-health-monitor = {
        description = "AI stack health monitor timer (hourly)";
        wantedBy = ["timers.target"];
        timerConfig = {
          OnBootSec = "5min";
          OnUnitActiveSec = "60min";
          Persistent = false;
        };
      };
    })

    # Keep the live main checkout (the code every repoPath unit executes) at origin/main.
    # Fast-forward only; the script skips on non-main, in-progress git ops or dirty build files.
    (lib.mkIf (roleEnabled && cfg.deployment.mainSync.enable) {
      systemd.services.aq-main-sync = {
        description = "Fast-forward the live main checkout to origin/main (ff-only, skips when unsafe)";
        after = ["network-online.target"];
        wants = ["network-online.target"];
        path = [pkgs.git pkgs.gnused pkgs.coreutils];
        serviceConfig = {
          Type = "oneshot";
          User = cfg.primaryUser;
          WorkingDirectory = cfg.mcpServers.repoPath;
          # Git needs the owner's HOME for its config and credentials (read-only under ProtectHome).
          Environment = [
            "HOME=${config.users.users.${cfg.primaryUser}.home}"
            "GIT_TERMINAL_PROMPT=0"
          ];
          ExecStart = "${pkgs.bash}/bin/bash ${cfg.mcpServers.repoPath}/scripts/maintenance/aq-main-sync --repo ${cfg.mcpServers.repoPath}";
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          # fetch writes .git; the merge rewrites tracked files anywhere in the checkout.
          ReadWritePaths = [cfg.mcpServers.repoPath];
          PrivateTmp = true;
          TimeoutStartSec = "120";
          MemoryMax = "256M";
        };
      };

      systemd.timers.aq-main-sync = {
        description = "Live main checkout sync timer (every 15 min)";
        wantedBy = ["timers.target"];
        timerConfig = {
          OnCalendar = "*:0/15";
          RandomizedDelaySec = "2min";
          Persistent = true;
          Unit = "aq-main-sync.service";
        };
      };
    })

    # Daily ledger sync: the tracked append-only ledgers agents write in the main checkout are landed as one
    # PR (aq-land, local review lane) so the checkout never accumulates uncommitted changes. Kill switch:
    # AQ_LEDGER_SYNC=0. Without forge credentials the unit stops after the local commit and logs the pending land.
    (lib.mkIf (roleEnabled && cfg.deployment.ledgerSync.enable) {
      systemd.services.aq-ledger-sync = {
        description = "Land main-checkout ledger appends as one PR";
        after = ["network-online.target"];
        wants = ["network-online.target"];
        path = [pkgs.git pkgs.coreutils pkgs.bash pkgs.util-linux pkgs.nodejs "/run/current-system/sw"];
        script = ''
          export PATH=${lib.escapeShellArg "${cfg.mcpServers.repoPath}/scripts/ai"}:"$PATH"
          exec /run/current-system/sw/bin/python3 ${lib.escapeShellArg "${cfg.mcpServers.repoPath}/scripts/ai/aq-ledger-sync"} --repo ${lib.escapeShellArg cfg.mcpServers.repoPath}
        '';
        startLimitIntervalSec = 300;
        startLimitBurst = 3;
        serviceConfig = {
          Type = "exec";
          Restart = "on-failure";
          RestartSec = "30s";
          User = cfg.primaryUser;
          WorkingDirectory = cfg.mcpServers.repoPath;
          Environment = [
            "HOME=${config.users.users.${cfg.primaryUser}.home}"
            "GIT_TERMINAL_PROMPT=0"
          ];
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          ReadWritePaths = [
            cfg.mcpServers.repoPath
            "${cfg.mcpServers.dataDir}/hybrid/telemetry"
            "-${config.users.users.${cfg.primaryUser}.home}/.codex"
          ];
          PrivateTmp = true;
          Nice = 19;
          CPUWeight = 20;
          RuntimeMaxSec = "1h";
          MemoryMax = "1G";
        };
      };

      systemd.timers.aq-ledger-sync = {
        description = "Daily main-checkout ledger sync";
        wantedBy = ["timers.target"];
        timerConfig = {
          OnCalendar = "daily";
          RandomizedDelaySec = "30min";
          Persistent = true;
          Unit = "aq-ledger-sync.service";
        };
      };
    })

    # db-4 F2 — weekly garbage collector for stale ephemeral agent-ctx-*
    # Qdrant scratch collections (scripts/ai/qdrant-scratch-gc.py). One
    # bounded sweep and exit — no in-flight state, so this is the
    # periodic-timer-oneshot class already covered as out_of_scope in
    # config/suspend-resume-workloads.json (same class as
    # disk-health-monitor / fast-lane-staleness-monitor).
    (lib.mkIf (roleEnabled && cfg.deployment.qdrantScratchGc.enable) {
      systemd.services.qdrant-scratch-gc = {
        description = "Qdrant agent-ctx-* scratch collection garbage collector";
        after = ["ai-stack.target" "qdrant.service"];
        wants = ["qdrant.service"];
        path = [monitorPython];
        serviceConfig = {
          Type = "oneshot";
          User = cfg.primaryUser;
          WorkingDirectory = cfg.mcpServers.repoPath;
          Environment = [
            "QDRANT_URL=http://127.0.0.1:${toString ports.qdrantHttp}"
            "RETENTION_DAYS=${toString cfg.deployment.qdrantScratchGc.retentionDays}"
          ];
          ExecStart = let
            script = "${cfg.mcpServers.repoPath}/scripts/ai/qdrant-scratch-gc.py";
          in "${monitorPython}/bin/python3 ${script}";
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          PrivateTmp = true;
          TimeoutStartSec = "180";
          MemoryMax = "256M";
        };
      };

      systemd.timers.qdrant-scratch-gc = {
        description = "Qdrant agent-ctx-* scratch collection garbage collector timer (weekly)";
        wantedBy = ["timers.target"];
        timerConfig = {
          OnCalendar = "Sun 09:00:00";
          Persistent = true;
          RandomizedDelaySec = "15min";
        };
      };
    })

    # Sprawl & Hygiene Consolidation — Weekly idle-priority worktree & merged branch GC.
    (lib.mkIf roleEnabled {
      systemd.services.ai-worktree-gc = {
        description = "Garbage-collect clean merged git worktrees and branches (aq-worktree-gc)";
        path = [pkgs.git pkgs.python3 pkgs.gh];
        serviceConfig = {
          Type = "oneshot";
          User = cfg.primaryUser;
          Group = "users";
          WorkingDirectory = cfg.mcpServers.repoPath;
          ExecStart = "${pkgs.python3}/bin/python3 ${cfg.mcpServers.repoPath}/scripts/ai/aq-worktree-gc --repo ${cfg.mcpServers.repoPath} --apply --max-age-days 7 --json";
          CPUSchedulingPolicy = "idle";
          IOSchedulingClass = "idle";
          Nice = 19;
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          TimeoutStartSec = "180";
          MemoryMax = "256M";
        };
      };

      systemd.timers.ai-worktree-gc = {
        description = "Weekly idle-priority git worktree & merged branch GC timer";
        wantedBy = ["timers.target"];
        timerConfig = {
          OnCalendar = "Sun 04:30:00";
          Persistent = true;
          RandomizedDelaySec = "15min";
        };
      };
    })

    # Milestone A (f3-s5-trajectory-collector) — Weekly idle-priority verified trajectory collector.
    (lib.mkIf roleEnabled {
      systemd.tmpfiles.rules = [
        "d /var/lib/ai-stack/trajectories 0750 ${cfg.primaryUser} users -"
        "d /var/lib/ai-stack/benchmarks 0750 ${cfg.primaryUser} ai-stack -"
      ];

      systemd.services.ai-trajectory-collect = {
        description = "Collect attribution-gated verified ShareGPT trajectories (aq-trajectory-collect)";
        path = [pkgs.git pkgs.python3];
        serviceConfig = {
          Type = "oneshot";
          User = cfg.primaryUser;
          Group = "users";
          WorkingDirectory = cfg.mcpServers.repoPath;
          ExecStart = "${pkgs.python3}/bin/python3 ${cfg.mcpServers.repoPath}/scripts/ai/aq-trajectory-collect --repo ${cfg.mcpServers.repoPath} --output /var/lib/ai-stack/trajectories/verified-trajectories.jsonl --json";
          CPUSchedulingPolicy = "idle";
          IOSchedulingClass = "idle";
          Nice = 19;
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          TimeoutStartSec = "300";
          MemoryMax = "256M";
        };
      };

      systemd.timers.ai-trajectory-collect = {
        description = "Weekly idle-priority attribution-gated trajectory collection timer";
        wantedBy = ["timers.target"];
        timerConfig = {
          OnCalendar = "Sun 05:00:00";
          Persistent = true;
          RandomizedDelaySec = "15min";
        };
      };
    })

    # Agent Work Durability (s3-boot-resume / s7-coordinator-reconcile / s0b-retention):
    # Boot-time step-journal & coordinator-state reconciliation + weekly idle-priority zstd retention.
    (lib.mkIf roleEnabled {
      systemd.services.ai-boot-reconcile = {
        description = "Reconcile durable agent step journals and coordinator state after boot (aq-boot-reconcile)";
        after = ["local-fs.target"];
        wantedBy = ["multi-user.target"];
        path = [pkgs.python3];
        serviceConfig = {
          Type = "oneshot";
          Restart = "no";
          User = cfg.primaryUser;
          Group = "users";
          WorkingDirectory = cfg.mcpServers.repoPath;
          ExecStart = "${pkgs.python3}/bin/python3 ${cfg.mcpServers.repoPath}/scripts/ai/aq-boot-reconcile --reconcile --coordinator-state-check --json";
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          TimeoutStartSec = "60";
          MemoryMax = "256M";
        };
      };

      systemd.services.ai-journal-retention = {
        description = "Archive aged completed agent step journals with verified zstd (aq-boot-reconcile --retention)";
        after = ["local-fs.target"];
        path = [pkgs.python3 pkgs.zstd];
        serviceConfig = {
          Type = "oneshot";
          Restart = "no";
          User = cfg.primaryUser;
          Group = "users";
          WorkingDirectory = cfg.mcpServers.repoPath;
          ExecStart = "${pkgs.python3}/bin/python3 ${cfg.mcpServers.repoPath}/scripts/ai/aq-boot-reconcile --retention --max-age-days 7 --json";
          CPUSchedulingPolicy = "idle";
          IOSchedulingClass = "idle";
          Nice = 19;
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          TimeoutStartSec = "180";
          MemoryMax = "256M";
        };
      };

      systemd.timers.ai-journal-retention = {
        description = "Weekly idle-priority verified zstd retention for agent step journals";
        wantedBy = ["timers.target"];
        timerConfig = {
          OnCalendar = "Sun 05:00:00";
          Persistent = true;
          RandomizedDelaySec = "15min";
        };
      };
    })

    # Phase 18.5.2 — Weekly report auto-imports to AIDB every Sunday 08:00.
    (lib.mkIf roleEnabled {
      systemd.services.ai-weekly-report = {
        description = "AI Stack weekly performance report and AIDB import";
        after = ["network-online.target" "ai-stack.target"];
        wants = ["network-online.target"];
        serviceConfig = {
          Type = "oneshot";
          User = "root";
          ExecStart = let
            script = "${cfg.mcpServers.repoPath}/scripts/ai/aq-report";
          in "${pkgs.python3}/bin/python3 ${script} --since=7d --format=md --aidb-import";
          # Weekly skill utility/prune-candidate report to the journal (read-only; "-" = never fails the report).
          ExecStartPost = "-${pkgs.python3}/bin/python3 ${cfg.mcpServers.repoPath}/scripts/ai/aq-skill-eval";
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          PrivateTmp = true;
          MemoryMax = "256M";
        };
      };

      systemd.timers.ai-weekly-report = {
        description = "Weekly AI stack performance report timer";
        wantedBy = ["timers.target"];
        timerConfig =
          {
            OnCalendar = "Sun 08:00:00";
            Persistent = true;
            RandomizedDelaySec = "15min";
          }
          // lib.optionalAttrs (lib.versionAtLeast lib.version "25.11") {
            DeferReactivation = true;
          };
      };
    })

    # Phase 18 — Bi-weekly prompt leaderboard update via aq-prompt-eval.
    (lib.mkIf roleEnabled {
      systemd.services.ai-prompt-eval = {
        description = "AI stack prompt registry evaluation and leaderboard update";
        after = ["network-online.target" "ai-stack.target" "llama-cpp.service" "ai-switchboard.service" "ai-hybrid-coordinator.service"];
        wants = ["network-online.target" "llama-cpp.service" "ai-switchboard.service" "ai-hybrid-coordinator.service"];
        path = [promptEvalPython];
        serviceConfig = {
          Type = "oneshot";
          # 75 = aq-prompt-eval deferred (inference saturated); retry next timer, not a failure.
          SuccessExitStatus = [0 75];
          User = cfg.primaryUser;
          WorkingDirectory = cfg.mcpServers.repoPath;
          ExecStart = "${promptEvalPython}/bin/python3 ${cfg.mcpServers.repoPath}/scripts/ai/aq-prompt-eval";
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          PrivateTmp = true;
          # Allow up to 1h total; Qwen 35B on CPU can take 3-5 min per test case.
          TimeoutStartSec = "3600";
          MemoryMax = "512M";
          # Each LLM call allowed 5 min; 64-token cap keeps prompts short.
          Environment = [
            "AQ_PROMPT_EVAL_TIMEOUT_S=300"
            "AQ_PROMPT_EVAL_MAX_TOKENS=64"
          ];
          ReadWritePaths = [
            "${cfg.mcpServers.repoPath}/ai-stack/prompts"
          ];
        };
      };

      systemd.timers.ai-prompt-eval = {
        description = "Bi-weekly prompt eval leaderboard refresh timer";
        wantedBy = ["timers.target"];
        timerConfig =
          {
            OnCalendar = "Wed 02:00:00";
            Persistent = true;
            RandomizedDelaySec = "30min";
          }
          // lib.optionalAttrs (lib.versionAtLeast lib.version "25.11") {
            DeferReactivation = true;
          };
      };
    })

    # Phase 19 — Weekly CLAUDE.md / AGENTS.md / registry import into AIDB.
    (lib.mkIf roleEnabled {
      systemd.services.ai-import-agent-instructions = {
        description = "Import agent instruction files (CLAUDE.md, AGENTS.md, registry) into AIDB";
        after = ["network-online.target" "ai-aidb.service"];
        wants = ["network-online.target"];
        path = [pkgs.bash pkgs.coreutils pkgs.curl pkgs.jq pkgs.python3];
        serviceConfig = {
          Type = "oneshot";
          User = cfg.primaryUser;
          WorkingDirectory = cfg.mcpServers.repoPath;
          ExecStart = "${pkgs.bash}/bin/bash ${cfg.mcpServers.repoPath}/scripts/data/import-agent-instructions.sh";
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          PrivateTmp = true;
          MemoryMax = "128M";
        };
      };

      systemd.timers.ai-import-agent-instructions = {
        description = "Weekly agent instruction AIDB import timer";
        wantedBy = ["timers.target"];
        timerConfig =
          {
            OnCalendar = "Mon 00:03:00";
            Persistent = true;
            RandomizedDelaySec = "10min";
          }
          // lib.optionalAttrs (lib.versionAtLeast lib.version "25.11") {
            DeferReactivation = true;
          };
      };
    })

    # PRSI — Weekly auto-import of knowledge for top recurring query gaps.
    # Runs aq-gap-import which: reads query-gaps.jsonl → gemini generates docs
    # → AIDB import → rebuild-qdrant-collections (closes gap→knowledge→Qdrant loop).
    (lib.mkIf roleEnabled {
      systemd.services.ai-gap-import = let
        stateName = "ai-gap-import";
        stateDir = "/var/lib/${stateName}";
      in {
        description = "AI gap knowledge auto-import (PRSI gap closure)";
        after = ["network-online.target" "ai-aidb.service"];
        wants = ["network-online.target"];
        path = [pkgs.bash pkgs.coreutils pkgs.git pkgs.gnugrep pkgs.gnused pkgs.python3 pkgs.curl pkgs.jq pkgs.postgresql];
        serviceConfig = {
          Type = "oneshot";
          User = cfg.primaryUser;
          WorkingDirectory = stateDir;
          ExecStart = "${pkgs.bash}/bin/bash ${cfg.mcpServers.repoPath}/scripts/ai/aq-gap-import";
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          StateDirectory = stateName;
          StateDirectoryMode = "0700";
          ReadWritePaths = [stateDir];
          PrivateTmp = true;
          # Needs network for Gemini API and Qdrant rebuild
          PrivateNetwork = false;
          MemoryMax = "512M";
          Environment =
            [
              "GAPS_JSONL=${mutableLogDir}/query-gaps.jsonl"
              "AQ_DELEGATION_DIR=${stateDir}/.agents/delegation"
              "GAP_IMPORT_LANE=local"
              "AIDB_PORT=${toString cfg.mcpServers.aidbPort}"
              "AIDB_URL=http://127.0.0.1:${toString cfg.mcpServers.aidbPort}"
              "LLAMA_PORT=${toString llama.port}"
              "MIN_OCCURRENCES=3"
              "MAX_GAPS=5"
            ]
            ++ lib.optionals cfg.secrets.enable [
              "AIDB_API_KEY_FILE=/run/secrets/${cfg.secrets.names.aidbApiKey}"
              "POSTGRES_PASSWORD_FILE=/run/secrets/${cfg.secrets.names.postgresPassword}"
            ];
        };
      };

      systemd.timers.ai-gap-import = {
        description = "Weekly PRSI gap knowledge import timer";
        wantedBy = ["timers.target"];
        timerConfig =
          {
            OnCalendar = "Sat 03:00:00";
            Persistent = true;
            RandomizedDelaySec = "30min";
          }
          // lib.optionalAttrs (lib.versionAtLeast lib.version "25.11") {
            DeferReactivation = true;
          };
      };

      # Phase 21.4: Daily automated gap remediation for self-improvement loops
      systemd.services.ai-gap-auto-remediate = {
        description = "AI gap auto-remediation (Phase 21.4 self-improvement)";
        after = ["network-online.target" "ai-aidb.service" "ai-hybrid-coordinator.service" "postgresql.service"];
        wants = ["network-online.target"];
        path = [pkgs.bash pkgs.bc pkgs.coreutils pkgs.curl pkgs.findutils pkgs.gawk pkgs.gnugrep pkgs.gnused pkgs.jq pkgs.postgresql pkgs.systemd];
        serviceConfig = {
          Type = "oneshot";
          User = cfg.primaryUser;
          WorkingDirectory = cfg.mcpServers.repoPath;
          # Run the deterministic script directly: the previous aq-ralph-task hop only
          # queued an aider task (which failed under CPU load or never ran the script)
          # while this unit exited 0, so nothing was written to GAP_REMEDIATION_LOG_DIR.
          ExecStart = "${pkgs.bash}/bin/bash ${cfg.mcpServers.repoPath}/scripts/ai/aq-gap-auto-remediate --limit 5 --verify";
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          PrivateTmp = true;
          PrivateNetwork = false;
          MemoryMax = "512M";
          ReadWritePaths = [
            mutableLogDir
            mutableOptimizerDir
          ];
          Environment =
            [
              "PATH=${gapAutoRemediatePath}"
              "HYBRID_COORDINATOR_URL=http://127.0.0.1:${toString cfg.mcpServers.hybridPort}"
              "GAP_REMEDIATION_LOG_DIR=${mutableOptimizerDir}/gap-remediation"
            ]
            ++ lib.optional cfg.secrets.enable
            "HYBRID_API_KEY_FILE=/run/secrets/${cfg.secrets.names.hybridApiKey}";
        };
      };

      systemd.timers.ai-gap-auto-remediate = {
        description = "Daily AI gap auto-remediation timer (Phase 21.4)";
        wantedBy = ["timers.target"];
        timerConfig =
          {
            OnCalendar = "*-*-* 06:00:00";
            Persistent = true;
            RandomizedDelaySec = "15min";
          }
          // lib.optionalAttrs (lib.versionAtLeast lib.version "25.11") {
            DeferReactivation = true;
          };
      };

      systemd.services.ai-optimizer = {
        description = "AI stack agentic optimizer (PRSI action loop)";
        after = ["network-online.target" "ai-aidb.service" "ai-hybrid-coordinator.service"];
        wants = ["network-online.target"];
        serviceConfig = {
          Type = "oneshot";
          User = cfg.primaryUser;
          WorkingDirectory = cfg.mcpServers.repoPath;
          ExecStart = "${pkgs.bash}/bin/bash ${cfg.mcpServers.repoPath}/scripts/ai/aq-ralph-task \"Run AI stack agentic optimizer: ${cfg.mcpServers.repoPath}/scripts/ai/aq-optimizer --since=1d\" aider";
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          PrivateTmp = true;
          PrivateNetwork = false;
          MemoryMax = "256M";
          ReadWritePaths = [
            mutableOptimizerDir
            mutableLogDir
          ];
          Environment =
            [
              "AIDB_URL=http://127.0.0.1:${toString cfg.mcpServers.aidbPort}"
              "PYTHONPATH=${cfg.mcpServers.repoPath}/scripts"
            ]
            ++ lib.optional cfg.secrets.enable
            "AIDB_API_KEY_FILE=/run/secrets/${cfg.secrets.names.aidbApiKey}";
        };
      };

      systemd.timers.ai-optimizer = {
        description = "Daily AI stack agentic optimizer timer";
        wantedBy = ["timers.target"];
        timerConfig =
          {
            OnCalendar = "*-*-* 01:10:00";
            Persistent = true;
            RandomizedDelaySec = "15min";
          }
          // lib.optionalAttrs (lib.versionAtLeast lib.version "25.11") {
            DeferReactivation = true;
          };
      };

      systemd.services.ai-prsi-orchestrator = {
        description = "PRSI orchestrator cycle (identify → approve-low-risk → execute)";
        after = ["network-online.target" "ai-aidb.service" "ai-hybrid-coordinator.service"];
        wants = ["network-online.target"];
        serviceConfig = {
          Type = "oneshot";
          User = cfg.primaryUser;
          WorkingDirectory = cfg.mcpServers.repoPath;
          # This cycle is deterministic Python orchestration. Do not submit the
          # fixed command through aq-ralph-task, which adds an unnecessary LLM call.
          ExecStart = "${pkgs.python3}/bin/python3 ${cfg.mcpServers.repoPath}/scripts/automation/prsi-orchestrator.py cycle --since=1d --execute-limit=5";
          # aq-report --format=json can take 180-240s on cold Qwen3 start; give the
          # full cycle (report + approve + execute) 10 minutes to avoid false failures.
          TimeoutSec = "600";
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          PrivateTmp = true;
          PrivateNetwork = false;
          MemoryMax = "256M";
          ReadWritePaths = [
            mutableOptimizerDir
            mutableLogDir
            mutableRsiDir
          ];
          Environment = [
            "PRSI_ACTION_QUEUE_PATH=${mutableOptimizerDir}/prsi/action-queue.json"
            "PRSI_ACTIONS_LOG_PATH=${mutableLogDir}/prsi-actions.jsonl"
            "PRSI_POLICY_FILE=${cfg.mcpServers.repoPath}/config/runtime-prsi-policy.json"
            "PRSI_STATE_PATH=${mutableOptimizerDir}/prsi/runtime-state.json"
            "RSI_STATE_DIR=${mutableRsiDir}"
          ];
        };
      };

      # Incident repair dispatch is event-driven with a short periodic sweep as
      # a lost-event backstop. The Python queue lock and per-cycle limit bound work.
      systemd.services.ai-prsi-rsi-dispatch = {
        description = "Bounded PRSI incident repair dispatch";
        after = ["network-online.target" "ai-hybrid-coordinator.service"];
        wants = ["network-online.target"];
        # delegate-to-local is `#!/usr/bin/env bash` and shells out to python3,
        # flock/setsid (util-linux) and curl; the unit PATH has none by default.
        # Agent mode imports httpx/pyyaml/etc., which only the system cliPython
        # (core/base.nix, let-scoped) provides — bare pkgs.python3 failed with
        # "No module named 'httpx'", so resolve python3 from the system profile.
        # pkgs.nodejs: ~/.npm-global/bin/codex is `#!/usr/bin/env node`; the RSI convene seats run it.
        path = [pkgs.git pkgs.bash pkgs.util-linux pkgs.curl pkgs.nodejs pkgs.ripgrep "/run/current-system/sw"];
        serviceConfig = {
          Type = "oneshot";
          User = cfg.primaryUser;
          WorkingDirectory = cfg.mcpServers.repoPath;
          ExecStart = "${pkgs.python3}/bin/python3 ${cfg.mcpServers.repoPath}/scripts/automation/prsi-orchestrator.py rsi-dispatch --execute --apply --limit=1 --timeout-seconds=2400";
          # Local agent-mode repair runs ~3-7 min per LLM step on the APU; a dependency
          # bump needs ~4-6 steps, so 600s guaranteed a timeout (rehearsal 2026-09-30).
          # 2400s repair dispatch + up to 900s for the RSI convene seats that run after it.
          TimeoutSec = "3360";
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          PrivateTmp = true;
          # Worktree checkout (~665M read / 111M written) plus the agent loop; 256M was
          # reached in 11s. MemoryHigh reclaims page cache before the hard cap.
          # Convene seats add two parallel CLIs (codex is node); the 1G cap was sized for the repair alone.
          MemoryHigh = "1536M";
          MemoryMax = "2G";
          # The delegation chain appends to the repo's collaboration runtime (a2a event
          # log, PENDING/HANDOFF, rsi ledger) and rsi_lifecycle appends to the two
          # registers; ProtectHome=read-only made the first live repair fail EROFS.
          ReadWritePaths = [
            mutableOptimizerDir
            mutableLogDir
            mutableRsiDir
            "${cfg.mcpServers.repoPath}/.git"
            "${cfg.mcpServers.repoPath}/.agent/collaboration"
            "${cfg.mcpServers.repoPath}/.agent/memory/issues-backlog.md"
            "${cfg.mcpServers.repoPath}/.agent/WORKAROUND-REGISTER.md"
            # The local seat's slot queue (state, flock, lease markers): one shared dir for unit and shell jobs.
            "${cfg.mcpServers.repoPath}/.agents/delegation/scheduler"
            # codex exec keeps sessions/logs under CODEX_HOME (default ~/.codex).
            "-${config.users.users.${cfg.primaryUser}.home}/.codex"
            # gemini keeps session/tmp state under ~/.gemini (the convene Gemini seat).
            "-${config.users.users.${cfg.primaryUser}.home}/.gemini"
          ];
          Environment = [
            # Activates RSI convene rounds (code default is off); RSI_CONVENE=0 is the kill switch.
            "RSI_CONVENE=1"
            "AQ_DELEGATION_DIR=${mutableOptimizerDir}/prsi/delegation"
            # The gemini CLI (~/.local/bin/agy) otherwise extracts/links its embedded ripgrep under the read-only
            # home (~/.cache, ~/.local/bin/vendor/ripgrep) and fails; with this set it uses the `rg` on PATH.
            "PRSI_ACTION_QUEUE_PATH=${mutableOptimizerDir}/prsi/action-queue.json"
            "PRSI_ACTIONS_LOG_PATH=${mutableLogDir}/prsi-actions.jsonl"
            "PRSI_POLICY_FILE=${cfg.mcpServers.repoPath}/config/runtime-prsi-policy.json"
            "PRSI_STATE_PATH=${mutableOptimizerDir}/prsi/runtime-state.json"
            "RSI_STATE_DIR=${mutableRsiDir}"
          ];
        };
      };

      systemd.paths.ai-prsi-rsi-dispatch = {
        description = "Dispatch PRSI when a new incident is recorded";
        wantedBy = ["multi-user.target"];
        pathConfig = {
          # Marker rewritten only when an incident is newly opened (rsi_lifecycle.failure). The ledger
          # itself is rewritten every ~25s by health-spider count/last_seen bumps, which wedged this path
          # in unit-start-limit-hit (2026-11-25). The 5-minute timer remains the lost-event backstop.
          PathChanged = "${mutableRsiDir}/rsi-incidents.new";
          Unit = "ai-prsi-rsi-dispatch.service";
        };
      };

      systemd.paths.ai-optimizer-overrides-reload = {
        description = "Reload override consumers when optimizer writes new configuration";
        wantedBy = ["multi-user.target"];
        pathConfig = {
          PathChanged = "${mutableOptimizerDir}/overrides.env";
          Unit = "ai-optimizer-overrides-reload.service";
        };
      };

      systemd.services.ai-optimizer-overrides-reload = {
        description = "Reload ai-hybrid-coordinator and ai-switchboard on optimizer config changes";
        after = ["basic.target"];
        # Constraint: optimizer runs unprivileged with NoNewPrivileges=true, so sudo restart always fails.
        # The reload is declared here at root privilege to reach the EnvironmentFile consumers.
        unitConfig = {
          StartLimitIntervalSec = 300;
          StartLimitBurst = 3;
        };
        serviceConfig = {
          Type = "oneshot";
          ExecStart = "${pkgs.systemd}/bin/systemctl try-restart ai-hybrid-coordinator.service ai-switchboard.service";
        };
      };

      # Detection side of the RSI loop: ingest persistent failure signals (failed
      # units, phase-0 QA, delegation outcomes across all lanes, recurring service
      # journal errors) into the incident ledger. Observation-only; dispatch above
      # acts on what this records. Runs as the primary user (wheel) so journalctl
      # can read system units; without it, error-only failures never became incidents.
      systemd.services.ai-rsi-sweep = {
        description = "RSI persistent-signal sweep (incident detection)";
        after = ["ai-hybrid-coordinator.service"];
        path = [pkgs.git pkgs.systemd "/run/current-system/sw"];
        serviceConfig = {
          Type = "oneshot";
          User = cfg.primaryUser;
          WorkingDirectory = cfg.mcpServers.repoPath;
          ExecStart = "/run/current-system/sw/bin/python3 ${cfg.mcpServers.repoPath}/scripts/ai/aq-rsi sweep --json";
          TimeoutSec = "300";
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          PrivateTmp = true;
          MemoryMax = "512M";
          Environment = ["RSI_STATE_DIR=${mutableRsiDir}"];
          # The ledger lives in mutableRsiDir; the only thing the sweep still writes under
          # .agent/collaboration is the a2a event log (rsi_lifecycle._event -> event_log.append,
          # canonical file, or the spool on EROFS/EACCES). Bind those two files, not the directory,
          # so the kernel keeps the rest of the checkout's collaboration dir read-only.
          ReadWritePaths = [
            mutableRsiDir
            "${cfg.mcpServers.repoPath}/.agent/collaboration/a2a-events.jsonl"
            "${cfg.mcpServers.repoPath}/.agent/collaboration/a2a-events-fallback.jsonl"
            "${cfg.mcpServers.repoPath}/.agent/memory/issues-backlog.md"
            "${cfg.mcpServers.repoPath}/.agent/WORKAROUND-REGISTER.md"
          ];
        };
      };

      systemd.timers.ai-rsi-sweep = {
        description = "Periodic RSI incident detection sweep";
        wantedBy = ["timers.target"];
        timerConfig = {
          OnBootSec = "10min";
          OnUnitActiveSec = "15min";
          Persistent = true;
        };
      };

      # Wave C3: Continuous notification-to-RSI feedback monitor. Reads recent desktop/HUD
      # notification history, pending aq-alerts, and journalctl err..alert entries, filters
      # benign noise, deduplicates by SHA-256 cursor, and emits new actionable errors to aq-rsi.
      systemd.services.ai-notify-rsi-watch = {
        description = "Continuous system notification-to-RSI feedback monitor";
        after = ["ai-hybrid-coordinator.service"];
        path = [pkgs.systemd pkgs.coreutils "/run/current-system/sw"];
        serviceConfig = {
          Type = "oneshot";
          User = cfg.primaryUser;
          WorkingDirectory = cfg.mcpServers.repoPath;
          ExecStart = "/run/current-system/sw/bin/python3 ${cfg.mcpServers.repoPath}/scripts/ai/aq-notify-rsi-watch --json";
          Nice = 19;
          CPUSchedulingPolicy = "idle";
          IOSchedulingClass = "idle";
          TimeoutSec = "120";
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          PrivateTmp = true;
          MemoryMax = "256M";
          Environment = [
            "RSI_STATE_DIR=${mutableRsiDir}"
            "AQ_NOTIFY_RSI_STATE=${mutableRsiDir}/notify-watch-cursor.json"
          ];
          ReadWritePaths = [
            mutableRsiDir
            "${cfg.mcpServers.repoPath}/.agent/collaboration/a2a-events.jsonl"
            "${cfg.mcpServers.repoPath}/.agent/collaboration/a2a-events-fallback.jsonl"
          ];
        };
      };

      systemd.timers.ai-notify-rsi-watch = {
        description = "Periodic notification-to-RSI feedback monitor";
        wantedBy = ["timers.target"];
        timerConfig = {
          OnBootSec = "8min";
          OnUnitActiveSec = "10min";
          Persistent = true;
        };
      };

      # Daily capability audit: classifies every capability (ACTIVE / UNUSED-AVAILABLE /
      # UNDISCOVERABLE / STALE-CLAIM / DEAD-CANDIDATE / BROKEN) and keeps dated reports so the
      # RSI sweep's capability-audit adapter can detect class regressions. Reads only files,
      # systemd and the journal; never touches the DB services. Primary user (wheel) so the
      # per-unit journal probes can read system units.
      systemd.services.ai-capability-audit = {
        description = "Capability audit (class report for RSI regression detection)";
        path = [pkgs.git pkgs.systemd pkgs.coreutils "/run/current-system/sw"];
        serviceConfig = {
          Type = "oneshot";
          User = cfg.primaryUser;
          WorkingDirectory = cfg.mcpServers.repoPath;
          ExecStart = let
            repo = cfg.mcpServers.repoPath;
            reports = "${repo}/.agents/reports/capability-audit";
            archive = "${repo}/.agents/archive/capability-audit";
          in "${pkgs.writeShellScript "ai-capability-audit-run" ''
            set -eu
            mkdir -p ${reports} ${archive}
            tmp=${reports}/.latest.tmp
            /run/current-system/sw/bin/python3 ${repo}/scripts/ai/aq-capability-audit --live-root ${repo} --json --out "$tmp" >/dev/null
            cp -f "$tmp" ${reports}/$(date +%Y%m%d).json
            mv -f "$tmp" ${reports}/latest.json
            # Rotation (no deletion): dated copies beyond the newest 14 are moved to the archive.
            ls -1 ${reports}/20*.json | sort -r | tail -n +15 | while read -r old; do mv -f "$old" ${archive}/; done
          ''}";
          TimeoutSec = "600";
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          PrivateTmp = true;
          MemoryMax = "512M";
          ReadWritePaths = [
            "${cfg.mcpServers.repoPath}/.agents/reports/capability-audit"
            "${cfg.mcpServers.repoPath}/.agents/archive/capability-audit"
          ];
        };
      };

      systemd.timers.ai-capability-audit = {
        description = "Daily capability audit";
        wantedBy = ["timers.target"];
        timerConfig = {
          OnCalendar = "*-*-* 05:20:00";
          Persistent = true;
          RandomizedDelaySec = "30min";
        };
      };

      # Weekly bounded, review-gated frontier scan (owner-approved 2026-10-14 amendment to
      # "pull, not poll"): fetches due PRIMARY sources via SSRF/robots-guarded GET and files
      # status=new candidates only. Kill switch: aiHarness.runtime.frontierScan.enable.
      systemd.services.ai-frontier-scan = lib.mkIf ai.aiHarness.runtime.frontierScan.enable {
        description = "Frontier source scan-due (bounded, review-gated)";
        after = ["network-online.target"];
        wants = ["network-online.target"];
        path = [pkgs.git pkgs.coreutils "/run/current-system/sw"];
        serviceConfig = {
          Type = "oneshot";
          User = cfg.primaryUser;
          WorkingDirectory = cfg.mcpServers.repoPath;
          ExecStart = "/run/current-system/sw/bin/python3 ${cfg.mcpServers.repoPath}/scripts/ai/aq-frontier scan-due --max-sources ${toString ai.aiHarness.runtime.frontierScan.maxSources}";
          TimeoutStartSec = "900";
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          PrivateTmp = true;
          MemoryMax = "512M";
          Environment = ["FRONTIER_STATE_DIR=${mutableFrontierDir}"];
          ReadWritePaths = [mutableFrontierDir];
        };
      };

      systemd.timers.ai-frontier-scan = lib.mkIf ai.aiHarness.runtime.frontierScan.enable {
        description = "Weekly frontier source scan";
        wantedBy = ["timers.target"];
        timerConfig = {
          OnCalendar = "weekly";
          Persistent = true;
          RandomizedDelaySec = "6h";
        };
      };

      systemd.timers.ai-prsi-rsi-dispatch = {
        description = "Periodic bounded PRSI incident queue sweep";
        wantedBy = ["timers.target"];
        timerConfig = {
          OnBootSec = "5min";
          OnUnitActiveSec = "5min";
          Persistent = true;
        };
      };

      systemd.timers.ai-prsi-orchestrator = {
        description = "Hourly PRSI orchestrator timer";
        wantedBy = ["timers.target"];
        timerConfig =
          {
            OnCalendar = "*-*-* *:35:00";
            Persistent = true;
            RandomizedDelaySec = "10min";
          }
          // lib.optionalAttrs (lib.versionAtLeast lib.version "25.11") {
            DeferReactivation = true;
          };
      };

      systemd.services.ai-cache-prewarm = lib.mkIf ai.aiHarness.runtime.cachePrewarm.enable {
        description = "AI stack semantic cache prewarm";
        after = ["network-online.target" "ai-hybrid-coordinator.service"];
        wants = ["network-online.target"];
        path = with pkgs; [
          bash
          coreutils
          curl
          findutils
          gnugrep
          gnused
          jq
          postgresql
          python3
          systemd
        ];
        serviceConfig = {
          Type = "oneshot";
          User = cfg.primaryUser;
          WorkingDirectory = cfg.mcpServers.repoPath;
          ExecStart = "${pkgs.bash}/bin/bash ${cfg.mcpServers.repoPath}/scripts/ai/aq-cache-prewarm";
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          ProtectHome = "read-only";
          PrivateTmp = true;
          PrivateNetwork = false;
          MemoryMax = "192M";
          ReadWritePaths = [
            mutableLogDir
          ];
          Environment =
            [
              "HYB_URL=http://127.0.0.1:${toString cfg.mcpServers.hybridPort}"
              "AIDB_URL=http://127.0.0.1:${toString cfg.mcpServers.aidbPort}"
              "SEED_ROUTING_PYTHON_BIN=${pkgs.python3}/bin/python3"
              "AI_CACHE_PREWARM_QUERY_COUNT=${toString ai.aiHarness.runtime.cachePrewarm.queryCount}"
            ]
            ++ lib.optional cfg.secrets.enable
            "HYBRID_API_KEY_FILE=/run/secrets/${cfg.secrets.names.hybridApiKey}";
        };
      };

      systemd.timers.ai-cache-prewarm = lib.mkIf ai.aiHarness.runtime.cachePrewarm.enable {
        description = "Periodic AI stack cache prewarm timer";
        wantedBy = ["timers.target"];
        timerConfig =
          {
            OnCalendar = "*-*-* *:0/${toString ai.aiHarness.runtime.cachePrewarm.intervalMinutes}:00";
            Persistent = true;
            RandomizedDelaySec = "5min";
          }
          // lib.optionalAttrs (lib.versionAtLeast lib.version "25.11") {
            DeferReactivation = true;
          };
      };
    })

    # Phase 20 — World Model: Predictive Context Warming (every 15 minutes)
    (lib.mkIf (roleEnabled && ai.worldModel.enable) {
      systemd.services.ai-context-warmer = {
        description = "AI world model predictive context warming";
        after = ["network-online.target" "ai-hybrid-coordinator.service"];
        wants = ["network-online.target"];
        serviceConfig = {
          Type = "oneshot";
          User = cfg.primaryUser;
          WorkingDirectory = cfg.mcpServers.repoPath;
          ExecStart = "${pkgs.bash}/bin/bash ${cfg.mcpServers.repoPath}/scripts/ai/aq-context-warm";
          StandardOutput = "journal";
          StandardError = "journal";
          NoNewPrivileges = true;
          ProtectSystem = "strict";
          PrivateTmp = true;
          MemoryMax = "128M";
          ReadWritePaths = [
            cfg.mcpServers.dataDir
          ];
          Environment = [
            "WORLD_MODEL_ENABLED=true"
            "WORLD_MODEL_WARM_THRESHOLD=${cfg.aiStack.worldModel.warmThreshold}"
            "WORLD_MODEL_MAX_WARM_QUERIES=${toString cfg.aiStack.worldModel.maxWarmQueriesPerRun}"
            "WORLD_MODEL_PATTERN_RETENTION_DAYS=${toString cfg.aiStack.worldModel.patternRetentionDays}"
            "PYTHON_BIN=${worldModelPython}/bin/python3"
            "DATA_DIR=${cfg.mcpServers.dataDir}/hybrid"
            "COORDINATOR_URL=http://127.0.0.1:${toString cfg.mcpServers.hybridPort}"
            "HYBRID_COORDINATOR_API_KEY_FILE=/run/secrets/hybrid_coordinator_api_key"
          ];
        };
      };

      systemd.timers.ai-context-warmer = {
        description = "Predictive context warming timer (every 15 minutes)";
        wantedBy = ["timers.target"];
        timerConfig =
          {
            OnCalendar = "*:0/15";
            Persistent = true;
            RandomizedDelaySec = "2min";
          }
          // lib.optionalAttrs (lib.versionAtLeast lib.version "25.11") {
            DeferReactivation = true;
          };
      };
    })

    # Log decay — daily trim of unbounded AI audit/telemetry JSONL files.
    # Prevents tool-audit.jsonl (372 MB+), hybrid-events.jsonl (203 MB+), etc.
    # from growing indefinitely and wasting context tokens on resolved errors.
    (lib.mkIf roleEnabled {
      services.data-retention = {
        enable = true;
        user = "root";
        scriptsDir = "${cfg.mcpServers.repoPath}/scripts";
        repoRoot = cfg.mcpServers.repoPath;
        temporalFactsFile = "${cfg.mcpServers.repoPath}/.aidb/temporal_facts.json";
        snapshotsDir = "${cfg.mcpServers.repoPath}/ai-stack/snapshots";
        temporalFactsDays = 30;
        snapshotsDays = 7;
        aiLogs = {
          enable = true;
          auditSidecarDays = 7;
          hintAuditDays = 7;
          hybridEventsDays = 14;
          delegationFeedbackDays = 30;
          delegationOutputsDays = 14;
          userSpoolDays = 14;
        };
        interval = "daily";
        onBoot = true;
      };
    })

    # Agent reaper — sweeps orphaned aq-agent-loop processes + reconciles stale
    # delegation-registry rows (status=running with dead pid) to orphaned every 30 min.
    # Runs as primaryUser (registry owner) so the os.replace rewrite preserves ownership.
    (lib.mkIf roleEnabled {
      services.agent-reap = {
        enable = true;
        user = cfg.primaryUser;
        repoRoot = cfg.mcpServers.repoPath;
        registryAge = 1800;
        maxAge = 3600;
        interval = "*:0/30";
        onBoot = true;
      };
    })

    (lib.mkIf (roleEnabled && ai.vectorDb.enable && hasQdrant) {
      services.qdrant.enable = true;
      services.qdrant.settings.service = {
        http_port = ports.qdrantHttp;
        grpc_port = ports.qdrantGrpc;
      };
      systemd.services.qdrant = {
        partOf = ["ai-stack.target"];
        after = ["network-online.target"];
        wants = ["network-online.target"];
        serviceConfig.ManagedOOMPreference = "omit";
      };
    })
  ];
}
