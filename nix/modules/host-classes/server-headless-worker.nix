{
  lib,
  config,
  ...
}: let
  cfg = config.mySystem;
  # Tier 0/1 headless server or VM worker: server role enabled, no desktop,
  # and either no GPU or < 20 GB RAM (so it does not overlap with Tier 3 GPU servers).
  isServerHeadlessWorker =
    cfg.roles.server.enable
    && !cfg.roles.desktop.enable
    && (cfg.hardware.gpuVendor == "none" || cfg.hardware.systemRamGb < 20);
in {
  config = lib.mkIf isServerHeadlessWorker {
    mySystem.roles.desktop.enable = lib.mkDefault false;
    mySystem.roles.mobile.enable = lib.mkDefault false;
    mySystem.branding.plymouth = lib.mkDefault false;

    # Headless workers delegate inference over LiteLLM instead of hosting
    # local llama-cpp weights by default.
    mySystem.aiStack.llamaCpp.enable = lib.mkDefault false;
    mySystem.aiStack.embeddingServer.enable = lib.mkDefault false;
    mySystem.aiStack.smallResident.enable = lib.mkDefault false;

    # Ready for durable Temporal workflows and remote LiteLLM routing.
    mySystem.aiStack.temporal.enable = lib.mkDefault true;
    mySystem.aiStack.litellm.enable = lib.mkDefault true;
  };
}
