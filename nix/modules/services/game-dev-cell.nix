# Game-Dev Execution Cell — Headless Engine, Shader Compiler, and Vulkan Diagnostics
{
  config,
  lib,
  pkgs,
  ...
}: let
  cfg = config.mySystem.aiStack.gameDevCell;
in {
  options.mySystem.aiStack.gameDevCell = {
    enable = lib.mkEnableOption "Game-Dev execution cell toolchain (Godot 4 headless, shaderc/glslc, vulkan-tools)";
  };

  config = lib.mkIf cfg.enable {
    environment.systemPackages = with pkgs; [
      godot_4
      shaderc
      vulkan-tools
    ];
  };
}
