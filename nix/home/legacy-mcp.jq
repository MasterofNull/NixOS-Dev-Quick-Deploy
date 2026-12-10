# Exact legacy MCP entries this repo used to write (stdio servers started through npx / nix run).
# Shared by the home activation scripts in base.nix and by scripts/testing/test-pr972-exhaustive-fixes.py.
# An entry is legacy only when BOTH its server id and its command/package match what the old generator wrote,
# or when it carries the placeholder GitHub token "set-me". Any other server (user-added npx or otherwise) is kept.
def legacy_mcp_ids: ["mcp-nixos", "filesystem", "git", "fetch", "memory", "postgres", "github"];
def legacy_mcp_packages: [
  "@modelcontextprotocol/server-filesystem", "@cyanheads/git-mcp-server", "mcp-server-fetch-typescript",
  "@modelcontextprotocol/server-memory", "@modelcontextprotocol/server-postgres", "@modelcontextprotocol/server-github"
];
def legacy_mcp_entry($id):
  if type != "object" then false
  else
    (.command // "") as $c
    | ((.args // []) | if type == "array" then . else [] end) as $a
    | ((.env // {}) | if type == "object" then . else {} end) as $env
    | (($c == "npx") and ((legacy_mcp_ids | index($id)) != null)
       and ($a | any(. as $x | (legacy_mcp_packages | index($x)) != null)))
      or (($c == "nix") and ($id == "mcp-nixos") and (($a | index("github:utensils/mcp-nixos")) != null))
      or (($env.GITHUB_PERSONAL_ACCESS_TOKEN // "") == "set-me")
  end;
def drop_legacy_mcp: with_entries(. as $e | select(($e.value | legacy_mcp_entry($e.key)) | not));
def any_legacy_mcp: to_entries | any(. as $e | $e.value | legacy_mcp_entry($e.key));
