{
  lib,
  config,
  ...
}: let
  cfg = config.mySystem;
  ram = cfg.hardware.systemRamGb;

  # Adaptive Nix build parallelism based on available RAM.
  # On <= 32 GB hosts, cap at 3 jobs x 4 cores (12 threads max) to prevent
  # 36-thread swap thrashing during nixos-rebuild; larger hosts scale up.
  maxJobs =
    if ram <= 32
    then lib.min 3 (lib.max 2 (ram / 4))
    else lib.min 16 (lib.max 2 (ram / 4));
  buildCores =
    if ram <= 32
    then lib.min 4 (lib.max 2 (ram / 4))
    else lib.min 8 (lib.max 2 (ram / 4));

  # Zswap pool: 20% on RAM-constrained (<= 8 GB) and workstation/AI (>= 24 GB)
  # hosts so compressed swap absorbs desktop/build bursts without paging out
  # llama-cpp (which enforces MemorySwapMax=0).
  zswapPoolPct =
    if ram <= 8
    then 20
    else if ram <= 16
    then 15
    else if ram >= 24
    then 20
    else 10;

  # zstd is available on all supported kernels in this stack.
  # Avoids "compressor lz4 not available" warnings on some hosts.
  zswapCompressor = "zstd";
  zswapZpool = "zsmalloc"; # Built-in; no extra kernel module needed.
in {
  # Adaptive Nix build limits (replaces @NIX_BUILD_CORES@ and @NIX_MAX_JOBS@).
  nix.settings = {
    max-jobs = lib.mkDefault maxJobs;
    cores = lib.mkDefault buildCores;
  };

  # Zswap compressed swap cache + THP mode (Phase 5.1).
  # Combined into one assignment — Nix does not allow duplicate attribute keys.
  boot.kernelParams = lib.mkAfter (
    # Zswap: compressed in-RAM swap cache with kernel shrinker enabled so cold
    # pages write back cleanly under pressure instead of pinning stale zswap.
    [
      "zswap.enabled=1"
      "zswap.compressor=${zswapCompressor}"
      "zswap.max_pool_percent=${toString zswapPoolPct}"
      "zswap.zpool=${zswapZpool}"
      "zswap.shrinker_enabled=1"
    ]
    # THP madvise: llama.cpp uses madvise(MADV_HUGEPAGE) for model weight buffers.
    # Only beneficial above 4 GB RAM; on ≤4 GB the fragmentation cost dominates.
    ++ lib.optionals (ram > 4) ["transparent_hugepage=madvise"]
  );

  # VM pressure tunables adaptive to RAM (replaces @KERNEL_SYSCTL_TUNABLES@ vm.* section).
  boot.kernel.sysctl = {
    "vm.swappiness" = lib.mkDefault (
      if ram <= 8
      then 60
      else if ram <= 16
      then 30
      else 10
    );
    "vm.dirty_ratio" = lib.mkDefault 10;
    "vm.dirty_background_ratio" = lib.mkDefault 5;
    "vm.vfs_cache_pressure" = lib.mkDefault (
      if ram <= 8
      then 100
      else 50
    );
  };
}
