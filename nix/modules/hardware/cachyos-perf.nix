{
  lib,
  config,
  pkgs,
  ...
}: let
  cfg = config.mySystem.hardware.cachyosPerf;
in {
  # CachyOS userspace performance stack (Slice 1):
  #   - sched_ext (`scx_lavd`) via nixpkgs 26.11 `services.scx-loader`
  #   - `ananicy-cpp` with `ananicy-rules-cachyos` + `llama-server` rule
  #   - BBR congestion control + CAKE qdisc (`lib.mkDefault` so host overrides win)
  #
  # HARD INVARIANT: Never override `zramSwap`, `vm.swappiness`, or `llama-cpp`
  # cgroup `MemoryLow`/`MemorySwapMax` here — preserve measured 0 B swap / UMA
  # residency on 27 GB hosts.
  config = lib.mkIf cfg.enable {
    services.scx-loader = {
      enable = true;
      schedsPackages = [pkgs.scx.rustscheds];
      config = {
        default_sched = "scx_lavd";
      };
    };

    services.ananicy = {
      enable = true;
      package = pkgs.ananicy-cpp;
      rulesProvider = pkgs.ananicy-rules-cachyos;
      extraRules = [
        # Keep local llama-server inference at balanced priority so background
        # compilers/indexers cannot starve token generation.
        {
          name = "llama-server";
          nice = 0;
          ioclass = "best-effort";
          ionice = 0;
        }
      ];
    };

    boot.kernelModules = [
      "tcp_bbr"
      "sch_cake"
    ];

    boot.kernel.sysctl = {
      "net.core.default_qdisc" = lib.mkDefault "cake";
      "net.ipv4.tcp_congestion_control" = lib.mkDefault "bbr";
    };
  };
}
