# SKILL_INDEX.md — Agent Skill Routing Table
# Usage: Scan tags column for your topic. Load the full SKILL.md only when you need the detail.
# Path pattern: .agent/skills/<name>/SKILL.md
# Agent compatibility: all agents (Claude, Gemini, Codex, Local/Qwen3)

## How to Use This Index

1. Match your task to a skill by **tags** or **when-to-use**
2. Load the full SKILL.md content if the task is non-trivial (read the file)
3. For simple lookups (e.g. "what port is X?"), the tag line may be enough
4. Skills are lazy-loaded — only pull what the current task needs

Machine-readable auto-selection:
```bash
aq-skill-auto "<task or user prompt>" --agent codex --json --test
```
Agents and recursive self-improvement loops should call this before planning when the user did not explicitly name skills. Pass `reference_skills` by name to sub-agents; do not inline full skill content.

---

## Harness-Specific Skills (this codebase)

| Skill | Tags (excerpt) | When to Use |
|-------|----------------|-------------|
| `self-improvement` | self-improvement, issues-backlog, PRD, aq-report, roadmap, slice, priority | When asked to "run a self-improvement slice" or "improve the harness" — discover priority from issues-backlog/PRDs/reports, propose 3 options, then execute |
| `minimal-code` | minimal-code, over-engineering, YAGNI, reuse, ponytail, decision-ladder, dependency | BEFORE writing any implementation/new file/dependency — walk the ladder (YAGNI→codebase→stdlib→native→dep→one-line→MVP); pairs with /simplify |
| `finding-freshness` | freshness, multi-agent, concurrent, audit, backlog, stale-finding, verify-before-act | BEFORE logging or acting on any audit/review finding in a multi-lane session — re-verify it against current HEAD + concurrent commits; never request a grant or dispatch a fix for an unverified finding (a concurrent lane may have already fixed+released it) |
| `capability-intake` | plugins, skills, tools, mcp, admission | Security-gated review before adding external agent capabilities |
| `t3mp3st-intake` | t3mp3st, redteam, dual-use, admission, scope-gate | Evaluating T3MP3ST as a blocked capability candidate; use metadata-only `aq-tempest` commands, never active execution |
| `system-dev` | pre-commit, doc-sync, rule11, RAG-seed, tier0 | Pre-commit sequence; doc sync check; issue logging; any commit workflow |
| `nixos-system` | nix, flake, rebuild, options.nix, module, AppArmor | Adding Nix module/option; triggering rebuild; NixOS-specific Python env; port SSOT |
| `apparmor-rules` | apparmor, profile, ix, Ux, NoNewPrivileges, deny | Writing AppArmor rules; diagnosing EPERM; profile reload; denial→rule workflow |
| `aq-workflow` | aq-resume, aq-qa, health, drop-zone, HITL, commit-gate | Session start/resume; health checks; drop zone ops; HITL queue; commit gate |
| `coordinator-api` | coordinator, 8003, auth, loopback, /query, /memory | Calling coordinator API; auth headers; loopback exemption list; route catalog |
| `rag-operations` | rag, qdrant, 8003, collection, embedding, seed | RAG queries; seeding knowledge; collection names; threshold tuning; retrieval quality checklist (absorbed the former `rag-techniques`) |
| `osint-systems` | osint, research, public-source, website, data-source, stix, ledger | Passive public-source research; website/client discovery; osint-intelligence ledger ingestion |
| `testing-patterns` | qa, harness_qa, http_get, check, phase, mock, timeout | Writing QA checks; debugging check failures; http_get tuple unpacking; xfail |
| `context-efficiency` | context, tokens, RESUME, PULSE, sub-agent, slicing | Compaction recovery; sub-agent context slicing; RESUME.json authoring; token budget |
| `provider-request-error-recovery` | delegation, error-handling, llama-cpp, provider, retry | Provider call fails (empty response, 4xx, timeout, thinking bleed); simplify payload; single retry |
| `strict-json-output-contract` | json, prompt-contract, validation, output-format | Model returns prose instead of JSON; aq-qa probe format failures; parse-before-accept pattern |

---

## Role, Persona & Delegation Skills

| Skill | Tags (excerpt) | When to Use |
|-------|----------------|-------------|
| `role-contracts` | role, orchestrator, architect, implementer, reviewer | Any multi-agent session; what you're allowed to do; escalation triggers |
| `slice-authoring` | slice, delegation, context, acceptance-criteria, scope | Writing delegation prompts; scoping sub-agent context; verdict request format |
| `reviewer-gate` | reviewer, verdict, PASS, FAIL, revision, Gemini, self-review | Acting as reviewer; verdict format; Gemini review-gate contract; consuming verdicts |
| `escalation-protocol` | escalation, stop, surface, blocking, out-of-scope, destructive | When to stop vs continue; surfacing blockers; PULSE.log escalation entries |
| `task-eligibility` | eligibility, routing, local, gemini, thermal, batch, MLFQ | Which agent can take which task; thermal gates; mode selection; lane cost routing |
| `domain-shells` | domain, persona, security, systems, data-eng, SRE, SDET | Activating a domain persona; RAG namespace per domain; multi-domain task composition |

