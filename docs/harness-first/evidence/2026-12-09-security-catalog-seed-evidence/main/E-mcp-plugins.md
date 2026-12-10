# E: MCP servers and plugins evaluation (2026-12-09)

## Summary table
| # | Item | Works? | Verdict |
|---|------|--------|---------|
| 1 | github MCP | Yes (get_me OK); list_pull_requests returned 118,480 chars (no minimal_output param exposed in this schema) | KEEP, but gh CLI stays canonical for scripts; use MCP with search_*/pull_request_read, not list_* |
| 2 | hybrid-coordinator MCP | Partial: get_hints, list_skills, coordinator_status, query_aidb OK; harness_health "timed out"; tool_catalog 401 Unauthorized (api-key mode) | FIX (auth for tool_catalog, harness_health timeout); KEEP |
| 3 | semgrep MCP | semgrep_scan FAILS: "Cannot create auto config when metrics are off" | FIX (config), fills a real gap (no SAST in CI/tier0) |
| 4 | osint-tools MCP | Schemas load; bbot stub, maigret=sherlock shim, mosaic=repo script | KEEP (no live runs); note bbot is a stub |
| 5 | rea MCP | Fails: `rea` binary does not exist anywhere | FIX (package it, or mark candidate not-enabled until packaged) |
| 6a | clangd-lsp plugin | clangd on PATH (/run/current-system/sw/bin/clangd); no .c/.cpp/.h files in repo | KEEP user-wide, DISABLE-HERE already correct |
| 6b | easel chart | Works (synthetic 3-row bar chart rendered) | KEEP |

## 1. github MCP vs gh
- Config: user scope, command scripts/ai/mcp-github-server (wrapper around ~/.nix-profile/bin/github-mcp-server). Registry candidate `github-mcp-readonly` uses `--read-only --toolsets context,repos,issues,pull_requests,actions,code_security`.
- mcp__github__get_me: OK, authenticated as MasterofNull (small output).
- mcp__github__list_pull_requests(owner=MasterofNull, repo=NixOS-Dev-Quick-Deploy, perPage=5, state=open): output 118,480 chars, spilled to a tool-results file. The loaded schema has no minimal_output parameter, so output cannot be trimmed on this tool version.
- `gh pr list --limit 5`: 5 tab-separated lines; with --json number,title,state 634 bytes. Roughly 150-200x smaller.
- Auth: MCP uses its own token via the wrapper; gh uses its own login. Two credentials to maintain.
- Repo usage: `rg "gh pr|gh api|mcp__github" scripts canon .agent` hits many scripts (scripts/upstream/dev, scripts/upstream/track; 115 files match gh pr/gh api); no mcp__github hits. CLAUDE.md/AGENTS.md/canon do not mention the github MCP.
- Coverage: MCP adds code-scanning alerts, get_job_logs, actions_*, search_code in typed form; gh covers all via `gh api`.
- Verdict: KEEP. CONSOLIDATE with gh as canonical for scripts and agents (already de facto, auditable via the aq wrappers, bounded output via --json/--jq). Use the MCP only for targeted reads (pull_request_read, get_job_logs, list_code_scanning_alerts). Optional FIX: pass a lower toolset or confirm the server version honors a minimal-output option.

## 2. hybrid-coordinator MCP
Command: python3 scripts/ai/mcp-bridge-hybrid.py (bridge to coordinator :8003; :8003/health returns 200).
- get_hints("fix nix module option"): OK, truncated at 4000 chars, returns hints, prompt_coaching, tool_suggestions. Includes a live runtime signal (ai_coordinator_delegate failed 2 times recently).
- list_skills: OK (truncated at 4000 chars; registry total 58).
- coordinator_status: OK (truncated; provider health, lessons, 58 skills).
- query_aidb("llama.cpp gpu layers"): OK but returned 2 CodeQL evidence chunks with content:null, source "documents_search_fallback". Poor relevance (the GPU-layer facts are in CLAUDE.md/infra docs) and no content field, so low utility.
- harness_health (aq-qa phase 0 equivalent): ERROR "timed out".
- tool_catalog: ERROR 401 Unauthorized {"mode":"api-key"}. The bridge lacks or mis-sends the coordinator API key for that endpoint, while other endpoints work, so auth is inconsistent per route.
- CLI comparison: `aq-hints "fix nix module option"` ran in 1.9 s wall and returned the same top hint (same backend). So get_hints is duplicate of aq-hints.
- Guidance direction: CLAUDE.md and AGENTS.md rules point at the CLI (`aq-hints`, `aq-resume`, `aq-session-start`, "Query aq-hints / /query / AIDB"); none names the mcp__hybrid-coordinator tools. That explains zero MCP usage.
- Verdict: FIX then KEEP. (a) Make the bridge send the API key for tool_catalog (401), (b) raise or stream the harness_health timeout (aq-qa phase 0 takes longer than the MCP deadline) or return async status, (c) fix query_aidb to return content. CONSOLIDATE: the CLI remains canonical in docs now; if the MCP becomes the preferred in-agent path, add one line to CLAUDE.md "Session Start" pointing at mcp get_hints, as it avoids shell wrapper overhead.

