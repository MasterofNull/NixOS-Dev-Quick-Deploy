# Evidence: Slice A Unified Opinionated `ai-dev` Base, Gaming/Perf Defaults & Seed-Once Themes

## Objective
Enable gaming and performance defaults (`mySystem.roles.gaming.enable`, `programs.gamemode.enable`, Steam, gamescope, mangohud, 32-bit Vulkan) by default in `nix/modules/profiles/ai-dev.nix`, remove the duplicate Flatpak `com.valvesoftware.Steam` entry from `nix/data/flatpak-profiles.nix`, and convert COSMIC wallpaper/theme and VSCodium theme activation in `nix/home/base.nix` to a seed-once non-clobbering pattern (`~/.config/aqos-theme-seeded`, `~/.config/aqos-vscodium-theme-seeded`).

## Workflow/Session IDs
- Orchestrator session: `a7345a84-2cb5-4834-86c0-27122d02df9d`
- Implementer delegation: `claude-20261223-112600-goqkag`
- Branch: `feat/ai-dev-unified-opinionated-base`

## Delegation Decision
- Implemented by Claude (`claude-20261223-112600-goqkag`, `--force-budget`) in isolated worktree; folded into `live-test-all`, switched live on `hyperd` (both NixOS + Home Manager), and verified end-to-end before PR creation.
- Independent review routed to Gemini (`delegate-to-gemini --role reviewer --mode plan`) per Rule 18.

## Commands Executed
- `nix-instantiate --parse nix/modules/profiles/ai-dev.nix nix/home/base.nix nix/data/flatpak-profiles.nix`
- `nix eval --raw .#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath`
- `nix eval --raw .#homeConfigurations.hyperd-hyperd.activationPackage.drvPath`
- Live switch on `hyperd`: `sudo nixos-rebuild switch` + `home-manager switch`
- `which gamemoderun gamescope steam mangohud` & `ls -la ~/.config/aqos-theme-seeded ~/.config/aqos-vscodium-theme-seeded`
- `python3 scripts/testing/aq-live-oracle`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- Live switch succeeded with 0 failed units; `gamemoderun`, `gamescope`, `steam`, and `mangohud` all active on `PATH`.
- Both `~/.config/aqos-theme-seeded` and `~/.config/aqos-vscodium-theme-seeded` created on activation; subsequent rebuilds preserve user theme/wallpaper edits.
- `aq-live-oracle`: 9/9 PASS; `test-aqos-mysystem-fieldset`, `test-aqos-golden-profile`, and `test-desktop-cosmic-greeter-config` all pass.

## Rollback Plan
Revert this PR commit and re-run `sudo nixos-rebuild switch` + `home-manager switch`.

## Residual Risk
Low: `flake.nix` retains `gaming` and `minimal` profile definitions for CI workflow/baseline compatibility until those CI references are updated in a follow-up.

## Hint Feedback
Seed-once sentinels cleanly separate initial curated polish from ongoing user appearance ownership across upgrades.
