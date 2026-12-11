# Exact legacy MCP entries this repo used to write (stdio servers started through npx / nix run).
# Shared by the home activation scripts in base.nix and by scripts/testing/test-pr972-exhaustive-fixes.py.
# An entry is legacy only when its command/package match what the old generator wrote for THAT server id,
# or when the github entry carries the placeholder token "set-me". Any other server (user-added npx or otherwise) is kept.
def legacy_mcp_pairs: {
  "mcp-nixos": {"command": "nix", "package": "github:utensils/mcp-nixos"},
  "filesystem": {"command": "npx", "package": "@modelcontextprotocol/server-filesystem"},
  "git": {"command": "npx", "package": "@cyanheads/git-mcp-server"},
  "fetch": {"command": "npx", "package": "mcp-server-fetch-typescript"},
  "memory": {"command": "npx", "package": "@modelcontextprotocol/server-memory"},
  "postgres": {"command": "npx", "package": "@modelcontextprotocol/server-postgres"},
  "github": {"command": "npx", "package": "@modelcontextprotocol/server-github"}
};
def legacy_mcp_entry($id):
  if type != "object" then false
  else
    (.command // "") as $c
    | ((.args // []) | if type == "array" then . else [] end) as $a
    | ((.env // {}) | if type == "object" then . else {} end) as $env
    | (legacy_mcp_pairs[$id]) as $p
    | ($p != null and $c == $p.command and ($a | index($p.package)) != null)
      or ($id == "github" and (($env.GITHUB_PERSONAL_ACCESS_TOKEN // "") == "set-me"))
  end;
def drop_legacy_mcp: with_entries(. as $e | select(($e.value | legacy_mcp_entry($e.key)) | not));
def any_legacy_mcp: to_entries | any(. as $e | $e.value | legacy_mcp_entry($e.key));
