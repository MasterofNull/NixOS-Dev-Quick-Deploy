{...}: {
  mySystem = {
    hostName = "hyperd";
    primaryUser = "hyperd";
    profile = "ai-dev";
    system = "x86_64-linux";
    hardware = {
      gpuVendor = "amd";
      igpuVendor = "none";
      rocmGpuTarget = null;
      accelerationClass = "amd-apu-renoir";
      cpuVendor = "amd";
      storageType = "nvme";
      systemRamGb = 27;
      isMobile = true;
      firmwareType = "efi";
      earlyKmsPolicy = "off";
      nixosHardwareModule = "lenovo-thinkpad-p14s-amd-gen2";
      cachyosPerf.enable = true;
    };
    kernel = {
      track = "latest-stable";
    };
    deployment = {
      enableHibernation = false;
      swapSizeGb = 0;
      rootFsckMode = "check";
      initrdEmergencyAccess = true;
    };
    disk = {
      layout = "none";
      device = "/dev/disk/by-id/CHANGE-ME";
      luks.enable = false;
      btrfsSubvolumes = ["@root" "@home" "@nix"];
    };
    secureboot.enable = false;
    aiStack = {
      # TEMPORARY (2026-07-08 — 26.05 upgrade unblock): open-webui-frontend-0.9.6-npm-deps fails to
      # build in nixpkgs 26.05 — its in-sandbox npm fetcher dies on "HTTP/2 framing" fetching a
      # macOS-only package (@napi-rs/canvas-darwin-x64) it does not need on Linux, and nix's http2=false
      # does not reach that separate fetcher. Disable Open WebUI to unblock the switch onto supported
      # 26.05; re-enable once the npm-deps builds (upstream fix / clean network pass / pinned build).
      # The harness CLIs + dashboard do not depend on Open WebUI. Plain assignment (no lib in this
      # module's scope) — overrides the ai-stack module's lib.mkDefault for ui.enable.
      ui.enable = false;
      # Q4_K_XL MTP trial (2026-10-08): Q5_K_S (~23.8 GiB) could not stay resident
      # next to the desktop (swap drift to 0.76 tok/s, Vulkan DeviceLost at 21:24).
      # Q4_K_XL is ~21.3 GiB with the same MTP heads/args. Revert to
      # "qwen3.6-35b-mtp-q5" if quality regresses (sudo aq-model-switch, no rebuild).
      # MTP draft heads enable speculative decoding (~1.5–2× throughput gain).
      llamaCpp.activeModel = "qwen3.6-35b-mtp";
      # Hybrid DeltaNet/SSM MoE: offload all 40 attention + router + shared-expert + KV
      # layers into 4 GiB Vega VRAM (--n-gpu-layers 99) while routed MoE experts stay in
      # system RAM (--cpu-moe); suppresses unsupported --cache-reuse automatically.
      llamaCpp.modelArchitecture = "moe_hybrid_ssm";
      llamaCpp.cpuMoeLayers = "all";
      llamaCpp.gpuLayers = 99;
      # This 27GB mobile workstation cannot keep the Q5_K_S chat
      # model mlocked while VSCodium, browser, dashboard, AIDB,
      # Qdrant, and the embedding server are active. Keep the local
      # model available, but reserve desktop headroom.
      # llama.cpp divides --ctx-size by --parallel slots; keep
      # one slot so local tool-calling gets the full 16k window.
      llamaCpp.ctxSize = 8192;
      # useSymlink: llama-server loads from a stable symlink path.
      # Future model swaps need NO rebuild: sudo aq-model-switch <key>
      llamaCpp.useSymlink = true;
      llamaCpp.extraArgs = [
        # Qwen3.6-35B on this CPU needs up to 5 minutes for large prompts.
        "--timeout"
        "3600"
        # 27GB RAM: one slot gets full 8192 ctx; SWB_LOCAL_CONCURRENCY=1.
        # Phase 176: was "2" — halved context to 4096 per slot, causing
        # agent context overflow on multi-tool tasks (4250 > 4096).
        "--parallel"
        "1"
        "--batch-size"
        "512"
        "--ubatch-size"
        "256"
        "--threads"
        "8"
        "--threads-batch"
        "8"
        # flash-attn is now enabled via ai-stack.nix kvCacheType block
        # (Phase 66.1: q8_0 KV cache requires --flash-attn)
        "--jinja"
      ];
      # Baked MTP speculative decoding (Qwen3.6-35B-A3B blk.40.nextn.* weights).
      llamaCpp.specType = "draft-mtp";
      llamaCpp.specDraftNMax = 2;
      llamaCpp.specDraftNMin = 1;
      embeddingServer = {
        activeModel = "bge-m3";
        # useSymlink: embedding model also uses stable symlink path.
        # Swap with: sudo aq-model-switch --embed <key>
        useSymlink = true;
        # Keep bge-m3 (606M) CPU-only on 4 AVX2 Zen 3 threads so 4 GiB Vega VRAM
        # stays dedicated to Qwen3.6's 40 attention + router + KV layers.
        gpuLayers = 0;
        # --kv-unified: an explicit --parallel disables the shared KV pool, splitting
        # ctx per slot (4096/4 = 1024) and 400-ing longer embed inputs.
        extraArgs = ["--threads" "4" "--parallel" "4" "--kv-unified" "--ubatch-size" "2048"];
      };

      switchboard.remoteModelAliases = {
        opencode = "qwen/qwen3-coder-32b";
      };
      aiHarness.eval.faithfulnessEnabled = true;
      # Phase 171: calibrated for actual 3.45 tok/s throughput.
      # Sync-safe budget: 2 tool calls × 74s + 232s synthesis
      # + 60s queue overhead + 30s slack = 500s → outer = 530s.
      # Tasks estimated >200s auto-route to async_mode via RoutingClass SSOT.
      aiHarness.runtime.delegateTimeoutSeconds = 530;
      autonomousImprovement.enable = true;
    };
  };
}
