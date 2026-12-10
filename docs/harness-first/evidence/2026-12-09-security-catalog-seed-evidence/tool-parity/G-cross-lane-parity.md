# G - Cross-lane tool/skill/MCP parity (2026-12-09)

Read-only slice. Env/headers/tokens were never printed. VERIFIED = ran or read; UNVERIFIED = inferred.
(Written in the worktree copy because the session was worktree-isolated; path relative to repo root: .agents/delegation/outputs/tool-eval-20261209/G-cross-lane-parity.md)

## 1. Where each lane's config comes from (no single MCP SSOT)

| Lane | Generator | Servers (keys) |
|---|---|---|
| Claude user | `nix/home/base.nix` `home.activation.reconcileAgentMcpClients` (l.1992-2090), jq merge into `~/.claude.json` | hybrid-coordinator, osint-tools, github; lean-ctx added outside this file (lean-ctx setup; not found in nix) |
| Claude project | hand-edited tracked `.mcp.json` | lean-ctx, hybrid-coordinator, semgrep, rea |
| Codex | same activation, yq merge into `~/.codex/config.toml` | hybrid-coordinator, osint-tools, semgrep, openaiDeveloperDocs; lean-ctx external (VERIFIED `codex mcp list`) |
| Gemini/agy user | `~/.gemini/settings.json`, no nix generator found | "Harness MCP", lean-ctx |
| Gemini project | hand-edited tracked `.gemini/settings.json` | "Harness MCP", "Playwright MCP", "REA MCP", "Semgrep MCP" |
| opencode | none | VERIFIED `opencode mcp list`: none configured; no opencode.json in `~/.config/opencode/` |
| local Qwen | aq-agent-loop / agent_executor own tool executor (not an MCP client, UNVERIFIED) | n.a. |
| generic | `createMcpConfig` (base.nix l.1913-1990) -> `~/.mcp/config.json` + `~/.config/claude/mcp.json` | hybrid-coordinator, osint-tools, github |

Three hand-written copies of the same server list (createMcpConfig heredoc, reconcile jq, reconcile yq) plus two tracked JSON files. Same server has different names per lane ("Harness MCP" vs hybrid-coordinator). Project `.mcp.json` vs user config disagree (github/osint user-only; semgrep/rea project-only). opencode gets zero MCP: the biggest gap.

## 2. Verified CLI skill support

- "gemini" on PATH is the Antigravity CLI (`~/.local/bin/agy`, v1.5.25). No `skills` subcommand; `plugin` (import from gemini or claude; none installed). Binary strings contain `.agents/skills`, `~/.agents/skills`, `.claude/skills`, `.gemini/skills`, `~/.claude/skills/*/SKILL.md`, `~/.codex/skills/*/SKILL.md`. It very likely already reads `~/.claude/skills` (our live SSOT link) and `~/.agents/skills`; runtime effect UNVERIFIED. Do not create `~/.gemini/skills`.
- Codex 0.174: reads `~/.codex/skills/<n>/SKILL.md`. VERIFIED on disk: 71 entries = 66 symlinks to SSOT (incl. `synced`, `auto-generated`) + 5 real dirs (gh-fix-ci, pdf, playwright, security-best-practices, spreadsheet, Feb 24 2026) + `.system/` built-ins (create-statusline, imagegen, openai-docs, review-agent, skill-creator, skill-installer). Correction to the brief: `synced` is in the SSOT; the real extras are those 5 (pdf was missed).
- opencode 1.19.6: `opencode debug skill` VERIFIED lists built-in `customize-opencode` plus skills located under `~/.claude/skills/...` (output truncated ~7.7 KB, full count unknown). It inherits the Claude link. `~/.config/opencode/skills/lean-ctx` is a stale real dir.
- Claude: `~/.claude/skills` -> `.agent/skills` live symlink (VERIFIED).

Net: `~/.claude/skills` (live) already serves Claude + opencode (+ probably agy). Only Codex uses per-skill links that go stale: new SSOT skills are missing until home-manager switch, and the loop never prunes, so archived skills leave dangling links.

## 3. Origin of extras

- understand-* (8): symlinks in `~/.agents/skills` (Jun 28) to `~/.understand-anything/repo/understand-anything-plugin/skills/*`, upstream plugin installer output outside the repo. SSOT already has wrapper skill `understand-anything` and `wiki-navigation`. Do not vendor upstream into SSOT (third-party, self-updating); document as upstream-managed, agy-only extras.
- Codex gh-fix-ci, playwright, security-best-practices, spreadsheet, pdf: Codex-bundled. pdf/spreadsheet duplicate SSOT pdf/xlsx; playwright overlaps webapp-testing; gh-fix-ci and security-best-practices have no SSOT equivalent. Treat as provider-bundled documented exceptions; optionally vendor gh-fix-ci later (license check first, not done).
- `scripts/ai/skills/*.skill.md` (8: aq-delegate, aq-hints, aq-memory, aq-qa, aq-report, aq-runtime-diagnose, impeccable, tradingagents) is a second source root read by hybrid `/skills/list` (`ai-stack/mcp-servers/hybrid-coordinator/extensions/auto_tool_select_handlers.py` `_skill_search_roots` l.369-374), linked to no CLI.

