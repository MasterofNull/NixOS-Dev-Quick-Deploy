# Only formatters the repo already enforces (alejandra: .github/workflows/test.yml
# nix-static-analysis step). Add others only once their CI/hook enforcement exists.
{
  projectRootFile = "flake.nix";
  programs.alejandra.enable = true;
  settings.global.excludes = ["templates/**" "archive/**" "nix/hosts/*/deploy-options.local.nix"];
}
