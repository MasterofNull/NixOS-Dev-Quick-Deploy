{
  lib,
  config,
  pkgs,
  ...
}: let
  cfg = config.mySystem.roles.agenticToolchain;

  # ---------------------------------------------------------------------------
  # ST-1 (.agents/plans/factory-shared-toolchain/DESIGN.md) — the shared
  # agentic dev toolchain SSOT. Pinned to this flake's nixpkgs (flake.lock);
  # reference-shared via the Nix store (one path, N projects, no vendoring).
  #
  # BASELINE — tools the agentic dev team needs on every project regardless
  # of domain. Seeded conservatively from the owner-reported gap (2026-09-19):
  # deployed projects (e.g. native-plant) lack Playwright/browser-testing
  # tooling — `playwright install` fails offline and NixOS can't run the
  # dynamically-linked, non-Nix browser binaries it tries to download.
  #
  # Deliberately NOT duplicated here (already system-wide — see SSOTs below,
  # checked before writing this list):
  #   - jq, ripgrep, git, curl  -> nix/modules/core/base.nix basePackageNames
  #     (unconditional, every profile)
  #   - fd, bottom (modern htop), procs (modern ps) -> nix/data/profile-
  #     system-packages.nix ai-dev profile list (already on PATH for the
  #     ai-dev profile, which is also where this role is surfaced)
  #   - nodejs, go, rustc, cargo, ruby, neovim -> base.nix basePackageNames
  # ---------------------------------------------------------------------------
  baselinePackages = with pkgs; [
    # Playwright driver + pre-fetched browser binaries (Chromium/Firefox/
    # WebKit). Mirrors the already-working flake.nix devShells.mobile-web /
    # devShells.qa-auto convention and nix/home/base.nix's
    # PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD pattern, but exposes it via
    # environment.systemPackages so ANY agent shell on the host reaches it —
    # not only this repo's own home-manager user session. A project's own
    # playwright npm/pip package still ships with the project; only the heavy
    # browser binaries are shared.
    playwright-driver
    # Playwright MCP server, launched only via scripts/ai/mcp-playwright-sandboxed
    # (tool filter + AppArmor). Built against the same nixpkgs playwright as
    # playwright-driver.browsers, so a flake.lock bump moves server and browser
    # revision together (npx @playwright/mcp drifted to a mismatched chromium).
    playwright-mcp

    # Terminal multi-window/observability CLI an operator needs on every
    # agent/operator shell (owner-reported gap 2026-09-24: tmux was only
    # reachable via `aq-tool tmux` live/on-demand — this makes it durably
    # present instead).
    tmux # multi-window/multi-pane terminal session multiplexer

    # Kept tight to the reported gap: `bottom` (htop-equivalent) and `procs`
    # (ps-equivalent) are already on PATH via the ai-dev profile (see the
    # "Deliberately NOT duplicated" note above), so htop itself is skipped.
    # procps is added only for `watch` — the one common operator/observability
    # command genuinely missing from both SSOTs above.
    procps # `watch`, plus `ps`/`top`/`free`/`pgrep`/`pkill`

    # psmisc provides classic process inspection and termination utilities:
    # `pstree`, `fuser`, `killall`. Essential for agent process-tree inspection
    # and deterministic subprocess management.
    psmisc # `pstree`, `fuser`, `killall`

    # Security scanners agents and MCP servers call by name. MCP clients launch
    # `semgrep mcp` only through scripts/ai/mcp-semgrep-filtered (runtime tool
    # allowlist); the binary version follows flake.lock;
    # gitleaks backs the documented secret-scan tooling (backlog
    # archive-secret-scan-tooling-is-not-runnable-as-documented).
    semgrep
    gitleaks
  ];

  # OPT-IN — heavier/specialized sets a project selects explicitly via
  # mySystem.roles.agenticToolchain.profiles. Never force-installed. Add new
  # profiles through the governed contribute-back flow (ST-4:
  # capability-intake + flake-review), not ad hoc.
  toolchainProfiles = {
    # Rust dev tooling beyond the bare compiler (cargo/rustc are already
    # system-wide via base.nix basePackageNames — not repeated here):
    # linting, formatting, LSP. Mirrors flake.nix devShells.rust minus the
    # already-system-wide duplicates.
    rust = with pkgs; [
      clippy
      rustfmt
      rust-analyzer
    ];

    # Polyglot Tier 1 (resident on PATH; docs/agent-guides/49-POLYGLOT-TOOLCHAIN.md).
    # PATH is the one surface every lane (Claude, Codex, Gemini, opencode)
    # reaches, so LSPs/formatters/linters for common languages live here.
    # An idle LSP costs only disk. Tier 2 = flake devShells polyglot-<lang>,
    # Tier 3 = aq-tool (scripts/ai/aq-tool CURATED_TOOLS). Python/C/C++/Nix/
    # shell-lint tooling (basedpyright, ruff, nil, clangd, shellcheck) is
    # already system-wide elsewhere and not repeated.
    polyglot = with pkgs; [
      gopls # Go LSP
      delve # Go debugger
      typescript-language-server # TS/JS LSP
      biome # JS/TS/JSON lint+format
      prettier # web/markdown/yaml formatter
      bash-language-server
      shfmt
      taplo # TOML LSP + formatter
      marksman # Markdown LSP
      yaml-language-server
      vscode-langservers-extracted # html/css/json/eslint LSPs
      hadolint # Dockerfile linter
      pyright # pyright-langserver, required by the Claude pyright-lsp plugin
    ];
  };

  # Polyglot Tier 3: PATH names for rare-language servers, resolved live from the
  # pinned nixpkgs by aq-tool (streams stdio, preserves caller cwd). Selected with
  # the `polyglot` profile. Name -> nixpkgs attr.
  tier3Shims = {
    zls = "zls";
    haskell-language-server-wrapper = "haskell-language-server";
    ocamllsp = "ocamlPackages.ocaml-lsp";
    elixir-ls = "elixir-ls";
    sourcekit-lsp = "sourcekit-lsp";
    dart = "dart";
    solc = "solc";
  };
  aqTool = "${config.mySystem.mcpServers.repoPath}/scripts/ai/aq-tool";
  tier3ShimPackages = lib.mapAttrsToList (bin: attr:
    pkgs.writeShellScriptBin bin ''exec "${aqTool}" ${attr} "$@"'')
  tier3Shims;

  knownProfileNames = builtins.attrNames toolchainProfiles;

  selectedProfilePackages =
    lib.concatMap (name: toolchainProfiles.${name}) cfg.profiles;
