---
name: aq-workflow
description: "AQ harness session workflow: resume, hints, QA/health checks, delegation, commit gate and validation."
metadata:
  doc_type: skill
  id: aq-workflow
  title: AQ Workflow Skill
  status: active
  tags: [aq-resume, aq-qa, aq-health, HITL, drop-zone, delegation, session, commit-gate, validation, aq-hints]

---

# AQ Workflow Skill — NixOS-Dev-Quick-Deploy Harness

## Description
Canonical workflow reference for NixOS-Dev-Quick-Deploy agent sessions, QA checks,
delegation routes, validation gates, recovery files, and commit conventions.

## Tags
aq-resume, aq-qa, aq-health, HITL, drop-zone, delegation, session, commit-gate, validation, aq-hints

## When to Use
Session start/resume after compaction; running health/QA checks; HITL alert queue; drop zone task dispatch;
choosing delegation mode (direct/agent/hybrid/auto); understanding aq-* CLI commands.

## Purpose
Canonical reference for all harness CLI tools, delegation modes, QA commands, and
session management. Use before reaching for raw shell commands.

## Usage
Load this skill at the start of non-trivial harness work to choose the correct
session, QA, delegation, validation, and handoff commands before executing a slice.

---

## 1. Session Lifecycle

```bash
aq-resume                          # FIRST after any compaction or context loss
                                   # Outputs: objective, phase, todo snapshot, uncommitted changes

aq-prime                           # Progressive disclosure onboarding (orient to harness state)

aq-session-start --task "<task>"   # Mandatory context hydration before starting work
                                   # Writes RESUME.json, loads HANDOFF.md, orient to phase
```

**Rule: aq-resume before anything else after compaction.**

---

## 2. Health + Reporting

```bash
# Quick health check (all phases, skip slow report-backed checks)
AQ_QA_SKIP_REPORT_BACKED_CHECKS=1 timeout 90 scripts/ai/aq-qa 0

# Full QA with report-backed checks (slower, needs aq-report snapshot)
AQ_PRIMARY_HOME=$HOME timeout 60 python3 scripts/ai/aq-report --format json > .agents/delegation/outputs/aq-report.json
AQ_QA_AQ_REPORT_PATH=.agents/delegation/outputs/aq-report.json scripts/ai/aq-qa 0

# Full system report (human-readable)
scripts/ai/aq-report

# Qwen3 analysis of latest report snapshot
scripts/ai/aq-insights

# Extract institutional memory from recent work
scripts/ai/aq-commit-facts
```

---

## 3. HITL Alert Queue (Phase 86)

```bash
# Check pending alerts
scripts/ai/aq-alerts                 # List all pending
scripts/ai/aq-alerts --count         # Count only (exits 1 if pending > 0, by design)

# Review an alert
scripts/ai/aq-review <alert-id>      # Show full alert detail

# Act on an alert
scripts/ai/aq-approve <alert-id>     # Approve (e.g. apply AppArmor rule, proceed with action)
scripts/ai/aq-reject <alert-id>      # Reject and archive
scripts/ai/aq-defer <alert-id>       # Defer to next session
```

`aq-approve`, `aq-reject` and `aq-defer` are owner acts; agents do not self-approve. Owner decisions are
asked as a plain numbered question in the CLI with a recommended default.

Alert severities: `critical` > `high` > `medium` > `low`
Alert types: `human_gate` (requires human), `auto_ok` (auto-approved), `rebuild_required`

---

## 4. Drop Zone (Phase 85)

```bash
# Queue a task for async execution by aq-drop-daemon
scripts/ai/aq-drop --title "Task title" --body "Task description" --severity medium

# Drop files: .agents/drops/*.drop.yaml (auto-picked up by daemon)
# Daemon status
systemctl is-active ai-drop-daemon
```

DropSpec fields: `title`, `body`, `severity` (critical/high/medium/low), `agent` (optional),
`human_gate` (bool), `rebuild_required` (bool).

