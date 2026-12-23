{
  lib,
  buildGoModule,
  fetchFromGitHub,
}:
buildGoModule rec {
  pname = "artex";
  version = "0.7.2";

  src = fetchFromGitHub {
    owner = "BaaRai";
    repo = "ARTEX";
    rev = "v${version}";
    hash = "sha256-dZTbFWutw8r5+kZE04TZFqRXtqd84Pcv/zW2OxxFmNA=";
  };

  vendorHash = "sha256-ZZbeLlg7JoubRU1avjnimIboANzNy0g8nJAsFmdUJvY=";

  # Build the defensive audit, MCP server, evidence verifier, and egress-proxy binaries.
  subPackages = [
    "cmd/artex"
    "cmd/artex-mcp-server"
    "cmd/artex-evidence-verify"
    "cmd/artex-egress-proxy"
  ];

  # Upstream integration tests expect live Docker/network fixtures; run offline unit tests separately.
  doCheck = false;

  meta = with lib; {
    description = "BaaRai/ARTEX defensive self-audit and security verification harness";
    homepage = "https://github.com/BaaRai/ARTEX";
    license = licenses.agpl3Only;
    platforms = platforms.linux;
    mainProgram = "artex";
  };
}
