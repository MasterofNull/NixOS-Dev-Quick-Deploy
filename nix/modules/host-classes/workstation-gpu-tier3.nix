{
  lib,
  config,
  ...
}: let
  cfg = config.mySystem;
  # Tier 3 dedicated GPU workstation/server: large hardware tier with a
  # dedicated NVIDIA or AMD GPU (not mobile, not Renoir APU).
  isWorkstationGpuTier3 =
    cfg.roles.aiStack.enable
    && cfg.hardwareTier == "large"
    && builtins.elem cfg.hardware.gpuVendor ["nvidia" "amd"]
    && cfg.hardware.accelerationClass != "amd-apu-renoir"
    && cfg.hardware.igpuVendor == "none"
    && !cfg.hardware.isMobile;

  # Full VRAM offload parameters: all layers on GPU, no CPU MoE split.
  gpuLayers = 99;
  cpuMoeLayers = null;
  moeArgs = lib.optionals (cpuMoeLayers != null) [
    "--n-cpu-moe"
    (toString cpuMoeLayers)
  ];
in {
  config = lib.mkIf isWorkstationGpuTier3 {
    mySystem.roles.mobile.enable = lib.mkDefault false;

    mySystem.aiStack.llamaCpp = {
      enable = lib.mkDefault true;
      vulkanAllowIgpuOffload = lib.mkDefault false;
      ctxSize = lib.mkDefault 32768;
      specType = lib.mkDefault "draft-mtp";
      extraArgs = lib.mkDefault (
        [
          "--n-gpu-layers"
          (toString gpuLayers)
          "--parallel"
          "2"
          "--batch-size"
          "1024"
          "--ubatch-size"
          "512"
          "--jinja"
        ]
        ++ moeArgs
      );
    };

    mySystem.aiStack.smallResident.gpuLayers = lib.mkDefault gpuLayers;

    mySystem.aiStack.embeddingServer = {
      enable = lib.mkDefault true;
      extraArgs = lib.mkDefault [
        "--n-gpu-layers"
        (toString gpuLayers)
        "--parallel"
        "4"
        "--kv-unified"
      ];
    };

    # Advertise full-GPU inference over the loopback/mesh LiteLLM proxy.
    mySystem.aiStack.litellm.enable = lib.mkDefault true;
  };
}