Security: injection guard rejects `$(`, `` ` ``, `&&` in drop fields.

---

## 5. Delegation — Agent Routing

### delegate-to-local
```bash
# Mode selection is critical:
scripts/ai/delegate-to-local --mode direct --role implementer --prompt "..."
# direct  = goes straight to llama.cpp (Qwen3). Use for analysis/reasoning/code gen.
#           Model CANNOT run shell commands — will hallucinate live results.

scripts/ai/delegate-to-local --mode agent --role implementer --prompt "..."
# agent   = full tool-calling loop (Qdrant, coordinator, AIDB queries). Use for live lookups.

scripts/ai/delegate-to-local --mode hybrid --role architect --prompt "..."
# hybrid  = RAG-grounded lookup ONLY. Coordinator intent classifier will defer "planning"
#           tasks to Claude and return empty response. Use only for RAG queries.

scripts/ai/delegate-to-local --mode auto --role implementer --prompt "..."
# auto    = classify_mode() heuristic selects mode. Default for general tasks.

# Token budget (direct mode only):
DIRECT_MAX_TOKENS=4096 scripts/ai/delegate-to-local --mode direct --prompt "..."
# WARNING: default direct mode = 4096 tokens = ~800s at about 5 tok/s on the Renoir APU.
# Use DIRECT_MAX_TOKENS=512 for focused tasks. Set explicitly — don't rely on defaults.

# Check status of async task:
scripts/ai/delegate-to-local --status local-YYYYMMDD-HHMMSS-<id>
```

### delegate-to-gemini
```bash
scripts/ai/delegate-to-gemini --prompt "..." --role reviewer --mode plan
# Valid modes: yolo|auto_edit|plan (default plan; a reviewer is plan only)
# Valid roles: implement|implementer|reviewer|review (see role-contracts)

# Async dispatch (returns immediately, check later):
scripts/ai/delegate-to-gemini --prompt "..."

# Blocking mode (waits for completion):
scripts/ai/delegate-to-gemini --prompt "..." --wait

# Check status:
scripts/ai/delegate-to-gemini --status gemini-<id>
scripts/ai/delegate-to-gemini --check gemini-<id>    # Also prints output preview
scripts/ai/delegate-to-gemini --list                 # All recent tasks

# Large prompts — use prompt file:
# write the prompt to .agents/delegation/outputs/<id>.prompt.txt (not /tmp: wiped on reboot)
scripts/ai/delegate-to-gemini --prompt-file .agents/delegation/outputs/<id>.prompt.txt --role reviewer
```

### delegate-to-codex
```bash
scripts/ai/delegate-to-codex --prompt "..." --mode edit
# Always pipe from /dev/null: < /dev/null (Codex reads stdin)
# Large prompts: --prompt-file .agents/delegation/outputs/<id>.prompt.txt (not inline)
scripts/ai/delegate-to-codex --status codex-<id>
```

### delegate-fanout (parallel to multiple agents)
```bash
scripts/ai/delegate-fanout --prompt "..." --agents gemini,local --role implementer
```

---

## 6. Validation Gates & Concurrency Checkout

```bash
# Check gate status (tier0, pre-deploy, etc.)
scripts/ai/aq-gate-checkout status --gate tier0

# Explicitly acquire or run under a gate checkout (prevents multi-agent race conditions)
scripts/ai/aq-gate-checkout acquire --gate tier0 --wait 300
scripts/ai/aq-gate-checkout run --gate tier0 -- scripts/governance/tier0-validation-gate.sh --pre-commit

# Required before every commit (automatically acquires and releases gate checkout):
AQ_QA_SKIP_REPORT_BACKED_CHECKS=1 scripts/governance/tier0-validation-gate.sh --pre-commit

# Bypass checkout if explicitly needed for isolated testing:
scripts/governance/tier0-validation-gate.sh --pre-commit --no-checkout