## 3. semgrep MCP
- Config: /run/current-system/sw/bin/semgrep mcp --transport stdio; env keys SEMGREP_MCP_DISABLE_TRACING and SEMGREP_SEND_METRICS (values set to off per nix/home/base.nix:2075-2082 which mirrors it for Codex). Installed via nix/modules/roles/agentic-toolchain.nix:62 (semgrep 1.161.0).
- semgrep_scan on scripts/ai/lib/a2a_guard.py + activation_signer.py: FAILED. "Cannot create auto config when metrics are off. Please allow metrics or run with a specific config." Root cause: the MCP tool passes `--config auto`, and auto requires metrics; our env sets metrics off.
- Direct CLI control: `semgrep --config p/python --metrics=off --quiet --json scripts/ai/lib/a2a_guard.py` works: 0 results, 0 errors, 1.35 s. So the engine and registry access work.
- Gap check: `rg semgrep .github/workflows scripts/governance` finds nothing (nix packaging only). Existing gates: grype in security.yml (dependency CVEs), tier0.d checks, CodeQL (recent commit #968 fixed CodeQL alerts). Semgrep adds local, fast, pre-commit SAST on Python/shell/YAML; CodeQL covers some of it only after push.
- Verdict: FIX. Options (least invasive first): use semgrep_scan_with_custom_rule with a local rule set (keeps metrics off), or add a repo rules file and call it. Setting SEMGREP_SEND_METRICS=auto lets `--config auto` work but sends metrics, which conflicts with the privacy intent; owner decision. Separate follow-up (not here): a tier0.d check running `semgrep --config <local rules> --metrics=off --error`.

## 4. osint-tools MCP
- Config: python3 ai-stack/mcp-servers/osint-tools/server.py (also projected into Codex config with approval mode "prompt").
- Schemas load: bbot(target), maigret(username), mosaic(selector). No live OSINT run. One validation call with empty username returned {"status":"failed","error":"username is required"} (no network).
- Backends: bbot at /run/current-system/sw/bin/bbot exists, but server.py's run_bbot is a stub ("BBOT derivation is pending. Use maigret or mosaic for now."); maigret is scripts/ai/maigret, a shim that execs `sherlock` (/run/current-system/sw/bin/sherlock present); mosaic is scripts/ai/mosaic.
- Relation to skill .agent/skills/osint-systems/SKILL.md: server implements the PRD's "Core Trinity"; the skill is the passive-research workflow guidance. They are complementary, not duplicate.
- Verdict: KEEP. Follow-up FIX: bbot installed but unused: wire run_bbot to the binary (passive preset only) when needed; maigret is really sherlock, so name/tool descriptions overstate. Leave "prompt" approval.

## 5. rea MCP
- .mcp.json: command scripts/ai/mcp-rea-sandboxed, args ["rea","--transport","stdio"]. Wrapper passes the admission gate (candidate `rea-reverse-engineering` state "enabled"), then runs `aq-confine --profile readonly-analysis --net none --scratch -- rea --transport stdio` (bwrap). `command -v rea` => MISSING, hence `bwrap: execvp rea: No such file or directory`.
- Provenance: rg for rea in config/, nix/, docs/, .agent/ finds the candidate registry entry (config/agent-capability-intake-candidates.json), capability catalog and index, the skill .agent/skills/rea-reverse-engineering/SKILL.md, the evidence docs/harness-first/evidence/2026-10-22-rea-activation.md, and tests scripts/testing/test-rea-sandbox.py (ci-checks.json id rea-sandbox-tests). The candidate has no `package`, `source` or `upstream` fields, and nix/ has zero references to a rea package. The activation evidence validated only the sandbox launcher and admission logic, not the server binary itself (tests pass without a real `rea`).
- What is missing: a Nix derivation or package providing a `rea` executable (REA = "Reverse Engineer Anything" MCP server) on PATH, plus pinned upstream source metadata in the candidate record. Also, inside `--net none` bwrap with tmpfs HOME, the binary must be reachable via the readonly-analysis profile (nix store paths on PATH).
- Minimal correct fix: (1) identify the upstream repo (not recorded in the repo; needs owner or a capability-intake lookup), (2) add a pinned package under nix (e.g. a derivation in nix/ or flake input, listed in nix/modules/roles/agentic-toolchain.nix near semgrep at line ~62), (3) add `source`/`package` fields to the candidate entry, (4) add a test asserting `command -v rea` or run `rea --help` inside the wrapper. Until packaged, set candidate state to a non-enabled state so the client config projection stops listing a dead server (honest status). Do not install anything now (not done).
- Verdict: FIX.

## 6. Plugins
- clangd-lsp: clangd on PATH at /run/current-system/sw/bin/clangd. `fd -e c -e cpp -e h` in the repo found no C/C++ sources. .agent/memory/prior-art-marlin-mcu-ci.md (2026-12-06) is a blueprint for future embedded-hardware firmware CI (PlatformIO, Marlin pattern), not existing C code. Verdict: KEEP enabled user-wide for future firmware work; keep disabled in this repo (.claude/settings.json) since there is nothing to index here. Re-enable per embedded project.
- easel: mcp__easel__chart rendered a synthetic 3-row bar chart ("bar chart Synthetic, calls, from JSON"; github 0, hybrid 3, semgrep 1). Verdict: KEEP.

## Notes
- Config read via `jq '.mcpServers.<name>|{command,args}'` only; no env values, headers or tokens were printed. github MCP server is in ~/.claude.json (keys: args, command, env, type). In .mcp.json (project): hybrid-coordinator, lean-ctx, rea, semgrep.
- No repo or settings edits were made; only this report was written.
