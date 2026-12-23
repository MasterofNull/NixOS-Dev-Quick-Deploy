# Removal-parity matrices + version SSOT (2026-12-17)

Owner rule: a package is removed or replaced only when the incoming one reaches FULL parity, as shipped or through our customization. Where warranted, upstream contributions are proposed, not pushed.

## 1. lean-ctx: ours (nix/pkgs/lean-ctx.nix 3.12.6) -> numtide llm-agents.nix (3.12.20+, sha 9a7d0a88)
| Aspect | Ours | llm-agents | Parity |
|---|---|---|---|
| Build | buildRustPackage, sourceRoot rust, doCheck=false, no version check | cargoRoot rust, cmake, explicit *_SYS_USE_PKG_CONFIG / OPENSSL_NO_VENDOR / JEMALLOC_OVERRIDE / AWS_LC_SYS_SYSTEM_DIR, versionCheckHook | Exceeds |
| System libs | openssl, aws-lc, jemalloc, sqlite, zstd | same set via pkg-config env | Equal |
| Module wiring (shellSecurity option, activation script, MCP merge into ~/.claude.json, hooks in nix/home/base.nix) | module-level | unaffected; swap only the derivation (`pkgs.llm-agents.lean-ctx`) | Kept |
| Release notes 3.12.14-3.12.22 | Read. No breaking changes. 3.12.15 restricts sqlite3/psql/mysql in the shell allowlist (check our DB scripts that run via ctx_shell). 3.12.22 makes hybrid semantic search the default. | | Action: verify DB scripts |
| Gap | 3.12.7-3.12.12 CHANGELOG not read yet | | Must read before the swap |
Verdict: SWAP once the CHANGELOG gap has been read.

## 2. opencode: ours (nix/pkgs/by-name/opencode 1.19.6, built from source with bun) -> llm-agents (2.5.1, prebuilt binary)
| Aspect | Ours | llm-agents | Parity |
|---|---|---|---|
| Provenance | fromSource | binaryNativeCode (wrapBuddy) | REGRESSION: supply-chain tradeoff, record it |
| PATH wrap | ripgrep | fzf + ripgrep, --inherit-argv0 | Exceeds |
| schema.json | installed | absent | Not needed: rg finds no consumer |
| Shell completions | bash/zsh | absent | Restore with an overrideAttrs postInstall; optional upstream PR (propose only) |
| Install check | disabled (bun undici bug) | versionCheckHook | Exceeds |
| Config coupling | jq merge of .mcp into ~/.config/opencode/opencode.json (nix/home/base.nix:2104-2116); switchboard remote-opencode uses OPENCODE_MODEL | No schema, mcp or OPENCODE_MODEL change found from 1.19.6 to 2.5.1 | Kept |
| Release notes | v2.4.0: Copilot stops reading GITHUB_TOKEN; generate_image rename. v2.4.5: mcp_resilience flag removed. v2.2.0: GitHub Action removed. | | Unread ranges: 2.0.1-2.1.x, 2.2.3-5, 2.3.1-2, 2.4.1-3 |
Verdict: SWAP with the completions override, after reading the unread ranges.

## 3. Omarchy menus/monitoring -> COSMIC (NetworkManager stack)
| Omarchy feature | Omarchy tool | Our equivalent | Status |
|---|---|---|---|
| Wifi menu | impala (iwd-only) | nmtui + COSMIC network applet | Parity via nmtui |
| Bluetooth | bluetui | bluetui | Add |
| Audio | wiremix | wiremix | Add |
| CPU/system | btop | btop (already installed) | Covered |
| GPU | none | amdgpu_top 0.11.5, nvtop | Exceeds |
| Network traffic | none | bandwhich (cap_net_raw via security.wrappers), sniffnet, trippy | Exceeds |
| Live panel stats | waybar glyphs | cosmic-ext-applet-minimon | Add |
| Restart hardware (pipewire, wifi, bt, trackpad) | Update menu | fuzzel --dmenu admin menu -> restart pipewire/wireplumber (user units), NetworkManager, bluetooth (pkexec) | Build |
| Firmware | fwupd | services.fwupd | Add or verify enabled |
| DNS | menu | resolvectl entries in the admin menu | Build |
| FIDO2 / fingerprint | Security menu | fprintd / FIDO2 enroll entries, only if the hardware is present | Build, gated |
| Notify time/battery/weather | notify-send binds | same, via COSMIC custom shortcuts | Build |
| Units/journal | none | systemctl-tui, journal entry in the menu | Exceeds |
| Menu structure | omarchy-menu | fuzzel menu: Admin / Dev / Monitor / System | Build |
| Super+Ctrl+T/A/B/W shortcuts | Hyprland binds | COSMIC custom shortcuts (cosmic-manager pilot) | Build |
Rule: claim "covered by COSMIC applets" only with proof.

## 4. Version SSOT (owner question 2026-12-17)
Current spread:
- flake.lock. Renovate covers the flake.nix inputs and refreshes the lock on the 1st and 15th.
- Kernel: selectedKernelPackages in nix/modules/core/base.nix:273 and custom-kernel.nix:423.
- nix/pins/llama-cpp.json, updated only by a manual script.
- 13 hand-written pins in nix/pkgs/* with no updater.
- Overrides in nix/overlays/security-fixes.nix.
- VSIX pins in nix/home/base.nix:204-245.
- config/tool-pins.json.

No workflow runs flake update or nix-update.

Design:
1. flake.lock holds the inputs and the kernel; the kernel is chosen by one option.
2. nvfetcher.toml generates _sources/generated.nix for every other pin.
3. llm-agents.nix supplies the agent CLIs, subject to the parity gate.
4. A weekly CI updater PR runs a toplevel build and posts an nvd diff.
5. A tier0 staleness check WARNs in pre-commit and is HARD in maintenance.

## 5. Developer-config bundle adds (16-config survey)
- ADD: nh (bundles nom), zoxide, nix-index-database + comma, treefmt-nix (replaces the slow per-file pre-commit loop), wl-clipboard, typos.
- Opt-in only: usbguard.
- Skip as redundant: alternate terminals/shells, compositor-specific tools, stylix, git-hooks.nix (tier0 is the gate).
- Owner decision needed: atuin, yazi, podman/distrobox, uv.
