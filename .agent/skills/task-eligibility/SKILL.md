---
name: task-eligibility
description: "Capability and eligibility matrix per lane (Claude, Gemini modes, Codex, local Qwen modes) plus MLFQ/thermal task-class limits. Use when choosing a lane or mode, or when a lane refused or failed a task."
---

# Task Eligibility Skill
## Tags
eligibility, task-class, routing, local, gemini, codex, claude, thermal, batch, background, MLFQ
## When to Use
Deciding which agent to route a task to; understanding why a task was refused by local model;
thermal-critical conditions; choosing between delegate-to-local modes; understanding batch vs
background task class restrictions.

---

## 1. Agent Capability Matrix

This skill owns the capability matrix; `agent-tool-map`, `reviewer-gate` and `slice-authoring` link here.
Gemini wrapper modes: `plan` (default, read-only), `auto_edit`, `yolo`.

| Capability | Claude | Gemini (plan) | Gemini (auto_edit) | Gemini (yolo) | Codex | Local (direct) | Local (agent) |
|-----------|--------|---------------|--------------------|---------------|-------|----------------|---------------|
| File read | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ | ✓ |
| File edit | ✓ | ✗ | ✓ | ✓ | ✓ (patch) | ✗ | ✓ |
| Shell exec | ✓ | ✗ | ✗ | ✓ | ✓ | ✗ | limited |
| Web fetch | ✓ | ✓ | ✓ | ✓ | ✗ | ✗ | ✗ |
| RAG query | ✓ | ✗ | ✗ | ✗ | ✗ | ✗ | ✓ (MCP) |
| Live service query | ✓ | ✗ | ✗ | ✓ | ✓ | ✗ | ✓ |
| Multi-turn reasoning | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | limited |
| Git operations | ✓ | ✗ | ✗ | ✓ | ✓ | ✗ | ✗ |

---

## 2. Local Model Task Eligibility

The local model (Qwen3-35B) is bounded by hardware and MLFQ scheduling.

### Mode Selection

| Mode | Best for | Constraints |
|------|---------|-------------|
| `--mode direct` | Reasoning, analysis, debate, structured JSON output | No tool access; cannot call live services; max ~512 tokens |
| `--mode agent` | Tasks needing RAG/memory/coordinator queries | Tool calls via MCP; slow (see project-local-agent-status, about 5 tok/s); output ceiling = `_LOCAL_MAX_TOKENS_HARD_CEILING` (`ai-stack/mcp-servers/hybrid-coordinator/extensions/ai_coordinator.py:430`) |
| `--mode hybrid` | RAG-grounded lookups ONLY (wrapper default) | Coordinator intent classifier may defer "planning" tasks to Claude (empty response) |
| `--mode ralph` | Iterative retry loop on a bounded task | Same local limits per iteration; see `delegate-to-local --help` |
| `--mode auto` | Heuristic selects direct/agent/hybrid | May mis-classify edge cases |

### Task Class Filter (MLFQ)

| Task Class | Eligibility | Notes |
|-----------|-------------|-------|
| `background` | ✓ always | Lowest priority, runs when CPU idle |
| `batch` | ✗ under thermal=critical | CPU temp ≥85°C blocks batch; use background instead |
| `interactive` | ✓ L0 priority | Set `agent_type=human` in coordinator delegate payload |
| `coding` | ✓ implementer only | Detected by `_CODE_TASK_RE` in agent_executor.py |

**Thermal gate**: when `thermal_tier == critical` (≥85°C), batch tasks are refused by MLFQ.
Use `background` task class or defer to remote agent.

---

## 3. Gemini Eligibility Rules

Gemini has three wrapper modes (`--mode plan|auto_edit|yolo`; default `plan`, read-only, forced for the reviewer role):

### plan mode (default; reviews and read-only research)
- File read/search and web fetch only; no edits, no shell.

