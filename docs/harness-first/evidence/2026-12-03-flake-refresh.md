# Flake refresh before rebuild (2026-12-03)

Slice: `nix flake update` of all inputs, release notes read, our Nix adapted in the same change.
Base: origin/main 3a0f6d245. Dates are the `lastModified` of each locked rev.

## Input table (moved inputs)

| Input | Old rev (date) | New rev (date) | Commits |
|---|---|---|---|
| nixpkgs (nixos-26.05) | f68407657ad2 (2026-11-16) | 02c2b5b48355 (2026-12-02) | 947 |
| nixpkgs-unstable | 04906337b6d5 (2026-11-17) | c555305170f8 (2026-12-01) | not read (fast-lane only) |
| home-manager (release-26.05) | 5643e73425b8 (2026-11-17) | 8427ce843886 (2026-11-30) | 3 |
| disko | 1dd30c29c88d (2026-11-10) | b4b178f363e2 (2026-11-30) | 6 |
| disko/nixpkgs | 8c3cede7ddc2 (2026-06-08) | d9479961b0aa (2026-11-29) | n/a |
| nixos-hardware | 33475966110d (2026-11-18) | 274a52685923 (2026-12-01) | 15 |
| sops-nix | 7c637afdccdf (2026-11-16) | d797e27c9d03 (2026-12-03) | 5 |
| nixified-ai (+enable-container-tests) | d65d4b026b18 (2026-11-19) | 0f8828c13521 (2026-12-01) | 30 |

Unchanged (already current): crane, flake-compat, flake-parts, hercules-ci-effects, impermanence, lanzaboote, nixos-rocm, pre-commit, rust-overlay, treefmt-nix, home-manager_2 and the other nested nixpkgs.

## Package versions that matter (nix eval against old vs new nixpkgs rev)

| Package | Old | New |
|---|---|---|
| kernel (host: `boot.kernelPackages` = linuxPackages_latest) | 7.3.4 | 7.3.7 |
| linuxPackages (LTS) | 6.18.63 | 6.18.66 |
| postgresql_17 (pinned by `nix/overlays/security-fixes.nix`) | 17.12 | 17.12 (NO major change) |
| llama-cpp | 9190 | 9190 |
| qdrant | 1.17.1 | 1.17.1 |
| redis | 8.8.4 | 8.8.4 |
| systemd | 260.5 | 260.5 |
| python3 | 3.13.18 | 3.13.18 |
| openssh | 10.6p2 | 10.6p2 |
| sops | 3.13.3 | 3.13.3 |

Running kernel on the host today: 7.3.6 (`uname -r`). Switching activates 7.3.7 after reboot.

## Release-note findings

