# Harness-First Evidence: CachyOS Performance Stack — Slice 1 (Userspace `scx_lavd` + `ananicy-cpp` + BBR/CAKE)

## Objective
Implement Slice 1 of the CachyOS Performance Stack in a declarative, opt-in NixOS hardware module (`nix/modules/hardware/cachyos-perf.nix`, gated by `mySystem.hardware.cachyosPerf.enable`, default `false`, enabled on `hyperd-ai-dev` via `nix/hosts/hyperd/facts.nix`):
- `services.scx-loader` running `scx_lavd` from `pkgs.scx.rustscheds` (verified nixpkgs 26.11 replacement for removed `services.scx`)
- `services.ananicy` using `pkgs.ananicy-cpp` and `pkgs.ananicy-rules-cachyos`, plus an `extraRules` entry keeping `llama-server` at balanced priority (`nice = 0`, `ioclass = "best-effort"`, `ionice = 0`) so background compilers cannot starve inference
- BBR + CAKE network sysctls (`boot.kernelModules = [ "tcp_bbr" "sch_cake" ]`, `net.core.default_qdisc = lib.mkDefault "cake"`, `net.ipv4.tcp_congestion_control = lib.mkDefault "bbr"`), with `nix/modules/hardware/network.nix` lowered to `lib.mkOptionDefault` so host overrides still win
- Hard invariant preserved: zero overrides to `zramSwap` (`10% lz4`), `vm.swappiness`, or `llama-cpp` cgroup `MemoryLow`/`MemorySwapMax`

## Workflow/Session IDs
- Branch: `feat/cachyos-perf-userspace-stack`
- Worktree: `/tmp/wt-cachyos-perf-slice1` (branched from `origin/main` `b79d744ca`)
- Lane: `gemini` (subagent prototype-first local commit prior to live switch & PR)

## Delegation Decision
- Executed in isolated worktree `/tmp/wt-cachyos-perf-slice1` under the Owner Prototype-First SOP (commit locally for live verification on `hyperd` before pushing or opening a PR).

## Commands Executed
- `zgrep -E 'CONFIG_SCHED_CLASS_EXT|CONFIG_TCP_CONG_BBR|CONFIG_NET_SCH_CAKE' /proc/config.gz`
- `nix eval --raw "path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath"`
- `nix eval --json --impure` (verified `cachyosPerf.enable`, `services.scx-loader`, `services.ananicy`, `boot.kernel.sysctl`, and `zramSwap` on `hyperd-ai-dev`)
- `python3 scripts/testing/test-cachyos-perf-module.py -v`
- `python3 scripts/governance/check-python-types.py --staged`
- `nix fmt -- --fail-on-change`
- `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`
- `bash scripts/governance/tier0.d/check-activation-manifest.sh`
- `bash scripts/governance/tier0.d/check-suspend-resume-contract.sh`
- `bash scripts/testing/check-harness-first-pr-evidence-gate.sh`

## Validation Evidence
- Kernel support verified on live host: `CONFIG_SCHED_CLASS_EXT=y`, `CONFIG_TCP_CONG_BBR=m`, `CONFIG_NET_SCH_CAKE=m`.
- `nix eval --raw "path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath"`: `/nix/store/cl2i8n3ynrbi9yc5sznd90z3rf5z2w7s-nixos-system-hyperd-26.11.20261220.1fbe61b.drv`.
- Evaluated `hyperd-ai-dev` config confirms `cachyosPerfEnable=true`, `scxLoaderEnable=true`, `scxDefaultSched="scx_lavd"`, `ananicyEnable=true`, `ananicyPackage="ananicy-cpp"`, `ananicyRulesProvider="ananicy-rules-cachyos"`, `ananicyExtraRules=[{"ioclass":"best-effort","ionice":0,"name":"llama-server","nice":0}]`, `defaultQdisc="cake"`, `tcpCongestion="bbr"`, `zramMemoryPercent=10`, `zramAlgorithm="lz4"`.
- `python3 scripts/testing/test-cachyos-perf-module.py -v`: PASS (5/5 tests).
- `nix fmt -- --fail-on-change`, `check-python-types.py --staged`, `check-ci-test-coverage.sh`, `check-activation-manifest.sh`, `check-suspend-resume-contract.sh`, `check-harness-first-pr-evidence-gate.sh`: PASS.

## Rollback Plan
- Set `mySystem.hardware.cachyosPerf.enable = false;` in `nix/hosts/hyperd/facts.nix` (or `git revert` the slice commit) and rebuild/switch to return to default EEVDF scheduling, no `ananicy-cpp`, and `fq` qdisc.

## Residual Risk
- Low: `scx_lavd` and `ananicy-cpp` are standard upstream nixpkgs 26.11 modules gated behind `mySystem.hardware.cachyosPerf.enable` (default `false`), leaving fresh hosts and VM tests unaffected. Live runtime verification (`scxctl get`, `systemctl status scx_loader ananicy-cpp`, `sysctl net.core.default_qdisc`, and `llama-cpp` swap/tok/s check) follows immediately after owner switch under the Prototype-First SOP.

## Hint Feedback
- Verifying nixpkgs 26.11 options before authoring caught that `services.scx` was removed in nixpkgs 26.11 (`rename.nix`) in favor of `services.scx-loader`, and inspecting `nix/modules/hardware/network.nix` caught a priority collision where unconditional `"net.core.default_qdisc" = "fq"` would have silently overridden `lib.mkDefault "cake"`.