## 4. Local lane skill path (VERIFIED by reading)

- `list_skills` (`scripts/ai/mcp-bridge-hybrid.py` l.1562-1584) reads AIDB `/skills` (DB registry, status=approved), not a directory. `get_skill_content` (l.1586) calls hybrid `/skills/{slug}/content`. Filesystem listing is `/skills/list` (SSOT + scripts/ai/skills merged with AIDB). AIDB has its own `AIDB_SHARED_SKILLS_DIR` (nix `${dataDir}/aidb/shared-skills`; default path absent on this host): a third copy that may retain archived skills. Stale-row behaviour UNVERIFIED.
- Qwen already gets compact skills: `scripts/ai/lib/local_skill_projection.py` (max 2 skills, 900 chars each, chosen by `aq-skill-auto --agent local`, reads `.agent/skills`), used by `aq-agent-loop` (l.454), `lib/local_preflight.py` (l.44) and `ai-stack/local-agents/agent_executor.py`. `scripts/ai/delegate-to-local` has no skill injection. Gap = delegate-to-local plus the compact form on the MCP/HTTP path.

## 5. Capability matrix (P present, M missing, n.a. not applicable)

MCP servers
| Server | Claude | Codex | Gemini(agy) | opencode | local | note |
|---|---|---|---|---|---|---|
| hybrid-coordinator | P | P | P ("Harness MCP") | M | n.a. (HTTP direct) | rename Gemini key |
| lean-ctx | P | P | P | M | n.a. | |
| osint-tools | P | P | M | M | n.a. | |
| github | P (user) | M | M | M | n.a. | |
| semgrep | P (project) | P | P (project) | M | n.a. | |
| rea | P (project; failed to connect this session) | M | P (project) | M | n.a. | |
| playwright | M | M (skill only) | P (project) | M | n.a. | |
| openaiDeveloperDocs | n.a. | P | n.a. | n.a. | n.a. | provider docs, legit exception |
| claude.ai connectors, easel, claude-artifacts | P | n.a. | n.a. | n.a. | n.a. | Claude-platform only |

Skills (66 SSOT dirs): Claude P (live); opencode P (via ~/.claude/skills, partial verify); Codex P with staleness/dangling risk; Gemini probable (UNVERIFIED); local P via projection (2 of 66 per task, 900 chars, by design). Lane extras: understand-* (agy, upstream), Codex bundled 5 + .system 6, opencode built-in customize-opencode, scripts/ai/skills 8 (hybrid HTTP only), Claude-platform skills (anthropic-skills:*, HF, loop, schedule: Claude-only, n.a. elsewhere).

Slash commands: `.claude/commands/` 11 (brownfield, commit, create-prd, execute, explore-harness, impeccable, plan-feature, prime, primer, project-init, trading-analysis): Claude P; Codex M (no ~/.codex/prompts); Gemini M; opencode M; local n.a. Equivalents exist as hybrid tools (primer_workflow, project_init_workflow, brownfield_workflow). Deferred: convert to SSOT skills later; not in the minimal change.

## 6. Minimal change (reuse base.nix activations; no new aq- command, no new service)

### 6a. Skills: extend `linkSharedAgentSkills` (base.nix l.2097-2122)
Apply one loop to every per-skill link target and prune dangling links into the SSOT (symlinks only). Keep the live `~/.claude/skills` link.

```nix
  home.activation.linkSharedAgentSkills = lib.hm.dag.entryAfter ["createMcpConfig"] ''
    src="${sharedSkillsDir}"
    if [ -d "$src" ]; then
      mkdir -p "$HOME/.claude"
      ln -sfn "$src" "$HOME/.claude/skills"
      for dest in "$HOME/.codex/skills" "$HOME/.agents/skills"; do
        mkdir -p "$dest"
        for d in "$src"/*; do
          [ -d "$d" ] || continue
          t="$dest/$(basename "$d")"
          if [ -L "$t" ]; then ln -sfn "$d" "$t"; continue; fi
          [ -e "$t" ] || ln -s "$d" "$t"
        done
        for t in "$dest"/*; do
          [ -L "$t" ] || continue
          case "$(readlink "$t")" in "$src"/*) [ -e "$t" ] || rm -f "$t" ;; esac
        done
      done
      unset dest d t
    fi
    unset src
  '';
```
Real dirs (Codex bundled, `.system`) and upstream understand-* links do not point into `$src`, so they are untouched. To avoid waiting for a switch for new skills, check whether `scripts/ai/aq-sync-shared-skills.py` already does this (not read) and reuse it. Stale `~/.config/opencode/skills/lean-ctx` real dir: owner may `mv` it to an archive.