---

## Agent Coordination Skills

| Skill | Tags (excerpt) | When to Use |
|-------|----------------|-------------|
| `multi-agent-collab` | orchestrator, delegation, RESUME, handoff, slice | Multi-agent review cycles; handoff protocol; RESUME.json schema; role matrix |
| `agent-tool-map` | gemini, codex, claude, tool-names, run_shell_command | Writing Gemini/Codex prompts; tool call failures; agent-specific tool name lookup |
| `llm-config` | llama, qwen3, enable_thinking, switchboard, profile | llama.cpp payloads; token budget chain; switchboard profile selection; role:"tool" |
| `async-delegation` | delegation, background, dispatch, pending, fanout | Async task dispatch; checking delegation outputs; fanout patterns |

---

## Language & Framework Skills

| Skill | Tags (excerpt) | When to Use |
|-------|----------------|-------------|
| `python-async` | asyncio, fastapi, aiohttp, blocking, to_thread | Async handlers; blocking I/O offload; aiohttp session scoping; background tasks |
| `rust-ecosystem` | rust, cargo, clippy, fmt, nix | Rust toolchain commands; cargo check/test; NixOS Rust setup |

---

## Infrastructure Skills

| Skill | Tags (excerpt) | When to Use |
|-------|----------------|-------------|
| `nixos-deployment` | nixos, deploy, flake, rebuild, channel | NixOS deployment workflows; channel management |
| `system-recovery` | recovery, rollback, failsafe | System rollback; service recovery procedures |

---

## Security Skills

| Skill | Tags (excerpt) | When to Use |
|-------|----------------|-------------|
| `capability-intake` | plugins, skills, tools, mcp, admission | Security-gated review before adding external agent capabilities |
| `t3mp3st-intake` | t3mp3st, redteam, dual-use, scope-gate | Blocked T3MP3ST intake review; metadata-only audit/status/gates via `aq-tempest` |
| `security-scanner` | scan, vulnerability, hardening, secrets, owasp, semgrep, gitleaks | Pre-commit security review (Rule 10), config audit, dependency/secret scans; absorbed `security-audit` |
| `flake-review` | supply-chain, flake, hash, trust | Nix flake supply-chain review; input integrity |

---

## AI Stack Operation Skills

| Skill | Tags (excerpt) | When to Use |
|-------|----------------|-------------|
| `ai-stack-qa` | qa, smoke, phase, stack, health | Full stack QA runs; phase verification; declarative health check (absorbed `health-monitoring`, `system_bootstrap`) |
| `prsi-review` | prsi, review, autonomous, claude | PRSI autonomous review workflow |
| `tradingagents` | trading, analysis, buy, hold, sell | Financial analysis via multi-agent team |
| `understand-anything` | graph, visualization, architecture, dashboard, diff, knowledge-graph | Generate/use codebase knowledge graphs; visualize harness/OS topology; graph-backed change impact; feeds aq-wiki |
| `wiki-navigation` | wiki, knowledge-graph, architecture, subsystem, function-discovery, context-efficient | Read .understand-anything/wiki/<subsystem>.md before raw files; aq-wiki --section, --status, --update; AIDB wiki-sections semantic search |
| `lean-ctx` | context, compress, token, mcp, read, shell | File reads, shell output, any task where token usage is a concern; 10 read modes, 62 tools |

---

## Workflow / Process Skills

| Skill | Tags (excerpt) | When to Use |
|-------|----------------|-------------|
| `debug-workflow` | debug, trace, stack, isolate, bisect | Systematic debugging; error isolation |
| `performance-profiler` | profiling, slow, optimize, resource | Performance investigation; bottleneck analysis |
| `test-remediation` | test, failure, fix, remediation | Auto-fix failing tests |
| `async-delegation` | async, dispatch, fanout, background | Background delegation; checking task outputs |

---

## Frontend / Design Skills

| Skill | Tags (excerpt) | When to Use |
|-------|----------------|-------------|
| `frontend-design` | react, web, components, tailwind | Web component/page/app building |
| `impeccable` | oklch, typography, ux, polish | Production-grade UI polish; color/type system |
| `webapp-testing` | playwright, browser, screenshot, ui | Browser testing; UI behavior verification |

