# Group B evaluation: system, NixOS, security, QA skills (2026-12-09)

Method: read each .agent/skills/<name>/SKILL.md, checked every referenced path/command/port with rg/fd/command -v, ran read-only probes with `timeout 30`. No repo edits. Caveat: the session was worktree-isolated and the Bash tool intermittently refused to run (cwd resolved to the shared checkout), so later probes ran via lean-ctx ctx_shell inside the worktree `.claude/worktrees/tool-parity-eval-20261209` (same tracked content). `aq-qa 0 | tail` returned empty output twice (inconclusive); `aq-qa 3` printed "1 passed, 0 failed".

## Summary table

| skill | works? | description ok? | overlaps | verdict |
|---|---|---|---|---|
| nixos-system | mostly; aidb port comment 8082 vs live 8002, section 5 contradicts section 3, HANDOFF.md ref missing | weak (title only) | apparmor-rules, system-dev | FIX |
| nixos-deployment | NO: removed phase-resume CLI flags, Ollama/MindsDB stack, missing scripts, nonexistent `ai-servicectl` | placeholder | system_bootstrap, health-monitoring | FIX (rewrite) |
| system-dev | mostly; delivery workflow stale, HANDOFF.md and memory/* paths missing | weak | nixos-system, testing-patterns | FIX |
| system_bootstrap | NO: body is a raw Python script, target scripts missing, duplicate copy in ai-stack/agents/skills | placeholder | health-monitoring, ai-stack-qa | MERGE into ai-stack-qa |
| system-recovery | yes (wired in config/drops.yaml); tells agent to run nixos-rebuild/systemctl (owner acts) | weak | debug-workflow | FIX |
| apparmor-rules | content yes; wrong Nix option (`enforce=true` vs `state="enforce"`); apparmor_parser not on PATH | weak | nixos-system sec 4, system-dev sec 9 | FIX |
| flake-review | yes: check-flake-age.sh runs, all PASS | weak | security-scanner | FIX (description, revert step) |
| security-audit | partly: script is only pip-audit/npm-audit wrapper | weak | security-scanner | MERGE into security-scanner |
| security-scanner | partly: raw grep/find/ls (hook-denied), host-wide scans, ignores gitleaks/semgrep | good | security-audit | KEEP + FIX |
| capability-intake | yes (list/audit ran, test passes) | good | t3mp3st-intake, rea | KEEP |
| t3mp3st-intake | yes (status/gates ran, test passes); example expiry date already past | good | capability-intake | KEEP + small FIX |
| osint-systems | yes (5 tests pass, slugs and tools exist) | good | none | KEEP |
| rea-reverse-engineering | NO: no runnable `rea`, upstream premise wrong | good wording, false "enabled" | capability-intake | FIX (mark blocked) |
| health-monitoring | script passes, skill documents an old version | placeholder | ai-stack-qa | MERGE into ai-stack-qa |
| ai-stack-qa | mostly; 4 wrong script paths | good | health-monitoring, system_bootstrap | KEEP + FIX (absorb) |
| debug-workflow | yes, generic; raw grep/ls; no harness aids | good | system-recovery, test-remediation | KEEP + small FIX |
| test-remediation | wired in drops.yaml; `bats` absent; commit step conflicts with delivery rules | weak | debug-workflow | FIX |
| testing-patterns | partly stale: runner.py, phaseNN/PHASE_CHECKS, xfail, app.py do not exist as described | weak | system-dev sec 8 | FIX (substantial) |
| performance-profiler | partly: py-spy/kernprof/pidstat/iotop/ab/perf not installed; one aq-report key not found | good | none | KEEP + FIX |

## Per-skill evidence

### nixos-system
- Exist: nix/modules/services/mcp-servers.nix, roles/ai-stack.nix, core/options.nix, profiles/ai-dev.nix. `commonServiceConfig` (mcp-servers.nix:357), `repoSource` (:77), `serviceWritablePaths` (:222), `hybridDeps` (:467) found. Profiles are not only in mcp-servers.nix: ai-llama-cpp in roles/ai-stack.nix:1992, dashboard in command-center-dashboard.nix:371, oncalld in oncalld.nix:67.
- `python3Env =` definition not found by rg in nix/modules (claim unverified).
- options.nix `ports` default aidb 8002 (options.nix:3706), hybrid 8003; skill comment says aidb 8082 (8082 is another option, options.nix:1887/3670). Live: 8002/health = 200.
- `.#hyperd-ai-dev` could not be confirmed statically: flake.nix builds nixosConfigurations dynamically from host facts (flake.nix:361).
- Section 5 uses `${cfg.repoPath}/service.py` while section 3 says never use the live repo path for ExecStart (contradiction).
- HANDOFF.md referenced; `fd -i handoff` (depth 4, excl. archive) finds none.
- Verdict FIX. Description: `Author and wire NixOS service modules in this repo: commonServiceConfig hardening, ports from options.nix, ExecStart under /home noexec/DAC limits, sops secrets, rebuild targets. Use when adding/changing a Nix module, service option or port, or when a service fails after nixos-rebuild.` Fix aidb comment to 8002; replace section-5 example with the `${toString repoSource}` pattern; replace "PENDING-REBUILD in HANDOFF.md" with RESUME.json/PULSE.log (or the real handoff location); reduce section 4 to a pointer to apparmor-rules.

### nixos-deployment
- `./nixos-quick-deploy.sh --help` (ran): options are --host --user --profile --nixos-target --update-lock --boot --recovery-mode --build-only --skip-system-switch --skip-health-check --list-phases --version. Banner: "No template rendering. No legacy phase path."
- `rg -c "start-from-phase|reset-state|--resume" nixos-quick-deploy.sh` = no matches (rg printed nothing): documented `--start-from-phase`, `--reset-state`, `--resume`, state.json ops do not exist.
- `--list-phases` prints 11 scripts (phase-01..08 plus three phase-09 variants).
- MISS scripts/system-health-check.sh (real: scripts/health/system-health-check.sh). `ai-servicectl` not on PATH (only templates/home.nix and archives). Ollama 11434 / MindsDB / Open WebUI 8081 do not match the stack (llama.cpp 8080, embed 8081). Related skills ai-service-management, ai-model-management, mcp-database-setup do not exist in .agent/skills.
- 549 lines mostly stale examples. Verdict FIX (rewrite to ~60 lines). Description: `Run or dry-run the flake-first nixos-quick-deploy.sh (fresh bootstrap or update): host/profile, build-only, boot vs switch, recovery mode. Use when asked to deploy, bootstrap or update this NixOS host; switch/sudo steps are owner acts.` Body: options from `--help`, owner-act commands printed not run, point to aq-deploy-current and ai-stack-qa for post-deploy checks; drop Ollama/MindsDB/phase-resume content.

### system-dev
- Exist: tier0-validation-gate.sh (uses AQ_QA_SKIP_REPORT_BACKED_CHECKS, line 1012), seed-rag-knowledge.py, aq-commit-facts, repo-structure-lint.sh, phase0.py, _aq-qa-bash, PULSE.log, RESUME.json, AGENTS.md, ai-stack/agent-memory/MEMORY.md.
- Missing: HANDOFF.md, `memory/issues-backlog.md` (real: .agent/memory/issues-backlog.md), `memory/apparmor-enforce.md`.
- Stale vs CLAUDE.md: six steps omit PM tracker, worktree-per-slice, `aq-land` PR delivery; step 6 `git add; git commit` contradicts the Delivery Workflow canon.
- Verdict FIX. Description: `Per-slice development discipline for this repo: tier0 pre-commit gate, PULSE/RESUME atomic state, doc-sync matrix, issue logging (Rule 11), RAG seeding, QA check authoring. Use before any commit and when logging a discovered issue.` Update section 1 to the worktree + tier0 && commit + aq-land flow with PM-tracker step; fix the three paths; move section 9 AppArmor line to apparmor-rules.

### system_bootstrap
- Description is "Instructions and workflow for the system_bootstrap skill."; body is an executable Python file. Diff against ai-stack/agents/skills/system_bootstrap/SKILL.md is empty (identical).
- It runs scripts/test_services.sh and scripts/test_real_world_workflows.sh: both MISSING. REPO_ROOT = parents[2] is wrong for its location.
- Verdict MERGE into ai-stack-qa (intent "verify stack before delegating" is covered by `aq-qa 0` + scripts/health/system-health-check.sh). Repoint config/capability-index.json and fix the ai-stack/agents/skills copy for parity.

### system-recovery
- Wired in config/drops.yaml:19 (watch logs/alerts/*.json; team Architect/Coder/Tester); grant subject in scripts/ai/aqos-rollback:92. Steps 4-5 run `nixos-rebuild switch` / `systemctl restart` (owner acts per CLAUDE.md and Rule 13); tool names are Gemini-lane names.
- Verdict FIX. Description: `Automated drop skill: diagnose a failing service from a logs/alerts/*.json health alert (journalctl, aq-qa re-check) and write a post-mortem. Use when an alert file lands or aq-qa reports a failed check.` Steps 4/5: prepare the fix in a worktree and print exact owner commands; step 1 add "query AIDB error-solutions".

### apparmor-rules
- Ran: /etc/apparmor.d lists ai-hybrid-coordinator, ai-llama-cpp; `journalctl -k --since "1 hour ago"` DENIED search returned none; `apparmor-fix-agent.py --help` works (--profile --input-json --since --dry-run --commit-staged --alert-id). `apparmor_parser` not on PATH (only `apparmor_status` in /run/current-system/sw/bin), so the "apparmor_parser -p" syntax-check advice is unverified on this host.
- Defect: section 7 uses `enforce = true;`/`complain = true;`; repo uses `state = "enforce"` or `"complain"` (ai-stack.nix:1993, oncalld.nix:67, mcp-servers.nix:2599). Patch: `state = "enforce";   # "complain" while developing`; last paragraph: `Start with state = "complain" during development; switch to "enforce" once denials are resolved.`
- Add pointers to scripts/ai/lib/apparmor_rules.py and the fix agent.
- Verdict FIX. Description: `Write and debug AppArmor profiles for NixOS services in this stack: valid modes (rwkix), NoNewPrivileges ix-only rule, denial-to-rule workflow, complain vs enforce state. Use when a service gets EPERM/EACCES, a profile fails to parse, or you add a service profile.`

### flake-review
- check-flake-age.sh ran (offline, 48h gate): all inputs PASS (e.g. crane age_hours=825). simulate_nix_change exists (domain_router.py, MCP tool). Wired in config/drops.yaml:47.
- Step 3/5 "revert flake.lock" conflicts with CLAUDE.md Dependency Hygiene (fix forward; release notes on every version change).
- Verdict FIX. Description: `Audit a flake.lock change: list moved inputs, enforce the 48h age gate (check-flake-age.sh), dry-build, require upstream release-note review. Use when flake.lock is modified or a flake update is proposed.` Replace "revert" with "hold the update and report; fix forward if build breaks"; add "read release notes for every moved input; list under Upstream changes reviewed".

### security-audit
- scripts/security/security-audit.sh exists; usage: runs pip-audit on ai-stack requirements.txt and npm audit on package.json roots, writes audit-YYYY-MM-DD.json and latest-security-audit.json. pip-audit and vulnix are not on PATH (npm is). The skill's ".gitleaks.toml allowlist" step and "AppArmor policy violations" are not done by the script; .gitleaks.toml exists, gitleaks 8.30.1 installed. "JIRA tickets" vestigial.
- Verdict MERGE into security-scanner (carry Rule 1 script use, Rule 3 actionable fixes, JSON report path, gitleaks step).

### security-scanner
- Helpers exist: check-api-auth-hardening.sh (ran: 4x PASS incl. runtime auth path code=200), check-mcp-health.sh, smoke-focused-parity.sh, check-sops-sync.sh, repo-structure-lint.sh. `getcap` present; pip-audit/vulnix absent (hidden by `2>/dev/null ||`).
- Problems: raw `grep -rn`, `find`, `ls -la` throughout (hook-denied); Phase 4 scans /etc/nixos not the repo; `sudo iptables`, `sudo -l` are owner acts; `curl https://localhost` for plain-HTTP loopback services; semgrep (on PATH), gitleaks, scripts/security/aq-closure-scan, osv-scanner/trivy/syft-grype (registry: enabled) not mentioned.
- Verdict KEEP + FIX. Replace Phase 1/4 with `rg -n --glob '*.{py,sh,nix}' -e '(password|secret|api_key|token)\s*=\s*["'"'"'][^"'"'"']+'`, `rg -n 'port = [0-9]+;' nix/`, `gitleaks detect --no-banner`, `semgrep --config auto <path>`, `scripts/security/security-audit.sh`, `scripts/security/aq-closure-scan`; mark sudo commands "owner act: give exact commands"; absorb security-audit.

### capability-intake
- `aq-capability-intake list` ran (17 candidates); `audit rea-reverse-engineering --json` ran; `test-capability-intake.py` PASS; all Files entries exist; 70 referencing files.
- Add trigger wording to frontmatter and one caution: registry `enabled` does not prove a runnable binary (rea case).
- Verdict KEEP. Description: `Deny-by-default admission review for external plugins, skills, MCP servers and CLIs via aq-capability-intake list/audit. Use before adding, enabling, updating or delegating review of any external capability.`

### t3mp3st-intake
- `aq-tempest status --json` ran (active_execution "scope-gated-runtime-pending", pinned ae32cf5...); `gates --json` ran; `test-aq-tempest.py` PASS; PRD/registry exist.
- Defect: `scope-create` example `--expires-at 2026-07-10T00:00:00Z` is already past (today 2026-12-09). Use `$(date -u -d '+7 days' +%Y-%m-%dT%H:%M:%SZ)`; label targets as placeholders.
- Verdict KEEP + small FIX; add a when-to-use sentence to frontmatter; cross-link with capability-intake.

### osint-systems
- Ran: test-osint-research-ingest, test-osint-active-recon-gate, test-osint-tools-mcp-contract, test-curated-web-research: all PASS. All six workflow slugs exist in config/curated-web-research-sources.json. `osint_research_ingest`/`osint_recon_status` exist in hybrid-coordinator extensions/mcp_handlers.py. Instructions and PRD files exist. No live OSINT run; osint-tools MCP (bbot/maigret/mosaic) not invoked.
- Gap: add one line that the osint-tools MCP tools (bbot, maigret, mosaic) are active-recon class and gated by `osint_recon_status`.
- Verdict KEEP.

### rea-reverse-engineering
- `command -v rea` empty. `mcp-rea-sandboxed` with no args prints usage (admission gate passes). `.mcp.json` entry runs `mcp-rea-sandboxed rea --transport stdio`, which execs `aq-confine --profile readonly-analysis --net none --scratch -- rea` and fails (`bwrap: execvp rea`). The `rea` MCP server also failed to connect in this session (CONNECTION_CLOSED).
- Source of rea: registry candidate `rea-reverse-engineering` (config/agent-capability-intake-candidates.json ~696-730): install type mcp, command scripts/ai/mcp-rea-sandboxed args `rea --transport stdio`, pinned_version 0.1.0, state "enabled", review_status accepted-with-mitigations, upstream https://github.com/morluto/rea; activation evidence docs/harness-first/evidence/2026-10-22-rea-activation.md and tasks_inbox/capability-intake-rea.md. rg over nix/, flake.nix: no `rea` package, home-manager entry or PATH provider.
- Root cause already recorded in docs/harness-first/evidence/2026-11-07-gate-lane-findings.md item 6 and still unresolved: npm package is `@morluto/rea` (I confirmed `npm view @morluto/rea version` = 0.2.1), described as reverse-engineering automation for Hopper Disassembler, needs macOS 12+ and the proprietary Hopper app, does not expose the allowlisted tools (`analyze_javascript_application` etc.), and the pinned integrity hash matches neither tarball nor npm sha512. test-rea-sandbox.py (4 tests) and test-capability-intake.py pass because they validate registry/launcher only, not a runnable server.
- Missing: (1) a Linux-capable REA server with the documented analyze_* tools; (2) a Nix package providing an executable `rea` inside the sandbox closure; (3) correct pin/hash; (4) an end-to-end launch test. The skill's example `mcp-rea-sandboxed analyze-javascript-application /path --json` is also wrong: the launcher takes `<cmd...>` and would exec a command with that name.
- Verdict FIX, do not archive. Description: `Reverse-engineering capability (REA) for JS/Electron, .NET and native binaries under a bwrap no-net sandbox. CURRENTLY BLOCKED: no runnable rea executable (upstream @morluto/rea is Hopper/macOS only). Use only after the intake is re-opened and a Linux-capable server is packaged.` Add a STATUS banner in the body citing the 2026-11-07 finding. Owner decision: set candidate blocked and drop `rea` from `.mcp.json`, or name a Linux replacement. Add a registry/test gate that `enabled` requires a resolvable executable.

### health-monitoring
- `scripts/health/system-health-check.sh` ran (read-only): OK for ai-stack.target, aidb, hybrid, ralph, aider, otel, switchboard, qdrant, llama-cpp and embed, postgres, redis-mcp, dashboard api, prometheus, plus endpoints; "Declarative health check passed", rc 0. Only `--detailed|-v` is parsed; `--fix` and the 14 sections (Flatpak, Ollama, Goose, Powerlevel10k, npm prefix) do not exist. DEPLOYMENT-SUCCESS-V5.md missing; related skills missing; "Last Updated 2025-11-22".
- Verdict MERGE into ai-stack-qa. Carry: script path, `--detailed`, exit-0 semantics, CI-gate use, tee-for-issue-report example. Drop `--fix` and the Flatpak/Ollama sections.

### ai-stack-qa
- All aq-* commands exist (aq-qa, aq-runtime-diagnose, aq-llama-debug, aq-context-card, aq-context-bootstrap, aq-capability-gap, aq-runtime-act/plan/remediate, aq-system-act, aq-capability-plan). `aq-runtime-diagnose --preset llama-cpp --json` ran (service active, ExecStart shown); `aq-qa 3` ran: 1 passed, 0 failed. Live GETs: 8002/health 200, 8003/health 200, /hints?q=nixos 200, 8080 200, 8081 200, 8085 200, 8004 200, 6333/collections 200 (6333/health is 404, skill uses /collections correctly).
- Wrong paths: scripts/ai-stack-health.sh (real scripts/ai/ai-stack-health.sh or scripts/testing/check-ai-stack-health.sh), scripts/check-mcp-health.sh (real scripts/testing/check-mcp-health.sh), scripts/import-agent-instructions.sh (real scripts/data/import-agent-instructions.sh), scripts/testing/check-runtime-incident-tooling.sh (no such file). `sudo systemctl restart ai-aidb.service` is an owner act. Two rules numbered "7."; lines ~115-155 are a wall of text better moved to a reference file.
- Verdict KEEP + FIX + absorb health-monitoring and system_bootstrap.

### debug-workflow
- Generic and sound; commands exist. Uses raw `grep` and `ls -la` (hook-denied). Lacks harness aids: `aq-hints`, AIDB `error-solutions` query, Rule 11 logging, Rule 6 three-retry stop.
- Verdict KEEP + small FIX: add Phase 0 `aq-hints "<error text>"` + error-solutions query; Phase 6.5 log to .agent/memory/issues-backlog.md and seed error-solutions if >10 min; replace grep/ls with rg/als; add "stop after 3 failed attempts and report".

### test-remediation
- Wired in config/drops.yaml:40. `pytest` present, `bats` absent (use `aq-tool bats`). Step 7 "Commit the fix" conflicts with delivery rules (tier0 pre-commit, aq-land PR, Rule 17).
- Verdict FIX. Description: `Automated drop skill: given a .reports/test-failures/*.json|log file, find the failing test and source, hypothesise, hand a bounded fix to the Coder, re-run only the failing test, and have the Auditor verify the assertion is not weakened. Use when a test-failure report lands.` Step 7: "stage the fix; commit via tier0 pre-commit and aq-land".

### testing-patterns
- `http_get` at scripts/testing/harness_qa/core/helpers.py:152 returns tuple[int,str], timeout 5, `(-1, '')` on error (skill omits the -1 case).
- Stale: `harness_qa/runner.py` absent (entry is main.py with --json/--sudo/--layer/--causality/--remediate); phases dir has phase0.py and phase8.py, not phase86.py; no PHASE_CHECKS/PHASES.extend registry found in main.py; no `xfail` anywhere in harness_qa (rg); `dashboard/backend/api/app.py` absent (api/main.py, routers under routes/). `systemctl restart` and `sudo nixos-rebuild` are owner acts.
- Verdict FIX (substantial). Description: `How to write and run harness_qa checks (scripts/testing/harness_qa): http_get tuple contract, timeouts, mock-vs-live boundaries, dashboard/coordinator check patterns. Use when adding or debugging an aq-qa check.` Keep sections 1, 2, 4, 5, 6; rewrite 3, 7, 8, 10 from phases/phase0.py and main.py; absorb system-dev "QA Check Authoring Rules" and leave a pointer there.

### performance-profiler
- Tools: strace, jq, psql, redis-cli present; py-spy, kernprof, pidstat, iotop, ab, perf absent (skill never mentions `aq-tool <pkg>`). aq-report exists with `--format json`; key `route_search_latency_decomposition` exists (aq-report:1766/8396); `semantic_cache_hit_rate` not found by rg (jq returns null). I did not run profilers or the load test.
- Verdict KEEP + FIX: add "missing tools: run via `aq-tool py-spy`"; replace the cache-hit key with a verified one (check `aq-report --format=json | jq 'keys'`); warn never to load-test :8080 (local model parallel=1) and note GPU layers <= 12 / 27 GB RAM constraints.

## Consolidation proposals

1. security-audit into security-scanner. Append to security-scanner:
```
## Dependency and secret audit (formerly security-audit)
- `scripts/security/security-audit.sh` runs pip-audit + npm audit; report: ${AI_SECURITY_AUDIT_DIR:-~/.local/share/nixos-ai-stack/security}/latest-security-audit.json. pip-audit/vulnix are not installed: `aq-tool pip-audit`.
- Secrets: `gitleaks detect --no-banner` (allowlist in .gitleaks.toml).
- Prioritise High/Critical; propose actionable fixes only.
```
Turn security-audit/SKILL.md into a short alias stub (`description: Alias: superseded by security-scanner; kept for config/drops and capability-index references.`) until its ~32 referencing files are repointed.

2. health-monitoring + system_bootstrap into ai-stack-qa. Insert after section 1:
```
### 1.5 Declarative unit + endpoint check
scripts/health/system-health-check.sh [--detailed]   # exit 0 and "Declarative health check passed" = healthy
```
plus the four path fixes. Leave alias stubs for both; strip the Python body from system_bootstrap in both copies (.agent/skills and ai-stack/agents/skills) for parity.

3. nixos-system / nixos-deployment / system-dev: keep three, state the boundary in each description (authoring modules / running nixos-quick-deploy.sh / commit discipline); move all AppArmor content into apparmor-rules.

4. debug-workflow vs system-recovery vs test-remediation: keep all (two are automation drops with fixed team handoffs); have the two drops begin with "follow debug-workflow Phases 1-4" to reduce drift.

5. capability-intake / t3mp3st-intake / rea: keep; add cross-reference line in capability-intake; add a registry validator that state `enabled` requires a resolvable executable (would have caught rea).

## Wiring (references outside each skill dir; rg over CLAUDE.md, AGENTS.md, .agent, canon, scripts, config, .claude/commands)
Counts: nixos-system 23, nixos-deployment 12, system-dev 8, system_bootstrap 3, system-recovery 6, apparmor-rules 9, flake-review 8, security-audit 32 (name collides with script names), security-scanner 8, capability-intake 70, t3mp3st-intake 7, osint-systems 15, rea 7, health-monitoring 8, ai-stack-qa 6, debug-workflow 6, test-remediation 6, testing-patterns 11, performance-profiler 4. Most hits are generated indexes (config/capability-index.json, progressive-disclosure-domains.json). Real workflow wiring exists only for system-recovery, test-remediation, flake-review (config/drops.yaml) and capability-intake/osint (catalog + tests). Suggested wiring: ai-stack-qa in CLAUDE.md Session Start/validation; debug-workflow in the RSI "Diagnose/Register" step; performance-profiler in .agent/INFRASTRUCTURE-CONSTRAINTS.md tuning guidance; security-scanner in Rule 10 SECURITY GATE; flake-review in Dependency Hygiene. No skill is an archive candidate on usage alone.
