# lean-ctx (LeanCTX) — context intelligence MCP server for AI agents
# Rust binary providing 62 MCP tools, 10 file read modes (signatures, map,
# lines:N-M, density, diff …), session memory, and up to 99% token savings
# for agentic file access.
#
# Source: https://github.com/yvgude/lean-ctx
# Crate:  https://crates.io/crates/lean-ctx
# License: Apache 2.0
#
# HOW TO COMPUTE HASHES after updating version:
#   src.hash:    nix-prefetch-github --owner yvgude --repo lean-ctx --rev v<VERSION>
#   cargoHash:   set to lib.fakeHash, run nixos-rebuild, copy the hash from the error
#
# ACTIVATION (run once per user after install):
#   lean-ctx init --agent claude    # registers MCP in ~/.claude.json + installs rules
#   lean-ctx setup                  # one-shot shell + editor + verification setup
{
  lib,
  rustPlatform,
  fetchFromGitHub,
  pkg-config,
  openssl,
  aws-lc,
  rust-jemalloc-sys,
  sqlite,
  zstd,
}:
rustPlatform.buildRustPackage rec {
  pname = "lean-ctx";
  version = "3.12.6";

  src = fetchFromGitHub {
    owner = "yvgude";
    repo = "lean-ctx";
    rev = "v${version}";
    hash = "sha256-x6ilo6lweJoi8Pkqw7PZ2bPBPomPcDnkM41ZPgmhP/w=";
  };

  # Rust sources live under the rust/ subdirectory of the monorepo
  sourceRoot = "source/rust";

  cargoHash = "sha256-e/b6z3Zzo72sYAkfN79w/AiXeD3XKhiTQeD0hxyynqs=";

  nativeBuildInputs = [ pkg-config ];
  # nixpkgs 26.11 cargoSetupHook (cargoUseSystemLibs) exports
  # AWS_LC_SYS_USE_SYSTEM=1, ZSTD_SYS_USE_PKG_CONFIG=1 and
  # LIBSQLITE3_SYS_USE_PKG_CONFIG=1 and a sentinel JEMALLOC_OVERRIDE, so the
  # -sys crates link system libraries; rust-jemalloc-sys's setup hook supplies
  # the real JEMALLOC_OVERRIDE for tikv-jemalloc-sys.
  buildInputs = [
    openssl
    aws-lc
    rust-jemalloc-sys
    sqlite
    zstd
  ];

  # lean-ctx has its own integration tests that require a live filesystem;
  # skip during Nix sandbox build.
  doCheck = false;

  meta = with lib; {
    description = "Context intelligence MCP server: 62 tools, 10 read modes, session memory, 60-90% token savings";
    homepage = "https://github.com/yvgude/lean-ctx";
    license = licenses.asl20;
    platforms = platforms.linux ++ platforms.darwin;
    mainProgram = "lean-ctx";
  };
}
