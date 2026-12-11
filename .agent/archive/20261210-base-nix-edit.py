p = "nix/home/base.nix"
s = open(p).read()
Q = chr(39)


def rep(a, b):
    global s
    assert s.count(a) == 1, a
    s = s.replace(a, b)


legacy = (
    'def legacy_mcp: with_entries(select(\n'
    '        ((.value.command // "") == "npx"\n'
    '         or ((.value.command // "") == "nix" and ((.value.args // []) | index("github:utensils/mcp-nixos")))\n'
    '         or (((.value.env // {}).GITHUB_PERSONAL_ACCESS_TOKEN // "") == "set-me")) | not));'
)

rep("    mcp_managed=" + Q + "${builtins.toJSON { mcpServers = mcpGeneric; }}" + Q + "\n",
    '    mcp_managed_file=${pkgs.writeText "mcp-managed.json" (builtins.toJSON { mcpServers = mcpGeneric; })}\n')
rep('''      if ! ${pkgs.jq}/bin/jq --argjson m "$mcp_managed" ''' + Q + '''
            if (type == "object") and ((.mcpServers // {}) | type == "object")
            then .mcpServers = ((.mcpServers // {}) + $m.mcpServers)''',
    '''      if ! ${pkgs.jq}/bin/jq --slurpfile m "$mcp_managed_file" ''' + Q + '''
            ''' + legacy + '''
            if (type == "object") and ((.mcpServers // {}) | type == "object")
            then .mcpServers = (((.mcpServers // {}) | legacy_mcp) + $m[0].mcpServers)''')
rep('''      printf '%s\\n' "$mcp_managed" | ${pkgs.jq}/bin/jq . > "$mcp_new" || mcp_ok=0''',
    '''      ${pkgs.jq}/bin/jq . "$mcp_managed_file" > "$mcp_new" || mcp_ok=0''')
rep("unset mcp_config mcp_new mcp_managed mcp_ok", "unset mcp_config mcp_new mcp_managed_file mcp_ok")

rep('''    ${pkgs.jq}/bin/jq --argjson servers ''' + Q + '''${builtins.toJSON mcpClaude}''' + Q + ''' '
      .mcpServers = ((.mcpServers // {}) + $servers)
''',
    '''    ${pkgs.jq}/bin/jq --slurpfile servers ${pkgs.writeText "mcp-claude.json" (builtins.toJSON mcpClaude)} ''' + Q + '''
      ''' + legacy + '''
      .mcpServers = (((.mcpServers // {}) | legacy_mcp) + $servers[0])
''')

# (c) hook merge failures warn instead of aborting activation
rep('''        rm -f "$codex_tmp"
        echo "error: failed to register Codex hooks in $codex_hooks" >&2
        exit 1''',
    '''        rm -f "$codex_tmp"
        echo "warning: failed to register Codex hooks in $codex_hooks; leaving it untouched" >&2''')
rep('''          rm -f "$gemini_tmp"
          echo "error: failed to register Gemini hooks in $gemini_cfg" >&2
          exit 1''',
    '''          rm -f "$gemini_tmp"
          echo "warning: failed to register Gemini hooks in $gemini_cfg; leaving it untouched" >&2''')
rep('''      printf '{}\\n' > "$codex_hooks" && chmod 600 "$codex_hooks" || { echo "error: cannot initialise $codex_hooks" >&2; exit 1; }''',
    '''      printf '{}\\n' > "$codex_hooks" && chmod 600 "$codex_hooks" || echo "warning: cannot initialise $codex_hooks" >&2''')
open(p, "w").write(s)
print("ok")
