/**
Phase 20.1 — llama.cpp latest version overlay with GPU support.

This overlay enables tracking the latest llama.cpp releases independent of
nixpkgs channel updates. It reads version pins from nix/pins/llama-cpp.json
and builds llama.cpp from source with GPU acceleration enabled.

Features:
  • Tracks latest llama.cpp releases via pinned version file
  • Preserves fallback to previous known-good version
  • Enables Vulkan, ROCm, or CUDA GPU acceleration
  • Integrates with existing aarch64 NEON overlay
  • Updated via scripts/ai/update-llama-cpp.sh

Configuration (via mySystem options):
  • mySystem.aiStack.llamaCpp.trackLatest = true  — use pinned latest
  • mySystem.aiStack.llamaCpp.useFallback = true  — use fallback version
  • mySystem.aiStack.llamaCpp.trackLatest = false — use nixpkgs version

GPU Support:
  • enableVulkan = true — Vulkan compute (best for AMD APUs via Mesa RADV)
  • enableRocm = true   — AMD ROCm/HIP (discrete GPUs, unstable on APUs)
  • enableCuda = true   — NVIDIA CUDA (requires cudaPackages)
*/
{
  pinFile,
  useFallback ? false,
  enableVulkan ? false,
  enableRocm ? false,
  enableCuda ? false,
  # Upstream refuses to add an iGPU to the auto device list when a discrete GPU
  # exists; the patch removes that. Only for iGPU-only hosts (the caller derives it
  # from host facts): on a dGPU+iGPU host it would split layers onto shared memory.
  vulkanAllowIgpuOffload ? false,
  rocmGpuTargets ? [],
}: _final: prev: let
  # Read the pin file
  pins = builtins.fromJSON (builtins.readFile pinFile);

  # Select current or fallback version
  selected =
    if useFallback
    then pins.fallback
    else pins.current;

  # Build flags to strip when applying platform-specific patches
  platformPatterns = ["GGML_NEON" "GGML_METAL" "GGML_OPENCL"];
  stripConflicts = flags:
    builtins.filter
    (f: builtins.all (pat: !(prev.lib.hasPrefix "-D${pat}" f)) platformPatterns)
    flags;

  # Get the base llama-cpp with GPU support enabled
  # Priority: Vulkan > ROCm > CUDA (Vulkan preferred for APUs)
  baseLlamaCpp =
    if enableVulkan
    then prev.llama-cpp.override {vulkanSupport = true;}
    else if enableRocm
    then prev.llama-cpp.override {rocmSupport = true;}
    else if enableCuda
    then prev.llama-cpp.override {cudaSupport = true;}
    else prev.llama-cpp;
  # b13265+ builds a pinned Shaderc inside ggml-vulkan via FetchContent, which cannot
  # download in the Nix sandbox. Pre-fetch the exact tarballs from the upstream manifest
  # (ggml/src/ggml-vulkan/cmake/shaderc/sources.json) and hand them over as a local checkout.
  needsShadercSource = enableVulkan && prev.lib.versionAtLeast selected.version "13265";
  shadercSrc = let
    fetch = repo: rev: sha256:
      prev.fetchurl {
        url = "https://codeload.github.com/${repo}/tar.gz/${rev}";
        inherit sha256;
      };
    shaderc = fetch "google/shaderc" "b64fd42c4a2a9d501c47aca5d3571f7673a5e9cc" "b0f73c2f50df5f24e78fae6d04f1e95131c65ea3ea13fd8998a317a5d632a51f";
    glslang = fetch "KhronosGroup/glslang" "e1b562a8bed273a02f30b59b66a5d499793cede5" "907174a24713c6202c146f164bf81783f1fbc79c8cb821a30f18f159eb980312";
    spirvTools = fetch "KhronosGroup/SPIRV-Tools" "ef96ed763b43b59b33b31b362f09a02b729fa1c9" "82c62146083fd558735a3171cf97cfc47903ca7d368482e87f94bd44883c0f00";
    spirvHeaders = fetch "KhronosGroup/SPIRV-Headers" "04fd3caa1e8267e4d95c806cad901181728e1006" "392f4801409aad9c4f1b77745f179952fd6264e4c8bd0fc1bc45dfa6807bf6d0";
  in
    prev.runCommand "ggml-vulkan-shaderc-src" {} ''
      mkdir -p $out/third_party/glslang $out/third_party/spirv-tools $out/third_party/spirv-headers
      tar -xzf ${shaderc} -C $out --strip-components=1
      tar -xzf ${glslang} -C $out/third_party/glslang --strip-components=1
      tar -xzf ${spirvTools} -C $out/third_party/spirv-tools --strip-components=1
      tar -xzf ${spirvHeaders} -C $out/third_party/spirv-headers --strip-components=1
    '';