- nixpkgs nixos-26.05 is a stable branch: 947 commits, almost all `[Backport release-26.05]`. Subject lines read from the compare API
  (https://github.com/NixOS/nixpkgs/compare/f68407657ad2...02c2b5b48355). No renamed/removed options touching our modules found.
  Relevant: kernel point releases (linux_7_3 7.3.4 -> 7.3.7, linux_6_18 -> 6.18.66), linux-firmware 20261019 -> 20261124,
  podman 5.8.9 -> 5.8.11, nvidia production 595.x bumps (not used), CVE patches (gdm, libressl, flatcc, shapelib, gleam).
  No postgresql/redis/qdrant/llama-cpp/systemd changes in subject lines; the nix eval above confirms same versions.
- home-manager release-26.05: 3 commits (nixpkgs flake bump, two CI action bumps). No module changes.
  https://github.com/nix-community/home-manager/compare/5643e73425b8...8427ce843886
- sops-nix: refactor splitting the NixOS backend out of `modules/sops/common.nix`, new Finix module. `sops-nix.nixosModules.sops`
  still evaluates for every host (eval below). https://github.com/Mic92/sops-nix/compare/7c637afdccdf...d797e27c9d03
- disko: nixfmt reformat, bcachefs test fix, flake input updates; its own nixpkgs pin moved 2026-06-08 -> 2026-11-29.
  That pin move broke our install-VM checks (see Adaptation). https://github.com/nix-community/disko/compare/1dd30c29c88d...b4b178f363e2
- nixos-hardware: raspberry-pi, apple/t2, spacemit changes only. Our module is `lenovo-thinkpad-p14s-amd-gen2`, untouched.
  https://github.com/NixOS/nixos-hardware/compare/33475966110d...274a52685923
- nixified-ai: automated comfyui npins updates only. https://github.com/nixified-ai/flake/compare/d65d4b026b18...0f8828c13521

## Adaptation (flake.nix)

Regression found by the CI per-output eval: `checks.x86_64-linux.aqos-install-vm-disko-luks` (and plain, same code path) failed with
`error: infinite recursion encountered` (while evaluating `testScriptString`, `makeTest parameters`) after the refresh; it evaluated
fine with the old lock (drv `fvx036...`). Root cause: `inputs.disko.lib.testLib` is built from disko's own nixpkgs pin, whose NixOS test
driver (`nixos/lib/testing/driver.nix`, newer pin) was mixed with our nixos-26.05 `pkgs`. Fix at the producer: build disko's lib on OUR
nixpkgs (`import (inputs.disko + "/lib") { lib, makeTest, eval-config, qemu-common }` from `nixpkgs`), mirroring disko's own flake.nix:25-30.
After the fix the drv evaluates (`xkm60530...-vm-test-run-disko-aqos-install-vm-luks.drv`).

## Validation (CI's exact commands from .github/workflows/test.yml "Flake show/check" and nix-build.yml)

Per-output eval, one nix process per output, `NIXPKGS_ALLOW_UNFREE=1`, `max-jobs=1 cores=2`, `--offline`:

1. Run 1 (before the adaptation): `nix flake show` OK; all 12 `nixosConfigurations.*.config.system.build.toplevel.drvPath` OK; both
   `homeConfigurations` OK; `checks...aqos-install-vm-disko-plain` OK; `checks...aqos-install-vm-disko-luks` FAILED (above).
   Log tail: `error: infinite recursion encountered`.
2. Baseline: same eval against the old lock: `/nix/store/fvx036li2gvv9r6x03jk9qa0zq7vs0nc-vm-test-run-disko-aqos-install-vm-luks.drv`.
3. Run 2 (after the adaptation, all of checks, packages, devShells for x86_64-linux): final line `EVAL2-OK`.
   Run 1 covered nixosConfigurations and homeConfigurations on the same lock; flake.nix change only touches `checks`.
4. `nixos-rebuild dry-build --flake .#hyperd-ai-dev` exit 0: `these 145 derivations will be built`, `these 195 paths will be fetched
   (347.8 MiB download, 842.5 MiB unpacked)`; includes `linux-7.3.7-modules`, `initrd-linux-7.3.7`,
   `nixos-system-hyperd-26.05.20261202.02c2b5b`. Only the profile-eval warning `services.crowdsec.localConfig.acquisitions` (pre-existing).
5. `nix eval ...hyperd-ai-dev.config.boot.kernelPackages.kernel.version` -> `7.3.7`; `services.postgresql.package.version` -> `17.12`.

Not run: CI's `nix flake check --all-systems --no-build` (nix-build.yml) and the full system build; the per-output evals above are the
documented lighter-weight equivalent in test.yml and the dry-build passed.

## Other update lanes

- `scripts/maintenance/aq-update-tiers check` (frontier tier): kernel row `linuxPackages_latest 7.3.7 -> 7.3.7` current. Candidates exist
  (claude-code, codex, gemini-cli, opencode 1.19.3 -> 2.4.1, rustc/cargo 1.95 -> 1.99, go, vscodium, zed, etc.).
- `scripts/maintenance/aq-pin-watch check` / `apply --dry-run`: `updates_applied: 0, signoff_needed: 1`.

## Holds (not included, with reason)

- Frontier-tier promotions (aq-update-tiers): promoted one per run by design into `fast-lane-manifest.nix` with their own build/test gate and
  include major bumps (opencode 2.x, rustc 1.99, go 1.27); they are a separate lane from the flake lock.
- nix pkg pins needing source/cargo hash recomputation and per-package release notes: lean-ctx 3.12.6 -> 3.12.11 (patch; it is also the tool
  serving the agents, so it is not swapped mid-session), maigret 0.6.6 -> 0.6.7 (patch), herdr ef4c23f -> e8d7d97, models-dev d893237 -> 5482a2a,
  mosaic (unpinned branch), pi-coding-agent 0.55.3 -> 1.8.0 (major). `aq-pin-watch apply` has no deterministic path for these (applied 0).
- Intake candidates: github-mcp-readonly 0.20.2 -> 2.3.0 (major), osv-scanner 2.2.4 -> 2.7.1, trivy 0.66.0 -> 0.77.0 (minor, need sign-off).
- Not run: the nixpkgs-unstable commit range was not read; it only feeds the fast-lane overlay (stable-vs-unstable eval above resolves).
