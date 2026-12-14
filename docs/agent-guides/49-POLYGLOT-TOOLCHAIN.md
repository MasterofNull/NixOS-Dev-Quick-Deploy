# Polyglot Toolchain (all languages, all lanes)

Owner directive 2026-12-09: language tooling is available at parity across Claude Code, Codex, Gemini CLI and opencode, including languages the harness itself does not use. PATH is the shared surface: Codex, Gemini and opencode have no LSP config, so anything on PATH (or reachable via `aq-tool`) is reachable by every lane.

## Tiers

| Tier | Mechanism | Contents | Reach |
|---|---|---|---|
| 1 resident | `mySystem.roles.agenticToolchain.profiles = ["rust" "polyglot"]` (default in the ai-dev profile; SSOT `nix/modules/roles/agentic-toolchain.nix`) | rust-analyzer, clippy, rustfmt; gopls, delve; typescript-language-server, biome, prettier; bash-language-server, shfmt; taplo, marksman, yaml-language-server, vscode-langservers-extracted, hadolint. Already system-wide: basedpyright, ruff, nil, clangd/clang-format, gdb, lldb, shellcheck | on PATH after rebuild |
| 2 devShell | `nix develop .#polyglot-<lang>` (flake.nix) | `java` (jdk, gradle, maven, jdtls, kotlin, kotlin-language-server, ktlint), `dotnet` (sdk, csharp-ls, netcoredbg), `lua` (lua-language-server, stylua), `php` (php, composer, phpactor, phpcs), `ruby` (ruby, solargraph, rubocop), `terraform` (opentofu, terraform-ls, tflint), `sql` (sqls, sqlfluff) | `nix develop .#polyglot-<lang> -c <cmd>` from any lane |
| 3 on demand | `aq-tool <attr> [args]` (`aq-tool --list`) | zig, zls, haskell-language-server, ocamlPackages.ocaml-lsp, elixir-ls, dart, sourcekit-lsp, solc, terraform | any lane's shell; LSP names also on PATH as shims |

## Lane access

- Claude Code: PATH binaries plus marketplace `*-lsp` plugins, declared in `nix/home/base.nix` (`claudeEnabledPlugins`) and merged into `~/.claude/settings.json` at activation by `scripts/deploy/merge-claude-enabled-plugins.sh` (only `.enabledPlugins` keys are set; other keys preserved; a malformed file is never overwritten; test `scripts/testing/test-merge-claude-enabled-plugins.sh`). ON: clangd, typescript, gopls, rust-analyzer, pyright, swift (sourcekit-lsp shim). Declared OFF (server not on PATH): csharp-lsp, jdtls-lsp, kotlin-lsp, lua-lsp, php-lsp, ruby-lsp; use the polyglot devShells.
- Codex, Gemini CLI, opencode: invoke the binary directly (`gopls check`, `biome check`, `shfmt -d`, `hadolint`) or through `aq-tool`/`nix develop`.

## Tier-3 PATH shims

With the `polyglot` profile, `zls`, `haskell-language-server-wrapper`, `ocamllsp`, `elixir-ls`, `sourcekit-lsp`, `dart` and `solc` are PATH shims that exec `aq-tool <attr> "$@"` (resolved live from the pinned nixpkgs, first use fetches). `aq-tool` streams stdin/stdout/stderr and preserves the caller's cwd, so long-lived stdio LSP sessions work (regression: `scripts/testing/test-aq-tool.py` sends `initialize` to `aq-tool zls` and reads the reply while the child is still running). The `haskell-language-server-wrapper` shim runs the `haskell-language-server` main program.

## Notes

- Terraform: the `polyglot-terraform` shell uses `opentofu` (`tofu`, open source, cached) plus terraform-ls and tflint, because HashiCorp terraform is unfree and compiles from source on this host. The HashiCorp binary is available on demand with `aq-tool terraform` (unfree: needs `NIXPKGS_ALLOW_UNFREE=1` and a source build; untested here).
- PHP: intelephense is unfree and not shipped; the php shell uses phpactor. Lua: nixpkgs has no luacheck; stylua + lua-language-server diagnostics only.
- Tier 1 adds disk only; idle LSPs use no RAM. Keep RAM-heavy servers (jdtls, haskell-language-server) in Tier 2/3.
- Rust supply chain: `deny.toml` + the `deny` job in `.github/workflows/rust.yml` run cargo-deny (advisories/licenses/bans/sources; ignores need reason + <=90d expiry); workspace clippy pedantic is warn-level with a ratchet allowlist in `Cargo.toml`. `cargo-deny` is in the `rust` devShell.