### 6b. MCP: one catalog, per-lane projection
Add `config/agent-mcp-catalog.json` (data only): per server `command`, `args` (with `{repo}`), `lanes` array, optional `exception` note, optional Codex `default_tools_approval_mode`. Entries: hybrid-coordinator, lean-ctx, osint-tools, github, semgrep (all lanes); rea (claude, gemini, opencode; Codex n.a. until sandbox validated); playwright (copy args from .gemini/settings.json); openaiDeveloperDocs (codex only, exception: provider docs). Env (HYBRID_URL, AIDB_URL, key files) stays in nix options (SSOT `nix/modules/core/options.nix`), never in the JSON.
In base.nix `let`: `mcpCatalog = builtins.fromJSON (builtins.readFile ../../config/agent-mcp-catalog.json);` and `mcpFor = lane: lib.filterAttrs (_: s: builtins.elem lane s.lanes) mcpCatalog.servers;`. Replace the literal jq/yq blocks in `reconcileAgentMcpClients` with `jq --argjson servers '${builtins.toJSON (mcpFor "claude")}' '.mcpServers += $servers'` (and yq for Codex). Add two steps in the same activation: Gemini (`~/.gemini/settings.json` `.mcpServers`, canonical ids, retiring "Harness MCP") and opencode (`~/.config/opencode/opencode.json` `.mcp.<id> = {type:"local", command:[cmd,args...], enabled:true}`; remote entries `type:"remote"`). Generate the `createMcpConfig` heredoc from the same attrset. Tracked `.mcp.json` and `.gemini/settings.json` are checked against the catalog (6d). Before renaming "Harness MCP" do a repo-wide rg for references (not done).
Owner decision: which servers go to every lane. Recommendation: read-only ones (github, semgrep, osint) everywhere; rea/playwright via sandboxed wrappers on lanes that already have them plus opencode; Codex keeps prompt approval.

### 6c. Local lane (scaffolded, not smaller)
1. `scripts/ai/delegate-to-local`: call `select_local_skills(task)` as `local_preflight.py` l.44-48 does and append `.prompt`.
2. `auto_tool_select_handlers.py` `handle_skill_content`: add `?compact=1` returning name, description, "When to Use", and first <=900 chars (reuse the limits in local_skill_projection); bridge `get_skill_content` (mcp-bridge-hybrid.py l.1586, schema l.878) gets optional `compact`. Full content remains available.
3. Make `list_skills` read `/skills/list` (SSOT filesystem merge) or have AIDB sync drop rows with no SSOT dir, so archived skills vanish. Needs a read of the AIDB sync path first (UNVERIFIED).

### 6d. Parity check
Existing, none cover lane parity: `skill-source-of-truth` (check-skill-source-of-truth.sh, only SKILL.md location), CI `skill-bundle-parity` (bundle registry), `tier0.d/check-agent-instruction-parity.sh` (instruction files), `tier0.d/check-lane-hook-parity.sh` (report-only; use as template). docs/AGENT-PARITY-MATRIX.md has no skill/MCP lane rows.
Add `scripts/governance/tier0.d/check-agent-surface-parity.sh`:
- Repo-checkable (HARD, CI-safe): catalog servers with lane claude/gemini present with identical command/args in tracked `.mcp.json` / `.gemini/settings.json` (jq on keys+commands only); no server in those files absent from the catalog; every non-all-lane server has an `exception` note; every SSOT skill dir has SKILL.md.
- Host-only (WARN, skip if `$HOME/.codex` absent): no dangling SSOT links in `~/.codex/skills`, `~/.agents/skills`; every SSOT skill linked; `~/.claude/skills` readlink equals SSOT; `codex mcp list` / `opencode mcp list` names match catalog.
Register in `config/ci-checks.json` (id `agent-surface-parity`, paths: catalog, .mcp.json, .gemini/settings.json, .agent/skills/**, nix/home/base.nix) and add rows to docs/AGENT-PARITY-MATRIX.md and a canon line (Rule 16) in the same PR.

## 7. Owner acts
- home-manager/nixos switch (e.g. `aq-deploy-current`) after merge: applies the new activations (Codex/agy links, Gemini + opencode MCP files). Catalog JSON edits also need a switch (read at eval time). Claude and opencode skills need no switch (already live).
- Optional `mv` of `~/.config/opencode/skills/lean-ctx` to an archive path.
- Decide server-to-lane scope (6b).

## Could not verify
Runtime skill discovery in agy (no list command; strings only); full opencode skill location list (truncated; `~/.agents/skills` scan unconfirmed); who adds lean-ctx to each lane's config (assumed lean-ctx setup); whether local Qwen has any MCP client; AIDB behaviour on archived skills; role of aq-sync-shared-skills.py; rea MCP failed to connect (CONNECTION_CLOSED) in this session. Reads were via ctx_shell in an isolated worktree (native Bash was blocked from the shared checkout), so uncommitted main-checkout files were not visible.