in {
  llama-cpp = baseLlamaCpp.overrideAttrs (oldAttrs:
    {
      version = selected.version;

      # The bumped src (b9222+) has different server-webui npm dependencies than nixpkgs' pinned
      # llama-cpp, so nixpkgs' npmDeps FOD hash no longer matches (build fails with a hash mismatch,
      # even though LLAMA_BUILD_UI=OFF disables USING the UI — the deps are still fetched as an input).
      # Pin the correct npm-deps hash for the selected version (nix/pins/llama-cpp.json). Only override
      # when a pin is present so the fallback version keeps nixpkgs' own hash.
    }
    // prev.lib.optionalAttrs (selected ? npmDepsHash) {
      npmDeps = oldAttrs.npmDeps.overrideAttrs (_: {
        outputHash = selected.npmDepsHash;
      });
    }
    // {
      src = prev.fetchFromGitHub {
        owner = "ggml-org";
        repo = "llama.cpp";
        tag = selected.rev;
        hash = selected.hash;
        # Preserve commit info for version reporting
        leaveDotGit = true;
        postFetch = ''
          git -C "$out" rev-parse --short HEAD > $out/COMMIT
          find "$out" -name .git -print0 | xargs -0 rm -rf
        '';
      };
    }
    // prev.lib.optionalAttrs (!(selected ? npmDepsHash)) {
      npmDeps = null;
      preConfigure = ''
        prependToVar cmakeFlags "-DLLAMA_BUILD_COMMIT:STRING=$(cat COMMIT)"
      '';
    }
    // {
      # Preserve cmake flags from nixpkgs, allowing further overlays to patch.
      # Note: We do NOT enable GGML_BACKEND_DL - static backend linking ensures
      # GGML_USE_VULKAN is defined and the Vulkan backend auto-registers in the
      # ggml_backend_registry constructor.
      # LLAMA_BUILD_UI=OFF: b9222+ tries to download the web UI at build time;
      # that fails in the Nix sandbox (no network), breaking xxd.cmake on an empty
      # file. Disable the embedded UI — the server still works without it.
      cmakeFlags =
        stripConflicts (oldAttrs.cmakeFlags or [])
        ++ ["-DLLAMA_BUILD_UI=OFF"]
        ++ prev.lib.optionals needsShadercSource ["-DGGML_VULKAN_SHADERC_SOURCE_DIR=${shadercSrc}"]
        ++ prev.lib.optionals (enableRocm && rocmGpuTargets != []) [
          "-DGPU_TARGETS=${prev.lib.concatStringsSep ";" rocmGpuTargets}"
        ];

      # Phase 36: Add dependencies for build 9144 Vulkan support
      nativeBuildInputs =
        (
          if selected ? npmDepsHash
          then (oldAttrs.nativeBuildInputs or [])
          # Newer sources no longer ship tools/ui (web UI sources moved out of tree and
          # LLAMA_BUILD_UI=OFF), so nixpkgs' npm hook and `npm run build` pushd would fail.
          else builtins.filter (d: (d.name or "") != "npm-config-hook") (oldAttrs.nativeBuildInputs or [])
        )
        ++ (with prev; [
          glslang
        ])
        # Shaderc's CMake (setup_build.cmake) requires a Python interpreter.
        ++ prev.lib.optionals needsShadercSource [prev.python3];

      buildInputs =
        (oldAttrs.buildInputs or [])
        ++ (with prev; [
          spirv-headers
        ]);

      patches =
        (oldAttrs.patches or [])
        # The iGPU offload patch only touches the Vulkan backend, so apply it for Vulkan
        # builds only (the CPU/ROCm/CUDA builds never compile that code), and only when
        # the host has an iGPU and no dGPU (mySystem.aiStack.llamaCpp.vulkanAllowIgpuOffload).
        ++ prev.lib.optionals (enableVulkan && vulkanAllowIgpuOffload) [
          # Patch hunks are source-version specific: the fallback pin (b9222) keeps its original
          # patch; the current pin uses the port that carries only the functional hunks.
          (
            if useFallback
            then ../../patches/llama-cpp/allow-vulkan-igpu-offload-b9222.patch
            else ../../patches/llama-cpp/allow-vulkan-igpu-offload.patch
          )
        ];

      # Add metadata for debugging/introspection
      passthru =
        (oldAttrs.passthru or {})
        // {
          llamaCppPin = {
            version = selected.version;
            rev = selected.rev;
            date = selected.date or "unknown";
            isFallback = useFallback;
            pinFile = toString pinFile;
            vulkanEnabled = enableVulkan;
            igpuOffloadPatched = enableVulkan && vulkanAllowIgpuOffload;
            rocmEnabled = enableRocm;
            rocmGpuTargets = rocmGpuTargets;
            cudaEnabled = enableCuda;
          };
        };

      meta =
        (oldAttrs.meta or {})
        // {
          description =
            (oldAttrs.meta.description or "llama.cpp")
            + " (pinned: ${selected.rev}${
              if useFallback
              then " [fallback]"
              else ""
            }${
              if enableVulkan
              then " +vulkan"
              else ""
            }${
              if enableRocm
              then " +rocm"
              else ""
            }${
              if enableCuda
              then " +cuda"
              else ""
            })";
        };
    });
}