# Repo structure lint (staged files):
scripts/governance/repo-structure-lint.sh --staged
```

Tier0 checks: roadmap verification (609 points), QA phase 0, env var contract, cross-surface
docs/dashboard contract. Multi-agent validation runs are automatically serialized via `aq-gate-checkout`
to prevent memory exhaustion, port collisions, and process hangs.

Note: `tier0-validation-gate.sh` has no `--help`; any invocation starts the real gate (it takes `aq-gate-checkout`). Never probe it with `--help`.

### 6.1. Recursive Self-Improvement (RSI) Closed-Loop
The loop (detect/measure, diagnose/register, seed/dogfood, synthesize guards, reuse) is owned by
`canon/blocks/recursive-self-improvement-sop.md`; the `self-improvement` skill links there.
Seed MemoryBroker facts via `POST` to the coordinator `/api/memory/facts` and AIDB RAG via
`scripts/data/seed-rag-knowledge.py --collection error-solutions` (collection names: `rag-operations`).

---

## 7. Task Registry + Cross-Session Recovery

```bash
# List all in-flight tasks
python3 scripts/ai/lib/pending-update list

# Persistent task outputs
als .agents/delegation/outputs/        # <id>.log files
acat .agents/delegation/outputs/<id>.log

# PENDING.json — current task state (survives compaction)
acat .agent/collaboration/PENDING.json

# HANDOFF.md — cross-session continuity doc
acat .agent/collaboration/HANDOFF.md

# RESUME.json — last-known objective + todo snapshot (compaction anchor)
acat .agent/collaboration/RESUME.json
```

---

## 8. Governance Scripts

```bash
# Repo structure policy checker
scripts/governance/repo-structure-lint.sh [--staged|--all]

# Tier0 validation gate
scripts/governance/tier0-validation-gate.sh --pre-commit

# Integrity scan (orphan handlers, zero-import modules)
scripts/ai/aq-integrity-scan

# Log trimming (run after large telemetry accumulation)
REPO_ROOT=$PWD scripts/data/trim-ai-logs.sh --dry-run   # Preview first
REPO_ROOT=$PWD scripts/data/trim-ai-logs.sh             # Execute
```

---

## 9. Key Env Vars

| Variable | Purpose | Default |
|----------|---------|---------|
| `AQ_QA_SKIP_REPORT_BACKED_CHECKS` | Skip slow report-backed QA checks | 0 |
| `AQ_QA_AQ_REPORT_PATH` | Path to pre-computed aq-report JSON | auto |
| `DIRECT_MAX_TOKENS` | Token budget for delegate-to-local direct mode | 4096 |
| `LLAMA_MAX_TOKENS` | Global llama.cpp token ceiling | 1200 |
| `HYBRID_URL` | Coordinator URL | from `nix/modules/core/options.nix` (hybridPort) |
| `AIDB_URL` | AIDB URL | from `nix/modules/core/options.nix` (aidb port) |
| `TIER0_AQ_QA_TIMEOUT_SECONDS` | Timeout for QA in tier0 gate | 120 |
| `AQ_PRIMARY_HOME` | Override $HOME for aq-report (fixes some path resolution) | $HOME |

---

## 10. Commit Format

Work in a slice worktree/branch, then `scripts/governance/tier0-validation-gate.sh --pre-commit && git commit`
and land with `aq-land` (PR only; see `canon/blocks/delivery-workflow.md`). The commit message:

```
type(scope): short description

Optional body — explain WHY not WHAT.

Co-Authored-By: <agent and model as given by the session> <noreply@domain>
```

Use the attribution line the session supplies (Rule 3); never copy a stale model name from this file.

Types: `feat`, `fix`, `chore`, `docs`, `refactor`, `test`, `perf`, `ci`

Scope examples: `coordinator`, `dashboard`, `dispatch`, `apparmor`, `harness`, `qa`, `nix`