### auto_edit mode (bounded edits)
- File read/edit/search: ✓
- Shell commands: ✗ (`run_shell_command` does not exist — wastes a turn)
- Live service queries: ✗
- Git operations: ✗
- Web fetch: ✓ (`web_fetch` tool available)

**Eligible task types in auto_edit**:
- Code editing within declared slice
- File content verification (acceptance criteria check via grep_search)
- Research and synthesis (reading files, searching patterns)
- Review (using file-verifiable criteria only)
- Writing new files

**Not eligible in auto_edit**:
- Running tests (`aq-qa`, `pytest`)
- Curling live endpoints
- Anything requiring shell execution

### yolo mode (explicit `--mode yolo`)
- Full shell access: ✓
- All git operations: ✓
- Live service queries: ✓
- Same eligibility as Codex

---

## 4. Codex Eligibility Rules

- Shell access: ✓ (but requires `< /dev/null` stdin)
- Large prompts: must use `--prompt-file .agents/delegation/outputs/<id>.prompt.txt` (not inline; /tmp is wiped on reboot)
- Wrapper flags: `--mode safe|edit`, `--role implement|review|research`, `--model`
- Edit format: uses `apply_patch` (unified diff) — request patches, not `replace` calls
- Git operations: ✓
- RAG queries: ✗ (no MCP access)

**Eligible for**: large implementation slices, complex multi-file refactors, integration work,
final acceptance when orchestrator needs a clean diff.

---

## 5. Task → Agent Routing Recommendations

Lane choice follows Rules 17 and 18: pick the most cost-effective correct, available, independent lane
(Codex or local first), Claude only with an explicit `--model`, the orchestrator never self-implements,
and local Qwen is the always-available floor. Capability limits above decide which lanes are correct
for a task; they do not set a fixed task-to-lane table.

| Task type | Capability needed | Lanes that qualify (cost order is Rule 17's call) |
|-----------|-------------------|-----------------------|
| Quick analysis, reasoning | none | Local (direct), then any |
| RAG lookup, memory recall | MCP/RAG | Local (agent), Claude |
| Code edit (bounded slice) | file edit | Codex, local (agent), Gemini (auto_edit), Claude |
| Code edit needing shell validation | shell | Codex, Gemini (yolo), Claude |
| Large refactor (multi-file) | shell + edit | Codex, Claude |
| Review (file-verifiable) | file read | any lane other than the author; Gemini runs `plan` |
| Review needing runtime check | shell | Claude, Codex, Gemini (yolo is refused for reviewers: use another lane) |
| NixOS module changes | edit + rebuild context | Codex, Claude |
| Emergency fix (runtime needed) | shell | Claude, Codex |

---

## 6. Refusing a Task (Implementer Self-Check)

If you receive a task that exceeds your eligibility:

```
ELIGIBILITY_REFUSED: <task type> exceeds this agent's capability class
Agent: gemini/auto_edit
Reason: task requires shell execution (aq-qa validation) — not available in auto_edit mode
Recommendation: re-delegate to Codex, Gemini yolo mode or Claude (with explicit --model)
```

Do NOT attempt a task you can't complete and then fail silently — state the limitation early
so the orchestrator can re-route efficiently.

---

## 7. Lane Selection (Cost-Aware Routing)

From CLAUDE.md Rule 4: "Prefer local inference for bounded tasks; remote only when task value justifies cost."

```
Local model:  0 API cost, about 5 tok/s (see project-local-agent-status), output ceiling =
              _LOCAL_MAX_TOKENS_HARD_CEILING (ai_coordinator.py:430), thermal-sensitive
Gemini:       API cost, fast, no shell in plan/auto_edit
Codex:        API cost, fast, needs /dev/null stdin
Claude:       API cost, highest quality, full tool access
```

Lane choice follows Rules 17/18: most cost-effective correct lane (Codex or local first), Claude only
with explicit `--model`, orchestrator never self-implements, local Qwen is the always-available floor.
