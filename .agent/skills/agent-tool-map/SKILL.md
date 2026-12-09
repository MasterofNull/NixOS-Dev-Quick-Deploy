---
name: agent-tool-map
description: "Map operations to the right tool and flag names for Claude, Gemini, Codex and the local Qwen agent when writing delegation prompts. Use when a delegated agent reports 'Tool not found', or before writing a prompt for a non-Claude lane."
---

# Agent Tool Map Skill
## Description
Maps common operations to the correct tool names for Claude, Gemini, Codex, and the local agent so delegated prompts do not ask an agent to call unavailable tools.

## Tags
gemini, codex, claude, tools, tool-names, grep_search, run_shell_command, read_file, replace
## When to Use
Writing prompts for Gemini or Codex; tool call failing with "Tool not found"; unsure which
tool name to use in a delegation prompt for a specific agent.

---

## 1. Tool Name Mapping by Agent

Each agent has different tool names for the same operation. Use the correct name when writing prompts or delegation instructions.

- Read file: Claude Code `Read`; Gemini CLI `read_file`; Codex CLI `read_file`; local agent `read_file` / `Read`.
- Search content: Claude Code `Grep`; Gemini CLI `grep_search`; Codex CLI `grep_search`; local agent `grep_search`.
- Find files: Claude Code `Glob`; Gemini CLI `find_files`; Codex CLI `find_files`; local agent `find_files`.
- Edit file: Claude Code `Edit`; Gemini CLI `replace`; Codex CLI `apply_patch`; local agent `replace`.
- Write new file: Claude Code `Write`; Gemini CLI `write_file`; Codex CLI `write_file`; local agent `write_file`.
- Terminal command: Claude Code `Bash`; Gemini CLI unavailable in `auto_edit`; Codex CLI terminal tool; local agent `run_command`.
- Web fetch: Claude Code `WebFetch`; Gemini CLI `web_fetch`; Codex CLI n/a; local agent n/a.

### Critical: Gemini `run_shell_command` Does Not Exist
In Gemini CLI `auto_edit` mode, `run_shell_command` is NOT available. Any attempt returns
"Tool not found" and wastes a turn.

**When writing Gemini delegation prompts:**
```
WRONG: "Run `python3 -m py_compile file.py` to validate"
RIGHT: "Validate by reading file.py and checking for obvious syntax errors with grep_search"

WRONG: "Execute the tier0 validation gate"
RIGHT: "Read the gate script and verify the conditions it checks are met in the files"
```

For validation in Gemini prompts, rely on:
- `read_file` to verify file contents
- `grep_search` to find patterns
- `replace` + re-read to confirm edits took effect

---

## 2. Gemini CLI Modes and Tool Availability

`delegate-to-gemini --mode` (wrapper values, mapped to the Gemini CLI `--mode`):

| Wrapper mode | CLI mode | Tools | Use for |
|------|----------|-------|---------|
| `plan` (default) | `plan` | read_file, grep_search, find_files, web_fetch (read-only) | Reviews and read-only research; the reviewer role is forced to `plan` |
| `auto_edit` | `accept-edits` | adds write_file, replace; no shell | Bounded code edits |
| `yolo` | `auto` | all tools incl. shell and git, auto-approved | Full autonomous operation |

The capability matrix (which lane may do what) is owned by the `task-eligibility` skill;
this skill only maps tool and flag names. Design delegation prompts that do not rely on
shell execution unless the mode is `yolo`.

Other wrappers: `delegate-to-claude --role plan|implement|review|research --model-tier TIER`;
`delegate-to-codex --mode safe|edit --role implement|review|research --model M --prompt-file F`.
Run `delegate-to-<lane> --help` for current flags.

---

## 3. Codex CLI Notes

Codex requires stdin from `/dev/null`:
```bash
scripts/ai/delegate-to-codex --prompt "..." < /dev/null
```

Large prompts must go in a file:
```bash
scripts/ai/delegate-to-codex --prompt-file .agents/delegation/outputs/<id>.prompt.txt < /dev/null
```

Codex uses `apply_patch` for edits (unified diff format). When writing Codex prompts for
code changes, describe the change and let Codex generate the patch — don't ask for `replace`.

---

## 4. Local Agent (Qwen3) Tool Notes

Local agent running via `--mode agent` has access to the coordinator's MCP tools:
- `hybrid_search` — searches AIDB collections
- `recall_memory` — retrieves from memory broker
- `store_memory` — writes to memory broker
- `get_hints` — gets contextual hints
- `ai_coordinator_delegate` — delegates to sub-agent (recursive)

Local agent in `--mode direct` has NO tool access — it receives only the prompt and produces
text. Do not ask it to "check the service status" or "run the QA" in direct mode.

---

## 5. Prompt Design by Agent

### For Gemini (plan / auto_edit)
- Be explicit about which files to read and edit
- Include acceptance criteria as readable conditions ("the file should contain X")
- Avoid asking for shell validation — use file verification instead
- Keep prompts under 2000 tokens to avoid routing classifier failure (429)

### For Codex
- Always include the full edit scope in a separate file (`--prompt-file`)
- Specify exact file paths
- Request a specific output format ("output a commit message at the end")

### For Local (direct mode)
- Use focused prompts under 512 tokens for best results
- No tool calls — analysis/reasoning only
- Ask for structured output (JSON/YAML) for programmatic use

### For Claude (this agent)
- Full tool access; prefer the lean-ctx `ctx_*` tools and the Bash tool contract (docs/agent-guides/47-AGENT-TOOL-CONTRACT.md)
- Can run any validation commands directly
