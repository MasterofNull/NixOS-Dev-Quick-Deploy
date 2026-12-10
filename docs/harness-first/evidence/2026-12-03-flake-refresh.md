# Flake refresh before rebuild (2026-12-03)

Slice: `nix flake update` of all inputs, release notes read, our Nix adapted in the same change.
Refreshed twice: 2026-12-03 (first lock, PR #937 as opened) and again 2026-12-10 after merging origin/main 704f91bdd
(the first lock was a week old). The tables below describe the 2026-12-10 lock; moves are measured against origin/main's lock. Dates are the `lastModified` of each locked rev.

## Objective

Refresh `flake.lock` (all inputs) before the next host rebuild, read the upstream notes for every moved input over the full range
(removed/renamed options, default changes, migrations), adapt our Nix in the same change, and show the refreshed lock still evaluates
for the host, the install-VM checks and the other flake outputs. No rebuild or switch is part of this slice.

## Workflow/Session IDs

- Implementer: `Simurg@claude/sonnet#aa34667` (Claude Sonnet 5.5, bounded implementer subagent). Dispatching orchestrator: the main conversation.
- Branch `chore/flake-refresh-20261203` (PR #937). Local working branch `pr937-fix` in worktree `.claude/worktrees/pr937`, based on origin/chore/flake-refresh-20261203, then merged origin/main (704f91bdd).
- The 2026-12-03 evidence below was written by an earlier session of the same PR; this refresh section set was added on 2026-12-10.
- No `aq-session-start`/`aq-hints` run was captured for the refresh itself; no workflow run id exists for it.

## Delegation Decision

Bounded mechanical slice (lock refresh, eval, notes review) executed by a Sonnet-tier implementer under Rule 17 (cheapest correct lane); the orchestrator
did not self-implement. Local Qwen was not used: it cannot reach GitHub release/compare APIs or run `nix flake update`/`nix eval` against the
full flake within its capability envelope, so this slice stayed on a remote Claude lane. Review by a different lane is requested at landing (`aq-land`).

## Input table (moved inputs, origin/main lock to 2026-12-10 lock)

| Input | origin/main rev (date) | New rev (date) | Commits |
|---|---|---|---|
| nixpkgs (nixos-26.05) | f68407657ad2 (2026-11-16) | 1a679097240b (2026-12-09) | 947 to 02c2b5b48355 (2026-12-02), then 230 more |
| nixpkgs-unstable | 04906337b6d5 (2026-11-17) | f13cc2263db2 (2026-12-06) | thousands (only fast-lane packages reviewed, see below) |
| home-manager (release-26.05) | 5643e73425b8 (2026-11-17) | 8427ce843886 (2026-11-30) | 3 |
| disko | 1dd30c29c88d (2026-11-10) | e1bafa5eb173 (2026-12-10) | 6 to b4b178f363e2, then 4 more |
| disko/nixpkgs | 8c3cede7ddc2 (2026-06-08) | 9215894a320d (2026-12-08) | n/a |
| nixos-hardware | 33475966110d (2026-11-18) | 0837393fc236 (2026-12-10) | 15 to 274a52685923, then 26 more |
| nixos-hardware/nixpkgs | b1b875982b17 (2026-09-16) | f13cc2263db2 (2026-12-06) | n/a |
| sops-nix | 7c637afdccdf (2026-11-16) | c60841d57ffe (2026-12-05) | 5 to d797e27c9d03, then 2 more |
| nixified-ai (+enable-container-tests) | d65d4b026b18 (2026-11-19) | 58489d37a323 (2026-12-09) | 30 to 0f8828c13521, then 18 more |

Unchanged (already current): crane, flake-compat, flake-parts, hercules-ci-effects, impermanence, lanzaboote, nixos-rocm, pre-commit, rust-overlay, treefmt-nix, home-manager_2 and the other nested nixpkgs/flake-parts inputs.

## Package versions that matter (nix eval, origin/main lock vs nixos-26.05 1a679097240b)

| Package | origin/main lock | 2026-12-10 lock |
|---|---|---|
| kernel (host: `boot.kernelPackages` = linuxPackages_latest) | 7.3.4 | 7.3.8 |
| linuxPackages (LTS) | 6.18.63 | 6.18.67 |
| postgresql_17 (pinned by `nix/overlays/security-fixes.nix`) | 17.12 | 17.12 (NO major change) |
| llama-cpp | 9190 | 9190 |
| qdrant | 1.17.1 | 1.17.1 |
| redis | 8.8.4 | 8.8.4 |
| systemd | 260.5 | 260.5 |
| python3 | 3.13.18 | 3.13.18 |
| openssh | 10.6p2 | 10.6p2 |
| sops | 3.13.3 | 3.13.3 |

Running kernel on the host today: 7.3.4 (`uname -r`). Switching activates 7.3.8 after reboot.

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

- 2026-12-10 range (second refresh), full commit lists read via the GitHub compare API:
  - nixpkgs 26.05 02c2b5b48355..1a679097240b (230 commits, release-26.05 backports): kernels linux_7_3 7.3.7 -> 7.3.8, linux_6_18 -> 6.18.67, linux_6_12/6_6/6_1 point
    releases; `linux_5_10`/`linux_5_15` removed (we use neither: host is linux_latest 7.3, the LTS lane is 6.18); `nixos/nginx` now prefers P-384 over X25519 and P-256
    (we do not enable nginx in the host profile); dhcpcd security patches; browser point releases; hugo, mastodon, tor, luanti bumps. No postgresql/redis/qdrant/llama-cpp/systemd/openssh changes (nix eval above agrees).
  - disko b4b178f363e2..e1bafa5eb173: 4 commits, automated flake-input updates only. The install-VM adaptation in flake.nix (disko testLib rebuilt on our nixpkgs) still evaluates.
  - sops-nix d797e27c9d03..c60841d57ffe: 2 commits, documentation only (SSH recipients, post-quantum age).
  - nixos-hardware 274a52685923..0837393fc236: 26 commits: new Acer Predator Helios 300 profile, helios4 kernel 5.15 -> 6.18, tests-only dependabot bumps. Our module (`lenovo-thinkpad-p14s-amd-gen2`) is untouched.
  - nixified-ai 0f8828c13521..58489d37a323: 18 commits, automated comfyui package updates only.
  - home-manager: unchanged since the first refresh (8427ce843886).
  - grafana 13.3.1 -> 13.3.2 (nixpkgs-unstable fast-lane): upstream v13.3.2 release notes list two CVE fixes (CVE-2026-107561, CVE-2026-88960) and provisioning fixes; no config or schema change. nmap 7.991 -> 7.993 (point release). antigravity-ide stays 2.9.0 (already reviewed below).

## Fast-lane packages (nix/overlays/fast-lane-manifest.nix: active + leaf) under old vs new nixpkgs-unstable

`NIXPKGS_ALLOW_UNFREE=1 nix eval --offline --impure --json --expr 'let p = (builtins.getFlake "github:NixOS/nixpkgs/<rev>").legacyPackages.x86_64-linux; in { grafana = p.grafana.version; ... antigravity-ide = p.antigravity-ide.version; }'`
for rev 04906337b6d5 (old) and c555305170f8 (new):

| Package (list) | Old | New |
|---|---|---|
| grafana (active) | 13.3.1 | 13.3.1 |
| nmap (active) | 7.991 | 7.991 |
| xdg-desktop-portal (active) | 1.22.1 | 1.22.1 |
| antigravity -> antigravity-ide (active, renamed) | 2.6.0 | 2.9.0 (MOVED) |
| ffmpeg (leaf) | 9.0.2 | 9.0.2 |
| perl (leaf) | 5.42.3 | 5.42.3 |
| pipewire (leaf) | 1.6.11 | 1.6.11 |

Only antigravity-ide moved. nixpkgs delta for it: `pkgs/by-name/an/antigravity-ide/information.json` only (versions, URLs, hashes; package.nix identical at both revs;
commits 2.6.0->2.7.0 1cc870adb, 2.7.0->2.9.0 a59561d9b). Upstream changelog (https://antigravity.google/docs/changelog?tab=ide) read for 2.7.0, 2.8.0, 2.9.0: UI/shortcut/sign-in/proxy
features and fixes (keybinding scheme selector, voice dictation, background update checks, startup timeout 30s->60s, Explorer attach action). No removed/renamed
flags, settings, CLI binary or data migrations. The binary rename (antigravity -> antigravity-ide) predates both revs and is already handled by fast-lane.nix. No config change needed.

## Adaptation (flake.nix)

Regression found by the CI per-output eval: `checks.x86_64-linux.aqos-install-vm-disko-luks` failed with
`error: infinite recursion encountered` (while evaluating `testScriptString`, `makeTest parameters`) after the refresh; it evaluated
fine with the old lock (drv `fvx036...`). Only LUKS failed; `aqos-install-vm-disko-plain` evaluated OK before the fix (Validation run 1).
Reproduce (CI form, test.yml:229): `NIXPKGS_ALLOW_UNFREE=1 nix eval --offline --raw '.#checks.x86_64-linux."aqos-install-vm-disko-luks".drvPath'`
on the refreshed lock without the flake.nix change -> `error: infinite recursion encountered`. Root cause: `inputs.disko.lib.testLib` is built from disko's own nixpkgs pin, whose NixOS test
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
4. `nixos-rebuild dry-build --flake .#hyperd-ai-dev` exit 0 (git flake ref; this ref EXCLUDES the gitignored `nix/hosts/hyperd/deploy-options.local.nix`
   that flake.nix:274 imports, so it is NOT evidence for the live configuration): `these 145 derivations will be built`, `these 195 paths will be fetched
   (347.8 MiB download, 842.5 MiB unpacked)`; includes `linux-7.3.7-modules`, `initrd-linux-7.3.7`, `nixos-system-hyperd-26.05.20261202.02c2b5b`.
   Only the profile-eval warning `services.crowdsec.localConfig.acquisitions` (pre-existing).
4b. Live-overrides build (`path:` ref, as nixos-quick-deploy.sh:60 `FLAKE_REF="path:${REPO_ROOT}"` does): attempted
   `nix build --dry-run --no-link --offline --no-write-lock-file --reference-lock-file <worktree>/flake.lock "path:<primary checkout>#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel"`
   (nixos-rebuild has no --reference-lock-file). It FAILED before evaluation, at input fetch:
   `error: file '<primary checkout>/.agents/tmp/aqc-test-0re3k991/tmpkin9x206/deep/er/agent.sock' has an unsupported type`
   (a leftover unix socket from an aqc test in the untracked, non-gitignored-for-path: tree). NOT yet validated with live overrides; owner/orchestrator must
   remove or archive that socket (or build from a clean copy) and rerun the command above. Note `scripts/maintenance/aq-deploy-current` itself builds from
   `git+file://<repo>?rev=<HEAD>` (line ~89), which also excludes ignored files; only nrs / nixos-quick-deploy use `path:`.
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
- Not run: a full read of the nixpkgs-unstable commit range (10982 commits); reviewed per fast-lane package instead (next section).

## Upstream changes reviewed

- nixpkgs nixos-26.05: 947 + 230 commit subject lines (compare API), kernel 7.3.8 / 6.18.67, removed linux_5_10/5_15, nginx TLS group preference, dhcpcd security patches. No option removed or renamed that our modules use.
- nixpkgs-unstable: fast-lane packages only (grafana 13.3.2 release notes, nmap, antigravity-ide 2.7.0/2.8.0/2.9.0 changelog); the other fast-lane and leaf packages evaluate to unchanged versions.
- home-manager release-26.05 (3 commits), sops-nix (7 commits across both refreshes), disko (10 across both), nixos-hardware (41 across both), nixified-ai (48 across both): commit lists read; none touches an option, module or flag we consume.
- Not reviewed: the full nixpkgs-unstable commit range; reviewed per fast-lane package instead. No upstream source diff was read for nixified-ai (automated npins updates).

## Commands Executed

- `git merge origin/main` in the pr937 worktree (clean, no conflicts); `nix flake update` (log shows each input old -> new rev).
- `gh api repos/<owner>/<repo>/compare/<old>...<new>` for disko, sops-nix, nixos-hardware, nixified-ai, nixpkgs; `gh release view v13.3.2 --repo grafana/grafana`.
- `nix-instantiate --eval --strict --json` of a version table against nixpkgs 1a679097240b and f13cc2263db2.
- Per-output eval, one `nix eval --raw .#<output>` per output with `NIXPKGS_ALLOW_UNFREE=1`:
  `nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath`, `checks.x86_64-linux."aqos-install-vm-disko-plain".drvPath`,
  `checks.x86_64-linux."aqos-install-vm-disko-luks".drvPath`, `...config.boot.kernelPackages.kernel.version`, `...config.services.postgresql.package.version`,
  plus a sweep over every `nixosConfigurations`, `homeConfigurations` and `checks` attribute listed by `nix flake show --json`.
- No `nixos-rebuild`, `nix build`, switch or reboot.

## Validation Evidence

- hyperd-ai-dev toplevel: `/nix/store/s3355nk722wch7r0b1yiqhx4gprd0vsr-nixos-system-hyperd-26.05.20261209.1a67909.drv`.
- `aqos-install-vm-disko-plain`: `/nix/store/97jq4plb08rj46cp8d0xi9jkxp195iqm-vm-test-run-disko-aqos-install-vm-plain.drv`; `aqos-install-vm-disko-luks`:
  `/nix/store/23p99611y8r0ddglkr9vr3dff0zzydv3-vm-test-run-disko-aqos-install-vm-luks.drv` (the flake.nix disko testLib adaptation from the first refresh still evaluates, no infinite recursion).
- Kernel 7.3.8, postgresql 17.12.
- Sweep: 14 of 15 outputs evaluated; the one reported failure was a bogus `homeConfigurations.type` attribute my sweep script derived from the `flake show` JSON (not a real output), not an evaluation failure.
- `flake.nix` needed no change from the second refresh.
- Not run: `nix flake check --all-systems --no-build` and a system build/dry-build on the new lock; the per-output evals are the documented lighter-weight equivalent. The live-overrides build (`path:` ref, includes the gitignored deploy-options.local.nix) is still unvalidated, as in item 4b below; the owner or orchestrator must run it before the rebuild.

## Rollback Plan

Revert the PR (restores the previous `flake.lock` and flake.nix); nothing was activated, so no host rollback is needed. After a later rebuild, boot the previous generation
(systemd-boot menu or `nixos-rebuild switch --rollback`) to return to the prior kernel and package set.

## Residual Risk

- A full build of the new closure was not run here; build failures that evaluation does not reveal remain possible (the 2026-12-03 dry-build covered an older lock).
- Kernel 7.3.8 and grafana 13.3.2 take effect only after rebuild/reboot; neither was exercised.
- The live host config (with the gitignored overrides) has not been evaluated on this lock.
- The nixpkgs-unstable range was reviewed only for fast-lane packages.

## Hint Feedback

No aq-hints query was made for this refresh and no hint was consumed, so there is no hint feedback to record. Friction noted: the first lock's tier0 python gate fails on merge commits because of main's baseline debt (fixed in slice `fix/python-gate-main-debt`).
