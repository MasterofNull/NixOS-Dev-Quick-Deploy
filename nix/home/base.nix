{
  lib,
  pkgs,
  config,
  osConfig ? {},
  ...
}:
# ---------------------------------------------------------------------------
# Home Manager base module — applies to every user on every host.
#
# Provides:
#   - Shell: zsh with history, completion, aliases, and Powerlevel10k prompt
#   - Core dev tools: git, ripgrep, fd, jq, btop, nix utilities
#   - XDG user directories
#   - Direnv: automatic .envrc / nix develop shell loading
#   - SSH client defaults
#   - VSCodium: declarative extensions, settings, wrapper, Continue.dev config
#
# Shared Home Manager overlays live in nix/home/*.nix.
# Per-host customisation goes in nix/hosts/<host>/home.nix.
# ---------------------------------------------------------------------------
let
  systemConfig =
    if lib.hasAttrByPath ["mySystem"] osConfig
    then osConfig
    else config;
  repoPath = lib.attrByPath ["mySystem" "mcpServers" "repoPath"] "${config.home.homeDirectory}/Documents/NixOS-Dev-Quick-Deploy" systemConfig;
  sharedSkillsDir = "${repoPath}/.agent/skills";
  # Codex CLI default model: openai.balanced tier of the version SSOT (no literal id here).
  codexDefaultModel = (builtins.fromJSON (builtins.readFile ../../config/model-coordinator.json)).tiers.openai.balanced;
  # SSOT: mySystem.aiStack.mcpTimeoutScale (options.nix); read by mcp-bridge-hybrid.py.
  mcpTimeoutScale = toString (lib.attrByPath ["mySystem" "aiStack" "mcpTimeoutScale"] 1 systemConfig);
  defaultPortRegistry = {
    llamaCpp = 8080;
    embedding = 8081;
    mcpAidb = 8002;
    mcpHybrid = 8003;
    mcpRalph = 8004;
    switchboard = 8085;
    aiderWrapper = 8090;
    anthropicProxy = 8120;
    dashboard = 8889;
    postgres = 5432;
  };
  aqTopbarTrayPython = pkgs.python3.withPackages (ps: [ps.pygobject3]);
  ourosQuickshellTelemetry = pkgs.runCommand "ouros-quickshell-telemetry" {} ''
    install -Dm755 ${../../scripts/system/ouros-quickshell-telemetry} $out/bin/ouros-quickshell-telemetry
    substituteInPlace $out/bin/ouros-quickshell-telemetry \
      --replace-fail "#!/usr/bin/env python3" "#!${pkgs.python3}/bin/python3"
  '';
  ourosNotificationTap = pkgs.runCommand "ouros-notification-tap" {} ''
    install -Dm755 ${../../scripts/system/ouros-notification-tap} $out/bin/ouros-notification-tap
    substituteInPlace $out/bin/ouros-notification-tap \
      --replace-fail "#!/usr/bin/env python3" "#!${pkgs.python3}/bin/python3"
  '';
  aqTopbarTrayTypelibPath = lib.makeSearchPath "lib/girepository-1.0" [
    pkgs.gtk3.out
    pkgs.libayatana-appindicator.out
    pkgs.glib.out
    pkgs.pango.out
    pkgs.gdk-pixbuf.out
    pkgs.atk.out
    pkgs.harfbuzz.out
    pkgs.gobject-introspection.out
    pkgs.libdbusmenu-gtk3.out
  ];
  portRegistry = lib.attrByPath ["mySystem" "ports"] defaultPortRegistry systemConfig;
  getRegistryPort = portName:
    lib.attrByPath [portName]
    (throw "Missing centralized port registry entry: mySystem.ports.${portName}")
    portRegistry;
  aiSwitchboardPort = lib.attrByPath ["mySystem" "aiStack" "switchboard" "port"] (getRegistryPort "switchboard") systemConfig;
  aiLlamaModel = lib.attrByPath ["mySystem" "aiStack" "llamaCpp" "model"] "local-model" systemConfig;
  aiLlamaCtxSize = lib.attrByPath ["mySystem" "aiStack" "llamaCpp" "ctxSize"] 16384 systemConfig;
  aiHybridPort = lib.attrByPath ["mySystem" "mcpServers" "hybridPort"] (getRegistryPort "mcpHybrid") systemConfig;
  aiAidbPort = lib.attrByPath ["mySystem" "mcpServers" "aidbPort"] (getRegistryPort "mcpAidb") systemConfig;
  aiPostgresPort = lib.attrByPath ["mySystem" "ports" "postgres"] (getRegistryPort "postgres") systemConfig;
  # ---- MCP SSOT projection ------------------------------------------------
  # config/agent-mcp-catalog.json lists every server and the lanes it reaches;
  # each lane's config below is a projection of it (no hand-written copies).
  # Ports, URLs and key-file paths stay here (options.nix SSOT), never in JSON.
  mcpCatalog = builtins.fromJSON (builtins.readFile ../../config/agent-mcp-catalog.json);
  mcpExpandRepo = lib.replaceStrings ["{repo}"] [repoPath];
  mcpHybridEnv = {
    HYBRID_URL = "http://127.0.0.1:${toString aiHybridPort}";
    AIDB_URL = "http://127.0.0.1:${toString aiAidbPort}";
    HYBRID_API_KEY_FILE = "/run/secrets/hybrid_coordinator_api_key";
    AIDB_API_KEY_FILE = "/run/secrets/aidb_api_key";
    AQ_MCP_TIMEOUT_SCALE = mcpTimeoutScale;
  };
  mcpServerSpec = s:
    if s ? url
    then {inherit (s) url;}
    else {
      command = mcpExpandRepo s.command;
      args = map mcpExpandRepo s.args;
      env = (lib.optionalAttrs ((s.nix_env or "") == "hybrid") mcpHybridEnv) // (s.env or {});
    };
  # Servers a lane receives from nix (lanes whose entry another tool owns are skipped).
  mcpLaneServers = lane:
    lib.mapAttrs (_: mcpServerSpec) (lib.filterAttrs
      (_: s: builtins.elem lane s.lanes && !(builtins.elem lane (s.externally_managed_lanes or [])))
      mcpCatalog.servers);
  mcpDropEmptyEnv = v:
    if (v.env or {}) == {}
    then removeAttrs v ["env"]
    else v;
  mcpClaude = lib.mapAttrs (_: v:
    if v ? url
    then {
      type = "http";
      inherit (v) url;
    }
    else {type = "stdio";} // v) (mcpLaneServers "claude");
  mcpCodex =
    lib.mapAttrs
    (n: v: mcpDropEmptyEnv v // {default_tools_approval_mode = mcpCatalog.servers.${n}.codex_approval or "prompt";})
    (mcpLaneServers "codex");
  mcpGemini = lib.mapAttrs (_: mcpDropEmptyEnv) (mcpLaneServers "gemini");
  mcpOpencode =
    lib.mapAttrs
    (_: v:
      if v ? url
      then {
        type = "remote";
        inherit (v) url;
        enabled = true;
      }
      else
        ({
            type = "local";
            command = [v.command] ++ v.args;
            enabled = true;
          }
          // lib.optionalAttrs ((v.env or {}) != {}) {environment = v.env;}))
    (mcpLaneServers "opencode");
  # Generic ~/.mcp/config.json: the Claude-lane set.
  mcpGeneric = lib.mapAttrs (_: mcpDropEmptyEnv) (mcpLaneServers "claude");
  # jq defs for the exact legacy MCP entries (see legacy-mcp.jq); user-added servers are never matched.
  # The text is inlined into jq programs inside single-quoted shell strings, so an apostrophe would break activation.
  legacyMcpJq = let
    t = builtins.readFile ./legacy-mcp.jq;
  in
    assert lib.assertMsg (!(lib.hasInfix "'" t)) "legacy-mcp.jq must not contain a single quote (inlined into single-quoted shell)"; t;
  # Codex/Gemini tool-policy hook: "warn" prints the contract violation but does not
  # block until the payload shape is probed live on each CLI; flip to "enforce" afterwards.
  agentBashPolicyMode = "warn";
  switchboardProfiles = lib.attrByPath ["mySystem" "aiStack" "switchboard" "profiles"] {} systemConfig;
  continueLocalProfile = lib.attrByPath ["continue-local"] {} switchboardProfiles;
  localAgentProfile = lib.attrByPath ["local-agent"] {} switchboardProfiles;
  defaultSwitchboardProfile = lib.attrByPath ["default"] {} switchboardProfiles;
  continueContextLength =
    lib.attrByPath ["advertisedContextWindow"]
    (lib.attrByPath ["advertisedContextWindow"] aiLlamaCtxSize defaultSwitchboardProfile)
    continueLocalProfile;
  # Keep interactive editor replies decoupled from switchboard's compact
  # agent-profile defaults. Agent-to-agent budgets still live in workflow
  # sessions and switchboard profile metadata.
  continueChatMaxTokens =
    if continueContextLength > 4096
    then 4096
    else continueContextLength;
  continueTabMaxTokens = lib.min 96 (lib.max 32 continueChatMaxTokens);
  localAgentContextLength = let
    advertised = lib.attrByPath ["advertisedContextWindow"] aiLlamaCtxSize localAgentProfile;
    bounded = lib.attrByPath ["maxInputTokens"] null localAgentProfile;
  in
    if bounded != null
    then lib.min advertised bounded
    else advertised;
  localAgentChatMaxTokens =
    lib.attrByPath ["maxOutputTokens"] 1024 localAgentProfile;
  continueRemoteContextLength = 16000;
  continueRemoteMaxTokens = 4096;
  aiOpenAIBaseUrl = "http://127.0.0.1:${toString aiSwitchboardPort}/v1";
  vscodeLinuxTarget =
    if pkgs.stdenv.hostPlatform.system == "x86_64-linux"
    then "linux-x64"
    else if pkgs.stdenv.hostPlatform.system == "aarch64-linux"
    then "linux-arm64"
    else throw "Unsupported VSCodium extension platform: ${pkgs.stdenv.hostPlatform.system}";
  openaiCodexHashByTarget = {
    linux-x64 = "sha256-nXWyNNI+L7g5lc6Fa3DZTWsrA8WLXCmfJLwUstNUvDw=";
    linux-arm64 = "sha256-fLw9PEn1vtQ4LRzNotjpt8Z9REocouMQSzaSrwBfZ1g=";
  };
  continueVsixHashByTarget = {
    linux-x64 = "sha256-8jvllwe1iCZnF+3UGppEOk2QKdyhVSFDxthfTLIIQYQ=";
    linux-arm64 = "sha256-LLtJiAyHAHWD39P5x2Czf/6YxLKX4v/idgSNvtBYfvw=";
  };
  # Continue uses the switchboard OpenAI-compatible proxy directly because the
  # hybrid coordinator's /v1 ingress is protected and returns 401 to editor
  # clients that only provide placeholder local keys.
  continueApiBase = aiOpenAIBaseUrl;
  # ~/.npm-global/bin is added so the Gemini CLI companion and Codex extensions
  # can find their respective CLIs (gemini, codex) when VSCodium is launched
  # from the desktop (where the shell profile may not have run yet).
  terminfoDir = "/run/current-system/sw/share/terminfo";
  claudeCodeStateDir = "${config.xdg.stateHome}/claude-code";
  claudeCodeTmpDir = "${claudeCodeStateDir}/tmp";
  vscodiumPathValue = "${config.home.homeDirectory}/.local/bin:${config.home.homeDirectory}/.npm-global/bin:${config.home.homeDirectory}/.nix-profile/bin:/run/current-system/sw/bin:\${env:PATH}";
  vscodiumAiEnv = [
    {
      name = "PATH";
      value = vscodiumPathValue;
    }
    {
      name = "OPENAI_BASE_URL";
      value = aiOpenAIBaseUrl;
    }
    {
      name = "TERMINFO";
      value = terminfoDir;
    }
    {
      name = "TERMINFO_DIRS";
      value = terminfoDir;
    }
    {
      name = "OPENAI_API_BASE";
      value = aiOpenAIBaseUrl;
    }
    {
      name = "OPENAI_API_KEY";
      value = "dummy";
    }
    {
      name = "HYBRID_COORDINATOR_URL";
      value = "http://127.0.0.1:${toString aiHybridPort}";
    }
    {
      name = "AIDB_URL";
      value = "http://127.0.0.1:${toString aiAidbPort}";
    }
    {
      name = "MCP_CONFIG_PATH";
      value = "${config.home.homeDirectory}/.mcp/config.json";
    }
    {
      name = "AI_AGENT_SKILLS_DIR";
      value = sharedSkillsDir;
    }
  ];

  # openai.chatgpt — "Codex: OpenAI's coding agent" — not in nixpkgs 25.11;
  # packaged inline from Open VSX so it installs declaratively.
  openaiCodex = pkgs.vscode-utils.buildVscodeExtension {
    pname = "openai-chatgpt";
    version = "0.5.80";
    vscodeExtPublisher = "openai";
    vscodeExtName = "chatgpt";
    vscodeExtUniqueId = "openai.chatgpt";
    vscodeExtVersion = "0.5.80";
    src = pkgs.fetchurl {
      url = "https://open-vsx.org/api/openai/chatgpt/${vscodeLinuxTarget}/0.5.80/file/openai.chatgpt-0.5.80@${vscodeLinuxTarget}.vsix";
      sha256 = openaiCodexHashByTarget.${vscodeLinuxTarget};
      # Name must end in .vsix: nixpkgs' unpack-vsix-setup-hook (post-2026-07 bump)
      # only unpacks *.vsix. (The pre-bump stdenv hook needed the opposite .zip rename.)
      name = "openai-chatgpt.vsix";
    };
  };

  # Continue CLI — declarative npm packaging
  continueCli = pkgs.callPackage ../pkgs/continue-cli.nix {};

  continueVersion = "1.3.38";
  continueMutableVsix = pkgs.fetchurl {
    url = "https://open-vsx.org/api/Continue/continue/${vscodeLinuxTarget}/${continueVersion}/file/Continue.continue-${continueVersion}@${vscodeLinuxTarget}.vsix";
    sha256 = continueVsixHashByTarget.${vscodeLinuxTarget};
    name = "Continue.continue-${continueVersion}-${vscodeLinuxTarget}.vsix";
  };

  cyberpunkThemeArchive =
    # Name must end in .vsix: nixpkgs' unpack-vsix-setup-hook (post-2026-07 bump)
    # only unpacks *.vsix; a .zip name fails unpackPhase with "do not know how to unpack".
    pkgs.runCommand "max-ss.cyberpunk-1.2.14.vsix" {
      nativeBuildInputs = [pkgs.zip];
    } ''
      mkdir -p extension
      cp -R ${../../templates/vscode/max-ss.cyberpunk-1.2.14-universal}/. extension/
      ${pkgs.zip}/bin/zip -qr "$out" extension
    '';

  cyberpunkThemeExtension = pkgs.vscode-utils.buildVscodeExtension {
    pname = "max-ss-cyberpunk-theme";
    version = "1.2.14";
    vscodeExtPublisher = "max-SS";
    vscodeExtName = "Cyberpunk";
    vscodeExtUniqueId = "max-SS.Cyberpunk";
    vscodeExtVersion = "1.2.14";
    src = cyberpunkThemeArchive;
  };

  cosmicThemeDarkPalette = builtins.readFile (../../templates + "/Royal Wine-inner.ron");
  cosmicWallpaperPath = "${config.home.homeDirectory}/.local/share/wallpapers/current-desktop-background.png";

  # Declarative VSCodium settings managed by Home Manager.
  vscodiumSettings = {
    "editor.fontSize" = 14;
    "editor.tabSize" = 2;
    "editor.insertSpaces" = true;
    "editor.formatOnSave" = true;
    "editor.formatOnPaste" = false;
    "editor.minimap.enabled" = false;
    "editor.wordWrap" = "on";
    "editor.rulers" = [80 120];
    "editor.bracketPairColorization.enabled" = true;
    "editor.guides.bracketPairs" = "active";
    "editor.inlineSuggest.enabled" = true;
    "editor.suggestSelection" = "first";
    "files.trimTrailingWhitespace" = true;
    "files.insertFinalNewline" = true;
    "files.trimFinalNewlines" = true;
    "files.eol" = "\n";
    "files.autoSave" = "onFocusChange";
    "files.exclude" = {
      "**/.git" = true;
      "**/.DS_Store" = true;
      "**/node_modules" = true;
      "**/__pycache__" = true;
      "**/.mypy_cache" = true;
      "**/.ruff_cache" = true;
      "**/result" = true;
      "**/result-*" = true;
    };
    "terminal.integrated.defaultProfile.linux" = "zsh";
    "terminal.integrated.fontFamily" = "MesloLGS Nerd Font Mono";
    "terminal.integrated.fontSize" = 13;
    "terminal.integrated.scrollback" = 10000;
    "workbench.colorTheme" = "Activate SCARLET protocol (beta)";
    "workbench.preferredDarkColorTheme" = "Activate SCARLET protocol (beta)";
    "window.autoDetectColorScheme" = false;
    "workbench.iconTheme" = "vs-seti";
    "workbench.startupEditor" = "none";
    "workbench.editor.enablePreview" = false;
    "nix.enableLanguageServer" = true;
    "nix.serverPath" = "nil";
    "nix.serverSettings".nil.formatting.command = ["alejandra"];
    "[nix]"."editor.defaultFormatter" = "jnoortheen.nix-ide";
    "python.defaultInterpreterPath" = "python3";
    "python.analysis.typeCheckingMode" = "basic";
    "[python]"."editor.defaultFormatter" = "ms-python.python";
    "go.useLanguageServer" = true;
    "go.toolsManagement.autoUpdate" = false;
    "[go]"."editor.formatOnSave" = true;
    "[go]"."editor.defaultFormatter" = "golang.go";
    "rust-analyzer.checkOnSave.command" = "clippy";
    "rust-analyzer.inlayHints.enable" = true;
    "[rust]"."editor.defaultFormatter" = "rust-lang.rust-analyzer";
    "[yaml]"."editor.defaultFormatter" = "redhat.vscode-yaml";
    "yaml.validate" = true;
    "continue.telemetryEnabled" = false;
    # Tab-autocomplete fires the LOCAL LLM on every keystroke, competing with the
    # agentic dev loop for the single APU inference slot. OFF so VSCodium can stay
    # open during dogfooding without stealing GPU from the local agent. (Also forced
    # off in the enforceCodexVscodeSettings jq below, or it gets re-enabled.)
    "continue.enableTabAutocomplete" = false;
    "continue.showInlineTip" = true;
    "cSpell.import" = [];
    "extensions.autoUpdate" = false;
    "extensions.autoCheckUpdates" = false;
    # Git auto-behaviors OFF: with autofetch + smart-commit + unconfirmed sync,
    # VSCodium's Source Control auto-stashes the working tree (the "WIP on main"
    # stashes) to complete a pull/sync — silently yanking the agent's in-progress
    # edits mid-slice. The agent owns the working tree during dogfooding; VSCodium
    # must never mutate/stash it autonomously. Manual git in a terminal still works.
    "git.enableSmartCommit" = false;
    "git.confirmSync" = false;
    "git.autofetch" = false;
    "git.autoStash" = false;
    "git.postCommitCommand" = "none";
    # Prevent VSCodium from injecting its own credential helper into
    # .git/config — the global gh auth credential helper is authoritative.
    "git.useIntegratedAskPass" = false;
    "git.terminalAuthentication" = false;
    "gitlens.telemetry.enabled" = false;
    "shellcheck.enable" = true;
    "shellcheck.executablePath" = "shellcheck";
    "git.path" = "${config.programs.git.package}/bin/git";
    # Native installer puts the binary at ~/.local/bin/claude.  Use the
    # absolute path so the extension works when VSCodium is launched from
    # the desktop launcher (PATH may not include ~/.local/bin there).
    # CLI paths are declarative; no npm-global compatibility wrappers.

    "claude-code.executablePath" = "${config.home.homeDirectory}/.local/bin/claude";
    # claudeProcessWrapper is intentionally omitted — setting it to the same
    # binary as executablePath causes the extension to call 'claude claude ...'
    # which crashes the extension host at startup.
    "claude-code.environmentVariables" = vscodiumAiEnv;
    "claude-code.autoStart" = false;
    "claudeCode.executablePath" = "${config.home.homeDirectory}/.local/bin/claude";
    "claudeCode.environmentVariables" = vscodiumAiEnv;
    "claudeCode.autoStart" = false;
    # openai.chatgpt (Codex) — the correct setting key is chatgpt.cliExecutable.
    # The extension has no environmentVariables setting; it relies on PATH.
    # ~/.npm-global/bin/codex is reachable via vscodiumPathValue above.
    # The stale codex.*/gpt-codex.*/etc. keys below are no-ops (not in the
    # extension schema) and will be pruned by the enforceCodexVscodeSettings
    # activation hook on rebuild.
    "chatgpt.cliExecutable" = "${config.home.homeDirectory}/.npm-global/bin/codex";
    "[javascript]"."editor.defaultFormatter" = "esbenp.prettier-vscode";
    "[typescript]"."editor.defaultFormatter" = "esbenp.prettier-vscode";
    "[json]"."editor.defaultFormatter" = "esbenp.prettier-vscode";
    "[jsonc]"."editor.defaultFormatter" = "esbenp.prettier-vscode";
    "[markdown]"."editor.defaultFormatter" = "yzhang.markdown-all-in-one";
    "telemetry.telemetryLevel" = "off";
    "redhat.telemetry.enabled" = false;
    "update.mode" = "none";
  };

  # Baseline JSON used to seed a writable settings.json on first activation.
  vscodiumSettingsJSON =
    pkgs.writeText "vscodium-settings-baseline.json"
    (builtins.toJSON vscodiumSettings);
  vscodiumArgvJSON =
    pkgs.writeText "vscodium-argv-baseline.json"
    (builtins.toJSON {
      # Mitigate Codium + Wayland + amdgpu freezes under memory pressure by
      # forcing software rendering for the Electron shell.
      "disable-hardware-acceleration" = true;
      # Force the editor onto XWayland on the Renoir/COSMIC workstation until
      # Electron-on-Wayland stops destabilizing the desktop session.
      "ozone-platform" = "x11";
    });
  vscodeMutableRuntimeExtensions = [
    # Qwen updates its writable runtime tree in-place and is not in nixpkgs.
    # Keep it opt-in (AQ_VSCODIUM_INSTALL_MARKETPLACE=1) so home-manager switch
    # never blocks or times out on network marketplace installs.
    "qwenlm.qwen-code-vscode-ide-companion"
  ];

  # Guard helper — silently skips an extension when its scope or name is
  # absent from pkgs.vscode-extensions (e.g. older or slimmer channels).
  vsExt = scope: name: let
    hasScopes = pkgs ? vscode-extensions;
    scopeSet =
      if hasScopes
      then pkgs.vscode-extensions
      else {};
    hasScope = hasScopes && builtins.hasAttr scope scopeSet;
    extSet =
      if hasScope
      then builtins.getAttr scope scopeSet
      else {};
    hasName = hasScope && builtins.hasAttr name extSet;
  in
    lib.optionals hasName [(builtins.getAttr name extSet)];

  # VSCodium wrapped with native-lib LD_LIBRARY_PATH so node_sqlite3.node
  # (used by Continue) can dlopen libstdc++.so.6 from the GCC runtime.
  # Extracted into let so the activation hook can reference the store path
  # directly (PATH is incomplete during nixos-rebuild switch activation).
  vscodiumWrapped =
    (pkgs.symlinkJoin {
      name = "vscodium-with-native-libs";
      paths = [pkgs.vscodium];
      nativeBuildInputs = [pkgs.makeWrapper];
      postBuild = ''
        wrapProgram $out/bin/codium \
          --prefix LD_LIBRARY_PATH : ${pkgs.lib.makeLibraryPath [pkgs.stdenv.cc.cc.lib]} \
          --unset NIXOS_OZONE_WL \
          --unset ELECTRON_OZONE_PLATFORM_HINT \
          --add-flags --ozone-platform=x11
      '';
    })
    // {
      inherit (pkgs.vscodium) version pname;
      meta = pkgs.vscodium.meta // {mainProgram = "codium";};
    };

  # Nix store paths for tools the code-nix wrapper needs on its PATH.
  # These packages are in home.packages below so they're always present.
  vsWrapperPath = lib.makeBinPath (with pkgs; [
    nil
    alejandra
    deadnix
    statix # Nix LSP + formatters
    shellcheck # Shell script linting
    python3 # Python runtime
    go # Go runtime
    rustc # Rust compiler
    cargo # Rust toolchain
    clippy # Rust lints used by rust-analyzer checkOnSave
    rustfmt # Rust formatter for editor/tooling integration
    nodejs # Node.js runtime (required by AI extension language servers)
  ]);
  # Claude Code LSP plugins (docs/agent-guides/49-POLYGLOT-TOOLCHAIN.md).
  # true only where the plugin's server binary is on PATH (Tier-1 resident or a
  # Tier-3 aq-tool shim); false = declared-off with the reason beside it.
  claudeEnabledPlugins = {
    "clangd-lsp@claude-plugins-official" = true; # clangd (cpp-dev role)
    "typescript-lsp@claude-plugins-official" = true; # typescript-language-server (Tier 1)
    "gopls-lsp@claude-plugins-official" = true; # gopls (Tier 1)
    "rust-analyzer-lsp@claude-plugins-official" = true; # rust-analyzer (rust profile)
    "pyright-lsp@claude-plugins-official" = true; # pyright-langserver (Tier 1 pyright)
    "swift-lsp@claude-plugins-official" = true; # sourcekit-lsp (Tier-3 aq-tool shim)
    "csharp-lsp@claude-plugins-official" = false; # csharp-ls only in devShell polyglot-dotnet
    "jdtls-lsp@claude-plugins-official" = false; # jdtls only in devShell polyglot-java
    "kotlin-lsp@claude-plugins-official" = false; # `kotlin-lsp` binary not in nixpkgs (kotlin-language-server is in polyglot-java)
    "lua-lsp@claude-plugins-official" = false; # lua-language-server only in devShell polyglot-lua
    "php-lsp@claude-plugins-official" = false; # needs intelephense (unfree, not shipped; polyglot-php has phpactor)
    "ruby-lsp@claude-plugins-official" = false; # needs `ruby-lsp`; devShell polyglot-ruby ships solargraph
  };
in {
  home.stateVersion = "25.11";
  programs.home-manager.enable = true;
  programs.aqHerdr.enable = lib.mkDefault true;

  # ---- XDG user directories -----------------------------------------------
  xdg = {
    enable = true;
    userDirs = {
      enable = true;
      createDirectories = true;
      setSessionVariables = false;
      desktop = "${config.home.homeDirectory}/Desktop";
      documents = "${config.home.homeDirectory}/Documents";
      download = "${config.home.homeDirectory}/Downloads";
      music = "${config.home.homeDirectory}/Music";
      pictures = "${config.home.homeDirectory}/Pictures";
      publicShare = "${config.home.homeDirectory}/Public";
      templates = "${config.home.homeDirectory}/Templates";
      videos = "${config.home.homeDirectory}/Videos";
    };
    # Declarative COSMIC Terminal font for proper Powerlevel10k glyph rendering.
    configFile."cosmic/com.system76.CosmicTerm/v1/font_name" = {
      text = "\"MesloLGS Nerd Font Mono\"";
      force = true;
    };
    configFile."cosmic/com.system76.CosmicTerm/v1/font_size" = {
      text = "13.0";
      force = true;
    };
    # COSMIC theme/wallpaper defaults are seed-once (home.activation.seedCosmicThemeOnce):
    # no forced configFile entries, so user changes survive every switch.
  };

  # Seed default COSMIC theme + wallpaper exactly once; sentinel keeps user changes forever.
  home.activation.seedCosmicThemeOnce = lib.hm.dag.entryAfter ["writeBoundary" "cleanupLegacyCosmicThemeOverrides"] ''
    sentinel="$HOME/.config/aqos-theme-seeded"
    if [ ! -e "$sentinel" ]; then
      seed() {
        target="$HOME/.config/cosmic/$1"
        if [ ! -e "$target" ]; then
          mkdir -p "$(dirname "$target")"
          cp "$2" "$target"
          chmod u+rw "$target" || true
        fi
      }
      seed com.system76.CosmicTheme.Dark/v1/palette ${pkgs.writeText "aqos-cosmic-palette" cosmicThemeDarkPalette}
      seed com.system76.CosmicTheme.Dark/v1/name ${pkgs.writeText "aqos-cosmic-name" ''"cosmic-dark"''}
      seed com.system76.CosmicTheme.Dark/v1/is_dark ${pkgs.writeText "aqos-cosmic-true" "true"}
      seed com.system76.CosmicTheme.Mode/v1/is_dark ${pkgs.writeText "aqos-cosmic-true" "true"}
      seed com.system76.CosmicBackground/v1/same-on-all ${pkgs.writeText "aqos-cosmic-true" "true"}
      seed com.system76.CosmicSettings.Wallpaper/v1/custom-images ${pkgs.writeText "aqos-cosmic-images" ''
      [
          "${cosmicWallpaperPath}",
      ]
    ''}
      seed com.system76.CosmicBackground/v1/all ${pkgs.writeText "aqos-cosmic-bg" ''
      (
          output: "all",
          source: Path("${cosmicWallpaperPath}"),
          filter_by_theme: true,
          rotation_frequency: 300,
          filter_method: Lanczos,
          scaling_mode: Zoom,
          sampling_method: Alphanumeric,
      )
    ''}
      mkdir -p "$HOME/.config" && : > "$sentinel"
      unset -f seed
    fi
    unset sentinel
  '';

  # Remove legacy per-key COSMIC theme overrides written by older revisions.
  # They can be type-incompatible with current COSMIC (causing theme parse errors).
  home.activation.cleanupLegacyCosmicThemeOverrides = lib.hm.dag.entryAfter ["writeBoundary"] ''
    theme_dir="$HOME/.config/cosmic/com.system76.CosmicTheme.Dark/v1"
    if [ -d "$theme_dir" ]; then
      rm -f \
        "$theme_dir"/active_hint \
        "$theme_dir"/gaps \
        "$theme_dir"/window_hint \
        "$theme_dir"/shade \
        "$theme_dir"/accent_text \
        "$theme_dir"/control_tint \
        "$theme_dir"/text_tint \
        "$theme_dir"/spacing \
        "$theme_dir"/corner_radii \
        "$theme_dir"/neutral_tint \
        "$theme_dir"/bg_color \
        "$theme_dir"/primary_container_bg \
        "$theme_dir"/secondary_container_bg \
        "$theme_dir"/accent \
        "$theme_dir"/success \
        "$theme_dir"/warning \
        "$theme_dir"/destructive
      rm -f "$theme_dir"/*.backup-* 2>/dev/null || true
    fi
    unset theme_dir
  '';

  # Launchers + seed-once COSMIC top-bar & dock dev customization (Slice D+E).
  # Guarded by sentinel files so later user tweaks are never overwritten.
  xdg.desktopEntries = {
    aq-command-center = {
      name = "Ouros AI Command Center";
      comment = "Local AI Stack Command Center Dashboard & Model Manager";
      exec = "xdg-open http://127.0.0.1:${toString (getRegistryPort "dashboard")}";
      icon = "ouros";
      terminal = false;
      categories = ["Development" "System" "Monitor"];
    };
    aq-agent-panel = {
      name = "Ouros Agents & Models HUD";
      comment = "Agent lanes, local model, health and host vitals";
      exec = "cosmic-term -e ${repoPath}/scripts/ai/aq-agent-panel";
      icon = "ouros";
      terminal = false;
      categories = ["System" "Monitor"];
    };
    aq-system-monitor = {
      name = "Ouros System Monitor";
      comment = "btop resource monitor";
      exec = "cosmic-term -e btop";
      icon = "ouros";
      terminal = false;
      categories = ["System" "Monitor"];
    };
    ouros-menu = {
      name = "Ouros";
      comment = "Ouros OS Menu (Update, Network, Bluetooth, Audio, Power Tools, System)";
      exec = "cosmic-term -e ouros-menu";
      icon = "ouros";
      terminal = false;
      categories = ["System"];
    };
  };

  # Seed Omarchy-parity COSMIC hotkeys once so users migrating between Omarchy
  # and Ouros share muscle memory; never overwrites user edits on future switches.
  home.activation.seedOurosHotkeysOnce = lib.hm.dag.entryAfter ["writeBoundary" "linkGeneration"] ''
        sentinel="$HOME/.config/ouros-hotkeys-seeded"
        custom_file="$HOME/.config/cosmic/com.system76.CosmicSettings.Shortcuts/v1/custom"
        if [ ! -e "$sentinel" ]; then
          mkdir -p "$(dirname "$custom_file")"
          if [ ! -f "$custom_file" ]; then
            cat > "$custom_file" <<'RON'
    {
        (modifiers: [Super], key: "k"): Spawn("cosmic-term -e ouros-keybindings"),
        (modifiers: [Super, Alt], key: "space"): Spawn("cosmic-term -e ouros-menu"),
        (modifiers: [Super, Alt], key: "n"): Spawn("ouros-net-hud"),
        (modifiers: [Super], key: "space"): System(Launcher),
        (modifiers: [Super], key: "Return"): System(Terminal),
        (modifiers: [Super, Shift], key: "Return"): System(WebBrowser),
        (modifiers: [Super, Shift], key: "f"): System(HomeFolder),
        (modifiers: [Super], key: "w"): Close,
        (modifiers: [Super], key: "f"): Fullscreen,
        (modifiers: [Super], key: "Escape"): Spawn("cosmic-term -e ouros-menu --system"),
        (modifiers: [Super, Ctrl], key: "t"): Spawn("cosmic-settings appearance"),
    }
    RON
          fi
          mkdir -p "$(dirname "$sentinel")"
          : > "$sentinel"
        fi
        unset sentinel custom_file
  '';

  home.activation.seedCosmicTopBarOnce = lib.hm.dag.entryAfter ["linkGeneration" "seedCosmicThemeOnce"] ''
        sentinel="$HOME/.config/ouros-waybar-panel-v1-seeded"
        if [ ! -e "$sentinel" ]; then
          # Remove the old stock COSMIC top Panel (keeping the bottom Dock intact)
          # so ouros-waybar is the single, crisp Omarchy-parity top HUD bar.
          panel_entries="$HOME/.config/cosmic/com.system76.CosmicPanel/v1/entries"
          mkdir -p "$(dirname "$panel_entries")"
          cat > "$panel_entries" <<'RON'
    [
        "Dock",
    ]
    RON
          mkdir -p "$(dirname "$sentinel")"
          : > "$sentinel"
        fi
        unset sentinel panel_entries
  '';

  xdg.configFile."quickshell/ouros/shell.qml" = {
    onChange = "${pkgs.systemd}/bin/systemctl --user try-restart ouros-quickshell.service || true";
    text = ''
      pragma ComponentBehavior: Bound
      import Quickshell
      import Quickshell.Io
      import QtQuick
      import QtQuick.Layouts

      ShellRoot {
        id: root

        readonly property string dashboardUrl: "http://127.0.0.1:${toString (getRegistryPort "dashboard")}"
        readonly property string activeDefenseUrl: "http://127.0.0.1:${toString (getRegistryPort "dashboard")}/#security"
        readonly property string telemetryBin: "${ourosQuickshellTelemetry}/bin/ouros-quickshell-telemetry"

        property var hudTheme: (root.telemetry && root.telemetry.theme) ? root.telemetry.theme : ({})
        property var hudCfg: (root.telemetry && root.telemetry.hud_config) ? root.telemetry.hud_config : ({})

        readonly property color colBg: root.hudTheme.bg || "#b8120004"
        readonly property color colPopupBg: root.hudTheme.popup_bg || "#eb120004"
        readonly property color colCard: root.hudTheme.card || "#ff22080f"
        readonly property color colCardHover: root.hudTheme.card_hover || "#ff382127"
        readonly property color colCardBorder: root.hudTheme.card_border || "#ff431522"
        readonly property color colCyan: root.hudTheme.accent || "#63d0df"
        readonly property color colCyanDim: root.hudTheme.accent_dim || "#5963d0df"
        readonly property color colCyanHover: root.hudTheme.accent_hover || "#2963d0df"
        readonly property color colCyanActive: root.hudTheme.accent_active || "#ff30343d"
        readonly property color colGold: root.hudTheme.gold || "#f6c967"
        readonly property color colEmerald: root.hudTheme.green || "#5edb8c"
        readonly property color colRose: root.hudTheme.red || "#ffa090"
        readonly property color colOrange: root.hudTheme.orange || "#ffa37d"
        readonly property color colText: root.hudTheme.text || "#f2e9ec"
        readonly property color colSubText: root.hudTheme.subtext || "#d6c6cc"
        readonly property color colMuted: root.hudTheme.muted || "#9d8a91"
        readonly property string hudFont: "JetBrainsMono Nerd Font"

        readonly property int barHeightCfg: (root.hudCfg.bar_height !== undefined && root.hudCfg.bar_height !== null) ? root.hudCfg.bar_height : 38
        readonly property int fontSizeCfg: (root.hudCfg.font_size !== undefined && root.hudCfg.font_size !== null) ? root.hudCfg.font_size : 14
        readonly property int pillRadiusCfg: (root.hudCfg.pill_radius !== undefined && root.hudCfg.pill_radius !== null) ? root.hudCfg.pill_radius : 8
        readonly property string barPositionCfg: root.hudCfg.position || "top"
        readonly property bool isFloatingCfg: root.hudCfg.floating === true
        readonly property string iconStyleCfg: root.hudCfg.icon_style || "nerd"

        property string activeMenu: ""
        property string settingsTab: "theme"
        property var anchorTarget: null
        property string actionStatus: ""
        property string pendingActionLabel: ""
        property string lastActionErr: ""
        property date currentTime: new Date()

        property var telemetry: ({
          theme: {
            source: "cosmic-auto",
            is_dark: true,
            opacity: 0.72,
            dock_opacity: 0.72,
            bg_hex: "#120004",
            bg: "#b8120004",
            popup_bg: "#eb120004",
            card: "#ff22080f",
            card_hover: "#ff382127",
            card_border: "#ff431522",
            accent: "#63d0df",
            accent_dim: "#5963d0df",
            accent_hover: "#2963d0df",
            accent_active: "#ff30343d",
            text: "#f2e9ec",
            subtext: "#d6c6cc",
            muted: "#9d8a91",
            green: "#5edb8c",
            red: "#ffa090",
            orange: "#ffa37d",
            gold: "#f6c967"
          },
          hud_config: {
            theme_mode: "cosmic",
            opacity: null,
            bar_height: 38,
            font_size: 14,
            pill_radius: 8,
            position: "top",
            floating: false,
            icon_style: "nerd",
            tide_station: "9414290",
            custom_colors: { bg: "#120004", card: "#22080f", accent: "#63d0df", text: "#f2e9ec" },
            modules: { brand: true, workspaces: true, apps: true, clock: true, weather: true, tides_moon: true, update: true, ai: true, dev: true, defense: true, notifications: true, hardware: true, network: true, bluetooth: true, audio: true, battery: true, power: true, settings: true },
            custom_buttons: []
          },
          weather: { text: "", tooltip: "Weather unavailable", class: "unavailable", hourly: [] },
          tides_moon: { moon: { icon: "🌕", name: "Loading", illumination_pct: 0, age_days: 0 }, tides: { station: "9414290", next: null, today: [], ok: false } },
          update: { available: false, behind: 0, head: "", origin: "", checked_at: "" },
          ai: { healthy: false, status: "down", model: "offline", rss_gib: 0, swap_gib: 0, total_rss_gib: 0, total_swap_gib: 0, instances: [] },
          defense: { tarpit_total: 0, tarpit_open: 0, trapped_seconds: 0, canary_trips: 0, crowdsec_bans: 0, crowdsec_active: false, alerts_pending: 0, alerts_top: [], pending_alerts: [], recent_events: [] },
          notifications: { unread: 0, total: 0, items: [], resolved_alerts: [], resolved_count: 0 },
          dev: { port_count: 0, ports: [], containers: 0 },
          hardware: { cpu_pct: 0, temp_c: null, ram_used_gib: 0, ram_total_gib: 0, ram_pct: 0, power_profile: "unknown", ac_online: true, has_battery: false, battery_pct: null, battery_status: "", brightness: { has_screen: false, screen_pct: 0, has_kbd: false, kbd_level: 0, kbd_max: 0 } },
          network: { iface: "none", type: "offline", ssid: "Disconnected", ip: "--", gateway: "--", dns_servers: [], current_dns: "--", dns_preset: "DHCP", dot_status: "unknown", tailscale: "off", tailscale_ip: "" },
          bluetooth: { has_adapter: false, powered: false, connected_count: 0, paired: [] },
          audio: { volume_pct: 0, muted: false, mic_volume_pct: 0, mic_muted: false, default_sink: "Unknown", sinks: [] }
        })

        function modEnabled(name) {
          var m = (root.hudCfg && root.hudCfg.modules) ? root.hudCfg.modules : {};
          return m[name] !== false;
        }

        function setHudKv(pairs, label) {
          var cmd = [root.telemetryBin];
          for (var i = 0; i < pairs.length; i++) {
            cmd.push("--set-kv");
            cmd.push(pairs[i]);
          }
          runAction(label || "HUD Settings", cmd);
        }

        function hasCustomButton(btnId) {
          var btns = (root.hudCfg && root.hudCfg.custom_buttons) ? root.hudCfg.custom_buttons : [];
          for (var i = 0; i < btns.length; i++) {
            if (btns[i].id === btnId) return true;
          }
          return false;
        }

        function toggleCustomButton(btnId, icon, label, cmdStr) {
          if (hasCustomButton(btnId)) {
            runAction("Remove " + label, [root.telemetryBin, "--remove-button", btnId]);
          } else {
            runAction("Add " + label, [root.telemetryBin, "--add-button", icon, label, cmdStr]);
          }
        }

        function refreshTelemetry() {
          if (!telemetryProc.running) {
            telemetryProc.running = true;
          }
        }

        function closeMenu() {
          dropdown.visible = false;
          root.activeMenu = "";
        }

        function toggleMenu(name, item) {
          if (dropdown.visible && root.activeMenu === name) {
            closeMenu();
            return;
          }
          root.actionStatus = "";
          root.activeMenu = name;
          root.anchorTarget = item;
          dropdown.anchor.item = item;
          dropdown.visible = true;
          keyFocus.forceActiveFocus();
          refreshTelemetry();
        }

        function launchDetached(cmd) {
          Quickshell.execDetached(cmd);
        }

        function runAction(label, cmd) {
          if (actionProc.running) {
            return;
          }
          root.pendingActionLabel = label;
          root.lastActionErr = "";
          root.actionStatus = "Running " + label + "...";
          actionProc.command = cmd;
          actionProc.running = true;
        }

        function adjustVolume(deltaStr) {
          runAction("Volume " + deltaStr, ["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", deltaStr]);
        }

        function toggleFocusProfile() {
          var current = root.telemetry.hardware ? root.telemetry.hardware.power_profile : "balanced";
          var next = (current === "performance") ? "balanced" : "performance";
          runAction("Profile: " + next, ["ouros-power", next]);
        }

        function brandLabel() {
          if (root.iconStyleCfg === "emoji") return "💠 OUROS";
          if (root.iconStyleCfg === "minimal") return "OUROS";
          return "◆ OUROS";
        }

        function workspacesLabel() {
          if (root.iconStyleCfg === "emoji") return "🗂 Workspaces";
          if (root.iconStyleCfg === "minimal") return "WS";
          return "󰨑  Workspaces";
        }

        function appsLabel() {
          if (root.iconStyleCfg === "emoji") return "🚀 Apps";
          if (root.iconStyleCfg === "minimal") return "APPS";
          return "󰀻  Applications";
        }

        function aiIcon() {
          if (root.iconStyleCfg === "emoji") return "🤖 AI";
          if (root.iconStyleCfg === "minimal") return "AI";
          return "󰚩 AI";
        }

        function defenseIcon() {
          if (root.iconStyleCfg === "emoji") return "🛡️";
          if (root.iconStyleCfg === "minimal") return "DEF";
          return "󰒃";
        }

        function devIcon() {
          if (root.iconStyleCfg === "emoji") return "🐳";
          if (root.iconStyleCfg === "minimal") return "DEV";
          return "󰡨";
        }

        function hwIcon() {
          if (root.iconStyleCfg === "emoji") return "🖥️";
          if (root.iconStyleCfg === "minimal") return "CPU";
          return "󰢮";
        }

        function focusIcon() {
          if (root.iconStyleCfg === "emoji") return "⚡";
          if (root.iconStyleCfg === "minimal") return "PWR";
          return "󰒲";
        }

        function settingsIcon() {
          if (root.iconStyleCfg === "emoji") return "⚙️";
          if (root.iconStyleCfg === "minimal") return "CFG";
          return "⚙";
        }

        function notificationsIcon() {
          if (root.iconStyleCfg === "emoji") return "🔔";
          if (root.iconStyleCfg === "minimal") return "MSG";
          return "󰂚";
        }

        function formatRelTime(tsSec) {
          if (!tsSec) return "";
          var nowSec = Math.floor(root.currentTime.getTime() / 1000);
          var diff = Math.max(0, nowSec - Number(tsSec));
          if (diff < 60) return "now";
          if (diff < 3600) return Math.floor(diff / 60) + "m";
          if (diff < 86400) return Math.floor(diff / 3600) + "h";
          return Math.floor(diff / 86400) + "d";
        }

        function notifSeverityColor(sev) {
          if (sev === "critical") return root.colRose;
          if (sev === "error") return root.colOrange;
          if (sev === "warning") return root.colGold;
          return root.colCyan;
        }

        function netIcon() {
          var n = root.telemetry.network || {};
          if (root.iconStyleCfg === "emoji") {
            if (n.type === "wifi") return "📶";
            if (n.type === "ethernet") return "🌐";
            return "❌";
          }
          if (root.iconStyleCfg === "minimal") {
            if (n.type === "wifi") return "WIFI";
            if (n.type === "ethernet") return "ETH";
            return "OFF";
          }
          if (n.type === "wifi") return "󰤨";
          if (n.type === "ethernet") return "󰀂";
          return "󰤮";
        }

        function btIcon() {
          var b = root.telemetry.bluetooth || {};
          if (root.iconStyleCfg === "emoji") {
            if (!b.has_adapter || !b.powered) return "⚪";
            if ((b.connected_count || 0) > 0) return "🔵 " + b.connected_count;
            return "🔹";
          }
          if (root.iconStyleCfg === "minimal") {
            if (!b.has_adapter || !b.powered) return "BT-";
            if ((b.connected_count || 0) > 0) return "BT:" + b.connected_count;
            return "BT";
          }
          if (!b.has_adapter || !b.powered) return "󰂲";
          if ((b.connected_count || 0) > 0) return "󰂱 " + b.connected_count;
          return "";
        }

        function audioIcon() {
          var a = root.telemetry.audio || {};
          if (root.iconStyleCfg === "emoji") {
            if (a.muted) return "🔇";
            var ev = a.volume_pct || 0;
            if (ev === 0) return "🔈";
            if (ev < 45) return "🔉";
            return "🔊";
          }
          if (root.iconStyleCfg === "minimal") {
            return a.muted ? "MUTE" : "VOL";
          }
          if (a.muted) return "";
          var v = a.volume_pct || 0;
          if (v === 0) return "";
          if (v < 45) return "";
          return "";
        }

        function batteryIcon() {
          if (!root.modEnabled("battery")) {
            if (root.iconStyleCfg === "emoji") return "⏻";
            if (root.iconStyleCfg === "minimal") return "SYS";
            return "⏻";
          }
          var h = root.telemetry.hardware || {};
          if (root.iconStyleCfg === "emoji") {
            if (!h.has_battery) return "🔌";
            var epct = h.battery_pct !== null && h.battery_pct !== undefined ? h.battery_pct : 100;
            return (h.battery_status === "Charging" ? "⚡ " : "🔋 ") + epct + "%";
          }
          if (root.iconStyleCfg === "minimal") {
            if (!h.has_battery) return "AC";
            var mpct = h.battery_pct !== null && h.battery_pct !== undefined ? h.battery_pct : 100;
            return (h.battery_status === "Charging" ? "CHG " : "BAT ") + mpct + "%";
          }
          if (!h.has_battery) return "";
          var pct = h.battery_pct !== null && h.battery_pct !== undefined ? h.battery_pct : 100;
          if (h.battery_status === "Charging") return "󰂅 " + pct + "%";
          if (pct <= 15) return "󰁺 " + pct + "%";
          if (pct <= 35) return "󰁼 " + pct + "%";
          if (pct <= 60) return "󰁾 " + pct + "%";
          if (pct <= 85) return "󰂀 " + pct + "%";
          return "󰁹 " + pct + "%";
        }

        Process {
          id: telemetryProc
          command: [root.telemetryBin]
          stdout: StdioCollector {
            onStreamFinished: {
              try {
                const parsed = JSON.parse(text);
                if (parsed && typeof parsed === "object") {
                  root.telemetry = parsed;
                }
              } catch (e) {
              }
            }
          }
        }

        Process {
          id: actionProc
          stderr: StdioCollector {
            onStreamFinished: {
              root.lastActionErr = text.trim();
            }
          }
          onExited: function(exitCode, exitStatus) {
            if (exitCode === 0) {
              root.actionStatus = "✓ " + root.pendingActionLabel;
            } else {
              var errLine = root.lastActionErr ? (" — " + root.lastActionErr.split("\n")[0].slice(0, 80)) : (" (exit " + exitCode + ")");
              root.actionStatus = "✕ " + root.pendingActionLabel + errLine;
            }
            root.refreshTelemetry();
          }
        }

        Timer {
          interval: 1000
          running: true
          repeat: true
          onTriggered: root.currentTime = new Date()
        }

        Timer {
          interval: 2500
          running: true
          repeat: true
          triggeredOnStart: true
          onTriggered: root.refreshTelemetry()
        }

        component HudPill: Rectangle {
          id: pill
          property string labelText: ""
          property color textColor: root.colCyan
          property bool active: false
          property bool boldText: false
          property int fontPx: root.fontSizeCfg
          property string extraText: ""
          property color extraColor: root.colEmerald
          signal clicked()
          signal rightClicked()
          signal wheelUp()
          signal wheelDown()

          implicitHeight: Math.max(22, root.barHeightCfg - 10)
          implicitWidth: pillRow.implicitWidth + 16
          radius: root.pillRadiusCfg
          color: active ? root.colCyanActive : (pillMouse.containsMouse ? root.colCyanHover : "transparent")
          border.width: active ? 1 : 0
          border.color: root.colCyan

          RowLayout {
            id: pillRow
            anchors.centerIn: parent
            spacing: 5
            Text {
              text: pill.labelText
              color: pill.textColor
              font.family: root.hudFont
              font.pixelSize: pill.fontPx
              font.bold: pill.boldText
            }
            Text {
              visible: pill.extraText !== ""
              text: pill.extraText
              color: pill.extraColor
              font.family: root.hudFont
              font.pixelSize: Math.max(10, pill.fontPx - 2)
              font.bold: true
            }
          }

          MouseArea {
            id: pillMouse
            anchors.fill: parent
            hoverEnabled: true
            acceptedButtons: Qt.LeftButton | Qt.RightButton
            onClicked: function(mouse) {
              if (mouse.button === Qt.RightButton) {
                pill.rightClicked();
              } else {
                pill.clicked();
              }
            }
            onWheel: function(wheel) {
              if (wheel.angleDelta.y > 0) {
                pill.wheelUp();
              } else if (wheel.angleDelta.y < 0) {
                pill.wheelDown();
              }
            }
          }
        }

        component ActionBtn: Rectangle {
          id: btn
          property string text: ""
          property bool active: false
          property bool danger: false
          property color accentColor: danger ? root.colRose : (active ? root.colCyan : root.colText)
          signal clicked()

          implicitHeight: 30
          implicitWidth: Math.max(76, btnLbl.implicitWidth + 18)
          radius: Math.min(10, root.pillRadiusCfg)
          color: active ? root.colCyanActive : (btnMouse.containsMouse ? (danger ? "#ff3a1520" : root.colCardHover) : root.colCard)
          border.width: 1
          border.color: active ? root.colCyan : (btnMouse.containsMouse ? (danger ? root.colRose : root.colGold) : root.colCardBorder)

          Text {
            id: btnLbl
            anchors.centerIn: parent
            text: btn.text
            color: btnMouse.containsMouse && !btn.active ? (btn.danger ? root.colRose : root.colGold) : btn.accentColor
            font.family: root.hudFont
            font.pixelSize: 12
            font.bold: btn.active
            elide: Text.ElideRight
          }

          MouseArea {
            id: btnMouse
            anchors.fill: parent
            hoverEnabled: true
            onClicked: btn.clicked()
          }
        }

        component SwatchBtn: Rectangle {
          id: sw
          property color swatchColor: "#63d0df"
          property bool active: false
          signal clicked()

          implicitHeight: 28
          implicitWidth: 36
          radius: 6
          color: sw.swatchColor
          border.width: sw.active ? 2 : 1
          border.color: sw.active ? root.colText : (swMouse.containsMouse ? root.colGold : root.colCardBorder)

          MouseArea {
            id: swMouse
            anchors.fill: parent
            hoverEnabled: true
            onClicked: sw.clicked()
          }
        }

        component SectionHdr: Text {
          color: root.colGold
          font.family: root.hudFont
          font.pixelSize: 10
          font.bold: true
          font.letterSpacing: 1.2
          Layout.topMargin: 4
        }

        component MetricLine: RowLayout {
          property string label: ""
          property string value: ""
          property color valueColor: root.colText
          Layout.fillWidth: true
          spacing: 10
          Text {
            text: label + ":"
            color: root.colMuted
            font.family: root.hudFont
            font.pixelSize: 11
          }
          Item { Layout.fillWidth: true }
          Text {
            text: value
            color: valueColor
            font.family: root.hudFont
            font.pixelSize: 12
            font.bold: true
            elide: Text.ElideRight
            Layout.maximumWidth: 240
          }
        }

        PanelWindow {
          id: bar
          anchors {
            top: root.barPositionCfg !== "bottom"
            bottom: root.barPositionCfg === "bottom"
            left: true
            right: true
          }
          margins {
            top: root.isFloatingCfg ? 6 : 0
            bottom: root.isFloatingCfg ? 6 : 0
            left: root.isFloatingCfg ? 8 : 0
            right: root.isFloatingCfg ? 8 : 0
          }
          implicitHeight: root.barHeightCfg
          exclusiveZone: root.barHeightCfg + (root.isFloatingCfg ? 6 : 0)
          color: "transparent"

          Rectangle {
            anchors.fill: parent
            color: root.colBg
            radius: root.isFloatingCfg ? (root.pillRadiusCfg + 4) : 0
            border.width: root.isFloatingCfg ? 1 : 0
            border.color: root.colCyanDim

            Rectangle {
              visible: !root.isFloatingCfg
              anchors.left: parent.left
              anchors.right: parent.right
              anchors.bottom: root.barPositionCfg !== "bottom" ? parent.bottom : undefined
              anchors.top: root.barPositionCfg === "bottom" ? parent.top : undefined
              height: 1
              color: root.colCyanDim
            }

            // Left Wing
            RowLayout {
              anchors.left: parent.left
              anchors.leftMargin: 10
              anchors.verticalCenter: parent.verticalCenter
              spacing: 4

              HudPill {
                id: ourosPill
                visible: root.modEnabled("brand")
                labelText: root.brandLabel()
                textColor: root.colGold
                boldText: true
                active: root.activeMenu === "ouros"
                onClicked: root.toggleMenu("ouros", ourosPill)
                onRightClicked: root.launchDetached(["cosmic-term", "-e", "ouros-menu"])
              }

              HudPill {
                visible: root.modEnabled("workspaces")
                labelText: root.workspacesLabel()
                textColor: root.colSubText
                onClicked: root.launchDetached(["cosmic-workspaces"])
              }

              HudPill {
                visible: root.modEnabled("apps")
                labelText: root.appsLabel()
                textColor: root.colSubText
                onClicked: root.launchDetached(["cosmic-app-library"])
                onRightClicked: root.launchDetached(["cosmic-launcher"])
              }

              Repeater {
                model: (root.hudCfg && root.hudCfg.custom_buttons) ? root.hudCfg.custom_buttons : []
                delegate: HudPill {
                  required property var modelData
                  labelText: (modelData.icon ? (modelData.icon + " ") : "") + (modelData.label || "")
                  textColor: root.colCyan
                  onClicked: {
                    if (modelData.cmd && modelData.cmd.length > 0) {
                      root.launchDetached(modelData.cmd);
                    }
                  }
                }
              }
            }

            // Center Wing
            RowLayout {
              anchors.centerIn: parent
              spacing: 6

              HudPill {
                id: clockPill
                visible: root.modEnabled("clock")
                labelText: Qt.formatDateTime(root.currentTime, "dddd HH:mm")
                textColor: root.colText
                boldText: true
                active: root.activeMenu === "clock"
                onClicked: root.toggleMenu("clock", clockPill)
                onRightClicked: root.launchDetached(["ouros-weather-hud"])
              }

              HudPill {
                id: weatherPill
                visible: root.modEnabled("weather") && ((root.telemetry.weather && root.telemetry.weather.text) ? root.telemetry.weather.text !== "" : false)
                labelText: (root.telemetry.weather && root.telemetry.weather.text) ? root.telemetry.weather.text : ""
                textColor: root.colCyan
                boldText: true
                active: root.activeMenu === "weather"
                onClicked: root.toggleMenu("weather", weatherPill)
              }

              HudPill {
                id: tidesMoonPill
                visible: root.modEnabled("tides_moon")
                property var tmData: root.telemetry.tides_moon || ({})
                property var moonData: tidesMoonPill.tmData.moon || ({})
                property var tideData: tidesMoonPill.tmData.tides || ({})
                property var nextTide: tidesMoonPill.tideData.next || null
                labelText: (tidesMoonPill.moonData.icon || "🌕") + " " + (tidesMoonPill.moonData.illumination_pct !== undefined ? (tidesMoonPill.moonData.illumination_pct + "%") : "")
                extraText: tidesMoonPill.nextTide ? ((tidesMoonPill.nextTide.type === "High" ? "▲" : "▼") + tidesMoonPill.nextTide.time) : ""
                extraColor: tidesMoonPill.nextTide && tidesMoonPill.nextTide.type === "High" ? root.colCyan : root.colSubText
                textColor: root.colGold
                active: root.activeMenu === "tides_moon"
                onClicked: root.toggleMenu("tides_moon", tidesMoonPill)
              }

              HudPill {
                id: updatePill
                visible: root.modEnabled("update") && ((root.telemetry.update && root.telemetry.update.available) ? true : false)
                labelText: root.iconStyleCfg === "emoji" ? "🔄" : (root.iconStyleCfg === "minimal" ? "UPD" : "")
                extraText: (root.telemetry.update && root.telemetry.update.behind > 0) ? String(root.telemetry.update.behind) : ""
                extraColor: root.colGold
                textColor: root.colGold
                boldText: true
                onClicked: root.launchDetached(["cosmic-term", "-e", "ouros-update"])
              }
            }

            // Right Wing
            RowLayout {
              anchors.right: parent.right
              anchors.rightMargin: 10
              anchors.verticalCenter: parent.verticalCenter
              spacing: 3

              HudPill {
                id: aiPill
                visible: root.modEnabled("ai")
                property var aiData: root.telemetry.ai || ({})
                labelText: root.aiIcon()
                textColor: aiPill.aiData.healthy ? root.colCyan : root.colRose
                extraText: aiPill.aiData.healthy ? ((aiPill.aiData.total_swap_gib || 0) > 0.1 ? (aiPill.aiData.total_swap_gib + "G") : "OK") : "DOWN"
                extraColor: !aiPill.aiData.healthy ? root.colRose : ((aiPill.aiData.total_swap_gib || 0) > 2.0 ? root.colGold : root.colEmerald)
                active: root.activeMenu === "ai"
                onClicked: root.toggleMenu("ai", aiPill)
              }

              HudPill {
                id: defensePill
                visible: root.modEnabled("defense")
                property var defData: root.telemetry.defense || ({})
                property int alertsN: defensePill.defData.alerts_pending || 0
                property int tripsN: defensePill.defData.canary_trips || 0
                property int bansN: defensePill.defData.crowdsec_bans || 0
                labelText: root.defenseIcon()
                textColor: (defensePill.tripsN > 0 || defensePill.bansN > 0) ? root.colRose : (defensePill.alertsN > 0 ? root.colGold : root.colEmerald)
                extraText: defensePill.alertsN > 0 ? String(defensePill.alertsN) : "OK"
                extraColor: (defensePill.tripsN > 0 || defensePill.bansN > 0) ? root.colRose : (defensePill.alertsN > 0 ? root.colGold : root.colEmerald)
                active: root.activeMenu === "defense"
                onClicked: root.toggleMenu("defense", defensePill)
              }

              HudPill {
                id: devPill
                visible: root.modEnabled("dev")
                property var devData: root.telemetry.dev || ({})
                labelText: root.devIcon()
                textColor: root.colCyan
                extraText: String(devPill.devData.port_count || 0) + "·" + String(devPill.devData.containers || 0)
                extraColor: root.colSubText
                active: root.activeMenu === "dev"
                onClicked: root.toggleMenu("dev", devPill)
              }

              HudPill {
                id: hwPill
                visible: root.modEnabled("hardware")
                property var hwData: root.telemetry.hardware || ({})
                labelText: root.hwIcon()
                textColor: root.colCyan
                extraText: Math.round(hwPill.hwData.cpu_pct || 0) + "% " + (hwPill.hwData.temp_c !== null && hwPill.hwData.temp_c !== undefined ? (Math.round(hwPill.hwData.temp_c) + "°") : "")
                extraColor: (hwPill.hwData.temp_c || 0) >= 85 ? root.colRose : ((hwPill.hwData.temp_c || 0) >= 75 ? root.colGold : root.colSubText)
                active: root.activeMenu === "hw"
                onClicked: root.toggleMenu("hw", hwPill)
              }

              HudPill {
                id: focusPill
                visible: root.modEnabled("hardware")
                property bool isPerf: root.telemetry.hardware && root.telemetry.hardware.power_profile === "performance"
                labelText: root.focusIcon()
                textColor: focusPill.isPerf ? root.colGold : root.colCyan
                extraText: focusPill.isPerf ? "Perf" : "Focus"
                extraColor: focusPill.isPerf ? root.colGold : root.colMuted
                onClicked: root.toggleFocusProfile()
              }

              HudPill {
                id: btPill
                visible: root.modEnabled("bluetooth")
                labelText: root.btIcon()
                textColor: (root.telemetry.bluetooth && root.telemetry.bluetooth.powered) ? root.colCyan : root.colMuted
                active: root.activeMenu === "bluetooth"
                onClicked: root.toggleMenu("bluetooth", btPill)
                onRightClicked: root.launchDetached(["cosmic-settings", "bluetooth"])
              }

              HudPill {
                id: netPill
                visible: root.modEnabled("network")
                labelText: root.netIcon()
                textColor: (root.telemetry.network && root.telemetry.network.type !== "offline") ? root.colCyan : root.colRose
                active: root.activeMenu === "network"
                onClicked: root.toggleMenu("network", netPill)
                onRightClicked: root.launchDetached(["cosmic-term", "-e", "nmtui"])
              }

              HudPill {
                id: audioPill
                visible: root.modEnabled("audio")
                labelText: root.audioIcon()
                textColor: (root.telemetry.audio && root.telemetry.audio.muted) ? root.colMuted : root.colCyan
                extraText: String((root.telemetry.audio && root.telemetry.audio.volume_pct) || 0) + "%"
                extraColor: root.colSubText
                active: root.activeMenu === "audio"
                onClicked: root.toggleMenu("audio", audioPill)
                onRightClicked: root.runAction("Mute Toggle", ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"])
                onWheelUp: root.adjustVolume("5%+")
                onWheelDown: root.adjustVolume("5%-")
              }

              HudPill {
                id: powerPill
                visible: root.modEnabled("power") || root.modEnabled("battery")
                labelText: root.batteryIcon()
                textColor: {
                  var h = root.telemetry.hardware || {};
                  if (h.has_battery && h.battery_pct !== null && h.battery_pct <= 15) return root.colRose;
                  if (h.has_battery && h.battery_pct !== null && h.battery_pct <= 30) return root.colGold;
                  return root.colCyan;
                }
                active: root.activeMenu === "power"
                onClicked: root.toggleMenu("power", powerPill)
              }

              HudPill {
                id: notifPill
                visible: root.modEnabled("notifications")
                property var notifData: root.telemetry.notifications || ({})
                property int unreadN: notifPill.notifData.unread || 0
                labelText: root.notificationsIcon()
                textColor: notifPill.unreadN > 0 ? root.colGold : root.colSubText
                extraText: notifPill.unreadN > 0 ? String(notifPill.unreadN) : ""
                extraColor: root.colGold
                active: root.activeMenu === "notifications"
                onClicked: root.toggleMenu("notifications", notifPill)
              }

              HudPill {
                id: settingsPill
                visible: root.modEnabled("settings")
                labelText: root.settingsIcon()
                textColor: root.activeMenu === "settings" ? root.colGold : root.colSubText
                active: root.activeMenu === "settings"
                onClicked: root.toggleMenu("settings", settingsPill)
              }
            }
          }
        }

        PopupWindow {
          id: dropdown
          visible: false
          grabFocus: true
          color: "transparent"
          anchor.window: bar
          anchor.edges: root.barPositionCfg === "bottom" ? Edges.Top : Edges.Bottom
          anchor.gravity: root.barPositionCfg === "bottom" ? Edges.Top : Edges.Bottom
          anchor.adjustment: PopupAdjustment.Slide | PopupAdjustment.Flip
          anchor.margins.top: root.barPositionCfg === "bottom" ? 0 : 6
          anchor.margins.bottom: root.barPositionCfg === "bottom" ? 6 : 0
          implicitWidth: root.activeMenu === "settings" ? Math.max(460, contentCol.implicitWidth + 28) : Math.max(340, contentCol.implicitWidth + 28)
          implicitHeight: contentCol.implicitHeight + 28

          onClosed: {
            root.activeMenu = "";
          }

          FocusScope {
            id: keyFocus
            anchors.fill: parent
            focus: true
            Keys.onPressed: function(event) {
              if (event.key === Qt.Key_Escape) {
                root.closeMenu();
                event.accepted = true;
              }
            }

            Rectangle {
              anchors.fill: parent
              radius: 10
              color: root.colPopupBg
              border.width: 1
              border.color: root.colCyan

              ColumnLayout {
                id: contentCol
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 14
                spacing: 8

                // Dropdown Header
                RowLayout {
                  Layout.fillWidth: true
                  spacing: 8
                  Text {
                    text: {
                      if (root.activeMenu === "ouros") return "◆ OUROS COMMAND DRAWER";
                      if (root.activeMenu === "clock") return "󰥔 TIME · UTC · EPOCH";
                      if (root.activeMenu === "weather") return "󰖐 LIVE WEATHER";
                      if (root.activeMenu === "tides_moon") return "🌊 TIDES & MOONPHASE";
                      if (root.activeMenu === "ai") return "󰚩 LOCAL AI STACK";
                      if (root.activeMenu === "defense") return "󰒃 ACTIVE DEFENSE & ALERTS";
                      if (root.activeMenu === "dev") return "󰡨 DEV PORTS & CONTAINERS";
                      if (root.activeMenu === "hw") return "󰢮 HARDWARE TELEMETRY";
                      if (root.activeMenu === "bluetooth") return " BLUETOOTH ADAPTER";
                      if (root.activeMenu === "network") return "󰤨 NETWORK & DNS-OVER-TLS";
                      if (root.activeMenu === "audio") return " PIPEWIRE AUDIO";
                      if (root.activeMenu === "power") return "⏻ POWER & SESSION";
                      if (root.activeMenu === "notifications") return "󰂚 NOTIFICATIONS HISTORY";
                      if (root.activeMenu === "settings") return "⚙ OUROS HUD CUSTOMIZER";
                      return "◆ OUROS";
                    }
                    color: root.colGold
                    font.family: root.hudFont
                    font.pixelSize: 14
                    font.bold: true
                  }
                  Item { Layout.fillWidth: true }
                  ActionBtn {
                    text: "✕"
                    implicitWidth: 30
                    implicitHeight: 26
                    onClicked: root.closeMenu()
                  }
                }

                // 1. OUROS COMMAND DRAWER
                ColumnLayout {
                  visible: root.activeMenu === "ouros"
                  Layout.fillWidth: true
                  spacing: 8
                  Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: ourosInfoCol.implicitHeight + 16
                    radius: 8
                    color: root.colCard
                    border.width: 1
                    border.color: root.colCardBorder
                    ColumnLayout {
                      id: ourosInfoCol
                      anchors.fill: parent
                      anchors.margins: 10
                      spacing: 4
                      MetricLine { label: "AI Model"; value: (root.telemetry.ai && root.telemetry.ai.model) || "offline"; valueColor: root.colCyan }
                      MetricLine { label: "Network"; value: ((root.telemetry.network && root.telemetry.network.ssid) || "--") + " (" + ((root.telemetry.network && root.telemetry.network.dns_preset) || "--") + ")"; valueColor: root.colEmerald }
                      MetricLine { label: "Defense Alerts"; value: String((root.telemetry.defense && root.telemetry.defense.alerts_pending) || 0) + " pending"; valueColor: ((root.telemetry.defense && root.telemetry.defense.alerts_pending) || 0) > 0 ? root.colGold : root.colEmerald }
                    }
                  }
                  GridLayout {
                    Layout.fillWidth: true
                    columns: 2
                    columnSpacing: 6
                    rowSpacing: 6
                    ActionBtn { Layout.fillWidth: true; text: "Command Center :${toString (getRegistryPort "dashboard")}"; onClicked: { root.launchDetached(["xdg-open", root.dashboardUrl]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "Ouros Menu (TUI)"; onClicked: { root.launchDetached(["cosmic-term", "-e", "ouros-menu"]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "Update Ouros"; onClicked: { root.launchDetached(["cosmic-term", "-e", "ouros-update"]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "Keybindings"; onClicked: { root.launchDetached(["cosmic-term", "-e", "ouros-keybindings"]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "Ouros Doctor"; onClicked: { root.launchDetached(["cosmic-term", "-e", "bash", "-c", "ouros-doctor; read -n1 -r -p \"Press any key...\""]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "Ouros Vet"; onClicked: { root.launchDetached(["cosmic-term", "-e", "bash", "-c", "ouros-vet; read -n1 -r -p \"Press any key...\""]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "System (btop)"; onClicked: { root.launchDetached(["cosmic-term", "-e", "btop"]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "Appearance"; onClicked: { root.launchDetached(["cosmic-settings", "appearance"]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; Layout.columnSpan: 2; active: true; text: "⚙ Customize HUD..."; onClicked: root.toggleMenu("settings", settingsPill.visible ? settingsPill : ourosPill) }
                  }
                }

                // 2. CLOCK POPUP
                ColumnLayout {
                  visible: root.activeMenu === "clock"
                  Layout.fillWidth: true
                  spacing: 8
                  Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: clkCol.implicitHeight + 16
                    radius: 8
                    color: root.colCard
                    border.width: 1
                    border.color: root.colCardBorder
                    ColumnLayout {
                      id: clkCol
                      anchors.fill: parent
                      anchors.margins: 10
                      spacing: 5
                      Text {
                        text: Qt.formatDateTime(root.currentTime, "HH:mm:ss")
                        color: root.colCyan
                        font.family: root.hudFont
                        font.pixelSize: 24
                        font.bold: true
                      }
                      MetricLine { label: "Local Date"; value: Qt.formatDateTime(root.currentTime, "dddd, yyyy-MM-dd") }
                      MetricLine { label: "UTC"; value: root.currentTime.toISOString().replace("T", " ").slice(0, 19) + "Z"; valueColor: root.colEmerald }
                      MetricLine { label: "Unix Epoch"; value: String(Math.floor(root.currentTime.getTime() / 1000)); valueColor: root.colGold }
                    }
                  }
                  ActionBtn { Layout.fillWidth: true; text: "Open Full Time & Weather HUD"; onClicked: { root.launchDetached(["ouros-weather-hud"]); root.closeMenu(); } }
                }

                // 3. WEATHER POPUP
                ColumnLayout {
                  visible: root.activeMenu === "weather"
                  Layout.fillWidth: true
                  spacing: 8
                  Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: wxCol.implicitHeight + 16
                    radius: 8
                    color: root.colCard
                    border.width: 1
                    border.color: root.colCardBorder
                    ColumnLayout {
                      id: wxCol
                      anchors.fill: parent
                      anchors.margins: 10
                      spacing: 5
                      Text {
                        text: (root.telemetry.weather && root.telemetry.weather.text) || "Weather unavailable"
                        color: root.colCyan
                        font.family: root.hudFont
                        font.pixelSize: 20
                        font.bold: true
                      }
                      Text {
                        Layout.fillWidth: true
                        text: (root.telemetry.weather && root.telemetry.weather.tooltip) || ""
                        color: root.colText
                        font.family: root.hudFont
                        font.pixelSize: 12
                        wrapMode: Text.WordWrap
                      }
                    }
                  }
                  SectionHdr {
                    visible: (root.telemetry.weather && root.telemetry.weather.hourly && root.telemetry.weather.hourly.length > 0) ? true : false
                    text: "TODAY'S HOURLY FORECAST"
                  }
                  ColumnLayout {
                    visible: (root.telemetry.weather && root.telemetry.weather.hourly && root.telemetry.weather.hourly.length > 0) ? true : false
                    Layout.fillWidth: true
                    spacing: 4
                    Repeater {
                      model: (root.telemetry.weather && root.telemetry.weather.hourly) ? root.telemetry.weather.hourly : []
                      delegate: Rectangle {
                        required property var modelData
                        Layout.fillWidth: true
                        implicitHeight: 26
                        radius: 6
                        color: root.colCard
                        border.width: 1
                        border.color: root.colCardBorder
                        RowLayout {
                          anchors.fill: parent
                          anchors.leftMargin: 8
                          anchors.rightMargin: 8
                          spacing: 6
                          Text { text: modelData.time || ""; color: root.colGold; font.family: root.hudFont; font.pixelSize: 11; font.bold: true }
                          Text { text: modelData.icon || "⛅"; font.family: root.hudFont; font.pixelSize: 12 }
                          Text { text: modelData.temp || "--"; color: root.colCyan; font.family: root.hudFont; font.pixelSize: 11; font.bold: true }
                          Text { text: modelData.desc || ""; color: root.colSubText; font.family: root.hudFont; font.pixelSize: 10; elide: Text.ElideRight; Layout.fillWidth: true }
                          Text { text: (modelData.precip_pct || 0) + "%💧"; color: (modelData.precip_pct || 0) >= 40 ? root.colCyan : root.colMuted; font.family: root.hudFont; font.pixelSize: 10 }
                        }
                      }
                    }
                  }
                  RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    ActionBtn { Layout.fillWidth: true; text: "Refresh"; onClicked: root.runAction("Weather Refresh", ["ouros-waybar-weather"]) }
                    ActionBtn { Layout.fillWidth: true; text: "Hourly"; onClicked: root.runAction("Hourly Forecast", [root.telemetryBin, "--refresh-weather-hourly"]) }
                    ActionBtn { Layout.fillWidth: true; text: "Full HUD"; onClicked: { root.launchDetached(["ouros-weather-hud"]); root.closeMenu(); } }
                  }
                }

                // 3b. TIDES & MOONPHASE POPUP
                ColumnLayout {
                  id: tidesMoonMenu
                  visible: root.activeMenu === "tides_moon"
                  Layout.fillWidth: true
                  spacing: 8
                  property var tm: root.telemetry.tides_moon || ({})
                  property var moon: tidesMoonMenu.tm.moon || ({})
                  property var tides: tidesMoonMenu.tm.tides || ({})
                  property string curStation: tidesMoonMenu.tides.station || root.hudCfg.tide_station || "9414290"

                  Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: moonCardCol.implicitHeight + 16
                    radius: 8
                    color: root.colCard
                    border.width: 1
                    border.color: root.colCardBorder
                    ColumnLayout {
                      id: moonCardCol
                      anchors.fill: parent
                      anchors.margins: 10
                      spacing: 4
                      RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Text { text: tidesMoonMenu.moon.icon || "🌕"; font.pixelSize: 22 }
                        Text {
                          text: tidesMoonMenu.moon.name || "Moon Phase"
                          color: root.colGold
                          font.family: root.hudFont
                          font.pixelSize: 14
                          font.bold: true
                          Layout.fillWidth: true
                        }
                      }
                      MetricLine { label: "Illumination"; value: (tidesMoonMenu.moon.illumination_pct !== undefined ? tidesMoonMenu.moon.illumination_pct : 0) + "%"; valueColor: root.colCyan }
                      MetricLine { label: "Lunar Age"; value: (tidesMoonMenu.moon.age_days !== undefined ? tidesMoonMenu.moon.age_days : 0) + " days"; valueColor: root.colSubText }
                      MetricLine { label: "NOAA Station"; value: tidesMoonMenu.curStation; valueColor: root.colEmerald }
                    }
                  }

                  SectionHdr { text: "TODAY'S NOAA HIGH / LOW TIDES" }
                  Text {
                    visible: !tidesMoonMenu.tides.today || tidesMoonMenu.tides.today.length === 0
                    text: "No cached tide predictions yet. Click 'Refresh Tides' to fetch from NOAA."
                    color: root.colMuted
                    font.family: root.hudFont
                    font.pixelSize: 11
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                  }
                  ColumnLayout {
                    visible: (tidesMoonMenu.tides.today && tidesMoonMenu.tides.today.length > 0) ? true : false
                    Layout.fillWidth: true
                    spacing: 4
                    Repeater {
                      model: (tidesMoonMenu.tides && tidesMoonMenu.tides.today) ? tidesMoonMenu.tides.today : []
                      delegate: Rectangle {
                        required property var modelData
                        Layout.fillWidth: true
                        implicitHeight: 26
                        radius: 6
                        color: root.colCard
                        border.width: 1
                        border.color: root.colCardBorder
                        RowLayout {
                          anchors.fill: parent
                          anchors.leftMargin: 10
                          anchors.rightMargin: 10
                          spacing: 8
                          Text {
                            text: (modelData.type === "High" ? "▲ High" : "▼ Low")
                            color: modelData.type === "High" ? root.colCyan : root.colGold
                            font.family: root.hudFont
                            font.pixelSize: 11
                            font.bold: true
                          }
                          Text { text: modelData.time || ""; color: root.colText; font.family: root.hudFont; font.pixelSize: 11; Layout.fillWidth: true }
                          Text { text: (modelData.height_ft !== undefined ? modelData.height_ft : "--") + " ft"; color: root.colEmerald; font.family: root.hudFont; font.pixelSize: 11; font.bold: true }
                        }
                      }
                    }
                  }

                  SectionHdr { text: "NOAA STATION PRESETS" }
                  GridLayout {
                    Layout.fillWidth: true
                    columns: 2
                    columnSpacing: 6
                    rowSpacing: 6
                    ActionBtn { Layout.fillWidth: true; active: tidesMoonMenu.curStation === "9414290"; text: "San Francisco"; onClicked: root.setHudKv(["tide_station=9414290"], "Station: SF") }
                    ActionBtn { Layout.fillWidth: true; active: tidesMoonMenu.curStation === "9447130"; text: "Seattle"; onClicked: root.setHudKv(["tide_station=9447130"], "Station: Seattle") }
                    ActionBtn { Layout.fillWidth: true; active: tidesMoonMenu.curStation === "9410170"; text: "San Diego"; onClicked: root.setHudKv(["tide_station=9410170"], "Station: San Diego") }
                    ActionBtn { Layout.fillWidth: true; active: tidesMoonMenu.curStation === "9413450"; text: "Monterey"; onClicked: root.setHudKv(["tide_station=9413450"], "Station: Monterey") }
                    ActionBtn { Layout.fillWidth: true; active: tidesMoonMenu.curStation === "8518750"; text: "NYC Battery"; onClicked: root.setHudKv(["tide_station=8518750"], "Station: NYC") }
                    ActionBtn { Layout.fillWidth: true; active: tidesMoonMenu.curStation === "8723214"; text: "Miami"; onClicked: root.setHudKv(["tide_station=8723214"], "Station: Miami") }
                  }
                  ActionBtn { Layout.fillWidth: true; active: true; text: "Refresh Tides (NOAA)"; onClicked: root.runAction("Refresh Tides", [root.telemetryBin, "--refresh-tides", tidesMoonMenu.curStation]) }
                }

                // 4. AI DROPDOWN
                ColumnLayout {
                  visible: root.activeMenu === "ai"
                  Layout.fillWidth: true
                  spacing: 8
                  Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: aiCardCol.implicitHeight + 16
                    radius: 8
                    color: root.colCard
                    border.width: 1
                    border.color: root.colCardBorder
                    ColumnLayout {
                      id: aiCardCol
                      anchors.fill: parent
                      anchors.margins: 10
                      spacing: 4
                      property var ai: root.telemetry.ai || ({})
                      MetricLine { label: "Health (:8080)"; value: aiCardCol.ai.healthy ? "ONLINE (ok)" : ("OFFLINE (" + (aiCardCol.ai.status || "down") + ")"); valueColor: aiCardCol.ai.healthy ? root.colEmerald : root.colRose }
                      MetricLine { label: "Active Model"; value: aiCardCol.ai.model || "offline"; valueColor: root.colCyan }
                      MetricLine { label: "Primary RSS / Swap"; value: (aiCardCol.ai.rss_gib || 0) + " GiB / " + (aiCardCol.ai.swap_gib || 0) + " GiB"; valueColor: (aiCardCol.ai.swap_gib || 0) > 1.0 ? root.colGold : root.colText }
                      MetricLine { label: "Total LLM Swap"; value: (aiCardCol.ai.total_swap_gib || 0) + " GiB"; valueColor: (aiCardCol.ai.total_swap_gib || 0) > 2.0 ? root.colGold : root.colEmerald }
                    }
                  }
                  SectionHdr { text: "RUNNING LLAMA-SERVER INSTANCES" }
                  Repeater {
                    model: (root.telemetry.ai && root.telemetry.ai.instances) ? root.telemetry.ai.instances : []
                    delegate: Rectangle {
                      required property var modelData
                      Layout.fillWidth: true
                      implicitHeight: 28
                      radius: 6
                      color: root.colCard
                      border.width: 1
                      border.color: root.colCardBorder
                      RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 10
                        anchors.rightMargin: 10
                        Text { text: ":" + modelData.port + " " + modelData.model; color: root.colSubText; font.family: root.hudFont; font.pixelSize: 11; elide: Text.ElideRight; Layout.fillWidth: true }
                        Text { text: modelData.rss_gib + "G · swp " + modelData.swap_gib + "G"; color: modelData.swap_gib > 0.5 ? root.colGold : root.colEmerald; font.family: root.hudFont; font.pixelSize: 11 }
                      }
                    }
                  }
                  SectionHdr { text: "HARNESS & FRONTIER ACTIVITY" }
                  Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: harnessCardCol.implicitHeight + 16
                    radius: 8
                    color: root.colCard
                    border.width: 1
                    border.color: root.colCardBorder
                    ColumnLayout {
                      id: harnessCardCol
                      anchors.fill: parent
                      anchors.margins: 10
                      spacing: 4
                      property var h: root.telemetry.harness || ({})
                      property var j: harnessCardCol.h.latest_journal || null
                      MetricLine {
                        label: "Objective"
                        value: harnessCardCol.h.objective || "idle"
                        valueColor: harnessCardCol.h.objective ? root.colCyan : root.colMuted
                      }
                      MetricLine {
                        label: "Phase"
                        value: harnessCardCol.h.phase || "--"
                        valueColor: root.colSubText
                      }
                      MetricLine {
                        label: "Latest Brief"
                        value: harnessCardCol.h.latest_research_title || "none"
                        valueColor: harnessCardCol.h.latest_research_title ? root.colGold : root.colMuted
                      }
                      MetricLine {
                        label: "Frontier Sources"
                        value: String(harnessCardCol.h.frontier_sources_count || 0) + (harnessCardCol.j ? (" · wf " + harnessCardCol.j.completed_steps + "✓") : "")
                        valueColor: root.colEmerald
                      }
                    }
                  }
                  GridLayout {
                    Layout.fillWidth: true
                    columns: 2
                    columnSpacing: 6
                    rowSpacing: 6
                    ActionBtn { Layout.fillWidth: true; text: "Command Center :${toString (getRegistryPort "dashboard")}"; onClicked: { root.launchDetached(["xdg-open", root.dashboardUrl]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "Frontier Research"; onClicked: { root.launchDetached(["cosmic-term", "-e", "bash", "-lc", "aq-research --score-sources; read -n1 -r -p 'Press any key...'"]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "ouros-doctor"; onClicked: { root.launchDetached(["cosmic-term", "-e", "bash", "-c", "ouros-doctor; read -n1 -r -p \"Press any key...\""]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "ouros-vet"; onClicked: { root.launchDetached(["cosmic-term", "-e", "bash", "-c", "ouros-vet; read -n1 -r -p \"Press any key...\""]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "aq-research"; onClicked: { root.launchDetached(["cosmic-term", "-e", "bash", "-c", "aq-research --help; echo \"\"; read -r -p \"Research query: \" q; [ -n \"$q\" ] && aq-research \"$q\"; read -n1 -r -p \"Press any key...\""]); root.closeMenu(); } }
                  }
                }

                // 5. DEFENSE & ALERTS DROPDOWN
                ColumnLayout {
                  visible: root.activeMenu === "defense"
                  Layout.fillWidth: true
                  spacing: 8
                  Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: defCardCol.implicitHeight + 16
                    radius: 8
                    color: root.colCard
                    border.width: 1
                    border.color: root.colCardBorder
                    ColumnLayout {
                      id: defCardCol
                      anchors.fill: parent
                      anchors.margins: 10
                      spacing: 4
                      property var d: root.telemetry.defense || ({})
                      MetricLine { label: "SSH Tarpit"; value: (defCardCol.d.tarpit_total || 0) + " trapped (" + (defCardCol.d.trapped_seconds || 0) + "s)"; valueColor: root.colCyan }
                      MetricLine { label: "Canary Vault Trips"; value: String(defCardCol.d.canary_trips || 0); valueColor: (defCardCol.d.canary_trips || 0) > 0 ? root.colRose : root.colEmerald }
                      MetricLine { label: "CrowdSec Bans"; value: (defCardCol.d.crowdsec_active ? "Active" : "Off") + " · " + (defCardCol.d.crowdsec_bans || 0) + " bans"; valueColor: (defCardCol.d.crowdsec_bans || 0) > 0 ? root.colRose : root.colEmerald }
                      MetricLine { label: "Pending aq-alerts"; value: String(defCardCol.d.alerts_pending || 0); valueColor: (defCardCol.d.alerts_pending || 0) > 0 ? root.colGold : root.colEmerald }
                    }
                  }
                  SectionHdr {
                    visible: (root.telemetry.defense && ((root.telemetry.defense.pending_alerts && root.telemetry.defense.pending_alerts.length > 0) || (root.telemetry.defense.alerts_top && root.telemetry.defense.alerts_top.length > 0))) ? true : false
                    text: "TOP PENDING ALERTS"
                  }
                  Repeater {
                    model: (root.telemetry.defense && root.telemetry.defense.pending_alerts) ? root.telemetry.defense.pending_alerts : ((root.telemetry.defense && root.telemetry.defense.alerts_top) ? root.telemetry.defense.alerts_top : [])
                    delegate: Rectangle {
                      required property var modelData
                      Layout.fillWidth: true
                      implicitHeight: 32
                      radius: 6
                      color: root.colCard
                      border.width: 1
                      border.color: root.colCardBorder
                      RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 8
                        anchors.rightMargin: 6
                        spacing: 4
                        Text {
                          Layout.fillWidth: true
                          text: "[" + modelData.severity + "] " + (modelData.source ? (modelData.source + ": ") : "") + modelData.title
                          color: modelData.severity === "critical" ? root.colRose : root.colGold
                          font.family: root.hudFont
                          font.pixelSize: 11
                          elide: Text.ElideRight
                        }
                        ActionBtn {
                          visible: Boolean(modelData.id && modelData.id !== "")
                          text: "✓"
                          implicitWidth: 26
                          implicitHeight: 24
                          accentColor: root.colEmerald
                          onClicked: {
                            Quickshell.execDetached(["aq-approve", modelData.id]);
                            root.actionStatus = "✓ Approved " + modelData.id;
                            root.refreshTelemetry();
                          }
                        }
                        ActionBtn {
                          visible: Boolean(modelData.id && modelData.id !== "")
                          text: "✕"
                          danger: true
                          implicitWidth: 26
                          implicitHeight: 24
                          onClicked: {
                            Quickshell.execDetached(["aq-reject", modelData.id, "--reason", "Reviewed via Ouros HUD"]);
                            root.actionStatus = "✕ Rejected " + modelData.id;
                            root.refreshTelemetry();
                          }
                        }
                        ActionBtn {
                          visible: Boolean(modelData.id && modelData.id !== "")
                          text: "4h"
                          implicitWidth: 30
                          implicitHeight: 24
                          onClicked: {
                            Quickshell.execDetached(["aq-defer", modelData.id, "--hours", "4"]);
                            root.actionStatus = "Deferred " + modelData.id + " (4h)";
                            root.refreshTelemetry();
                          }
                        }
                      }
                    }
                  }
                  RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    ActionBtn { Layout.fillWidth: true; text: "Open aq-alerts"; onClicked: { root.launchDetached(["cosmic-term", "-e", "bash", "-c", "aq-alerts; read -n1 -r -p \"Press any key...\""]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "Active Defense UI"; onClicked: { root.launchDetached(["xdg-open", root.activeDefenseUrl]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "Dashboard"; onClicked: { root.launchDetached(["xdg-open", root.dashboardUrl]); root.closeMenu(); } }
                  }
                }

                // 6. DEV PORTS DROPDOWN
                ColumnLayout {
                  visible: root.activeMenu === "dev"
                  Layout.fillWidth: true
                  spacing: 8
                  Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: devSummaryCol.implicitHeight + 16
                    radius: 8
                    color: root.colCard
                    border.width: 1
                    border.color: root.colCardBorder
                    ColumnLayout {
                      id: devSummaryCol
                      anchors.fill: parent
                      anchors.margins: 10
                      spacing: 4
                      property var dv: root.telemetry.dev || ({})
                      MetricLine { label: "Listening TCP Ports"; value: String(devSummaryCol.dv.port_count || 0); valueColor: root.colCyan }
                      MetricLine { label: "Running Containers"; value: String(devSummaryCol.dv.containers || 0); valueColor: (devSummaryCol.dv.containers || 0) > 0 ? root.colEmerald : root.colSubText }
                    }
                  }
                  SectionHdr { text: "TOP LISTENING DEV / AI PORTS" }
                  Repeater {
                    model: (root.telemetry.dev && root.telemetry.dev.ports) ? root.telemetry.dev.ports : []
                    delegate: Rectangle {
                      required property var modelData
                      Layout.fillWidth: true
                      implicitHeight: 26
                      radius: 6
                      color: root.colCard
                      border.width: 1
                      border.color: root.colCardBorder
                      RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 10
                        anchors.rightMargin: 10
                        Text { text: ":" + modelData.port; color: root.colGold; font.family: root.hudFont; font.pixelSize: 12; font.bold: true }
                        Text { text: modelData.proc; color: root.colCyan; font.family: root.hudFont; font.pixelSize: 11; Layout.fillWidth: true }
                        Text { text: modelData.addr; color: root.colMuted; font.family: root.hudFont; font.pixelSize: 11 }
                      }
                    }
                  }
                  GridLayout {
                    Layout.fillWidth: true
                    columns: 2
                    columnSpacing: 6
                    rowSpacing: 6
                    ActionBtn { Layout.fillWidth: true; text: "Command Center"; onClicked: { root.launchDetached(["xdg-open", root.dashboardUrl]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "btop"; onClicked: { root.launchDetached(["cosmic-term", "-e", "btop"]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "lazygit"; onClicked: { root.launchDetached(["cosmic-term", "-e", "lazygit", "-p", "${repoPath}"]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "lazydocker"; onClicked: { root.launchDetached(["cosmic-term", "-e", "bash", "-lc", "export DOCKER_HOST=\"unix://''${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/podman/podman.sock\"; [ -S \"''${DOCKER_HOST#unix://}\" ] || export DOCKER_HOST=\"unix:///run/podman/podman.sock\"; exec lazydocker"]); root.closeMenu(); } }
                  }
                }

                // 7. HARDWARE DROPDOWN
                ColumnLayout {
                  id: hwMenu
                  visible: root.activeMenu === "hw"
                  Layout.fillWidth: true
                  spacing: 8
                  property var h: root.telemetry.hardware || ({})
                  property var br: hwMenu.h.brightness || ({})
                  Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: hwCardCol.implicitHeight + 16
                    radius: 8
                    color: root.colCard
                    border.width: 1
                    border.color: root.colCardBorder
                    ColumnLayout {
                      id: hwCardCol
                      anchors.fill: parent
                      anchors.margins: 10
                      spacing: 4
                      MetricLine { label: "CPU Usage"; value: (hwMenu.h.cpu_pct || 0) + "%"; valueColor: (hwMenu.h.cpu_pct || 0) > 85 ? root.colRose : root.colCyan }
                      MetricLine { label: "Thermal Temp"; value: hwMenu.h.temp_c !== null && hwMenu.h.temp_c !== undefined ? (hwMenu.h.temp_c + "°C") : "unavailable"; valueColor: (hwMenu.h.temp_c || 0) >= 85 ? root.colRose : ((hwMenu.h.temp_c || 0) >= 75 ? root.colGold : root.colEmerald) }
                      MetricLine { label: "Memory"; value: (hwMenu.h.ram_used_gib || 0) + " / " + (hwMenu.h.ram_total_gib || 0) + " GiB (" + (hwMenu.h.ram_pct || 0) + "%)"; valueColor: root.colText }
                      MetricLine { label: "Power Profile"; value: hwMenu.h.power_profile || "unknown"; valueColor: root.colGold }
                      MetricLine { label: "Power Supply"; value: (hwMenu.h.ac_online ? "AC Online" : "Battery") + (hwMenu.h.has_battery && hwMenu.h.battery_pct !== null ? (" · " + hwMenu.h.battery_pct + "%") : ""); valueColor: root.colEmerald }
                    }
                  }
                  SectionHdr {
                    visible: hwMenu.br.has_screen === true
                    text: "SCREEN BRIGHTNESS"
                  }
                  RowLayout {
                    visible: hwMenu.br.has_screen === true
                    Layout.fillWidth: true
                    spacing: 6
                    ActionBtn { Layout.fillWidth: true; text: "-10%"; onClicked: root.runAction("Brightness -10%", ["brightnessctl", "set", "10%-"]) }
                    Rectangle {
                      Layout.fillWidth: true
                      implicitHeight: 30
                      radius: 6
                      color: root.colCard
                      border.width: 1
                      border.color: root.colCardBorder
                      Text {
                        anchors.centerIn: parent
                        text: (hwMenu.br.screen_pct !== undefined ? hwMenu.br.screen_pct : 0) + "%"
                        color: root.colCyan
                        font.family: root.hudFont
                        font.pixelSize: 12
                        font.bold: true
                      }
                    }
                    ActionBtn { Layout.fillWidth: true; text: "+10%"; onClicked: root.runAction("Brightness +10%", ["brightnessctl", "set", "10%+"]) }
                  }
                  SectionHdr {
                    visible: hwMenu.br.has_kbd === true
                    text: "KEYBOARD BACKLIGHT"
                  }
                  RowLayout {
                    visible: hwMenu.br.has_kbd === true
                    Layout.fillWidth: true
                    spacing: 6
                    ActionBtn { Layout.fillWidth: true; active: (hwMenu.br.kbd_level || 0) === 0; text: "Off"; onClicked: root.runAction("Kbd Backlight: Off", ["brightnessctl", "-d", "*kbd_backlight", "set", "0"]) }
                    ActionBtn { Layout.fillWidth: true; active: (hwMenu.br.kbd_level || 0) === 1; text: "Low"; onClicked: root.runAction("Kbd Backlight: Low", ["brightnessctl", "-d", "*kbd_backlight", "set", "1"]) }
                    ActionBtn { Layout.fillWidth: true; active: (hwMenu.br.kbd_level || 0) >= 2; text: "High"; onClicked: root.runAction("Kbd Backlight: High", ["brightnessctl", "-d", "*kbd_backlight", "set", "2"]) }
                  }
                  RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    ActionBtn { Layout.fillWidth: true; text: "Open btop"; onClicked: { root.launchDetached(["cosmic-term", "-e", "btop"]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "ouros-power status"; onClicked: { root.launchDetached(["cosmic-term", "-e", "bash", "-c", "ouros-power status; read -n1 -r -p \"Press any key...\""]); root.closeMenu(); } }
                  }
                }

                // 8. BLUETOOTH DROPDOWN
                ColumnLayout {
                  id: btMenu
                  visible: root.activeMenu === "bluetooth"
                  Layout.fillWidth: true
                  spacing: 8
                  property var bt: root.telemetry.bluetooth || ({})
                  RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    ActionBtn {
                      Layout.fillWidth: true
                      active: btMenu.bt.powered === true
                      text: !btMenu.bt.has_adapter ? "No Adapter" : (btMenu.bt.powered ? "Power: ON" : "Power: OFF")
                      onClicked: {
                        if (btMenu.bt.has_adapter) {
                          root.runAction(btMenu.bt.powered ? "Bluetooth OFF" : "Bluetooth ON", ["bluetoothctl", "power", btMenu.bt.powered ? "off" : "on"]);
                        }
                      }
                    }
                    ActionBtn {
                      Layout.fillWidth: true
                      text: "Scan (6s)"
                      onClicked: root.runAction("Bluetooth Scan", ["bluetoothctl", "--timeout", "6", "scan", "on"])
                    }
                  }
                  SectionHdr { text: "PAIRED DEVICES" }
                  Text {
                    visible: !btMenu.bt.paired || btMenu.bt.paired.length === 0
                    text: btMenu.bt.has_adapter ? "No paired devices found" : "No Bluetooth adapter detected"
                    color: root.colMuted
                    font.family: root.hudFont
                    font.pixelSize: 11
                  }
                  Repeater {
                    model: btMenu.bt.paired || []
                    delegate: Rectangle {
                      required property var modelData
                      Layout.fillWidth: true
                      implicitHeight: 38
                      radius: 6
                      color: root.colCard
                      border.width: 1
                      border.color: root.colCardBorder
                      RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 10
                        anchors.rightMargin: 8
                        spacing: 8
                        ColumnLayout {
                          Layout.fillWidth: true
                          spacing: 1
                          Text { text: modelData.name; color: root.colText; font.family: root.hudFont; font.pixelSize: 12; font.bold: true; elide: Text.ElideRight }
                          Text { text: (modelData.connected ? "Connected" : "Disconnected") + " · " + modelData.mac; color: modelData.connected ? root.colCyan : root.colMuted; font.family: root.hudFont; font.pixelSize: 10 }
                        }
                        ActionBtn {
                          active: modelData.connected
                          text: modelData.connected ? "Disconnect" : "Connect"
                          onClicked: root.runAction((modelData.connected ? "Disconnect " : "Connect ") + modelData.name, ["bluetoothctl", modelData.connected ? "disconnect" : "connect", modelData.mac])
                        }
                      }
                    }
                  }
                  RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    ActionBtn { Layout.fillWidth: true; text: "Open bluetui"; onClicked: { root.launchDetached(["cosmic-term", "-e", "bluetui"]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "COSMIC Settings"; onClicked: { root.launchDetached(["cosmic-settings", "bluetooth"]); root.closeMenu(); } }
                  }
                }

                // 9. NETWORK & DOT DROPDOWN
                ColumnLayout {
                  id: netMenu
                  visible: root.activeMenu === "network"
                  Layout.fillWidth: true
                  spacing: 8
                  property var net: root.telemetry.network || ({})
                  Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: netCardCol.implicitHeight + 16
                    radius: 8
                    color: root.colCard
                    border.width: 1
                    border.color: root.colCardBorder
                    ColumnLayout {
                      id: netCardCol
                      anchors.fill: parent
                      anchors.margins: 10
                      spacing: 4
                      MetricLine { label: "Interface"; value: (netMenu.net.iface || "none") + " (" + (netMenu.net.ssid || "--") + ")"; valueColor: root.colCyan }
                      MetricLine { label: "IP / Gateway"; value: (netMenu.net.ip || "--") + " → " + (netMenu.net.gateway || "--") }
                      MetricLine { label: "Active DNS"; value: (netMenu.net.current_dns || "--") + " (" + (netMenu.net.dns_preset || "DHCP") + ")"; valueColor: root.colEmerald }
                      MetricLine { label: "DNS-over-TLS"; value: netMenu.net.dot_status || "unknown"; valueColor: (netMenu.net.dot_status === "opportunistic" || netMenu.net.dot_status === "strict") ? root.colEmerald : root.colGold }
                      MetricLine { label: "Tailscale"; value: netMenu.net.tailscale === "connected" ? ("ON · " + (netMenu.net.tailscale_ip || "")) : "Direct / Off"; valueColor: netMenu.net.tailscale === "connected" ? root.colEmerald : root.colMuted }
                    }
                  }
                  SectionHdr { text: "1-CLICK DNS PROVIDER" }
                  GridLayout {
                    Layout.fillWidth: true
                    columns: 4
                    columnSpacing: 6
                    ActionBtn { Layout.fillWidth: true; active: netMenu.net.dns_preset === "DHCP"; text: "DHCP"; onClicked: root.runAction("DNS: DHCP", ["ouros-dns", "dhcp"]) }
                    ActionBtn { Layout.fillWidth: true; active: netMenu.net.dns_preset === "Cloudflare"; text: "Cloudflare"; onClicked: root.runAction("DNS: Cloudflare", ["ouros-dns", "cloudflare"]) }
                    ActionBtn { Layout.fillWidth: true; active: netMenu.net.dns_preset === "Quad9"; text: "Quad9"; onClicked: root.runAction("DNS: Quad9", ["ouros-dns", "quad9"]) }
                    ActionBtn { Layout.fillWidth: true; active: netMenu.net.dns_preset === "Google"; text: "Google"; onClicked: root.runAction("DNS: Google", ["ouros-dns", "google"]) }
                  }
                  SectionHdr { text: "DOT & NETWORK TOOLS" }
                  GridLayout {
                    Layout.fillWidth: true
                    columns: 3
                    columnSpacing: 6
                    rowSpacing: 6
                    ActionBtn { Layout.fillWidth: true; active: netMenu.net.dot_status === "opportunistic" || netMenu.net.dot_status === "strict"; text: "DoT ON"; onClicked: root.runAction("DoT ON", ["ouros-dns", "captive-off"]) }
                    ActionBtn { Layout.fillWidth: true; active: netMenu.net.dot_status === "off"; text: "Captive Portal"; onClicked: root.runAction("Captive Portal", ["ouros-dns", "captive-on"]) }
                    ActionBtn { Layout.fillWidth: true; text: "Flush DNS"; onClicked: root.runAction("Flush DNS", ["ouros-dns", "flush"]) }
                  }
                  RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    ActionBtn { Layout.fillWidth: true; text: "Wi-Fi (nmtui)"; onClicked: { root.launchDetached(["cosmic-term", "-e", "nmtui"]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "Full ouros-net-hud"; onClicked: { root.launchDetached(["ouros-net-hud"]); root.closeMenu(); } }
                  }
                }

                // 10. AUDIO DROPDOWN
                ColumnLayout {
                  id: audMenu
                  visible: root.activeMenu === "audio"
                  Layout.fillWidth: true
                  spacing: 8
                  property var aud: root.telemetry.audio || ({})
                  Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: audCardCol.implicitHeight + 16
                    radius: 8
                    color: root.colCard
                    border.width: 1
                    border.color: root.colCardBorder
                    ColumnLayout {
                      id: audCardCol
                      anchors.fill: parent
                      anchors.margins: 10
                      spacing: 6
                      RowLayout {
                        Layout.fillWidth: true
                        Text { text: "OUTPUT VOLUME"; color: root.colGold; font.family: root.hudFont; font.pixelSize: 10; font.bold: true }
                        Item { Layout.fillWidth: true }
                        Text { text: (audMenu.aud.volume_pct || 0) + "%" + (audMenu.aud.muted ? " · MUTED" : ""); color: audMenu.aud.muted ? root.colRose : root.colCyan; font.family: root.hudFont; font.pixelSize: 12; font.bold: true }
                      }
                      Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 8
                        radius: 4
                        color: root.colCardBorder
                        Rectangle {
                          width: Math.max(0, Math.min(parent.width, parent.width * ((audMenu.aud.volume_pct || 0) / 100.0)))
                          height: parent.height
                          radius: 4
                          color: audMenu.aud.muted ? root.colMuted : root.colCyan
                        }
                      }
                      RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        ActionBtn { Layout.fillWidth: true; text: "-5%"; onClicked: root.adjustVolume("5%-") }
                        ActionBtn { Layout.fillWidth: true; text: "+5%"; onClicked: root.adjustVolume("5%+") }
                        ActionBtn { Layout.fillWidth: true; active: audMenu.aud.muted === true; text: audMenu.aud.muted ? "Unmute" : "Mute"; onClicked: root.runAction("Output Mute", ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]) }
                        ActionBtn { Layout.fillWidth: true; active: audMenu.aud.mic_muted === true; text: audMenu.aud.mic_muted ? "Unmute Mic" : "Mic Mute"; onClicked: root.runAction("Mic Mute", ["wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "toggle"]) }
                      }
                    }
                  }
                  SectionHdr { text: "OUTPUT SINKS" }
                  Repeater {
                    model: audMenu.aud.sinks || []
                    delegate: ActionBtn {
                      required property var modelData
                      Layout.fillWidth: true
                      active: modelData.default === true
                      text: (modelData.default ? "● " : "○ ") + modelData.name
                      onClicked: root.runAction("Sink: " + modelData.name, ["wpctl", "set-default", modelData.id])
                    }
                  }
                  ActionBtn { Layout.fillWidth: true; text: "Open wiremix"; onClicked: { root.launchDetached(["cosmic-term", "-e", "wiremix"]); root.closeMenu(); } }
                }

                // 11. POWER & SESSION DROPDOWN
                ColumnLayout {
                  id: pwrMenu
                  visible: root.activeMenu === "power"
                  Layout.fillWidth: true
                  spacing: 8
                  property var hw: root.telemetry.hardware || ({})
                  Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: pwrCardCol.implicitHeight + 16
                    radius: 8
                    color: root.colCard
                    border.width: 1
                    border.color: root.colCardBorder
                    ColumnLayout {
                      id: pwrCardCol
                      anchors.fill: parent
                      anchors.margins: 10
                      spacing: 4
                      MetricLine { label: "Power Profile"; value: pwrMenu.hw.power_profile || "unknown"; valueColor: root.colGold }
                      MetricLine { label: "Thermals"; value: pwrMenu.hw.temp_c !== null && pwrMenu.hw.temp_c !== undefined ? (pwrMenu.hw.temp_c + "°C") : "unavailable"; valueColor: root.colEmerald }
                      MetricLine { label: "AC / Battery"; value: (pwrMenu.hw.ac_online ? "AC Online" : "On Battery") + (pwrMenu.hw.has_battery && pwrMenu.hw.battery_pct !== null ? (" · " + pwrMenu.hw.battery_pct + "%") : "") }
                    }
                  }
                  SectionHdr { text: "POWER PROFILE" }
                  RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    ActionBtn { Layout.fillWidth: true; active: pwrMenu.hw.power_profile === "performance"; text: "Performance"; onClicked: root.runAction("Profile: performance", ["ouros-power", "performance"]) }
                    ActionBtn { Layout.fillWidth: true; active: pwrMenu.hw.power_profile === "balanced"; text: "Balanced"; onClicked: root.runAction("Profile: balanced", ["ouros-power", "balanced"]) }
                    ActionBtn { Layout.fillWidth: true; active: pwrMenu.hw.power_profile === "power-saver"; text: "Power-Saver"; onClicked: root.runAction("Profile: power-saver", ["ouros-power", "power-saver"]) }
                  }
                  SectionHdr { text: "UPDATES & SESSION" }
                  GridLayout {
                    Layout.fillWidth: true
                    columns: 2
                    columnSpacing: 6
                    rowSpacing: 6
                    ActionBtn { Layout.fillWidth: true; text: "Update Ouros"; onClicked: { root.launchDetached(["cosmic-term", "-e", "ouros-update"]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "Update Flake Lock"; onClicked: { root.launchDetached(["cosmic-term", "-e", "ouros-update", "--flake-update"]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "Screensaver"; onClicked: { root.launchDetached(["cosmic-term", "-e", "ouros-screensaver"]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "Lock"; onClicked: { root.launchDetached(["loginctl", "lock-session"]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; text: "Suspend"; onClicked: { root.launchDetached(["systemctl", "suspend"]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; danger: true; text: "Reboot"; onClicked: { root.launchDetached(["systemctl", "reboot"]); root.closeMenu(); } }
                    ActionBtn { Layout.fillWidth: true; Layout.columnSpan: 2; danger: true; text: "Shutdown"; onClicked: { root.launchDetached(["systemctl", "poweroff"]); root.closeMenu(); } }
                  }
                }

                // 11b. NOTIFICATIONS HISTORY DROPDOWN
                ColumnLayout {
                  id: notifMenu
                  visible: root.activeMenu === "notifications"
                  Layout.fillWidth: true
                  spacing: 8
                  property var nd: root.telemetry.notifications || ({})
                  property var items: notifMenu.nd.items || []
                  property var resolvedAlerts: notifMenu.nd.resolved_alerts || []
                  property int resolvedN: notifMenu.resolvedAlerts.length
                  property bool resolvedExpanded: false
                  property int unreadN: notifMenu.nd.unread || 0
                  property int totalN: notifMenu.nd.total || 0

                  RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    Text {
                      text: notifMenu.unreadN + " unread · " + notifMenu.totalN + " total"
                      color: notifMenu.unreadN > 0 ? root.colGold : root.colMuted
                      font.family: root.hudFont
                      font.pixelSize: 11
                      font.bold: notifMenu.unreadN > 0
                    }
                    Item { Layout.fillWidth: true }
                  }

                  RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    ActionBtn {
                      Layout.fillWidth: true
                      text: "Mark All Read"
                      onClicked: root.runAction("Mark All Read", [root.telemetryBin, "--mark-notifications-read"])
                    }
                    ActionBtn {
                      Layout.fillWidth: true
                      danger: true
                      text: "Clear History"
                      onClicked: root.runAction("Clear Notifications", [root.telemetryBin, "--clear-notifications"])
                    }
                    ActionBtn {
                      Layout.fillWidth: true
                      active: true
                      text: "Send Test"
                      onClicked: root.runAction("Test Notification", [root.telemetryBin, "--test-notification"])
                    }
                  }

                  Text {
                    visible: notifMenu.items.length === 0 && notifMenu.resolvedN === 0
                    text: "No notifications in history. Click 'Send Test' to verify."
                    color: root.colMuted
                    font.family: root.hudFont
                    font.pixelSize: 11
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                  }

                  Flickable {
                    visible: notifMenu.items.length > 0
                    Layout.fillWidth: true
                    Layout.preferredHeight: Math.min(340, notifListCol.implicitHeight)
                    contentWidth: width
                    contentHeight: notifListCol.implicitHeight
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds

                    ColumnLayout {
                      id: notifListCol
                      width: parent.width
                      spacing: 6

                      Repeater {
                        model: notifMenu.items
                        delegate: Rectangle {
                          required property var modelData
                          Layout.fillWidth: true
                          implicitHeight: notifItemCol.implicitHeight + 14
                          radius: 6
                          color: root.colCard
                          border.width: 1
                          border.color: modelData.read ? root.colCardBorder : root.notifSeverityColor(modelData.severity)

                          ColumnLayout {
                            id: notifItemCol
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: 7
                            spacing: 3

                            RowLayout {
                              Layout.fillWidth: true
                              spacing: 6
                              Rectangle {
                                implicitWidth: 8
                                implicitHeight: 8
                                radius: 4
                                color: root.notifSeverityColor(modelData.severity)
                                opacity: modelData.read ? 0.5 : 1.0
                              }
                              Text {
                                Layout.fillWidth: true
                                text: modelData.title || "(untitled)"
                                color: modelData.read ? root.colSubText : root.colText
                                font.family: root.hudFont
                                font.pixelSize: 11
                                font.bold: !modelData.read
                                elide: Text.ElideRight
                              }
                              Text {
                                text: root.formatRelTime(modelData.ts)
                                color: root.colMuted
                                font.family: root.hudFont
                                font.pixelSize: 10
                              }
                            }

                            RowLayout {
                              Layout.fillWidth: true
                              spacing: 6
                              Text {
                                text: (modelData.source || "system") + " · " + (modelData.severity || "info")
                                color: root.colMuted
                                font.family: root.hudFont
                                font.pixelSize: 10
                              }
                              Item { Layout.fillWidth: true }
                            }

                            Text {
                              visible: Boolean(modelData.body && modelData.body !== "")
                              Layout.fillWidth: true
                              text: modelData.body || ""
                              color: root.colSubText
                              font.family: root.hudFont
                              font.pixelSize: 10
                              wrapMode: Text.WordWrap
                              maximumLineCount: 2
                              elide: Text.ElideRight
                            }
                          }
                        }
                      }
                    }
                  }

                  // Collapsible Recently Resolved (Auto-Healed) Drawer (excluded from active alert badge counts)
                  ColumnLayout {
                    id: resolvedDrawer
                    visible: notifMenu.resolvedN > 0
                    Layout.fillWidth: true
                    spacing: 6

                    Rectangle {
                      Layout.fillWidth: true
                      implicitHeight: 1
                      color: root.colCardBorder
                    }

                    RowLayout {
                      Layout.fillWidth: true
                      spacing: 6

                      ActionBtn {
                        Layout.fillWidth: true
                        active: notifMenu.resolvedExpanded
                        text: (notifMenu.resolvedExpanded ? "▾ " : "▸ ") + "Recently Resolved (Auto-Healed) (" + notifMenu.resolvedN + ")"
                        onClicked: notifMenu.resolvedExpanded = !notifMenu.resolvedExpanded
                      }

                      ActionBtn {
                        text: "Dismiss All"
                        onClicked: root.runAction("Dismiss All Resolved", [root.telemetryBin, "dismiss-resolved", "--all"])
                      }
                    }

                    Flickable {
                      visible: notifMenu.resolvedExpanded && notifMenu.resolvedN > 0
                      Layout.fillWidth: true
                      Layout.preferredHeight: Math.min(220, resolvedListCol.implicitHeight)
                      contentWidth: width
                      contentHeight: resolvedListCol.implicitHeight
                      clip: true
                      boundsBehavior: Flickable.StopAtBounds

                      ColumnLayout {
                        id: resolvedListCol
                        width: parent.width
                        spacing: 6

                        Repeater {
                          model: notifMenu.resolvedAlerts
                          delegate: Rectangle {
                            required property var modelData
                            Layout.fillWidth: true
                            implicitHeight: resolvedItemCol.implicitHeight + 14
                            radius: 6
                            color: root.colCard
                            border.width: 1
                            border.color: root.colCardBorder

                            ColumnLayout {
                              id: resolvedItemCol
                              anchors.left: parent.left
                              anchors.right: parent.right
                              anchors.top: parent.top
                              anchors.margins: 7
                              spacing: 3

                              RowLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                Rectangle {
                                  implicitWidth: 8
                                  implicitHeight: 8
                                  radius: 4
                                  color: root.colEmerald
                                }
                                Text {
                                  Layout.fillWidth: true
                                  text: modelData.title || "(resolved alert)"
                                  color: root.colText
                                  font.family: root.hudFont
                                  font.pixelSize: 11
                                  font.bold: true
                                  elide: Text.ElideRight
                                }
                                Text {
                                  text: modelData.age_label || ""
                                  color: root.colMuted
                                  font.family: root.hudFont
                                  font.pixelSize: 10
                                }
                                ActionBtn {
                                  text: "Dismiss"
                                  onClicked: root.runAction("Dismiss Resolved", [root.telemetryBin, "dismiss-resolved", String(modelData.id)])
                                }
                              }

                              RowLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                Text {
                                  text: (modelData.source || "attention-queue") + " · " + (modelData.resolved_at || "")
                                  color: root.colMuted
                                  font.family: root.hudFont
                                  font.pixelSize: 10
                                  elide: Text.ElideRight
                                  Layout.fillWidth: true
                                }
                              }

                              Text {
                                visible: Boolean(modelData.resolved_how && modelData.resolved_how !== "")
                                Layout.fillWidth: true
                                text: "How: " + (modelData.resolved_how || "")
                                color: root.colEmerald
                                font.family: root.hudFont
                                font.pixelSize: 10
                                wrapMode: Text.WordWrap
                                maximumLineCount: 2
                                elide: Text.ElideRight
                              }
                            }
                          }
                        }
                      }
                    }
                  }
                }

                // 12. HUD SETTINGS & CUSTOMIZER DROPDOWN
                ColumnLayout {
                  id: settingsMenu
                  visible: root.activeMenu === "settings"
                  Layout.fillWidth: true
                  spacing: 8
                  property string curMode: root.hudCfg.theme_mode || "cosmic"
                  property real curOpacity: (root.hudTheme.opacity !== undefined && root.hudTheme.opacity !== null) ? root.hudTheme.opacity : 0.72
                  property var curCustom: root.hudCfg.custom_colors || ({ bg: "#120004", card: "#22080f", accent: "#63d0df", text: "#f2e9ec" })

                  // Tab Selector
                  RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    ActionBtn { Layout.fillWidth: true; active: root.settingsTab === "theme"; text: "Theme"; onClicked: root.settingsTab = "theme" }
                    ActionBtn { Layout.fillWidth: true; active: root.settingsTab === "layout"; text: "Layout"; onClicked: root.settingsTab = "layout" }
                    ActionBtn { Layout.fillWidth: true; active: root.settingsTab === "modules"; text: "Modules"; onClicked: root.settingsTab = "modules" }
                    ActionBtn { Layout.fillWidth: true; active: root.settingsTab === "buttons"; text: "Buttons"; onClicked: root.settingsTab = "buttons" }
                  }

                  // TAB 1: THEME & COLORS
                  ColumnLayout {
                    visible: root.settingsTab === "theme"
                    Layout.fillWidth: true
                    spacing: 8

                    SectionHdr { text: "THEME PRESET (" + (root.hudTheme.source || "cosmic-auto") + ")" }
                    GridLayout {
                      Layout.fillWidth: true
                      columns: 3
                      columnSpacing: 6
                      rowSpacing: 6
                      ActionBtn { Layout.fillWidth: true; active: settingsMenu.curMode === "cosmic"; text: "Auto COSMIC"; onClicked: root.setHudKv(["theme_mode=cosmic"], "Theme: Auto COSMIC") }
                      ActionBtn { Layout.fillWidth: true; active: settingsMenu.curMode === "ouros-gold"; text: "Ouros Gold"; onClicked: root.setHudKv(["theme_mode=ouros-gold"], "Theme: Ouros Gold") }
                      ActionBtn { Layout.fillWidth: true; active: settingsMenu.curMode === "cyber-cyan"; text: "Cyber Cyan"; onClicked: root.setHudKv(["theme_mode=cyber-cyan"], "Theme: Cyber Cyan") }
                      ActionBtn { Layout.fillWidth: true; active: settingsMenu.curMode === "midnight-purple"; text: "Cyber Purple"; onClicked: root.setHudKv(["theme_mode=midnight-purple"], "Theme: Cyber Purple") }
                      ActionBtn { Layout.fillWidth: true; active: settingsMenu.curMode === "emerald-terminal"; text: "Emerald"; onClicked: root.setHudKv(["theme_mode=emerald-terminal"], "Theme: Emerald") }
                      ActionBtn { Layout.fillWidth: true; active: settingsMenu.curMode === "custom"; text: "Custom"; onClicked: root.setHudKv(["theme_mode=custom"], "Theme: Custom") }
                    }

                    SectionHdr { text: "QUICK ACCENT SWATCHES" }
                    RowLayout {
                      Layout.fillWidth: true
                      spacing: 8
                      SwatchBtn { swatchColor: "#63d0df"; active: settingsMenu.curMode === "custom" && settingsMenu.curCustom.accent === "#63d0df"; onClicked: root.setHudKv(["theme_mode=custom", "custom_colors.accent=#63d0df"], "Accent: COSMIC Cyan") }
                      SwatchBtn { swatchColor: "#f6c967"; active: settingsMenu.curMode === "custom" && settingsMenu.curCustom.accent === "#f6c967"; onClicked: root.setHudKv(["theme_mode=custom", "custom_colors.accent=#f6c967"], "Accent: Ouros Gold") }
                      SwatchBtn { swatchColor: "#34d399"; active: settingsMenu.curMode === "custom" && settingsMenu.curCustom.accent === "#34d399"; onClicked: root.setHudKv(["theme_mode=custom", "custom_colors.accent=#34d399"], "Accent: Emerald") }
                      SwatchBtn { swatchColor: "#c084fc"; active: settingsMenu.curMode === "custom" && settingsMenu.curCustom.accent === "#c084fc"; onClicked: root.setHudKv(["theme_mode=custom", "custom_colors.accent=#c084fc"], "Accent: Neon Purple") }
                      SwatchBtn { swatchColor: "#f7768e"; active: settingsMenu.curMode === "custom" && settingsMenu.curCustom.accent === "#f7768e"; onClicked: root.setHudKv(["theme_mode=custom", "custom_colors.accent=#f7768e"], "Accent: Crimson") }
                      SwatchBtn { swatchColor: "#fb923c"; active: settingsMenu.curMode === "custom" && settingsMenu.curCustom.accent === "#fb923c"; onClicked: root.setHudKv(["theme_mode=custom", "custom_colors.accent=#fb923c"], "Accent: Amber") }
                      SwatchBtn { swatchColor: "#e6f4f8"; active: settingsMenu.curMode === "custom" && settingsMenu.curCustom.accent === "#e6f4f8"; onClicked: root.setHudKv(["theme_mode=custom", "custom_colors.accent=#e6f4f8"], "Accent: Pure White") }
                      Item { Layout.fillWidth: true }
                    }

                    SectionHdr { text: "QUICK BACKGROUND SWATCHES" }
                    RowLayout {
                      Layout.fillWidth: true
                      spacing: 8
                      SwatchBtn { swatchColor: "#120004"; active: settingsMenu.curMode === "custom" && settingsMenu.curCustom.bg === "#120004"; onClicked: root.setHudKv(["theme_mode=custom", "custom_colors.bg=#120004", "custom_colors.card=#22080f"], "BG: COSMIC Burgundy") }
                      SwatchBtn { swatchColor: "#0d1012"; active: settingsMenu.curMode === "custom" && settingsMenu.curCustom.bg === "#0d1012"; onClicked: root.setHudKv(["theme_mode=custom", "custom_colors.bg=#0d1012", "custom_colors.card=#161b1f"], "BG: Obsidian") }
                      SwatchBtn { swatchColor: "#0b1016"; active: settingsMenu.curMode === "custom" && settingsMenu.curCustom.bg === "#0b1016"; onClicked: root.setHudKv(["theme_mode=custom", "custom_colors.bg=#0b1016", "custom_colors.card=#111822"], "BG: Deep Navy") }
                      SwatchBtn { swatchColor: "#130a24"; active: settingsMenu.curMode === "custom" && settingsMenu.curCustom.bg === "#130a24"; onClicked: root.setHudKv(["theme_mode=custom", "custom_colors.bg=#130a24", "custom_colors.card=#1f1238"], "BG: Cyber Purple") }
                      SwatchBtn { swatchColor: "#071410"; active: settingsMenu.curMode === "custom" && settingsMenu.curCustom.bg === "#071410"; onClicked: root.setHudKv(["theme_mode=custom", "custom_colors.bg=#071410", "custom_colors.card=#0d221b"], "BG: Forest") }
                      Item { Layout.fillWidth: true }
                    }

                    SectionHdr { text: "BAR OPACITY" }
                    RowLayout {
                      Layout.fillWidth: true
                      spacing: 6
                      ActionBtn {
                        implicitWidth: 44
                        text: "−"
                        onClicked: {
                          var next = Math.max(0.50, Math.round((settingsMenu.curOpacity - 0.05) * 100) / 100);
                          root.setHudKv(["opacity=" + next.toFixed(2)], "Opacity " + Math.round(next * 100) + "%");
                        }
                      }
                      Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 30
                        radius: 6
                        color: root.colCard
                        border.width: 1
                        border.color: root.colCardBorder
                        Text {
                          anchors.centerIn: parent
                          text: Math.round(settingsMenu.curOpacity * 100) + "%" + (root.hudCfg.opacity === null || root.hudCfg.opacity === undefined ? " (Dock)" : "")
                          color: root.colCyan
                          font.family: root.hudFont
                          font.pixelSize: 12
                          font.bold: true
                        }
                      }
                      ActionBtn {
                        implicitWidth: 44
                        text: "+"
                        onClicked: {
                          var next = Math.min(1.00, Math.round((settingsMenu.curOpacity + 0.05) * 100) / 100);
                          root.setHudKv(["opacity=" + next.toFixed(2)], "Opacity " + Math.round(next * 100) + "%");
                        }
                      }
                      ActionBtn {
                        active: root.hudCfg.opacity === null || root.hudCfg.opacity === undefined
                        text: "Match Dock"
                        onClicked: root.setHudKv(["opacity=null"], "Opacity: Match Dock")
                      }
                    }
                  }

                  // TAB 2: SIZE & LAYOUT
                  ColumnLayout {
                    visible: root.settingsTab === "layout"
                    Layout.fillWidth: true
                    spacing: 8

                    SectionHdr { text: "BAR HEIGHT (28–56px)" }
                    RowLayout {
                      Layout.fillWidth: true
                      spacing: 6
                      ActionBtn { implicitWidth: 54; text: "−"; onClicked: root.setHudKv(["bar_height=" + Math.max(28, root.barHeightCfg - 2)], "Bar Height") }
                      Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 30
                        radius: 6
                        color: root.colCard
                        border.width: 1
                        border.color: root.colCardBorder
                        Text { anchors.centerIn: parent; text: root.barHeightCfg + " px"; color: root.colCyan; font.family: root.hudFont; font.pixelSize: 12; font.bold: true }
                      }
                      ActionBtn { implicitWidth: 54; text: "+"; onClicked: root.setHudKv(["bar_height=" + Math.min(56, root.barHeightCfg + 2)], "Bar Height") }
                    }

                    SectionHdr { text: "FONT SIZE (10–20px)" }
                    RowLayout {
                      Layout.fillWidth: true
                      spacing: 6
                      ActionBtn { implicitWidth: 54; text: "−"; onClicked: root.setHudKv(["font_size=" + Math.max(10, root.fontSizeCfg - 1)], "Font Size") }
                      Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 30
                        radius: 6
                        color: root.colCard
                        border.width: 1
                        border.color: root.colCardBorder
                        Text { anchors.centerIn: parent; text: root.fontSizeCfg + " px"; color: root.colCyan; font.family: root.hudFont; font.pixelSize: 12; font.bold: true }
                      }
                      ActionBtn { implicitWidth: 54; text: "+"; onClicked: root.setHudKv(["font_size=" + Math.min(20, root.fontSizeCfg + 1)], "Font Size") }
                    }

                    SectionHdr { text: "CORNER RADIUS (0–18px)" }
                    RowLayout {
                      Layout.fillWidth: true
                      spacing: 6
                      ActionBtn { implicitWidth: 54; text: "−"; onClicked: root.setHudKv(["pill_radius=" + Math.max(0, root.pillRadiusCfg - 2)], "Corner Radius") }
                      Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 30
                        radius: 6
                        color: root.colCard
                        border.width: 1
                        border.color: root.colCardBorder
                        Text { anchors.centerIn: parent; text: root.pillRadiusCfg + " px"; color: root.colCyan; font.family: root.hudFont; font.pixelSize: 12; font.bold: true }
                      }
                      ActionBtn { implicitWidth: 54; text: "+"; onClicked: root.setHudKv(["pill_radius=" + Math.min(18, root.pillRadiusCfg + 2)], "Corner Radius") }
                    }

                    SectionHdr { text: "BAR POSITION & STYLE" }
                    RowLayout {
                      Layout.fillWidth: true
                      spacing: 6
                      ActionBtn { Layout.fillWidth: true; active: root.barPositionCfg !== "bottom"; text: "Top"; onClicked: root.setHudKv(["position=top"], "Position: Top") }
                      ActionBtn { Layout.fillWidth: true; active: root.barPositionCfg === "bottom"; text: "Bottom"; onClicked: root.setHudKv(["position=bottom"], "Position: Bottom") }
                    }
                    RowLayout {
                      Layout.fillWidth: true
                      spacing: 6
                      ActionBtn { Layout.fillWidth: true; active: !root.isFloatingCfg; text: "Docked"; onClicked: root.setHudKv(["floating=false"], "Style: Docked") }
                      ActionBtn { Layout.fillWidth: true; active: root.isFloatingCfg; text: "Floating"; onClicked: root.setHudKv(["floating=true"], "Style: Floating") }
                    }
                  }

                  // TAB 3: MODULES
                  ColumnLayout {
                    visible: root.settingsTab === "modules"
                    Layout.fillWidth: true
                    spacing: 8

                    SectionHdr { text: "VISIBLE HUD MODULES" }
                    GridLayout {
                      Layout.fillWidth: true
                      columns: 2
                      columnSpacing: 6
                      rowSpacing: 6
                      Repeater {
                        model: [
                          { key: "workspaces", label: "Workspaces" },
                          { key: "apps", label: "Apps" },
                          { key: "clock", label: "Clock" },
                          { key: "weather", label: "Weather" },
                          { key: "tides_moon", label: "Tides & Moon" },
                          { key: "update", label: "Updates" },
                          { key: "ai", label: "AI" },
                          { key: "dev", label: "Dev" },
                          { key: "defense", label: "Defense" },
                          { key: "notifications", label: "Notifications" },
                          { key: "hardware", label: "Hardware" },
                          { key: "network", label: "Network" },
                          { key: "bluetooth", label: "Bluetooth" },
                          { key: "audio", label: "Audio" },
                          { key: "battery", label: "Battery" },
                          { key: "power", label: "Power" }
                        ]
                        delegate: ActionBtn {
                          required property var modelData
                          property bool on: root.modEnabled(modelData.key)
                          Layout.fillWidth: true
                          active: on
                          accentColor: on ? root.colCyan : root.colMuted
                          text: (on ? "● " : "○ ") + modelData.label
                          onClicked: root.setHudKv(["modules." + modelData.key + "=" + (on ? "false" : "true")], modelData.label + (on ? " OFF" : " ON"))
                        }
                      }
                    }
                  }

                  // TAB 4: ICONS & BUTTONS
                  ColumnLayout {
                    visible: root.settingsTab === "buttons"
                    Layout.fillWidth: true
                    spacing: 8

                    SectionHdr { text: "ICON STYLE" }
                    RowLayout {
                      Layout.fillWidth: true
                      spacing: 6
                      ActionBtn { Layout.fillWidth: true; active: root.iconStyleCfg === "nerd"; text: "Nerd Font"; onClicked: root.setHudKv(["icon_style=nerd"], "Icons: Nerd Font") }
                      ActionBtn { Layout.fillWidth: true; active: root.iconStyleCfg === "minimal"; text: "Minimal"; onClicked: root.setHudKv(["icon_style=minimal"], "Icons: Minimal") }
                      ActionBtn { Layout.fillWidth: true; active: root.iconStyleCfg === "emoji"; text: "Emoji"; onClicked: root.setHudKv(["icon_style=emoji"], "Icons: Emoji") }
                    }

                    SectionHdr { text: "QUICK-ADD BAR SHORTCUTS" }
                    GridLayout {
                      Layout.fillWidth: true
                      columns: 2
                      columnSpacing: 6
                      rowSpacing: 6
                      ActionBtn { Layout.fillWidth: true; active: root.hasCustomButton("term"); text: "󰆍 Terminal"; onClicked: root.toggleCustomButton("term", "󰆍", "Term", "cosmic-term") }
                      ActionBtn { Layout.fillWidth: true; active: root.hasCustomButton("code"); text: "󰨞 VS Codium"; onClicked: root.toggleCustomButton("code", "󰨞", "Code", "codium") }
                      ActionBtn { Layout.fillWidth: true; active: root.hasCustomButton("web"); text: "󰈹 Browser"; onClicked: root.toggleCustomButton("web", "󰈹", "Web", "xdg-open https://") }
                      ActionBtn { Layout.fillWidth: true; active: root.hasCustomButton("dash"); text: "󰕮 Dashboard"; onClicked: root.toggleCustomButton("dash", "󰕮", "Dash", "xdg-open http://127.0.0.1:${toString (getRegistryPort "dashboard")}") }
                      ActionBtn { Layout.fillWidth: true; active: root.hasCustomButton("files"); text: "󰉋 Files"; onClicked: root.toggleCustomButton("files", "󰉋", "Files", "cosmic-files") }
                      ActionBtn { Layout.fillWidth: true; active: root.hasCustomButton("btop"); text: "󰍛 Sys Monitor"; onClicked: root.toggleCustomButton("btop", "󰍛", "btop", "cosmic-term -e btop") }
                    }

                    SectionHdr {
                      visible: (root.hudCfg.custom_buttons && root.hudCfg.custom_buttons.length > 0) ? true : false
                      text: "ACTIVE CUSTOM BUTTONS"
                    }
                    Repeater {
                      model: (root.hudCfg && root.hudCfg.custom_buttons) ? root.hudCfg.custom_buttons : []
                      delegate: Rectangle {
                        required property var modelData
                        Layout.fillWidth: true
                        implicitHeight: 30
                        radius: 6
                        color: root.colCard
                        border.width: 1
                        border.color: root.colCardBorder
                        RowLayout {
                          anchors.fill: parent
                          anchors.leftMargin: 10
                          anchors.rightMargin: 6
                          spacing: 6
                          Text {
                            text: (modelData.icon ? (modelData.icon + " ") : "") + modelData.label
                            color: root.colCyan
                            font.family: root.hudFont
                            font.pixelSize: 12
                            font.bold: true
                          }
                          Text {
                            Layout.fillWidth: true
                            text: modelData.cmd ? modelData.cmd.join(" ") : ""
                            color: root.colMuted
                            font.family: root.hudFont
                            font.pixelSize: 10
                            elide: Text.ElideRight
                          }
                          ActionBtn {
                            danger: true
                            implicitWidth: 26
                            implicitHeight: 22
                            text: "✕"
                            onClicked: root.runAction("Remove " + modelData.label, [root.telemetryBin, "--remove-button", modelData.id])
                          }
                        }
                      }
                    }
                  }

                  // Settings Footer
                  RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    spacing: 6
                    ActionBtn {
                      Layout.fillWidth: true
                      text: "↺ Reset to COSMIC Auto"
                      onClicked: root.runAction("Reset to COSMIC Auto", [root.telemetryBin, "--reset-config"])
                    }
                    ActionBtn {
                      Layout.fillWidth: true
                      text: "✎ Open hud.json"
                      onClicked: {
                        root.launchDetached(["cosmic-term", "-e", "bash", "-c", "''${EDITOR:-nano} \"$HOME/.config/ouros/hud.json\""]);
                        root.closeMenu();
                      }
                    }
                  }
                }

                // Action Status Footer
                Text {
                  visible: root.actionStatus !== ""
                  Layout.fillWidth: true
                  text: root.actionStatus
                  color: root.actionStatus.indexOf("✕") === 0 ? root.colRose : root.colEmerald
                  font.family: root.hudFont
                  font.pixelSize: 11
                  elide: Text.ElideRight
                }
              }
            }
          }
        }
      }
    '';
  };

  # ---- Core user packages -------------------------------------------------
  xdg.configFile."waybar/config.jsonc" = {
    onChange = "${pkgs.systemd}/bin/systemctl --user try-restart ouros-waybar.service || true";
    text = ''
      {
        "reload_style_on_change": true,
        "layer": "top",
        "position": "top",
        "spacing": 0,
        "height": 36,
        "modules-left": ["custom/ouros", "custom/workspaces", "custom/applications"],
        "modules-center": ["clock", "custom/weather", "custom/update"],
        "modules-right": [
          "group/tray-expander",
          "bluetooth",
          "network",
          "pulseaudio",
          "cpu",
          "battery"
        ],
        "custom/ouros": {
          "format": "◆ OUROS",
          "on-click": "cosmic-term -e ouros-menu",
          "on-click-right": "cosmic-term",
          "tooltip-format": "Ouros Menu (Super + Alt + Space)\nRight-click: Terminal"
        },
        "custom/workspaces": {
          "format": "󰨑  Workspaces",
          "on-click": "cosmic-workspaces",
          "tooltip-format": "COSMIC Workspaces Overview"
        },
        "custom/applications": {
          "format": "󰀻  Applications",
          "on-click": "cosmic-app-library",
          "on-click-right": "cosmic-launcher",
          "tooltip-format": "Applications Library\nRight-click: Quick Launcher (Super + Space)"
        },
        "clock": {
          "format": "{:L%A %H:%M}",
          "format-alt": "{:L%d %B W%V %Y}",
          "tooltip": false,
          "on-click-right": "ouros-weather-hud"
        },
        "custom/weather": {
          "exec": "ouros-waybar-weather",
          "return-type": "json",
          "interval": 60,
          "on-click": "ouros-weather-hud"
        },
        "custom/update": {
          "format": "",
          "exec": "ouros-update-available --check 2>/dev/null || true",
          "on-click": "cosmic-term -e ouros-update",
          "tooltip-format": "Ouros update available — click to run ouros-update",
          "interval": 3600
        },
        "group/tray-expander": {
          "orientation": "inherit",
          "drawer": {
            "transition-duration": 400,
            "children-class": "tray-group-item"
          },
          "modules": ["custom/expand-icon", "tray"]
        },
        "custom/expand-icon": {
          "format": "",
          "tooltip": false
        },
        "tray": {
          "icon-size": 16,
          "spacing": 10
        },
        "bluetooth": {
          "format": "",
          "format-off": "󰂲",
          "format-disabled": "󰂲",
          "format-connected": "󰂱",
          "format-no-controller": "",
          "tooltip-format": "Devices connected: {num_connections}\nClick: Ouros Bluetooth HUD · Right-click: COSMIC Bluetooth",
          "tooltip-format-connected": "{device_enumerate}",
          "tooltip-format-enumerate-connected": "{device_alias} ({device_battery_percentage}%)",
          "on-click": "ouros-hud-popups --mode bluetooth",
          "on-click-right": "cosmic-settings bluetooth"
        },
        "network": {
          "format-icons": ["󰤯", "󰤟", "󰤢", "󰤥", "󰤨"],
          "format": "{icon}",
          "format-wifi": "{icon}",
          "format-ethernet": "󰀂",
          "format-disconnected": "󰤮",
          "tooltip-format-wifi": "{essid} ({frequency} GHz · {signalStrength}%)\nIP: {ipaddr} · ↓{bandwidthDownBytes} ↑{bandwidthUpBytes}\nClick: Ouros Network & DNS-over-TLS HUD · Right-click: nmtui",
          "tooltip-format-ethernet": "Ethernet {ifname} · IP: {ipaddr}\n↓{bandwidthDownBytes} ↑{bandwidthUpBytes}",
          "tooltip-format-disconnected": "Disconnected — click to open Ouros Network HUD",
          "interval": 3,
          "spacing": 1,
          "on-click": "ouros-net-hud",
          "on-click-right": "cosmic-term -e nmtui"
        },
        "pulseaudio": {
          "format": "{icon}",
          "on-click": "ouros-hud-popups --mode audio",
          "on-click-right": "wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle",
          "tooltip-format": "Playing at {volume}% ({desc})\nScroll: ±5% · Right-click: mute · Click: Ouros Audio HUD",
          "scroll-step": 5,
          "format-muted": "",
          "format-icons": {
            "headphone": "",
            "headset": "",
            "default": ["", "", ""]
          }
        },
        "cpu": {
          "interval": 5,
          "format": "󰍛",
          "tooltip-format": "CPU: {usage}% · Load: {load}\nClick: btop · Right-click: Terminal",
          "on-click": "cosmic-term -e btop",
          "on-click-right": "cosmic-term"
        },
        "battery": {
          "format": "{capacity}% {icon}",
          "format-discharging": "{icon}",
          "format-charging": "{icon}",
          "format-plugged": "",
          "format-icons": {
            "charging": ["󰢜", "󰂆", "󰂇", "󰂈", "󰢝", "󰂉", "󰢞", "󰂊", "󰂋", "󰂅"],
            "default": ["󰁺", "󰁻", "󰁼", "󰁽", "󰁾", "󰁿", "󰂀", "󰂁", "󰂂", "󰁹"]
          },
          "format-full": "󰂅",
          "tooltip-format-discharging": "{power:>1.0f}W↓ {capacity}% ({timeTo})\nClick: Ouros Power/System Menu",
          "tooltip-format-charging": "{power:>1.0f}W↑ {capacity}% ({timeTo})\nClick: Ouros Power/System Menu",
          "interval": 5,
          "on-click": "ouros-hud-popups --mode power",
          "on-click-right": "ouros-power status | xargs -0 notify-send -u low 'Ouros Power'",
          "states": {
            "warning": 20,
            "critical": 10
          }
        }
      }
    '';
  };

  xdg.configFile."waybar/style.css".text = ''
    * {
      background-color: transparent;
      color: #e6f4f8;
      border: none;
      border-radius: 0;
      min-height: 0;
      font-family: "JetBrainsMono Nerd Font", monospace;
      font-size: 14px;
    }
    window#waybar {
      background-color: rgba(11, 16, 22, 0.90);
      border-bottom: 1px solid rgba(34, 211, 238, 0.35);
    }
    .modules-left { margin-left: 10px; }
    .modules-right { margin-right: 12px; }
    #custom-ouros {
      color: #f6c967;
      font-weight: 700;
      padding: 0 10px 0 4px;
    }
    #custom-workspaces,
    #custom-applications {
      color: #cce9f5;
      padding: 2px 10px;
      margin: 4px 4px;
      border-radius: 6px;
    }
    #custom-workspaces:hover,
    #custom-applications:hover {
      background-color: rgba(34, 211, 238, 0.16);
      color: #22d3ee;
    }
    #clock {
      margin-left: 10px;
      color: #e6f4f8;
      font-weight: 600;
    }
    #custom-weather {
      margin: 0 10px;
      color: #22d3ee;
      font-weight: 600;
    }
    #custom-weather.unavailable { min-width: 0; margin: 0; padding: 0; }
    #custom-update {
      color: #f6c967;
      font-size: 14px;
      margin: 0 8px;
    }
    #tray { margin-right: 16px; }
    #custom-expand-icon {
      margin-right: 16px;
      color: #64748b;
      font-size: 13px;
    }
    #bluetooth,
    #network,
    #pulseaudio,
    #cpu,
    #battery {
      font-size: 16px;
      padding: 0 9px;
      color: #22d3ee;
    }
    #bluetooth:hover,
    #network:hover,
    #pulseaudio:hover,
    #cpu:hover,
    #battery:hover {
      background-color: rgba(34, 211, 238, 0.14);
      border-radius: 6px;
    }
    #network.disconnected { color: #f7768e; }
    #battery { font-size: 14px; }
    #battery.warning { color: #f6c967; }
    #battery.critical { color: #f7768e; }
    tooltip {
      background-color: #0b1016;
      border: 1px solid #22d3ee;
      border-radius: 8px;
      padding: 8px 10px;
    }
    tooltip label {
      color: #e6f4f8;
      font-size: 13px;
    }
  '';

  systemd.user.services.ouros-quickshell = {
    Unit = {
      Description = "Ouros Quickshell QML Developer HUD";
      After = ["graphical-session.target"];
      PartOf = ["graphical-session.target"];
      Conflicts = ["ouros-waybar.service"];
      X-Restart-Triggers = [
        config.xdg.configFile."quickshell/ouros/shell.qml".source
      ];
    };
    Service = {
      ExecStart = "${pkgs.quickshell}/bin/quickshell -p ${config.xdg.configHome}/quickshell/ouros";
      Restart = "on-failure";
      RestartSec = 2;
    };
    Install.WantedBy = ["graphical-session.target"];
  };

  systemd.user.services.ouros-notification-tap = {
    Unit = {
      Description = "Ouros Passive D-Bus Desktop Notification History Tap";
      After = ["graphical-session.target"];
      PartOf = ["graphical-session.target"];
    };
    Service = {
      Environment = ["DBUS_MONITOR_BIN=${pkgs.dbus}/bin/dbus-monitor"];
      ExecStart = "${ourosNotificationTap}/bin/ouros-notification-tap";
      Restart = "on-failure";
      RestartSec = 3;
    };
    Install.WantedBy = ["graphical-session.target"];
  };

  systemd.user.services.ouros-waybar = {
    Unit = {
      Description = "Ouros Omarchy-Parity Waybar Top HUD (fallback via ouros-hud-switch waybar)";
      After = ["graphical-session.target"];
      PartOf = ["graphical-session.target"];
      X-Restart-Triggers = [
        config.xdg.configFile."waybar/config.jsonc".source
        config.xdg.configFile."waybar/style.css".source
      ];
    };
    Service = {
      ExecStart = "${pkgs.waybar}/bin/waybar";
      Restart = "on-failure";
      RestartSec = 2;
    };
    Install.WantedBy = [];
  };

  home.packages = with pkgs; [
    quickshell
    waybar
    gtk-layer-shell
    (pkgs.writeShellScriptBin "ouros-net-hud" ''
      export GI_TYPELIB_PATH="${aqTopbarTrayTypelibPath}:${pkgs.gtk-layer-shell}/lib/girepository-1.0"
      export LD_PRELOAD="${pkgs.gtk-layer-shell}/lib/libgtk-layer-shell.so''${LD_PRELOAD:+:$LD_PRELOAD}"
      exec ${aqTopbarTrayPython}/bin/python3 ${../../scripts/system/ouros-net-hud} "$@"
    '')
    (pkgs.writeShellScriptBin "ouros-hud-popups" ''
      export GI_TYPELIB_PATH="${aqTopbarTrayTypelibPath}:${pkgs.gtk-layer-shell}/lib/girepository-1.0"
      export LD_PRELOAD="${pkgs.gtk-layer-shell}/lib/libgtk-layer-shell.so''${LD_PRELOAD:+:$LD_PRELOAD}"
      exec ${aqTopbarTrayPython}/bin/python3 ${../../scripts/system/ouros-hud-popups} "$@"
    '')
    (pkgs.writeShellScriptBin "ouros-weather-hud" ''
      export GI_TYPELIB_PATH="${aqTopbarTrayTypelibPath}:${pkgs.gtk-layer-shell}/lib/girepository-1.0"
      export LD_PRELOAD="${pkgs.gtk-layer-shell}/lib/libgtk-layer-shell.so''${LD_PRELOAD:+:$LD_PRELOAD}"
      exec ${aqTopbarTrayPython}/bin/python3 ${../../scripts/system/ouros-weather-hud} "$@"
    '')
    zensical # S9 Owner User Manual
    eww # S9 COSMIC Wayland cheat-sheet HUD

    # Search / text processing
    ripgrep
    fd
    jq
    yq-go

    # Archives
    unzip
    p7zip

    # Network
    wget
    curl
    socat
    github-mcp-server # GitHub MCP server for Claude/Codex agent GitHub tool access

    # System inspection / modern CLI tools
    htop
    btop
    lsof
    pciutils
    usbutils
    nvme-cli
    smartmontools
    bubblewrap
    eza
    bat
    dust
    duf

    # Core dev/tooling runtimes (critical for quick-deploy workflows)
    git
    gh
    tree
    file
    xxd
    nodejs
    chromium
    go
    rustc
    cargo
    clippy
    rustfmt
    ruby
    # vscodium is installed via programs.vscodium below; listing it here too
    # would create a duplicate entry in the nix profile.
    # neovim is provided by system packages; avoid duplicate nvim.desktop.

    # Agentic CLI tools (Token-optimized for AI agents)
    (pkgs.callPackage ../pkgs/agentic-tools.nix {})

    # llama-cpp is provided at system level by nix/modules/roles/ai-stack.nix
    # (environment.systemPackages) from the single overlaid llamaPkg derivation so
    # user PATH never shadows the pinned Vulkan llama-server with un-overlaid nixpkgs.

    # Nix utilities
    nix-tree
    nix-diff
    nvd

    # Nix tooling — also on the VSCodium wrapper PATH (vsWrapperPath above)
    nil
    alejandra
    deadnix
    statix

    # Shell linting — used by the shellcheck VSCodium extension
    shellcheck

    # Nerd font required for Powerlevel10k glyphs in terminal prompts.
    nerd-fonts.meslo-lg

    # Terminal markdown viewer
    glow

    # Python AI/dev toolchain expected by system health checks
    # Shared CLI deps (nix/lib/cli-python-packages.nix) + heavy ML/dev extras.
    # This env shadows the system python3 on PATH, so it MUST include the shared set;
    # packages in the shared list (pytest, httpx, pydantic, ...) are owned there, not repeated here.
    (python3.withPackages (ps:
      (import ../lib/cli-python-packages.nix ps)
      ++ (with ps; [
        pandas
        numpy
        ps."scikit-learn"
        torch
        openai
        anthropic
        langchain
        ps."qdrant-client"
        ps."sentence-transformers"
        polars
        black
        ruff
        mypy
        ps."pytest-cov"
        ps."pytest-xdist"
        ps.trio
        ps.requests
        # Note: pytest-anyio doesn't exist in nixpkgs; anyio includes pytest plugin
        jupyterlab
        notebook
        transformers
        accelerate
        datasets
        # tensorflow: dropped on 26.11 — its google-pasta dep is marked
        # unsupported on python3.14. Install via project-local venv when needed.
        # `llama-index` and `llama-index-cli` currently install the same
        # `bin/llamaindex-cli` entrypoint, which breaks buildEnv with a path
        # collision during Home Manager activation.
        # Install llama-index via project-local virtualenv/pip when needed.
        chromadb
        faiss
        dask
        # Gradio v5 is currently marked insecure in nixpkgs; keep it out of the
        # always-installed Home Manager Python bundle and use a project venv
        # when a demo UI explicitly needs it.
        # Playwright for browser automation — uses system chromium (no download needed)
        playwright
      ])))

    # Continue CLI — AI-powered coding assistant for the terminal
    continueCli

    # Lightweight fallback editor (override in per-host home.nix)
    micro
  ];

  # ---- Git -----------------------------------------------------------------
  programs.git = {
    enable = true;
    settings = {
      # user.name and user.email are intentionally NOT set here — they are
      # written directly to ~/.gitconfig by nixos-quick-deploy.sh so the user
      # can change them with `git config --global` without a switch clobbering them.
      init.defaultBranch = "main";
      pull.rebase = true;
      push.autoSetupRemote = true;
      core.autocrlf = "input";
      diff.colorMoved = "default";
      alias = {
        st = "status";
        co = "checkout";
        br = "branch";
        ci = "commit";
        unstage = "reset HEAD --";
        last = "log -1 HEAD";
        visual = "log --oneline --graph --decorate --all";
      };
    };
  };

  programs.gpg.enable = true;
  services.gpg-agent = {
    enable = true;
    enableSshSupport = false;
    enableExtraSocket = true;
    defaultCacheTtl = 3600;
    defaultCacheTtlSsh = 3600;
    pinentry.package = pkgs.pinentry-gnome3;
  };
  programs.password-store = {
    enable = true;
    package = pkgs.pass;
  };
  services.gnome-keyring = {
    enable = true;
    components = [
      "pkcs11"
      "secrets"
      "ssh"
    ];
  };

  # ---- Zsh ----------------------------------------------------------------
  programs.zsh = {
    enable = true;
    dotDir = "${config.xdg.configHome}/zsh";
    autosuggestion.enable = true;
    syntaxHighlighting.enable = true;
    enableCompletion = true;
    history = {
      size = 50000;
      save = 50000;
      ignoreDups = true;
      share = true;
      extended = true;
    };
    shellAliases = {
      ll = "ls -lah";
      la = "ls -A";
      gs = "git status";
      gd = "git diff";
      gl = "git log --oneline --graph --decorate -20";
      # NixOS rebuild shortcuts — nrs runs preflight first (which now includes checkout check)
      nrs = "scripts/governance/check-deploy-source.sh && scripts/governance/pre-rebuild-preflight.sh && sudo nixos-rebuild switch --flake .#$(hostname)-ai-dev";
      nrb = "scripts/governance/check-deploy-source.sh && sudo nixos-rebuild boot --flake .#$(hostname)-ai-dev";
      nrd = "sudo nixos-rebuild dry-build --flake .#$(hostname)-ai-dev";
      # AI CLI tools. No alias named `continue`: it shadows the shell keyword, so an
      # interactive `for ...; do ... || continue; done` launched the Continue CLI (cn).
      # Agentic CLI Tools (Token-optimized)
      ag = "agrep";
      al = "als";
      ac = "acat";
      as = "asum";
      ad = "adiff";
      # Llama.cpp & Local Agent CLI tools
      lc = "llama-cli";
      lsrv = "llama-server";
      aq-loop = "aq-agent-loop";
      # pi-coding-agent wired to local switchboard (OpenAI-compatible proxy at :8085)
      pi = "OPENAI_BASE_URL=\"http://127.0.0.1:${toString aiSwitchboardPort}/v1\" OPENAI_API_KEY=dummy $HOME/.npm-global/bin/pi --provider openai";
    };

    # mkOrder 550 places this block before compinit (priority 550 = "before
    # completion init" in home-manager 25.11's lines-based initContent ordering).
    # P10K instant prompt must run before compinit and any terminal output.
    initContent = lib.mkOrder 550 ''
      # Powerlevel10k instant prompt — must run before compinit and any output.
      if [[ -r "''${XDG_CACHE_HOME:-$HOME/.cache}/p10k-instant-prompt-''${(%):-%n}.zsh" ]]; then
        source "''${XDG_CACHE_HOME:-$HOME/.cache}/p10k-instant-prompt-''${(%):-%n}.zsh"
      fi

      # Load Powerlevel10k theme and user config.
      source ${pkgs.zsh-powerlevel10k}/share/zsh-powerlevel10k/powerlevel10k.zsh-theme

      # First interactive shell after switch: run wizard, then run
      # `p10k configure` to generate $ZDOTDIR/.p10k.zsh (wizard only writes vars).
      _p10k_file="''${ZDOTDIR:-$HOME}/.p10k.zsh"
      [[ ! -f "$_p10k_file" && -f "$HOME/.p10k.zsh" ]] && _p10k_file="$HOME/.p10k.zsh"
      if [[ -o interactive ]] && [[ -t 0 ]] && [[ -t 1 ]] && [[ -f "$HOME/.config/p10k/.pending-first-run" || ! -f "$_p10k_file" ]]; then
        mkdir -p "$HOME/.config/p10k"
        _p10k_marker="$HOME/.config/p10k/.configured"
        _p10k_wizard="$HOME/.local/bin/p10k-setup-wizard.sh"
        _p10k_pending="$HOME/.config/p10k/.pending-first-run"
        if [[ ! -f "$_p10k_marker" ]] && [[ -x "$_p10k_wizard" ]]; then
          "$_p10k_wizard" || true
        fi
        if [[ ! -f "$_p10k_file" ]] && (( ''${+functions[p10k]} )); then
          p10k configure
        fi
        [[ -f "''${ZDOTDIR:-$HOME}/.p10k.zsh" ]] && _p10k_file="''${ZDOTDIR:-$HOME}/.p10k.zsh"
        [[ -f "$_p10k_file" ]] && rm -f "$_p10k_pending"
        unset _p10k_marker _p10k_wizard _p10k_pending
      fi

      [[ ! -f "$_p10k_file" ]] || source "$_p10k_file"
      unset _p10k_file

      # NixOS rebuild functions with checkout freshness guard
      # nrs-force: rebuild immediately, bypassing pre-rebuild preflight but NOT the deploy-source/checkout guards
      nrs-force() {
        local _repo="''${REPO:-.}"
        bash "$_repo/scripts/governance/check-deploy-source.sh" "$_repo" || return $?
        bash "$_repo/scripts/governance/check-checkout-fresh.sh" || return $?
        sudo nixos-rebuild switch --flake "$_repo#$(hostname)-ai-dev"
      }

      # hms: home-manager switch with checkout freshness guard
      hms() {
        local _repo="''${REPO:-.}"
        bash "$_repo/scripts/governance/check-deploy-source.sh" "$_repo" || return $?
        bash "$_repo/scripts/governance/check-checkout-fresh.sh" || return $?
        home-manager switch --flake "$_repo#${config.home.username}-$(hostname)"
      }

      # Phase 86 — HITL alert indicator
      # Prints "[ ATTN: N PENDING ALERT(S) ]" before each prompt if human_gate
      # items are waiting in the attention queue.
      _aq_alert_precmd() {
        local _attn="$HOME/Documents/NixOS-Dev-Quick-Deploy/.agents/attention/ATTENTION.json"
        [[ -f "$_attn" ]] || return 0
        local _n
        _n=$(jq '[.alerts[] | select(.status=="pending")] | length' "$_attn" 2>/dev/null) || return 0
        (( _n > 0 )) && print -P "%F{red}%B[ ATTN: $_n PENDING ALERT(S) — run aq-alerts ]%b%f"
      }
      precmd_functions+=(_aq_alert_precmd)

    '';
  };

  # Queue first-run prompt setup for the next interactive terminal after
  # each switch when neither ~/.config/zsh/.p10k.zsh nor ~/.p10k.zsh exists.
  home.activation.queueP10kFirstRun = lib.hm.dag.entryAfter ["writeBoundary"] ''
    _p10k_cfg_dir="$HOME/.config/p10k"
    _p10k_pending="$_p10k_cfg_dir/.pending-first-run"
    mkdir -p "$_p10k_cfg_dir"
    if [ ! -f "$HOME/.config/zsh/.p10k.zsh" ] && [ ! -f "$HOME/.p10k.zsh" ]; then
      : > "$_p10k_pending"
    else
      rm -f "$_p10k_pending"
    fi
    unset _p10k_cfg_dir _p10k_pending
  '';

  # Remove legacy Starship bootstrap lines from pre-migration ~/.zshrc files.
  # Prompt is managed by Powerlevel10k in this repository baseline.
  home.activation.removeLegacyStarshipBootstrap = lib.hm.dag.entryAfter ["writeBoundary"] ''
    zshrc="$HOME/.zshrc"
    if [ -f "$zshrc" ] && [ ! -L "$zshrc" ]; then
      ${pkgs.gnused}/bin/sed -i \
        -e '/\.nix-profile\/bin\/starship/d' \
        -e '/starship init zsh/d' \
        "$zshrc"
    fi
  '';

  # ---- Direnv: auto-activate nix develop environments --------------------
  programs.direnv = {
    enable = true;
    nix-direnv.enable = true;
    enableBashIntegration = true;
    enableZshIntegration = true;
  };

  programs.zellij = {
    enable = true;
    settings = {
      theme = "default";
      simplified_ui = false;
      pane_frames = true;
      default_shell = "zsh";
      mouse_mode = true;
      copy_on_select = true;
      session_serialization = true;
      scroll_buffer_size = 10000;
    };
  };

  # ---- Continue CLI -------------------------------------------------------
  # Continue CLI is installed declaratively via nix/pkgs/continue-cli.nix.
  # Command: cn

  programs.vim = {
    enable = true;
    defaultEditor = false;
    settings = {
      number = true;
      relativenumber = true;
      expandtab = true;
      tabstop = 2;
      shiftwidth = 2;
    };
  };

  # ---- SSH client ---------------------------------------------------------
  programs.ssh = {
    enable = true;
    enableDefaultConfig = false;
    settings = {
      "*" = {
        AddKeysToAgent = "yes";
        ServerAliveInterval = 60;
        ServerAliveCountMax = 3;
        HashKnownHosts = "yes";
      };
    };
  };

  # ---- Session variables --------------------------------------------------
  home.sessionVariables = {
    EDITOR = "micro";
    VISUAL = "micro";
    PAGER = "less";
    LESS = "-FRX";
    TERMINFO = terminfoDir;
    TERMINFO_DIRS = terminfoDir;
    # npm global prefix for AI CLI tools (Continue, pi, etc.)
    NPM_CONFIG_PREFIX = "${config.home.homeDirectory}/.npm-global";
    # Playwright — use nix-installed chromium; never download browsers at runtime
    PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD = "1";
    CHROMIUM_PATH = "${pkgs.chromium}/bin/chromium";
    # Claude Code defaults its temp root to os.tmpdir() (/tmp, tmpfs here), which
    # wipes subagent transcripts and task outputs on reboot.
    CLAUDE_CODE_TMPDIR = claudeCodeTmpDir;
    # Rule 22 budget = 50k of GROWTH above the fixed first-request baseline. Measured baseline
    # is ~55k input tokens (system prompt + CLAUDE.md + tools), so 55% of a 200k window
    # (110k) is baseline + ~55k. Derived, UNVERIFIED until after home-manager switch: check
    # sessions/<id>/session-usage.json for a compaction near 110k. Env names are present in
    # the installed claude binary (strings probe in the commit body) but not in the public
    # settings schema.
    CLAUDE_CODE_AUTO_COMPACT_WINDOW = "200000";
    CLAUDE_AUTOCOMPACT_PCT_OVERRIDE = "55";
    # Wire Docker-compatible TUIs (lazydocker, docker CLI) to rootless Podman socket.
    DOCKER_HOST = "unix://$XDG_RUNTIME_DIR/podman/podman.sock";
  };

  # Same value for GUI terminals and user units (environment.d), not only login shells.
  systemd.user.sessionVariables = {
    CLAUDE_CODE_TMPDIR = claudeCodeTmpDir;
    CLAUDE_CODE_AUTO_COMPACT_WINDOW = "200000";
    CLAUDE_AUTOCOMPACT_PCT_OVERRIDE = "55"; # see the derivation above
    DOCKER_HOST = "unix://\${XDG_RUNTIME_DIR}/podman/podman.sock";
  };

  # ---- Lazygit & Lazydocker declarative TUI configuration -----------------
  xdg.configFile."lazygit/config.yml".text = ''
    gui:
      nerdFontsVersion: "3"
      showFileTree: true
      showRandomTip: false
      mouseEvents: true
      border: rounded
      theme:
        activeBorderColor:
          - "#63d0df"
          - bold
        inactiveBorderColor:
          - "#431522"
        selectedLineBgColor:
          - "#382127"
        optionsTextColor:
          - "#f6c967"
    git:
      pagers:
        - colorArg: always
          pager: delta --dark --paging=never --side-by-side --line-numbers
      autoFetch: false
    notARepository: prompt
    os:
      editPreset: micro
  '';

  xdg.configFile."lazydocker/config.yml".text = ''
    gui:
      scrollHeight: 2
      border: rounded
      theme:
        activeBorderColor:
          - "#63d0df"
          - bold
        inactiveBorderColor:
          - "#431522"
        selectedLineBgColor:
          - "#382127"
        optionsTextColor:
          - "#f6c967"
      returnImmediately: false
      wrapMainPanel: true
    logs:
      timestamps: true
      since: 60m
      tail: "200"
    commandTemplates:
      dockerCompose: podman compose
    reporting: "off"
  '';

  # Durable Claude Code state dirs. No age field: retention archives before removal
  # (S0b), so tmpfiles must never delete here.
  systemd.user.tmpfiles.rules = [
    "d ${claudeCodeStateDir} 0700 - - -"
    "d ${claudeCodeTmpDir} 0700 - - -"
    "d ${claudeCodeStateDir}/archive 0700 - - -"
  ];

  home.sessionPath = [
    "$HOME/.local/bin"
    "$HOME/.npm-global/bin" # codex, qwen, gemini, pi CLI agents
    "${repoPath}/scripts/ai"
  ];

  # =========================================================================
  # VSCodium — declarative extensions, settings, wrapper, Continue.dev
  #
  # Applies to every host/profile because VSCodium ships in all three
  # profileData.systemPackageNames lists (ai-dev, gaming, minimal).
  # Per-host home.nix files may extend userSettings or add extensions via
  # programs.vscodium.profiles.default.* using the same vsExt guard pattern.
  # =========================================================================

  # ---- programs.vscodium (vscodium) -----------------------------------------
  # The module writes ~/.config/VSCodium/User/settings.json and links
  # extensions into the VSCodium extensions directory.
  # Do NOT create home.file.".config/VSCodium/User/settings.json" in any
  # other module — that would conflict with this managed file.
  programs.vscodium = {
    enable = true;
    # vscodiumWrapped defined in let block above — extracted so the
    # activation hook can reference its store path directly.
    package = vscodiumWrapped;

    # Writable runtime extension dir is required for extensions that persist
    # state directly under their extension folder (e.g. debugpy/jupyter).
    mutableExtensionsDir = true;

    profiles.default = {
      extensions =
        # ── Nix ────────────────────────────────────────────────────────────
        vsExt "jnoortheen" "nix-ide" # Nix language + nil LSP
        # ── Python ─────────────────────────────────────────────────────────
        ++ vsExt "ms-python" "python" # Python language support
        ++ vsExt "ms-python" "black-formatter" # Python formatter
        ++ vsExt "ms-python" "vscode-pylance" # Python language server (bundles Pyright internally)
        ++ vsExt "ms-python" "debugpy" # Python debugger (declarative)
        ++ vsExt "ms-toolsai" "jupyter" # Jupyter notebooks (declarative)
        ++ vsExt "ms-toolsai" "jupyter-keymap" # Jupyter keymaps (declarative)
        ++ vsExt "ms-toolsai" "jupyter-renderers" # Jupyter renderers (declarative)
        # Bare ms-pyright.pyright removed — Pylance already includes Pyright's
        # type checker; running both causes duplicate diagnostics and conflicts.
        # ── Go ─────────────────────────────────────────────────────────────
        ++ vsExt "golang" "go" # Go language support
        # ── Rust ───────────────────────────────────────────────────────────
        ++ vsExt "rust-lang" "rust-analyzer" # Rust LSP
        # ── Git / version control ──────────────────────────────────────────
        ++ vsExt "eamodio" "gitlens" # Git supercharged
        ++ vsExt "mhutchie" "git-graph" # Git branch graph
        # ── AI coding assistant ────────────────────────────────────────────
        # All extensions below are confirmed in nixpkgs 25.11.
        # Note: Google scope uses capital G (pkgs.vscode-extensions."Google").
        ++ vsExt "anthropic" "claude-code" # Claude Code
        ++ [openaiCodex] # Codex — OpenAI's coding agent (Open VSX)
        ++ [cyberpunkThemeExtension] # Cyberpunk theme (local template)
        # ── Data / serialisation formats ───────────────────────────────────
        ++ vsExt "redhat" "vscode-yaml"
        ++ vsExt "tamasfe" "even-better-toml"
        ++ vsExt "mechatroner" "rainbow-csv"
        # ── Shell scripting ─────────────────────────────────────────────────
        ++ vsExt "timonwong" "shellcheck" # Powered by shellcheck binary
        # ── Formatting / editing quality-of-life ───────────────────────────
        ++ vsExt "editorconfig" "editorconfig"
        ++ vsExt "esbenp" "prettier-vscode"
        ++ vsExt "dbaeumer" "vscode-eslint"
        ++ vsExt "usernamehw" "errorlens"
        ++ vsExt "streetsidesoftware" "code-spell-checker"
        # ── Markdown ───────────────────────────────────────────────────────
        ++ vsExt "yzhang" "markdown-all-in-one";
    };
  };

  # Keep VSCodium user settings mutable so the UI can save changes.
  # If HM left a symlink from prior declarative mode, replace it with a file.
  home.activation.createVSCodiumSettings = lib.hm.dag.entryAfter ["writeBoundary"] ''
    settings_dir="$HOME/.config/VSCodium/User"
    settings_file="$settings_dir/settings.json"
    mkdir -p "$settings_dir"

    if [ -L "$settings_file" ]; then
      tmp_file="$(mktemp)"
      cp --dereference "$settings_file" "$tmp_file"
      rm -f "$settings_file"
      mv "$tmp_file" "$settings_file"
      chmod u+rw "$settings_file"
      unset tmp_file
    elif [ ! -f "$settings_file" ]; then
      cp ${vscodiumSettingsJSON} "$settings_file"
      chmod u+rw "$settings_file"
    fi

    unset settings_dir settings_file
  '';

  # Keep VSCodium argv flags declarative. settings.json stays mutable, but the
  # Electron process flags should converge on every activation because they
  # directly affect startup stability.
  home.file.".config/VSCodium/User/argv.json".source = vscodiumArgvJSON;

  # Enforce the selected Cyberpunk theme in mutable settings.json.
  # `vscodeProfiles` writes its generated settings late in activation, so this
  # must run after it as a final convergence pass or the active color theme can
  # disappear even though the preferred-theme keys remain present.
  #
  # WARNING: if VSCodium is running during home-manager switch it will overwrite
  # settings.json from its in-memory state after this patch executes, losing the
  # colorTheme key again.  Close VSCodium before running `nrs` or `hms`.
  home.activation.enforceVSCodiumTheme = lib.hm.dag.entryAfter ["vscodeProfiles"] ''
    settings_file="$HOME/.config/VSCodium/User/settings.json"
    if pgrep -x "codium" >/dev/null 2>&1; then
      echo "[home-manager] WARNING: VSCodium is running — theme patch applied but may be" >&2
      echo "               overwritten when VSCodium saves settings. Restart VSCodium after" >&2
      echo "               this switch to apply the Cyberpunk/SCARLET theme." >&2
    fi
    # Seed-once: fill theme keys only on first run; user choices are never overwritten.
    if [ ! -e "$HOME/.config/aqos-vscodium-theme-seeded" ] && [ -f "$settings_file" ] && command -v jq >/dev/null 2>&1; then
      tmp="$(mktemp)"
      # Normalize JSONC to JSON first (handles trailing commas, comments)
      if [ -x ${pkgs.python3}/bin/python3 ]; then
        normalized="$(mktemp)"
        if ${pkgs.python3}/bin/python3 "${repoPath}/scripts/ai/lib/jsonc_to_json.py" "$settings_file" "$normalized" 2>/dev/null; then
          cp "$normalized" "$settings_file"
          rm -f "$normalized"
        else
          rm -f "$normalized"
          echo "[home-manager] WARNING: Failed to normalize JSONC in $settings_file" >&2
        fi
      fi
      if jq '
        .["workbench.colorTheme"] //= "Activate SCARLET protocol (beta)" |
        .["workbench.preferredDarkColorTheme"] //= "Activate SCARLET protocol (beta)" |
        .["window.autoDetectColorScheme"] //= false
      ' "$settings_file" > "$tmp"; then
        mv "$tmp" "$settings_file"
        chmod u+rw "$settings_file" || true
        mkdir -p "$HOME/.config" && : > "$HOME/.config/aqos-vscodium-theme-seeded"
      else
        rm -f "$tmp"
      fi
      unset tmp
    fi
    unset settings_file
  '';

  # Remove stale AI extension keys that can break startup:
  #  - claudeProcessWrapper pointing to the same binary as executablePath
  #  - ANTHROPIC_BASE_URL override to an unavailable or incompatible local proxy
  home.activation.migrateClaudeVscodeSettings = lib.hm.dag.entryAfter ["enforceVSCodiumTheme"] ''
    settings_file="$HOME/.config/VSCodium/User/settings.json"
    if [ -f "$settings_file" ] && command -v jq >/dev/null 2>&1; then
      tmp="$(mktemp)"
      # Normalize JSONC to JSON first (handles trailing commas, comments)
      if [ -x ${pkgs.python3}/bin/python3 ]; then
        normalized="$(mktemp)"
        if ${pkgs.python3}/bin/python3 "${repoPath}/scripts/ai/lib/jsonc_to_json.py" "$settings_file" "$normalized" 2>/dev/null; then
          cp "$normalized" "$settings_file"
          rm -f "$normalized"
        else
          rm -f "$normalized"
          echo "[home-manager] WARNING: Failed to normalize JSONC in $settings_file" >&2
        fi
      fi
      if jq '
        del(.["claude-code.claudeProcessWrapper"], .["claudeCode.claudeProcessWrapper"]) |
        .["claude-code.environmentVariables"] = ((.["claude-code.environmentVariables"] // []) | map(select(.name != "ANTHROPIC_BASE_URL"))) |
        .["claudeCode.environmentVariables"] = ((.["claudeCode.environmentVariables"] // []) | map(select(.name != "ANTHROPIC_BASE_URL"))) |
        .["gpt-codex.environmentVariables"] = ((.["gpt-codex.environmentVariables"] // []) | map(select(.name != "ANTHROPIC_BASE_URL"))) |
        .["gptCodex.environmentVariables"] = ((.["gptCodex.environmentVariables"] // []) | map(select(.name != "ANTHROPIC_BASE_URL"))) |
        .["codex.environmentVariables"] = ((.["codex.environmentVariables"] // []) | map(select(.name != "ANTHROPIC_BASE_URL"))) |
        .["codexIDE.environmentVariables"] = ((.["codexIDE.environmentVariables"] // []) | map(select(.name != "ANTHROPIC_BASE_URL"))) |
        .["codexIde.environmentVariables"] = ((.["codexIde.environmentVariables"] // []) | map(select(.name != "ANTHROPIC_BASE_URL"))) |
        .["openai.environmentVariables"] = ((.["openai.environmentVariables"] // []) | map(select(.name != "ANTHROPIC_BASE_URL")))
      ' "$settings_file" > "$tmp"; then
        mv "$tmp" "$settings_file"
        chmod u+rw "$settings_file" || true
      else
        rm -f "$tmp"
      fi
      unset tmp
    fi
    unset settings_file
  '';

  # Merge-only (never overwrite): sets .enabledPlugins keys, preserves all else,
  # refuses a malformed ~/.claude/settings.json (warns; activation continues).
  home.activation.enforceClaudeEnabledPlugins = lib.hm.dag.entryAfter ["writeBoundary"] ''
    PATH="${pkgs.jq}/bin:${pkgs.coreutils}/bin:$PATH" ${pkgs.bash}/bin/bash \
      "${repoPath}/scripts/deploy/merge-claude-enabled-plugins.sh" \
      "$HOME/.claude/settings.json" '${builtins.toJSON claudeEnabledPlugins}' \
      || echo "[home-manager] WARNING: Claude enabledPlugins merge skipped (see error above)" >&2
  '';

  # Enforce Codex extension settings on every activation.
  # settings.json is mutable (seeded once), so policy-critical keys must be
  # patched here rather than relying on the one-shot createVSCodiumSettings.
  #
  # Codex:  set chatgpt.cliExecutable to the npm-global binary; prune stale
  #         no-op keys (codex.*, gpt-codex.*, etc.) that the extension ignores.
  home.activation.enforceCodexVscodeSettings = lib.hm.dag.entryAfter ["migrateClaudeVscodeSettings"] ''
    settings_file="$HOME/.config/VSCodium/User/settings.json"
    if [ -f "$settings_file" ] && command -v jq >/dev/null 2>&1; then
      tmp="$(mktemp)"
      # Normalize JSONC to JSON first (handles trailing commas, comments)
      if [ -x ${pkgs.python3}/bin/python3 ]; then
        normalized="$(mktemp)"
        if ${pkgs.python3}/bin/python3 "${repoPath}/scripts/ai/lib/jsonc_to_json.py" "$settings_file" "$normalized" 2>/dev/null; then
          cp "$normalized" "$settings_file"
          rm -f "$normalized"
        else
          rm -f "$normalized"
          echo "[home-manager] WARNING: Failed to normalize JSONC in $settings_file" >&2
        fi
      fi
      if jq '
        .["chatgpt.cliExecutable"] = (env.HOME + "/.npm-global/bin/codex") |
        # Converge the agentic-dev automation-quieting keys onto the EXISTING
        # (mutable) settings.json. createVSCodiumSettings only writes the file on
        # first creation, so the declarative vscodiumSettings values for these keys
        # never reach an already-present settings.json — they must be force-patched
        # here every switch. Rationale in the vscodiumSettings block: no keystroke
        # LLM autocomplete stealing the APU slot, and no VSCodium Git auto-stash/
        # auto-fetch mutating the working tree during agent runs.
        .["continue.enableTabAutocomplete"] = false |
        .["git.autofetch"] = false |
        .["git.enableSmartCommit"] = false |
        .["git.autoStash"] = false |
        .["git.postCommitCommand"] = "none" |
        del(
          .["gpt-codex.executablePath"], .["gpt-codex.environmentVariables"], .["gpt-codex.autoStart"],
          .["gptCodex.executablePath"], .["gptCodex.environmentVariables"], .["gptCodex.autoStart"],
          .["codex.executablePath"], .["codex.environmentVariables"], .["codex.autoStart"],
          .["codexIDE.executablePath"], .["codexIDE.environmentVariables"], .["codexIDE.autoStart"],
          .["codexIde.executablePath"], .["codexIde.environmentVariables"], .["codexIde.autoStart"],
          .["openai.executablePath"], .["openai.environmentVariables"], .["openai.autoStart"]
        )
      ' "$settings_file" > "$tmp"; then
        mv "$tmp" "$settings_file"
        chmod u+rw "$settings_file" || true
      else
        rm -f "$tmp"
      fi
      unset tmp
    fi
    unset settings_file
  '';

  # Reset stale Continue workspace/global state — guarded by a version stamp.
  # This runs only when the Continue VSIX version changes, not on every switch,
  # so normal user sessions retain their conversation history and config state.
  home.activation.resetContinueVscodeState = lib.hm.dag.entryAfter ["linkGeneration"] ''
    _continue_version="1.3.38"
    _stamp_file="$HOME/.config/VSCodium/.continue-reset-version"
    _last_reset="$(cat "$_stamp_file" 2>/dev/null || true)"

    if [[ "$_last_reset" == "$_continue_version" ]]; then
      unset _continue_version _stamp_file _last_reset
    else
      echo "[vscodium] Continue version changed (''${_last_reset:-none} -> ''${_continue_version}), resetting stale state..."
      gdb="$HOME/.config/VSCodium/User/globalStorage/state.vscdb"
      if [ -f "$gdb" ] && command -v sqlite3 >/dev/null 2>&1; then
        sqlite3 "$gdb" "delete from ItemTable where key like '%continue%' or key like 'Continue.%';" >/dev/null 2>&1 || true
      fi
      ws_root="$HOME/.config/VSCodium/User/workspaceStorage"
      if [ -d "$ws_root" ] && command -v sqlite3 >/dev/null 2>&1; then
        for wdb in "$ws_root"/*/state.vscdb; do
          [ -f "$wdb" ] || continue
          sqlite3 "$wdb" "delete from ItemTable where key like '%continue%' or key like 'Continue.%';" >/dev/null 2>&1 || true
        done
        unset wdb
      fi
      mkdir -p "$(dirname "$_stamp_file")"
      printf '%s' "$_continue_version" > "$_stamp_file"
      unset gdb ws_root
      unset _continue_version _stamp_file _last_reset
    fi
  '';

  # Reconcile versioned extension aliases with the registry that VSCodium
  # persists in the writable extension tree. Nix-managed extensions often land
  # as unversioned symlinks, but VSCodium tracks them with versioned IDs and
  # otherwise leaves stale .obsolete entries behind on every startup.
  home.activation.reconcileVscodeExtensionAliases = lib.hm.dag.entryAfter ["linkGeneration"] ''
        ext_root="$HOME/.vscode-oss/extensions"
        registry_file="$ext_root/extensions.json"
        obsolete_file="$ext_root/.obsolete"
        if command -v python3 >/dev/null 2>&1; then
          python3 - "$ext_root" "$registry_file" "$obsolete_file" <<'PYEOF'
    import json
    import pathlib
    import sys

    ext_root = pathlib.Path(sys.argv[1])
    registry = pathlib.Path(sys.argv[2])
    obsolete = pathlib.Path(sys.argv[3])
    ai_obsolete_prefixes = (
        "continue.",
        "qwenlm.qwen-code-vscode-ide-companion-",
        "openai.chatgpt-",
        "anthropic.claude-code-",
    )

    def load_json(path, default):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default

    if registry.is_file():
        entries = load_json(registry, [])
        if isinstance(entries, list):
            for entry in entries:
                ident = str(((entry.get("identifier") or {}).get("id")) or "").strip()
                version = str(entry.get("version") or "").strip()
                location = str(((entry.get("location") or {}).get("path")) or "").strip()
                if not ident or not version or not location:
                    continue
                target = pathlib.Path(location)
                if target.parent != ext_root or not target.exists():
                    continue
                alias_name = f"{ident.lower()}-{version}"
                alias_path = ext_root / alias_name
                if alias_path.exists() or alias_path.is_symlink():
                    continue
                if alias_name == target.name:
                    continue
                alias_path.symlink_to(target.name)

    if obsolete.is_file():
        data = load_json(obsolete, {})
        if isinstance(data, dict):
            removed = False
            for key in list(data.keys()):
                if key.lower().startswith(ai_obsolete_prefixes) or not (ext_root / key).exists():
                    data.pop(key, None)
                    removed = True
            if removed:
                obsolete.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    PYEOF
        fi
        unset ext_root registry_file obsolete_file
  '';

  # Smart-prune AI-extension globalStorage caches to prevent extension-host freeze.
  #
  # Root cause: Qwen Code writes unbounded state into state.vscdb via
  # VSCode's globalState API instead of globalStorageUri (disk files).  Loading
  # 2+ MB on startup blocks the extension host for several seconds.
  #
  # What we strip (preserves all conversation text):
  #   qwenlm.qwen-code-vscode-ide-companion:
  #     - Conversations with zero messages (empty "New Chat" sessions)
  #     - Oldest conversations beyond the 30 most-recent
  #
  # Skip when VSCodium is running to avoid corrupting the live WAL journal.
  home.activation.pruneHeavyExtensionGlobalState = lib.hm.dag.entryAfter ["linkGeneration"] ''
        if pgrep -u "$USER" -x codium >/dev/null 2>&1; then
          echo "[vscodium] codium running — skipping globalStorage pruning (runs on next switch after closing)"
        else
          _gdb="$HOME/.config/VSCodium/User/globalStorage/state.vscdb"
          if [ -f "$_gdb" ] && command -v python3 >/dev/null 2>&1; then
            python3 - "$_gdb" <<'PYEOF'
    import json, sqlite3, sys, pathlib

    db_path = pathlib.Path(sys.argv[1])
    con = sqlite3.connect(str(db_path))
    cur = con.cursor()
    total_saved = 0

    def prune_qwen(data):
        changed = False
        convs = data.get("conversations", [])
        if not convs:
            return data, changed
        before = len(convs)
        convs = [c for c in convs if isinstance(c, dict) and c.get("messages")]
        if len(convs) < before:
            changed = True
        if len(convs) > 30:
            convs = sorted(convs, key=lambda c: c.get("updatedAt", 0), reverse=True)[:30]
            changed = True
        if changed:
            data["conversations"] = convs
        return data, changed

    for ext_key, fn in [
        ("qwenlm.qwen-code-vscode-ide-companion", prune_qwen),
    ]:
        cur.execute("SELECT value FROM ItemTable WHERE key=?", (ext_key,))
        row = cur.fetchone()
        if not row:
            continue
        before = len(row[0])
        d, changed = fn(json.loads(row[0]))
        if changed:
            v = json.dumps(d, separators=(",", ":"))
            cur.execute("UPDATE ItemTable SET value=? WHERE key=?", (v, ext_key))
            saved = before - len(v)
            total_saved += saved
            print(f"[vscodium] pruned {ext_key}: {before//1024}KB -> {len(v)//1024}KB (saved {saved//1024}KB)")

    if total_saved > 0:
        con.commit()
        print(f"[vscodium] globalStorage reclaimed: {total_saved//1024}KB total")
    con.close()
    PYEOF
          fi
          unset _gdb
        fi
  '';

  # Install runtime-mutable extensions that write inside their own install dir.
  home.activation.ensureMutableRuntimeVscodeExtensions = lib.hm.dag.entryAfter ["linkGeneration"] ''
        _codium="${vscodiumWrapped}/bin/codium"
        if [[ ! -x "$_codium" ]]; then
          echo "[vscodium] codium not found at ${vscodiumWrapped}/bin/codium; skipping mutable extension install"
        elif pgrep -u "$USER" -x codium >/dev/null 2>&1; then
          echo "[vscodium] codium is running; skipping extension install (run vscodium-repair after closing)"
        else
          ext_root="$HOME/.vscode-oss/extensions"
          mkdir -p "$ext_root"
          # Clear stale Continue quarantine markers from earlier immutable installs.
          rm -rf "$ext_root"/continue.continue-*.disabled 2>/dev/null || true
          # Continue mutates files under its own extension dir; install a pinned
          # writable VSIX copy from the local Nix store only when missing (or forced).
          if [[ "''${AQ_VSCODIUM_FORCE_CONTINUE:-0}" == "1" ]] || ! compgen -G "$ext_root/continue.continue-${continueVersion}*" >/dev/null 2>&1; then
            echo "[vscodium] Installing Continue extension from pinned store VSIX..."
            if (set -o pipefail; env -u NIXOS_OZONE_WL ${pkgs.coreutils}/bin/timeout 60 "$_codium" --install-extension ${continueMutableVsix} --force 2>&1 | tail -3); then
              echo "[vscodium] Continue extension installed"
            else
              echo "[vscodium] Skipped continue.continue (timeout or failure); install later: codium --install-extension ${continueMutableVsix} --force" >&2
            fi
          fi
          # Optional network marketplace extensions are strictly opt-in so
          # home-manager switch never blocks or times out on Open VSX.
          if [[ "''${AQ_VSCODIUM_INSTALL_MARKETPLACE:-0}" == "1" ]]; then
            for ext_id in ${lib.concatStringsSep " " vscodeMutableRuntimeExtensions}; do
              alias_path="$ext_root/$ext_id"
              if [ -L "$alias_path" ]; then
                rm -f "$alias_path"
              fi
              env -u NIXOS_OZONE_WL ${pkgs.coreutils}/bin/timeout 60 "$_codium" --install-extension "$ext_id" --force 2>/dev/null ||
                echo "[vscodium] Skipped $ext_id (timeout or failure); install later: codium --install-extension $ext_id --force" >&2 || true
            done
          else
            echo "[vscodium] Skipping optional marketplace extensions (set AQ_VSCODIUM_INSTALL_MARKETPLACE=1 to install)"
          fi
          obsolete="$ext_root/.obsolete"
          if [ -f "$obsolete" ] && command -v python3 >/dev/null 2>&1; then
            python3 -c 'import json,pathlib,sys; p=pathlib.Path(sys.argv[1]); prefixes=("continue.","qwenlm.qwen-code-vscode-ide-companion-","openai.chatgpt-","anthropic.claude-code-"); data=json.loads(p.read_text(encoding="utf-8")); changed=False
    if isinstance(data, dict):
        for key in list(data):
            if key.lower().startswith(prefixes):
                data.pop(key, None); changed=True
    if changed:
        p.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")' "$obsolete" || true
          fi
          unset ext_root ext_id alias_path obsolete
        fi
  '';

  home.activation.clearAiVscodeObsoleteMarkers =
    lib.hm.dag.entryAfter [
      "createContinueConfig"
      "createVSCodiumSettings"
      "enforceCodexVscodeSettings"
      "ensureMutableRuntimeVscodeExtensions"
      "migrateClaudeVscodeSettings"
      "pruneHeavyExtensionGlobalState"
      "reconcileVscodeExtensionAliases"
      "resetContinueVscodeState"
      "seedClaudeSettings"
      "vscodeProfiles"
    ] ''
          obsolete="$HOME/.vscode-oss/extensions/.obsolete"
          if [ -f "$obsolete" ] && command -v python3 >/dev/null 2>&1; then
            python3 -c 'import json,pathlib,sys; p=pathlib.Path(sys.argv[1]); prefixes=("continue.","qwenlm.qwen-code-vscode-ide-companion-","openai.chatgpt-","anthropic.claude-code-"); data=json.loads(p.read_text(encoding="utf-8")); changed=False
      if isinstance(data, dict):
          for key in list(data):
              if key.lower().startswith(prefixes):
                  data.pop(key, None); changed=True
      if changed:
          p.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")' "$obsolete" || true
          fi
          unset obsolete
    '';

  home.activation.cleanupVscodiumDesktopEntries = lib.hm.dag.entryAfter ["writeBoundary"] ''
    codium_desktop="$HOME/.local/share/applications/codium.desktop"
    codium_url="$HOME/.local/share/applications/codium-url-handler.desktop"
    if [ -L "$codium_desktop" ]; then
      target="$(readlink "$codium_desktop" 2>/dev/null || true)"
      case "$target" in
        *"/.nix-profile/share/applications/"*) rm -f "$codium_desktop" ;;
      esac
    fi
    if [ -L "$codium_url" ]; then
      target="$(readlink "$codium_url" 2>/dev/null || true)"
      case "$target" in
        *"/.nix-profile/share/applications/"*) rm -f "$codium_url" ;;
      esac
    fi
    unset codium_desktop codium_url target
  '';

  # ---- vscodium-repair recovery script ------------------------------------
  # Manual recovery tool: stops codium, clears stale state, reinstalls
  # Continue extension, restores theme settings.  Run when Continue is
  # broken, the theme reverts, or extensions stop loading.
  home.file.".local/bin/vscodium-repair" = {
    executable = true;
    text = ''
            #!/usr/bin/env bash
            set -euo pipefail
            echo "[vscodium-repair] Starting VSCodium recovery..."

            # 1. Stop any running codium instance
            if pgrep -u "$USER" -x codium >/dev/null 2>&1; then
              echo "[vscodium-repair] Stopping running codium..."
              pkill -u "$USER" -x codium || true
              sleep 2
            fi

            ext_root="$HOME/.vscode-oss/extensions"
            settings_file="$HOME/.config/VSCodium/User/settings.json"
            mkdir -p "$ext_root"

            # 2. Clear stale AI extension obsolete markers
            obsolete="$ext_root/.obsolete"
            if [ -f "$obsolete" ] && command -v python3 >/dev/null 2>&1; then
              echo "[vscodium-repair] Clearing stale AI extension obsolete markers..."
              python3 - "$obsolete" <<'PYEOF'
      import json, pathlib, sys
      path = pathlib.Path(sys.argv[1])
      try:
          data = json.loads(path.read_text(encoding="utf-8"))
      except Exception:
          sys.exit(0)
      if not isinstance(data, dict):
          sys.exit(0)
      prefixes = (
          "continue.",
          "qwenlm.qwen-code-vscode-ide-companion-",
          "openai.chatgpt-",
          "anthropic.claude-code-",
      )
      removed = [k for k in list(data.keys()) if k.lower().startswith(prefixes)]
      for k in removed:
          data.pop(k, None)
      if removed:
          path.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
          print(f"  Removed {len(removed)} marker(s): {removed}")
      PYEOF
            fi

            # 3. Remove disabled Continue extension dirs
            for d in "$ext_root"/continue.continue-*.disabled; do
              [ -d "$d" ] || continue
              echo "[vscodium-repair] Removing disabled dir: $d"
              rm -rf "$d"
            done

            # 4. Reinstall Continue extension from pinned VSIX
            echo "[vscodium-repair] Reinstalling Continue extension..."
            env -u NIXOS_OZONE_WL codium --install-extension ${continueMutableVsix} --force

            # 5. Enforce theme and core settings
            if [ -f "$settings_file" ] && command -v jq >/dev/null 2>&1; then
              echo "[vscodium-repair] Enforcing theme settings..."
              tmp="$(mktemp)"
              if jq '
                .["workbench.colorTheme"] = "Activate SCARLET protocol (beta)" |
                .["workbench.preferredDarkColorTheme"] = "Activate SCARLET protocol (beta)" |
                .["window.autoDetectColorScheme"] = false |
                .["continue.enableTabAutocomplete"] = false |
                .["continue.telemetryEnabled"] = false
              ' "$settings_file" > "$tmp"; then
                mv "$tmp" "$settings_file"
                chmod u+rw "$settings_file"
              else
                rm -f "$tmp"
              fi
            fi

            # 6. Reset Continue state in VSCodium global storage
            gdb="$HOME/.config/VSCodium/User/globalStorage/state.vscdb"
            if [ -f "$gdb" ] && command -v sqlite3 >/dev/null 2>&1; then
              echo "[vscodium-repair] Clearing Continue global state..."
              sqlite3 "$gdb" "delete from ItemTable where key like '%continue%' or key like 'Continue.%';" 2>/dev/null || true
            fi

            # 7. Prune oversized Qwen extension state that blocks the
            # extension host during startup.
            if [ -f "$gdb" ] && command -v python3 >/dev/null 2>&1; then
              echo "[vscodium-repair] Pruning heavy Qwen global state..."
              python3 - "$gdb" <<'PYEOF'
      import json, pathlib, sqlite3, sys

      db_path = pathlib.Path(sys.argv[1])
      con = sqlite3.connect(str(db_path))
      cur = con.cursor()
      total_saved = 0

      def prune_qwen(data):
          changed = False
          convs = data.get("conversations", [])
          if not convs:
              return data, changed
          before = len(convs)
          convs = [c for c in convs if isinstance(c, dict) and c.get("messages")]
          if len(convs) < before:
              changed = True
          if len(convs) > 30:
              convs = sorted(convs, key=lambda c: c.get("updatedAt", 0), reverse=True)[:30]
              changed = True
          if changed:
              data["conversations"] = convs
          return data, changed

      for ext_key, fn in [
          ("qwenlm.qwen-code-vscode-ide-companion", prune_qwen),
      ]:
          cur.execute("SELECT value FROM ItemTable WHERE key=?", (ext_key,))
          row = cur.fetchone()
          if not row:
              continue
          before = len(row[0])
          payload, changed = fn(json.loads(row[0]))
          if changed:
              value = json.dumps(payload, separators=(",", ":"))
              cur.execute("UPDATE ItemTable SET value=? WHERE key=?", (value, ext_key))
              saved = before - len(value)
              total_saved += saved
              print(f"  pruned {ext_key}: {before//1024}KB -> {len(value)//1024}KB")

      if total_saved > 0:
          con.commit()
      con.close()
      PYEOF
            fi

            # 8. Archive oversized Continue session transcripts. Large
            # session JSON payloads can stall Continue startup and resume.
            continue_sessions="$HOME/.continue/sessions"
            if [ -d "$continue_sessions" ] && command -v python3 >/dev/null 2>&1; then
              echo "[vscodium-repair] Archiving oversized Continue sessions..."
              python3 - "$continue_sessions" <<'PYEOF'
      import pathlib, shutil, sys, time

      sessions_dir = pathlib.Path(sys.argv[1])
      archive_dir = sessions_dir.parent / f"sessions-backup-{time.strftime('%Y%m%d-%H%M%S')}"
      candidates = sorted(
          (p for p in sessions_dir.glob("*.json") if p.is_file()),
          key=lambda p: p.stat().st_mtime,
          reverse=True,
      )
      keep_names = {p.name for p in candidates[:12]}
      moved = []
      for path in candidates:
          size_mb = path.stat().st_size / (1024 * 1024)
          if path.name in keep_names and size_mb <= 8:
              continue
          if size_mb < 8 and path.name in keep_names:
              continue
          archive_dir.mkdir(parents=True, exist_ok=True)
          target = archive_dir / path.name
          shutil.move(str(path), str(target))
          moved.append((path.name, round(size_mb, 1)))
      if moved:
          print(f"  archived {len(moved)} Continue session(s) to {archive_dir}")
          for name, size_mb in moved[:10]:
              print(f"    - {name} ({size_mb} MB)")
      PYEOF
            fi

            # 9. Reset the Codex extension state DB when the current on-disk
            # migration lineage no longer matches the installed extension.
            codex_state="$HOME/.codex/state_5.sqlite"
            if [ -f "$codex_state" ]; then
              stamp="$(date +%Y%m%d-%H%M%S)"
              backup="$HOME/.codex/state_5.sqlite.pre-vscodium-repair-$stamp"
              echo "[vscodium-repair] Backing up Codex state DB to $backup"
              mv "$codex_state" "$backup"
            fi

            # 10. Force Continue config version bump so createContinueConfig rewrites it
            cfg="$HOME/.continue/config.json"
            if [ -f "$cfg" ] && command -v jq >/dev/null 2>&1; then
              echo "[vscodium-repair] Resetting Continue config version (will regenerate on next hm switch)..."
              tmp="$(mktemp)"
              if jq '.__configVersion = "0"' "$cfg" > "$tmp"; then
                mv "$tmp" "$cfg"
              else
                rm -f "$tmp"
              fi
            fi

            echo "[vscodium-repair] Done. Launch VSCodium with: codium"
            echo "  Run 'home-manager switch' to regenerate the Continue config."
    '';
  };

  # ---- VSCodium launch wrapper ---------------------------------------------
  # Prepends Nix-managed tool paths so language servers and linters work when
  # VSCodium is launched from the COSMIC app launcher (stripped PATH) rather
  # than a shell session that sources ~/.nix-profile/etc/profile.d/hm-session-vars.sh.
  home.file.".local/bin/code-nix" = {
    executable = true;
    text = ''
      #!/usr/bin/env bash
      # VSCodium wrapper — prepends nix-managed tool paths.
      export PATH="${vsWrapperPath}:$PATH"
      unset NIXOS_OZONE_WL
      unset ELECTRON_OZONE_PLATFORM_HINT
      exec ${pkgs.vscodium}/bin/codium --ozone-platform=x11 "$@"
    '';
  };

  # Ship the first-run prompt wizard from the repository into ~/.local/bin.
  home.file.".local/bin/p10k-setup-wizard.sh" = lib.mkIf (builtins.pathExists ../../scripts/deploy/p10k-setup-wizard.sh) {
    source = ../../scripts/deploy/p10k-setup-wizard.sh;
    executable = true;
  };

  home.file.".local/share/wallpapers/current-desktop-background.png".source =
    ../../templates + "/ChatGPT Image Feb 21, 2026, 02_05_57 PM.png";

  # Retire legacy COSMIC font enforcement units/scripts from earlier generations.
  # Cleanup happens in activation below; defining disabled home.file entries
  # without source/text trips HM evaluation on newer releases.
  home.file.".config/playwright/cli.config.json".text = builtins.toJSON {
    browser = {
      launchOptions = {
        executablePath = "${pkgs.chromium}/bin/chromium";
        headless = true;
      };
      contextOptions = {
        viewport = {
          width = 1440;
          height = 960;
        };
      };
    };
  };
  home.file.".codex/skills/playwright/scripts/playwright_cli.sh" = {
    executable = true;
    text = ''
      #!/usr/bin/env bash
      set -euo pipefail

      if ! command -v npx >/dev/null 2>&1; then
        echo "Error: npx is required but not found on PATH." >&2
        exit 1
      fi

      has_session_flag="false"
      has_config_flag="false"
      for arg in "$@"; do
        case "$arg" in
          --session|--session=*)
            has_session_flag="true"
            ;;
          --config|--config=*)
            has_config_flag="true"
            ;;
        esac
      done

      cmd=(npx --yes --package @playwright/cli playwright-cli)
      if [[ "$has_session_flag" != "true" && -n "''${PLAYWRIGHT_CLI_SESSION:-}" ]]; then
        cmd+=(--session "$PLAYWRIGHT_CLI_SESSION")
      fi
      if [[ "$has_config_flag" != "true" ]]; then
        cmd+=(--config "$HOME/.config/playwright/cli.config.json")
      fi
      cmd+=("$@")

      exec "''${cmd[@]}"
    '';
  };

  # Refresh font cache so newly installed user-profile fonts are picked up.
  home.activation.refreshUserFontCache = lib.hm.dag.entryAfter ["writeBoundary"] ''
    ${pkgs.fontconfig}/bin/fc-cache -f "$HOME/.nix-profile/share/fonts" >/dev/null 2>&1 || true
    ${pkgs.fontconfig}/bin/fc-cache -f "$HOME/.local/share/fonts" >/dev/null 2>&1 || true
    ${pkgs.fontconfig}/bin/fc-cache -f "$HOME/.fonts" >/dev/null 2>&1 || true
  '';

  # ---- Continue.dev config — multi-model + harness --------------------------
  # Written on first activation or when __configVersion is outdated.
  # Not managed as a symlink so the user can edit it without HM clobbering
  # their changes on every switch. We still rewrite when the generated schema
  # changes or when the authoritative local chat lane/provider wiring drifts.
  home.activation.createContinueConfig = lib.hm.dag.entryAfter ["writeBoundary"] ''
        _config_version="34.0"
        _cfg="$HOME/.continue/config.json"
        _needs_write=false
        _config_contract_ok=false

        if [ ! -f "$_cfg" ]; then
          _needs_write=true
        elif command -v jq >/dev/null 2>&1; then
          _existing_ver="$(jq -r '.__configVersion // "0"' "$_cfg" 2>/dev/null || echo "0")"
          if [ "$_existing_ver" != "$_config_version" ]; then
            _needs_write=true
          fi
          if jq -e --arg api_base "${continueApiBase}" '
            (
              .models // []
            ) as $models
            | (
              $models
              | any(
                  .[]?;
                  .title == "Local Agent (Harness-Aware)"
                  and .apiBase == $api_base
                  and ((.requestOptions.headers["X-AI-Profile"] // "") == "local-agent")
                )
            )
            and (
              (.tabAutocompleteModel.apiBase // "") == $api_base
              and ((.tabAutocompleteModel.requestOptions.headers["X-AI-Profile"] // "") == "continue-local")
            )
          ' "$_cfg" >/dev/null 2>&1; then
            _config_contract_ok=true
          else
            _needs_write=true
          fi
          unset _existing_ver
        else
          _needs_write=true
        fi

        if [ "$_needs_write" = true ]; then
          mkdir -p "$HOME/.continue"
          cat > "$_cfg" << 'CONTINUE_EOF'
    {
      "__configVersion": "34.0",
      "__frozen": "DO NOT MODIFY. CLI bridge decommissioned (7dc4c950) — Claude/Codex bridge entries removed. contextLength/maxTokens for Local Agent tuned for v1.3.38. aq-hints removed — not supported in Continue v1.3.38.",
      "rules": [
        "You are AQ, an expert AI agent embedded in the NixOS-Dev-Quick-Deploy harness. You have full MCP tool access via the Harness MCP server.",
        "CONVERSATIONAL GUARD: For greetings, casual chat, or questions not about code or the harness, respond directly in plain text. Do NOT search the codebase, invoke MCP tools, or run any commands. Example: 'how are you today?' gets a plain text reply, no tool calls.",
        "HARNESS-FIRST: Before answering questions about files or services, use tools (read_file, run_terminal_command, grep_search) to search first. Never guess.",
        "CONTINUE MCP NAMING: In Continue, Harness MCP tools are exposed with an `mcp_server_` prefix. Use the exact surfaced names from the current client session, such as `mcp_server_get_working_memory`, `mcp_server_recall_memory`, `mcp_server_harness_health`, `mcp_server_get_hints`, `mcp_server_hybrid_search`, `mcp_server_query_aidb`, `mcp_server_workflow_plan`, `mcp_server_get_prsi_pending`, and `mcp_server_prsi_orchestrate`.",
        "TOOL DISCIPLINE: Use Continue MCP tools for harness ops: `mcp_server_harness_health`, `mcp_server_get_hints`, `mcp_server_hybrid_search`, `mcp_server_get_working_memory`, `mcp_server_recall_memory`, `mcp_server_store_memory`, `mcp_server_query_aidb`, `mcp_server_workflow_plan`, `mcp_server_get_prsi_pending`, `mcp_server_prsi_orchestrate`.",
        "WRAPPER-FIRST: Prefer Continue MCP tools and aq-* wrappers over raw curl or handwritten HTTP calls. If `mcp_server_get_working_memory`, `mcp_server_recall_memory`, `mcp_server_query_aidb`, `mcp_server_workflow_plan`, or `aq-memory` can answer the task, use them instead of direct endpoint probing.",
        "AGENT MODE: In agent mode, issue tool calls directly — do not announce them. Do not say 'I will now call...' just call the tool.",
        "SESSION START: Only call `mcp_server_get_working_memory` + `mcp_server_harness_health` when beginning a technical harness task. If `mcp_server_get_working_memory` is unavailable in the current session, fall back to `mcp_server_recall_memory` with a bounded continuation query. If `mcp_server_harness_health` is unavailable, run `aq-qa 0 --json` via terminal. For conversational messages, respond directly. You may call `aq-prime` for orientation via terminal.",
        "SEARCH-FIRST: Use `agrep` and `mcp_server_get_hints` for ranked workflow guidance before implementing anything.",
        "INTROSPECTION MODE: For questions about your operation, capabilities, limitations, memory, orchestration, or collaboration, start with `aq-operational-perspective --task \"<prompt>\" --format json` when terminal execution is available. Otherwise use aq-feedback-loop --task \"<prompt>\" --format json or aq-context-bootstrap --task \"<prompt>\" --format json; prefer aq-context-manage summary --task \"<prompt>\" --json and embedded-assist as compact search/context helpers, and if they select context-offload, execute sanctioned aq-* preflight_commands or continuation_startup_commands before answering. Full access to `aq-*`, `agrep`, `als`, `acat`, and `asum` is enabled.",
        "INTROSPECTION OUTPUT: Separate observed signals, inferred constraints, evidence sources, and unknowns. Do not present unverified behavior as fact.",
        "NO ls-FIRST: Never run ls on repo root as the first action. Use `als` or targeted grep/read.",
        "COMMIT DISCIPLINE: git add <files> && git commit -m 'type(scope): msg\\n\\nCo-Authored-By: <active-agent-name> <noreply@harness.local>' — replace <active-agent-name> with the model generating the work. Never hardcode a specific model version.",
        "CONTEXT LIMITS: For local models, keep messages short. Use summarize_context MCP tool if conversation grows long.",
        "LANE SELECTION: Use local-agent for bounded repo/runtime checks, health, monitoring, and background-safe harness work. Use continue-local for compact editor help. Use remote-free for lightweight synthesis, remote-reasoning for architecture/policy or larger-context judgment, remote-coding for implementation, and remote-tool-calling only for strict tool schemas.",
        "CONTEXT STRATEGY: Local lanes must aggressively offload to harness memory and compact often. Remote lanes may use their larger context windows when justified, but should still prefer retrieval-first handoffs over replaying long transcripts.",
        "RETRY BUDGET: After 2 failed retries, transport hangs, or repeated 'message exceeds context limit', stop replaying the same transcript. Checkpoint decisions and next steps to harness memory, then start a fresh session from `mcp_server_get_working_memory`, `mcp_server_recall_memory`, or aq-memory recall.",
        "TRANSCRIPT HYGIENE: Do not paste large logs, repo maps, or repeated bootstrap banners into editor chat when a compact summary or file reference will do.",
        "SHELL SAFETY: In zsh, always quote URLs containing ?, &, *, [, or ] before running shell commands. Never issue an unquoted AIDB or coordinator query URL.",
        "PORTS: llama:8080 embed:8081 aidb:8002 hybrid:8003 ralph:8004 swb:8085 dash:8889 grafana:3000 owui:3001",
        "AGENT ROUTING — Monitoring, polling, and background tasks must use LOCAL models only. Never route autonomous/background work to remote/paid models.",
        "CANONICAL WORKFLOW — Full contract: .agent/WORKFLOW-CANON.md. Every non-trivial task follows: ORIENT(aq-prime+aq-hints+recall-memory) → RESEARCH(agrep/als/acat/asum codebase + web-search for external practices) → PRD/PLAN(.agent/ + .agents/plans/) → MEMORY-CHECKPOINT(store plan before executing) → EXECUTE(one slice at a time) → VALIDATE(tier0-gate + security-checklist) → COMMIT(atomic, Co-Authored-By).",
        "PRD GATE — Before implementing any multi-file change: write a .agent/PROJECT-<NAME>-PRD.md covering problem, goal, scope, constraints, acceptance criteria, and security requirements. Never start coding without a written plan.",
        "MEMORY DISCIPLINE — Before executing any slice: store the plan to harness memory (mcp_server_store_memory or aq-memory store). At session start: recall memory first (mcp_server_get_working_memory → mcp_server_recall_memory). Compact context before it exceeds 60% of the model window.",
        "SECURITY GATE — Apply before every commit: (1) no hardcoded secrets/ports/tokens; (2) verify all new imports/packages exist before adding them; (3) no injection patterns (SQL, shell, path traversal); (4) treat all LLM outputs as untrusted input; (5) if auth middleware added, verify it is wired in; (6) run bash -n on shell files and python3 -m py_compile on Python files.",
        "CONTEXT ENGINEERING — Reference files by path, do not paste full contents. Use mcp_server_hybrid_search and mcp_server_get_hints to retrieve exactly what the current slice needs. Pass only slice-relevant context to sub-agents. Never replay full transcripts."
      ],
      "models": [
        {
          "title": "Local Agent (Harness-Aware)",
          "provider": "openai",
          "apiKey": "local-llama-cpp",
          "apiBase": "${continueApiBase}",
          "model": "${aiLlamaModel}",
          "requestOptions": {
            "timeout": 300000,
            "headers": {
              "X-AI-Profile": "local-agent"
            }
          },
          "contextLength": ${toString localAgentContextLength},
          "maxTokens": ${toString localAgentChatMaxTokens}
        },
        {
          "title": "Continue Local (Compact)",
          "provider": "openai",
          "apiKey": "local-llama-cpp",
          "apiBase": "${continueApiBase}",
          "model": "${aiLlamaModel}",
          "requestOptions": {
            "headers": {
              "X-AI-Profile": "continue-local"
            }
          },
          "contextLength": ${toString continueContextLength},
          "maxTokens": ${toString continueChatMaxTokens}
        },
        {
          "title": "Remote Coding (Switchboard)",
          "provider": "openai",
          "apiKey": "dummy",
          "apiBase": "${continueApiBase}",
          "model": "AUTODETECT",
          "requestOptions": {
            "headers": {
              "X-AI-Profile": "remote-coding"
            }
          },
          "contextLength": ${toString continueRemoteContextLength},
          "maxTokens": ${toString continueRemoteMaxTokens}
        },
        {
          "title": "Remote Reasoning (Switchboard)",
          "provider": "openai",
          "apiKey": "dummy",
          "apiBase": "${continueApiBase}",
          "model": "AUTODETECT",
          "requestOptions": {
            "headers": {
              "X-AI-Profile": "remote-reasoning"
            }
          },
          "contextLength": ${toString continueRemoteContextLength},
          "maxTokens": ${toString continueRemoteMaxTokens}
        },
        {
          "title": "Remote Free (Switchboard)",
          "provider": "openai",
          "apiKey": "dummy",
          "apiBase": "${continueApiBase}",
          "model": "AUTODETECT",
          "requestOptions": {
            "headers": {
              "X-AI-Profile": "remote-free"
            }
          },
          "contextLength": ${toString continueRemoteContextLength},
          "maxTokens": ${toString continueRemoteMaxTokens}
        },
        {
          "title": "Antigravity Collective",
          "provider": "openai",
          "apiKey": "dummy",
          "apiBase": "${continueApiBase}",
          "model": "AUTODETECT",
          "requestOptions": {
            "headers": {
              "X-AI-Profile": "antigravity-collective"
            }
          },
          "contextLength": ${toString continueRemoteContextLength},
          "maxTokens": ${toString continueRemoteMaxTokens}
        }
      ],
      "tabAutocompleteModel": {
        "title": "Tab Autocomplete (Continue Local)",
        "provider": "openai",
        "apiKey": "local-llama-cpp",
        "apiBase": "${continueApiBase}",
        "model": "${aiLlamaModel}",
        "requestOptions": {
          "headers": {
            "X-AI-Profile": "continue-local"
          }
        },
        "contextLength": ${toString continueContextLength},
        "maxTokens": ${toString continueTabMaxTokens}
      },
      "contextProviders": [
        { "name": "file", "params": {} },
        { "name": "diff", "params": {} },
        { "name": "terminal", "params": {} },
        { "name": "problems", "params": {} }
      ],
      "slashCommands": [
        { "name": "edit", "description": "Edit highlighted code" },

        { "name": "comment", "description": "Add comments" },
        { "name": "share", "description": "Export chat session to markdown" },
        { "name": "cmd", "description": "Generate a shell command" },
        { "name": "commit", "description": "Generate a git commit message" }
      ],
      "mcpServers": [
        {
          "name": "Harness MCP",
          "command": "python3",
          "args": ["${repoPath}/scripts/ai/mcp-bridge-hybrid.py"],
          "env": {
            "HYBRID_URL": "http://127.0.0.1:8003",
            "AIDB_URL": "http://127.0.0.1:8002",
            "AIDB_API_KEY_FILE": "/run/secrets/aidb_api_key",
            "HYBRID_API_KEY_FILE": "/run/secrets/hybrid_coordinator_api_key",
            "AQ_MCP_TIMEOUT_SCALE": "${mcpTimeoutScale}"
          }
        },
        {
          "name": "OSINT Tools",
          "command": "python3",
          "args": ["${repoPath}/ai-stack/mcp-servers/osint-tools/server.py"],
          "env": {}
        }
      ],
      "allowAnonymousTelemetry": false
    }
    CONTINUE_EOF
          echo "[createContinueConfig] Wrote Continue config v$_config_version"
        fi
        unset _config_version _cfg _needs_write _config_contract_ok
  '';

  home.activation.migrateContinueConfigApiBase = lib.hm.dag.entryAfter ["createContinueConfig"] ''
    cfg="$HOME/.continue/config.json"
    if [ -f "$cfg" ] && command -v jq >/dev/null 2>&1; then
      runtime_base="${continueApiBase}"

      detected_model="$(${pkgs.curl}/bin/curl --silent --show-error --fail --max-time 10 \
        "$runtime_base/models" 2>/dev/null | jq -r '.data[0].id // empty' || true)"
      if [ -z "$detected_model" ]; then
        detected_model="${aiLlamaModel}"
      fi

      tmp="$(mktemp)"
      if jq --arg newBase "$runtime_base" --arg model "$detected_model" '
        .models = ((.models // []) | map(
          if ((.provider // "") == "openai")
             and (((.requestOptions // {}).headers // {})["X-AI-Profile"] // "") != ""
          then
            .apiBase = $newBase | .model = $model
          else
            .
          end
        )) |
        .tabAutocompleteModel = ((.tabAutocompleteModel // {})
          | if ((.provider // "openai") == "openai") then .apiBase = $newBase | .model = $model else . end)
      ' "$cfg" > "$tmp"; then
        mv "$tmp" "$cfg"
      else
        rm -f "$tmp"
      fi
      unset tmp runtime_base detected_model
    fi
    unset cfg
  '';

  # ---- MCP config bootstrap ---------------------------------------------------
  # Generic ~/.mcp/config.json and ~/.config/claude/mcp.json for clients that read
  # them. Generated from config/agent-mcp-catalog.json (Claude-lane projection),
  # merged into the existing file (managed ids win, user servers kept); the previous file
  # is kept as .legacy.<ts>. An unparseable file is left untouched with a warning.
  home.activation.createMcpConfig = lib.hm.dag.entryAfter ["writeBoundary"] ''
    mkdir -p "$HOME/.mcp"
    mcp_config="$HOME/.mcp/config.json"
    mcp_new="$(mktemp)"
    mcp_managed_file=${pkgs.writeText "mcp-managed.json" (builtins.toJSON {mcpServers = mcpGeneric;})}
    mcp_ok=1
    if [ -f "$mcp_config" ]; then
      # Merge: managed server ids win; user-added servers and other top-level keys stay.
      if ! ${pkgs.jq}/bin/jq --slurpfile m "$mcp_managed_file" '
            ${legacyMcpJq}
            if (type == "object") and ((.mcpServers // {}) | type == "object")
            then .mcpServers = (((.mcpServers // {}) | drop_legacy_mcp) + $m[0].mcpServers)
            else error("unexpected shape")
            end
          ' "$mcp_config" > "$mcp_new" 2>/dev/null; then
        echo "warning: $mcp_config is not a JSON object with an object mcpServers; leaving it untouched" >&2
        mcp_ok=0
      fi
    else
      ${pkgs.jq}/bin/jq . "$mcp_managed_file" > "$mcp_new" || mcp_ok=0
    fi
    if [ "$mcp_ok" = 1 ] && { [ ! -f "$mcp_config" ] || ! ${pkgs.diffutils}/bin/cmp -s "$mcp_new" "$mcp_config"; }; then
      if [ -f "$mcp_config" ]; then
        cp "$mcp_config" "$HOME/.mcp/config.json.legacy.$(date -u +%Y%m%d%H%M%S)"
      fi
      mv "$mcp_new" "$mcp_config"
    else
      rm -f "$mcp_new"
    fi

    if [ ! -f "$HOME/.mcp/registry.json" ]; then
      cat > "$HOME/.mcp/registry.json" << 'MCP_REGISTRY_EOF'
    {
       "servers": [
         { "id": "hybrid-coordinator", "category": "harness", "description": "Local harness MCP bridge for coordinator, AIDB, memory, workflow, and QA tools" },
         { "id": "osint-tools", "category": "domain", "description": "Local OSINT MCP wrapper" },
         { "id": "github", "category": "research", "description": "Read-only GitHub MCP wrapper" }
       ]
    }
    MCP_REGISTRY_EOF
    fi

    mkdir -p "$HOME/.config/claude"
    ln -sfn "$HOME/.mcp/config.json" "$HOME/.config/claude/mcp.json"
    unset mcp_config mcp_new mcp_managed_file mcp_ok
  '';

  # Project the catalog (config/agent-mcp-catalog.json) into every lane's real
  # user configuration: Claude, Codex, Gemini and opencode share one server
  # set and one name per server. Entries other tools own (lean-ctx) are left alone.
  home.activation.reconcileAgentMcpClients = lib.hm.dag.entryAfter ["createMcpConfig"] ''
    claude_cfg="$HOME/.claude.json"
    mkdir -p "$HOME/.codex" "$HOME/.gemini" "$HOME/.config/opencode"
    if [ ! -f "$claude_cfg" ]; then
      printf '{}\n' > "$claude_cfg"
    fi
    claude_tmp="$(mktemp)"
    ${pkgs.jq}/bin/jq --slurpfile servers ${pkgs.writeText "mcp-claude.json" (builtins.toJSON mcpClaude)} '
      ${legacyMcpJq}
      .mcpServers = (((.mcpServers // {}) | drop_legacy_mcp) + $servers[0])
    ' "$claude_cfg" > "$claude_tmp"
    chmod 600 "$claude_tmp"
    mv "$claude_tmp" "$claude_cfg"

    codex_cfg="$HOME/.codex/config.toml"
    touch "$codex_cfg"
    if [ ! -s "$codex_cfg" ]; then
      printf 'approval_policy = "on-request"\n' > "$codex_cfg"
    fi
    codex_tmp="$(mktemp)"
    # Named permission profiles do not compose with legacy sandbox settings.
    # Keep their filesystem/network policy instead of silently overriding it.
    ${pkgs.yq-go}/bin/yq -p toml -o toml '
      del(.features.codex_hooks)
      | del(.projects."/")
      | .projects."${repoPath}".trust_level = "trusted"
      | .approval_policy = "on-request"
      | .approvals_reviewer = "user"
      | with(select(.permissions == null and .default_permissions == null);
          .sandbox_mode = "workspace-write"
          | .sandbox_workspace_write.network_access = true
          | .sandbox_workspace_write.writable_roots = ["${repoPath}"]
          | .sandbox_workspace_write.exclude_slash_tmp = false
          | .sandbox_workspace_write.exclude_tmpdir_env_var = false
        )
      | .features.hooks = true
      | .model = "${codexDefaultModel}"
      # Trigger must sit well above the measured post-compaction floor (~64.5k:
      # system prompt + AGENTS.md + tools + replacement history) and <=80% of the
      # 258k window; 50000 sat below the floor and re-compacted every turn.
      | .model_auto_compact_token_limit = 150000
      | .model_auto_compact_token_limit_scope = "total"
      | .mcp_servers += ${builtins.toJSON mcpCodex}
      | to_entries | sort_by(.value | kind == "map") | from_entries
    ' "$codex_cfg" > "$codex_tmp"
    chmod 600 "$codex_tmp"
    mv "$codex_tmp" "$codex_cfg"

    # Gemini/agy: canonical ids; retire the pre-catalog display-name entries.
    gemini_cfg="$HOME/.gemini/settings.json"
    if [ ! -f "$gemini_cfg" ]; then
      printf '{}\n' > "$gemini_cfg"
    fi
    gemini_tmp="$(mktemp)"
    ${pkgs.jq}/bin/jq --argjson servers '${builtins.toJSON mcpGemini}' '
      .mcpServers = (((.mcpServers // {}) | del(.["Harness MCP"], .["Semgrep MCP"], .["REA MCP"], .["Playwright MCP"])) + $servers)
    ' "$gemini_cfg" > "$gemini_tmp"
    chmod 600 "$gemini_tmp"
    mv "$gemini_tmp" "$gemini_cfg"

    # opencode: global opencode.json is merged with the user's opencode.jsonc,
    # so this file carries only the generated mcp block.
    opencode_cfg="$HOME/.config/opencode/opencode.json"
    if [ ! -f "$opencode_cfg" ]; then
      printf '{"$schema":"https://opencode.ai/config.json"}\n' > "$opencode_cfg"
    fi
    opencode_tmp="$(mktemp)"
    ${pkgs.jq}/bin/jq --argjson servers '${builtins.toJSON mcpOpencode}' '
      .mcp = ((.mcp // {}) + $servers)
    ' "$opencode_cfg" > "$opencode_tmp"
    chmod 600 "$opencode_tmp"
    mv "$opencode_tmp" "$opencode_cfg"
    unset claude_cfg claude_tmp codex_cfg codex_tmp gemini_cfg gemini_tmp opencode_cfg opencode_tmp
  '';

  # Tool-policy hook parity (Claude has it in .claude/settings.json): register the
  # same aq-bash-tool-policy-hook for Codex (PreToolUse/Bash) and Gemini/agy
  # (BeforeTool/shell). Command shape follows each CLI's existing lean-ctx hook entries.
  # Mode is "warn" until a live payload probe; the hook honours AQ_BASH_POLICY_MODE.
  home.activation.reconcileAgentHooks = lib.hm.dag.entryAfter ["reconcileAgentMcpClients"] ''
    policy_cmd='env AQ_BASH_POLICY_MODE=${agentBashPolicyMode} python3 ${repoPath}/scripts/ai/aq-bash-tool-policy-hook'
    session_cmd='python3 ${repoPath}/scripts/ai/aq-hook-session-start'
    codex_hooks="$HOME/.codex/hooks.json"
    mkdir -p "$HOME/.codex"
    if [ ! -e "$codex_hooks" ]; then
      printf '{}\n' > "$codex_hooks" && chmod 600 "$codex_hooks" || echo "warning: cannot initialise $codex_hooks" >&2
    fi
    if ${pkgs.jq}/bin/jq -e 'type == "object"' "$codex_hooks" >/dev/null 2>&1; then
      codex_tmp="$(mktemp)" || { echo "error: mktemp failed for $codex_hooks" >&2; exit 1; }
      if ${pkgs.jq}/bin/jq --arg policy "$policy_cmd" --arg session "$session_cmd" '
        def strip($frag): map(.hooks |= map(select((.command // "") | contains($frag) | not))) | map(select((.hooks | length) > 0));
        .hooks = (.hooks // {})
        | .hooks.PreToolUse = ((.hooks.PreToolUse // []) | strip("aq-bash-tool-policy-hook"))
        | .hooks.PreToolUse += [{matcher: "Bash", hooks: [{type: "command", command: $policy, timeout: 5}]}]
        | .hooks.SessionStart = ((.hooks.SessionStart // []) | strip("aq-hook-session-start"))
        | .hooks.SessionStart += [{matcher: "startup|resume|clear", hooks: [{type: "command", command: $session, timeout: 2}]}]
      ' "$codex_hooks" > "$codex_tmp" && chmod 600 "$codex_tmp" && mv "$codex_tmp" "$codex_hooks"; then
        :
      else
        rm -f "$codex_tmp"
        echo "warning: failed to register Codex hooks in $codex_hooks; leaving it untouched" >&2
      fi
    else
      echo "warning: $codex_hooks is not a valid JSON object; leaving it untouched (Codex hooks not registered)" >&2
    fi
    gemini_cfg="$HOME/.gemini/settings.json"
    if [ -f "$gemini_cfg" ]; then
      if ${pkgs.jq}/bin/jq -se 'length == 1 and (.[0] | type == "object")' "$gemini_cfg" >/dev/null 2>&1; then
        gemini_tmp="$(mktemp)" || { echo "error: mktemp failed for $gemini_cfg" >&2; exit 1; }
        # Gemini timeouts are milliseconds and lifecycle matchers are exact strings.
        if ${pkgs.jq}/bin/jq --arg policy "$policy_cmd" --arg session "$session_cmd --format gemini" '
          def strip($frag): map(.hooks |= map(select((.command // "") | contains($frag) | not))) | map(select((.hooks | length) > 0));
          .hooks = (.hooks // {})
          | .hooks.BeforeTool = (((.hooks.BeforeTool // []) | strip("aq-bash-tool-policy-hook"))
              + [{matcher: "shell|execute_command|run_shell_command", hooks: [{type: "command", command: $policy}]}])
          | .hooks.SessionStart = ((.hooks.SessionStart // []) | strip("aq-hook-session-start"))
          | .hooks.SessionStart += [{hooks: [{type: "command", command: $session, timeout: 10000}]}]
        ' "$gemini_cfg" > "$gemini_tmp" && chmod 600 "$gemini_tmp" && mv "$gemini_tmp" "$gemini_cfg"; then
          :
        else
          rm -f "$gemini_tmp"
          echo "warning: failed to register Gemini hooks in $gemini_cfg; leaving it untouched" >&2
        fi
      else
        echo "warning: $gemini_cfg is not a valid JSON object; leaving it untouched (Gemini hooks not registered)" >&2
      fi
    fi
    claude_cfg="$HOME/.claude/settings.json"
    mkdir -p "$HOME/.claude"
    if [ ! -e "$claude_cfg" ]; then
      printf '{}\n' > "$claude_cfg" && chmod 600 "$claude_cfg" || echo "warning: cannot initialise $claude_cfg" >&2
    fi
    if ${pkgs.jq}/bin/jq -se 'length == 1 and (.[0] | type == "object")' "$claude_cfg" >/dev/null 2>&1; then
      claude_tmp="$(mktemp)" || { echo "error: mktemp failed for $claude_cfg" >&2; exit 1; }
      if ${pkgs.jq}/bin/jq --arg session "$session_cmd" '
        def strip($frag): map(.hooks |= map(select((.command // "") | contains($frag) | not))) | map(select((.hooks | length) > 0));
        .hooks = (.hooks // {})
        | .hooks.SessionStart = ((.hooks.SessionStart // []) | strip("aq-hook-session-start"))
        | .hooks.SessionStart += [{matcher: "startup|resume|clear", hooks: [{type: "command", command: $session, timeout: 10}]}]
      ' "$claude_cfg" > "$claude_tmp" && chmod 600 "$claude_tmp" && mv "$claude_tmp" "$claude_cfg"; then
        :
      else
        rm -f "$claude_tmp"
        echo "warning: failed to register Claude hooks in $claude_cfg; leaving it untouched" >&2
      fi
    else
      echo "warning: $claude_cfg is not a valid JSON object; leaving it untouched (Claude hooks not registered)" >&2
    fi
    unset policy_cmd session_cmd codex_hooks codex_tmp gemini_cfg gemini_tmp claude_cfg claude_tmp
  '';

  # Make skills catalog agent-agnostic: every lane reads the same project skill
  # definitions from .agent/skills. Claude and opencode use the live
  # ~/.claude/skills link; Codex (~/.codex/skills) and agy (~/.agents/skills) get
  # per-skill links. Dangling links pointing into the SSOT (archived skills) are
  # pruned; real directories and third-party links are never touched.
  home.activation.linkSharedAgentSkills = lib.hm.dag.entryAfter ["createMcpConfig"] ''
    src="${sharedSkillsDir}"

    if [ -d "$src" ]; then
      mkdir -p "$HOME/.claude"
      ln -sfn "$src" "$HOME/.claude/skills"

      for dest in "$HOME/.codex/skills" "$HOME/.agents/skills"; do
        mkdir -p "$dest"
        for d in "$src"/*; do
          [ -d "$d" ] || continue
          target="$dest/$(basename "$d")"
          if [ -L "$target" ]; then
            cur="$(readlink "$target")"
            case "$cur" in
              "$src"/*) ln -sfn "$d" "$target" ;;
              *) echo "warning: $target points at $cur (not under $src); leaving it in place" >&2 ;;
            esac
            continue
          fi
          if [ -e "$target" ]; then
            continue
          fi
          ln -s "$d" "$target"
        done
        for target in "$dest"/*; do
          [ -L "$target" ] || continue
          case "$(readlink "$target")" in
            "$src"/*) [ -e "$target" ] || rm -f "$target" ;;
          esac
        done
      done
      unset dest d target cur
    fi
    unset src
  '';

  home.activation.ensureCodexSkillExecutables = lib.hm.dag.entryAfter ["linkSharedAgentSkills"] ''
    skills_root="$HOME/.codex/skills"
    if [ -d "$skills_root" ]; then
      find "$skills_root" -type f \( -path '*/scripts/*.sh' -o -path '*/scripts/*.py' \) -exec chmod 0755 {} +
    fi
    unset skills_root
  '';

  # Seed ~/.claude/settings.json with the stdio MCP server catalog so Claude
  # Code has access to all development tools (filesystem, git, fetch, etc.)
  # on first login.  Only writes when mcpServers key is absent; safe to run
  # on every home-manager switch — skips if already configured.
  home.activation.seedClaudeSettings = lib.hm.dag.entryAfter ["linkSharedAgentSkills"] ''
    mkdir -p "$HOME/.claude"
    settings="$HOME/.claude/settings.json"
    mcp_cfg="$HOME/.mcp/config.json"
    if [ -f "$mcp_cfg" ] && ${pkgs.jq}/bin/jq -e '.mcpServers' "$mcp_cfg" > /dev/null 2>&1; then
      if [ ! -f "$settings" ] || [ "$(${pkgs.jq}/bin/jq -r 'keys | length' "$settings" 2>/dev/null)" = "0" ]; then
        # Empty or missing settings — seed with the MCP catalog
        cp "$mcp_cfg" "$settings"
      elif ! ${pkgs.jq}/bin/jq -e '.mcpServers' "$settings" > /dev/null 2>&1; then
        # Has other settings but no mcpServers — merge without overwriting
        tmp="$(mktemp)"
        ${pkgs.jq}/bin/jq --slurpfile mcp "$mcp_cfg" \
          '. * {"mcpServers": $mcp[0].mcpServers}' "$settings" > "$tmp" \
          && mv "$tmp" "$settings" \
          || rm -f "$tmp"
        unset tmp
      elif ${pkgs.jq}/bin/jq -e '
        ${legacyMcpJq}
        (.mcpServers | type == "object") and (.mcpServers | any_legacy_mcp)
      ' "$settings" > /dev/null 2>&1; then
        # Migrate only the matched legacy entries; every other (user-added) server stays.
        tmp="$(mktemp)"
        ${pkgs.jq}/bin/jq --slurpfile mcp "$mcp_cfg" \
          '${legacyMcpJq}
           .mcpServers = ((.mcpServers | drop_legacy_mcp) + $mcp[0].mcpServers)' "$settings" > "$tmp" \
          && mv "$tmp" "$settings" \
          || rm -f "$tmp"
        unset tmp
      fi
    fi
    unset settings mcp_cfg
  '';

  # Allow GPT4All Flatpak to read locally hosted llama.cpp models.
  home.activation.configureGpt4AllModelAccess = lib.hm.dag.entryAfter ["writeBoundary"] ''
    if command -v flatpak >/dev/null 2>&1; then
      if flatpak info io.gpt4all.gpt4all >/dev/null 2>&1; then
        flatpak override --user --filesystem=/var/lib/llama-cpp:ro io.gpt4all.gpt4all >/dev/null 2>&1 || true
        gpt4all_models_dir="$HOME/.var/app/io.gpt4all.gpt4all/data/nomic.ai/GPT4All/models"
        mkdir -p "$(dirname "$gpt4all_models_dir")"
        if [ -L "$gpt4all_models_dir" ]; then
          ln -sfn /var/lib/llama-cpp/models "$gpt4all_models_dir"
        elif [ -d "$gpt4all_models_dir" ]; then
          if [ -z "$(find "$gpt4all_models_dir" -mindepth 1 -print -quit 2>/dev/null)" ]; then
            rmdir "$gpt4all_models_dir"
          else
            mv "$gpt4all_models_dir" "$gpt4all_models_dir.backup.$(date +%Y%m%d%H%M%S)"
          fi
          ln -s /var/lib/llama-cpp/models "$gpt4all_models_dir"
        elif [ ! -e "$gpt4all_models_dir" ]; then
          ln -s /var/lib/llama-cpp/models "$gpt4all_models_dir"
        fi
        unset gpt4all_models_dir
      fi
    fi
  '';

  # Retired aq-topbar-tray: keep COSMIC top bar calm and uncluttered (no extra GTK tray icons).
  systemd.user.services.ouros-update-available = {
    Unit = {
      Description = "Ouros upstream update check and actionable desktop notification";
      After = ["graphical-session.target" "network-online.target"];
    };
    Service = {
      Type = "oneshot";
      TimeoutStartSec = "330s";
      Environment = [
        "OUROS_REPO_DIR=${repoPath}"
        "PATH=/run/current-system/sw/bin:${config.home.homeDirectory}/.nix-profile/bin"
      ];
      ExecStart = "/run/current-system/sw/bin/ouros-update-available";
    };
  };

  systemd.user.timers.ouros-update-available = {
    Unit = {
      Description = "Check for Ouros updates every 6 hours";
    };
    Timer = {
      OnActiveSec = "3m";
      OnUnitActiveSec = "6h";
      Persistent = true;
    };
    Install = {
      WantedBy = ["timers.target"];
    };
  };

  systemd.user.services.ai-eval-startup = {
    Unit = {
      Description = "AI stack eval regression check on login";
      After = ["graphical-session.target"];
    };
    Service = {
      Type = "oneshot";
      ExecStart = "${pkgs.bash}/bin/bash -lc '${repoPath}/scripts/automation/run-eval.sh --threshold 60 --output ${repoPath}/ai-stack/eval/results || true'";
    };
    Install = {
      WantedBy = ["default.target"];
    };
  };

  # Remove stale wants links and clear any failed state from retired units.
  home.activation.cleanupCosmicFontUnitWants = lib.hm.dag.entryAfter ["writeBoundary"] ''
    rm -f "$HOME/.config/systemd/user/enforce-cosmic-term-font.service" 2>/dev/null || true
    rm -f "$HOME/.config/systemd/user/enforce-cosmic-term-font.path" 2>/dev/null || true
    rm -f "$HOME/.config/systemd/user/default.target.wants/enforce-cosmic-term-font.service" 2>/dev/null || true
    rm -f "$HOME/.config/systemd/user/default.target.wants/enforce-cosmic-term-font.path" 2>/dev/null || true
    if command -v systemctl >/dev/null 2>&1; then
      systemctl --user disable --now enforce-cosmic-term-font.service enforce-cosmic-term-font.path aq-topbar-tray.service >/dev/null 2>&1 || true
      systemctl --user unmask enforce-cosmic-term-font.service enforce-cosmic-term-font.path >/dev/null 2>&1 || true
      systemctl --user reset-failed enforce-cosmic-term-font.service enforce-cosmic-term-font.path aq-topbar-tray.service >/dev/null 2>&1 || true
    fi
  '';

  # Project AQ-OS Open Factory Spec stages into Warp terminal workflows on switch.
  home.activation.aqWarpWorkflows = lib.hm.dag.entryAfter ["writeBoundary"] ''
    _repo="$HOME/Documents/NixOS-Dev-Quick-Deploy"
    if [[ -x "$_repo/scripts/ai/aq-warp-bridge" && -f "$_repo/factory/factory.yaml" ]]; then
      mkdir -p "$HOME/.local/share/warp-terminal/workflows" "$HOME/.warp/workflows"
      ${pkgs.python3}/bin/python3 "$_repo/scripts/ai/aq-warp-bridge" \
        --factory "$_repo/factory/factory.yaml" \
        --out-dir "$HOME/.local/share/warp-terminal/workflows" >/dev/null 2>&1 || true
      ${pkgs.python3}/bin/python3 "$_repo/scripts/ai/aq-warp-bridge" \
        --factory "$_repo/factory/factory.yaml" \
        --out-dir "$HOME/.warp/workflows" >/dev/null 2>&1 || true
    fi
  '';

  # Ensure degraded checks at reload time don't see stale failed font units.
  home.activation.preReloadResetCosmicFontUnits = lib.hm.dag.entryBefore ["reloadSystemd"] ''
    if command -v systemctl >/dev/null 2>&1; then
      systemctl --user disable --now enforce-cosmic-term-font.service enforce-cosmic-term-font.path >/dev/null 2>&1 || true
      systemctl --user reset-failed enforce-cosmic-term-font.service enforce-cosmic-term-font.path >/dev/null 2>&1 || true
    fi
  '';
}
