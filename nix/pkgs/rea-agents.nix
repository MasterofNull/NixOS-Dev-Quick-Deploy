# rea-agents (REA: Reverse Engineer Anything) — MCP server for the
# rea-reverse-engineering capability (scripts/ai/mcp-rea-sandboxed).
# Upstream: https://github.com/morluto/rea ; npm package `rea-agents`
# (the npm name `rea` is an unrelated package).
#
# Built from the published registry tarball; its npm-shrinkwrap.json is the
# lockfile. dist/ ships prebuilt, so no build step runs. Install scripts are
# disabled: the only dependency with one is the optional `frida` binding,
# which downloads a prebuild at install time (no network in the sandbox and
# the MCP runs with --net none anyway).
#
# Registry integrity (verified 2026-12-17):
#   sha512-cI5q3PhNHIhvpKtY3tqkIDcdfo79S2gcM3xtzzkkz1YYqEyfk7uvu20niLCqvMqyS4Eel03cEfxzg3xj8Ku4pg==
# Update: bump version, then
#   nix-prefetch-url https://registry.npmjs.org/rea-agents/-/rea-agents-<v>.tgz
#   prefetch-npm-deps <unpacked>/package/npm-shrinkwrap.json
{
  lib,
  pkgs,
}:
pkgs.buildNpmPackage rec {
  pname = "rea-agents";
  version = "7.2.0";

  src = pkgs.fetchurl {
    url = "https://registry.npmjs.org/rea-agents/-/rea-agents-${version}.tgz";
    hash = "sha256-HEnqLfIYeh3LgK3UonHMmBKT2cuZGEEo3OiWB5V9k/g=";
  };

  # engines.node = ^22.23.4 || ^24.22.1 || >=26.12.1
  nodejs = pkgs.nodejs_22;

  npmDepsHash = "sha256-YWy9IOPehx7YkKmGaXCrxeOEgW8v6pu7QFpDi70oojY=";

  postPatch = ''
    cp npm-shrinkwrap.json package-lock.json
  '';

  dontNpmBuild = true;
  npmFlags = ["--ignore-scripts"];
  npmRebuildFlags = ["--ignore-scripts"];
  npmPackFlags = ["--ignore-scripts"];

  meta = {
    description = "REA: Reverse Engineer Anything (CLI + MCP server)";
    homepage = "https://github.com/morluto/rea";
    license = lib.licenses.mit;
    mainProgram = "rea";
    platforms = lib.platforms.linux;
  };
}