---

## Knowledge / RAG Skills

| Skill | Tags (excerpt) | When to Use |
|-------|----------------|-------------|
| `aidb-knowledge` | docs, lookup, offline | Offline keyword lookup in `docs/` (does not query AIDB) |

---

## Additional Skills (generated from .agent/skills/*/SKILL.md)

| Skill | Tags (excerpt) | When to Use |
|-------|----------------|-------------|
| `brand-guidelines` | brand, guidelines | Applies Anthropic's official brand colors and typography to any sort of artifact that may benefit from having Anthropic's look-and-feel. Use it when brand colors or style guidelines, visual formatting, or company desi... |
| `canvas-design` | canvas, design | Create beautiful visual art in .png and .pdf documents using design philosophy. You should use this skill when the user asks to create a poster, piece of art, design, or other static piece. Create original visual desi... |
| `internal-comms` | internal, comms | A set of resources to help me write all kinds of internal communications, using the formats that my company likes to use. Claude should use this skill whenever asked to write some sort of internal communications (stat... |
| `mcp-builder` | mcp, builder | Guide for creating high-quality MCP (Model Context Protocol) servers that enable LLMs to interact with external services through well-designed tools. Use when building MCP servers to integrate external APIs or service... |
| `mcp-server` | mcp, server | Inspect and operate the harness MCP services (ai-aidb, ai-aider-wrapper, ai-nixos-docs, redis-mcp, hybrid-coordinator) and discover community MCP servers. Use to check MCP service status/logs read-only or to browse ca... |
| `pdf` | pdf | Comprehensive PDF manipulation toolkit for extracting text and tables, creating new PDFs, merging/splitting documents, and handling forms. When Claude needs to fill in a PDF form or programmatically process, generate,... |
| `pptx` | pptx | Presentation creation, editing, and analysis. When Claude needs to work with presentations (.pptx files) for: (1) Creating new presentations, (2) Modifying or editing content, (3) Working with layouts, (4) Adding comm... |
| `project-import` | project, import | Sync docs/ into the AIDB catalog via scripts/data/sync-docs-to-ai.sh. Use after documentation changes that should be searchable through rag-operations; dry-run first. |
| `rea-reverse-engineering` | rea, reverse, engineering | BLOCKED: no runnable rea executable on this host (upstream @morluto/rea is macOS/Hopper-only). Reverse-engineering workflow (JS/Electron, .NET, native binaries under a bwrap no-net sandbox) to use only after the intak... |
| `skill-creator` | skill, creator | Create new skills, modify and improve existing skills, and measure skill performance. Use when users want to create a skill from scratch, edit, or optimize an existing skill, run evals to test a skill, benchmark skill... |
| `slack-gif-creator` | slack, gif, creator | Knowledge and utilities for creating animated GIFs optimized for Slack. Provides constraints, validation tools, and animation concepts. Use when users request animated GIFs for Slack like "make me a GIF of X doing Y f... |
| `theme-factory` | theme, factory | Toolkit for styling artifacts with a theme. These artifacts can be slides, docs, reportings, HTML landing pages, etc. There are 10 pre-set themes with colors/fonts that you can apply to any artifact that has been crea... |
| `web-artifacts-builder` | web, artifacts, builder | Suite of tools for creating elaborate, multi-component claude.ai HTML artifacts using modern frontend web technologies (React, Tailwind CSS, shadcn/ui). Use for complex artifacts requiring state management, routing, o... |
| `xlsx` | xlsx | Comprehensive spreadsheet creation, editing, and analysis with support for formulas, formatting, data analysis, and visualization. When Claude needs to work with spreadsheets (.xlsx, .xlsm, .csv, .tsv, etc) for: (1) C... |

## Skill Loading Protocol (for agents writing delegation prompts)

When instructing a sub-agent to use a skill:
```
# In delegation prompt — reference by name only:
reference_skills: ["apparmor-rules", "nixos-system"]

# Sub-agent reads the skill file at start of task:
# Path: .agent/skills/<name>/SKILL.md
```

Do NOT inline full skill content into delegation prompts.
Pass skill names — sub-agents load on demand.
Loading 1 skill ≈ 400–1000 tokens. Load max 2–3 skills per delegation.

---

## Adding a New Skill

1. Create directory: `mkdir -p .agent/skills/<name>`
2. Write `SKILL.md` with `## Tags` and `## When to Use` sections as first sections
3. Add a row to this index under the appropriate category
4. If skill fixes a recurring problem (2+ sessions): add it to the `ai-stack/agent-memory/MEMORY.md` index too
5. Run `scripts/governance/tier0-validation-gate.sh --pre-commit` before committing