in {
  # ---------------------------------------------------------------------------
  # Shared Agentic Dev Toolchain (ST-1)
  #
  # DEFAULT OFF. Activated when: mySystem.roles.agenticToolchain.enable = true
  #
  # When enabled (owner sets the flag + reruns nixos-rebuild), the baseline
  # toolchain lands on every agent shell's PATH via environment.systemPackages
  # — no per-project vendoring, no restart beyond the one rebuild. Until the
  # owner flips this flag, this module changes nothing about the running
  # system: no packages added, no env vars set, no PATH changes.
  #
  # See .agents/plans/factory-shared-toolchain/DESIGN.md for the two-speed
  # model this module implements the "durable / pinned / fleet-wide" half of
  # — live/on-demand tool reach (aq-tool, ST-2) is a separately implemented
  # runtime path, not part of this default-off module.
  # ---------------------------------------------------------------------------
  options.mySystem.roles.agenticToolchain = {
    enable = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        DEFAULT OFF. When true, adds the baseline shared agentic dev toolchain
        (currently: Playwright driver + pre-fetched browsers, plus tmux and
        procps for terminal multi-window and observability) to every agent
        shell's PATH via environment.systemPackages, pinned to this flake's
        nixpkgs (flake.lock) and reference-shared via the Nix store — never
        vendored per project.

        Enabling this requires the owner to set this to true and run
        `nixos-rebuild switch` (or `build` to preview) — it is inert until
        then. See .agents/plans/factory-shared-toolchain/DESIGN.md (ST-1).
      '';
    };

    profiles = lib.mkOption {
      type = lib.types.listOf (lib.types.enum knownProfileNames);
      default = [];
      description = ''
        Opt-in, named toolchain profiles layered on top of the baseline when
        mySystem.roles.agenticToolchain.enable = true. Never force-installed —
        a project selects only what it needs. Ignored entirely when enable =
        false. Available profiles: ${toString knownProfileNames}.
      '';
    };
  };

  config = lib.mkIf cfg.enable {
    environment.systemPackages =
      baselinePackages
      ++ selectedProfilePackages
      ++ lib.optionals (builtins.elem "polyglot" cfg.profiles) tier3ShimPackages;

    environment.sessionVariables = {
      # Same convention as nix/home/base.nix: point any project's own
      # Playwright bindings at the Nix-store browsers instead of letting them
      # try (and fail, on NixOS) to download their own.
      PLAYWRIGHT_BROWSERS_PATH = "${pkgs.playwright-driver.browsers}";
      PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD = "1";
    };
  };
}
