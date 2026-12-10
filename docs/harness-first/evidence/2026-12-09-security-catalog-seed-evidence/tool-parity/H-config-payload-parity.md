# H. Config and payload parity across lanes (2026-12-09)

Scope: everything except skills/MCP distribution (sibling G). Read-only; no edits. Paths relative to repo root (worktree identical to main at 1d0d417e8).
Local-lane exception (Qwen): allowed reduced/scaffolded form (`config/local-agent-grounding-micro.md`, `delegate-to-local:115`; `.agent/LOCAL-AGENT.md` overlays). Marked LOCAL-OK below.

## 1. Parity matrix

Lanes: CL=Claude, CX=Codex, GE=Gemini, LO=Local Qwen, PI=pi/opencode.

| Item | CL | CX | GE | LO | PI/opencode | Evidence |
|---|---|---|---|---|---|---|
| Canon blocks (10, summary mode) in instruction file | same | same | same | same | missing (no file) | `canon-compile.py --check` OK; `check-agent-instruction-parity.py` OK; `aq-provider-projection check` drift=[]; 10 `canon:begin` in each of 6 files; `canon/canon.yaml:20-115` |
| Instruction file actually loaded by the lane | same (`CLAUDE.md` symlink -> `.claude/CLAUDE.md`) | same (root `AGENTS.md`) | **different**: no root `GEMINI.md`, no context-file key in `.gemini/settings.json`; canon is in `.agent/GEMINI.md`, which the CLI does not auto-load. `~/.gemini/GEMINI.md` = lean-ctx rules only (28 L). `.gemini/context.md` last synced 2026-05-18, no canon markers | LO: wrapper-loaded | missing: only `~/.pi/rules/lean-ctx.md` | root dir listing; `.gemini/context.md:3-4` |
| Lane region mentions tool contract (`47-AGENT-TOOL-CONTRACT`) | same | same | **missing** | missing (LOCAL-OK) | missing | rg counts GEMINI.md=0, LOCAL-AGENT.md=0 |
| Session-start injection | RESUME one-liner (`aq-hook-session-start:17-26`) | lean-ctx `codex-session-start` only | lean-ctx observe only | wrapper grounding | missing | `.claude/settings.json`; `~/.codex/hooks.json`; `~/.gemini/settings.json` |
| Multi-agent mandate at session start | **missing** (hook prints RESUME only) | missing | missing | in grounding | missing | `aq-hook-session-start` |
| Tool-contract enforcement `aq-bash-tool-policy-hook` | enforced | **missing** | **missing** | n/a | missing | only in `.claude/settings.json`; hook reads `tool_input.command`, exit 2 + stderr (`:30-48`) |
| `aq-approval-ask-hook`, `aq-worktree-write-guard` | enforced | missing | missing | worktree isolation in wrapper | missing | `.claude/settings.json` |
| lean-ctx hooks (observe/rewrite/redirect/write-guard) | same | same | same | n/a | missing | user-level files |
| Hook config source of truth | repo `.claude/settings.json` | `~/.codex/hooks.json` (user-level; only `aq-rsi-hook-install` touches it) | `~/.gemini/settings.json` (unmanaged) | n/a | `~/.pi` unmanaged | |
| Delegation payload | `delegate-to-claude:436` grounding SSOT | `delegate-to-codex:546` grounding + constraints `:525-579` | `delegate-to-gemini:390` grounding + constraints `:412-431` | `delegate-to-local:115` micro grounding (LOCAL-OK) | `aq-delegate pi`: own block | `config/local-agent-grounding.md` shared by 3 wrappers |
| `aq-delegate` (legacy generic) | n/a | **different**: separate hardcoded block `:112-266`; `:115` says "use grep/find", contradicting tool contract | same | same | same | `scripts/ai/aq-delegate` |
| Sandbox / approval | `defaultMode: auto`, deny `Grep`,`Glob`; user allow=342; project allow=10, ask=16 (all `aq-approve` verbs) | `approval_policy=on-request`, `sandbox_mode=workspace-write`; delegate edit mode = `--dangerously-bypass-approvals-and-sandbox` (`delegate-to-codex:657-659`) | `--mode plan` default; reviewer refused non-plan (`delegate-to-gemini:616`) | worktree | none found | |
| Reviewer read-only enforcement | no permission flag (`delegate-to-claude:470`, plain `-p`) | **missing**: `aq-collab-round:321` dispatches codex review with `--mode edit`; wrapper `ROLE` is a registry label only | enforced | `--role reviewer` | missing | |
| Model SSOT use | `--model-tier` from `config/model-coordinator.json` (`delegate-to-claude:15,67,475`) | **different**: no SSOT lookup; empty `MODEL` -> `~/.codex/config.toml` `model="gpt-6.2-astra"` (equals `tiers.openai.flagship` by coincidence). `~/.codex/agents/aq-*.toml` use `gpt-5.6-sol/terra`, absent from SSOT (`tiers.openai` = gpt-6.2-astra/sol, gpt-6-luna) | prefix guard only (`gemini-model-guard.sh`); CLI default; `role_map` not applied by wrapper | qwen3.6-35b | missing | |
| Role matrix vs lane | referenced | referenced | referenced, but `role-matrix.md:166` still says "Gemini (Antigravity IDE)" (retired 2026-11-05) | referenced | missing | |
| Review dispatch | `aq-land:83` via delegate-to-claude | `aq-review-request:117` | not in `aq-review-request`; only `aq-collab-round:328` | `aq-review-request:120` | missing | |

## 2. Ranked gaps

1. (Correctness) `aq-delegate codex` launches the interactive TUI: `scripts/ai/aq-delegate:325-331` runs `"$bin" "$task"`; `--approval-mode full-auto` is not a current flag (codex-cli 0.174.0 has `exec`, `-s`, `-C`).
2. (Correctness) `aq-delegate --no-context` calls undefined `_invoke_agent` (`:103`); the function is `_invoke`, defined at `:315`, after its use. Exits 127.
3. (Security) Codex and Gemini lack `aq-bash-tool-policy-hook`, `aq-approval-ask-hook`, worktree write guard. Tool-contract enforcement is Claude-only.
4. (Security) Codex reviewer dispatch runs with sandbox bypass (`aq-collab-round:321`, `delegate-to-codex:657`); Gemini reviewer is forced read-only. Asymmetric.
5. (Parity) Gemini never receives canon via auto-load (no root `GEMINI.md` / context key; `.gemini/context.md` 7 months stale).
6. (Parity) Session start injects only RESUME, only for Claude; no mandate or tool-contract reminder for any lane; Codex/Gemini get no RESUME.
7. (Parity) Codex model not resolved from SSOT; stale `~/.codex/agents/*.toml` ids.
8. (Parity) `aq-delegate` carries a divergent payload instead of the grounding SSOT.
9. (Docs) role-matrix still names Antigravity IDE; no pi/opencode instruction file or wrapper (only `aq-delegate pi`).
10. (Hygiene) `check-lane-hook-parity.sh` currently reports 2 GAPs: absolute `core.hooksPath`, and ~50 old agent worktrees inheriting it.

## 3. Minimal fixes (reuse existing files; no new aq- commands)

**G1+G2 `scripts/ai/aq-delegate`**
```
-    codex)
-      if [[ "$auto_approve" -eq 1 ]]; then
-        "$bin" --approval-mode full-auto "$task"
-      else
-        "$bin" "$task"
-      fi
-      ;;
+    codex)
+      # headless: bare `codex <task>` starts the TUI ("stdin is not a terminal")
+      if [[ "$auto_approve" -eq 1 ]]; then
+        "$bin" exec -C "$REPO_ROOT" -s workspace-write "$task" </dev/null
+      else
+        "$bin" exec -C "$REPO_ROOT" -s read-only "$task" </dev/null
+      fi
+      ;;
```
Line 103: `_invoke_agent` -> `_invoke`, and move the `_invoke()` definition (`:315-347`) above the `NO_CONTEXT` block (`:98`). Line 115: replace "Use grep/find to locate files" with "Use agrep/rg (never raw grep/find/ls/cat); see docs/agent-guides/47-AGENT-TOOL-CONTRACT.md". Not executed (read-only brief); `codex exec --help` confirms the flags. Same fix covers G8 for codex; preferably have `aq-delegate` exec `delegate-to-codex|gemini|claude|local` so one payload (grounding SSOT) exists.

**G3** Register the same hook in Codex and Gemini (identical stdin protocol: `tool_input.command`, exit 2 blocks). `~/.codex/hooks.json` PreToolUse Bash: add `python3 <repo>/scripts/ai/aq-bash-tool-policy-hook`. `~/.gemini/settings.json` BeforeTool, matcher `shell|execute_command|run_shell_command`: same command (log path falls back to cwd when `CLAUDE_PROJECT_DIR` is unset, `:15`). Unverified: Gemini payload key names; probe with a synthetic denied command first. Make `aq-rsi-hook-install` (already owns codex hooks.json) the single writer so this is repo-declared.

**G4** `delegate-to-codex` after `--role` parse (`:786`): add `[[ "$ROLE" == review* && "$MODE" == edit ]] && die "reviewer must not use edit mode"` (mirrors `delegate-to-gemini:616`), and change `aq-collab-round:321` to `"--mode", "safe"`. Unverified: `aq-collab-round` collect may need edit mode to import the lane's owned file (comment `:319-320`); needs a dry run before landing.

**G5** Add root `GEMINI.md` symlink -> `.agent/GEMINI.md` (same pattern as `CLAUDE.md`) and the Gemini context-file setting to `.gemini/settings.json`; drop `.gemini/context.md` generation (`sync-agent-instructions:36,288`) or regenerate it from AGENTS.md. Unverified: exact Gemini CLI 1.5.12 key name.

**G6** Extend `aq-hook-session-start` (`:17-26`) with one fixed line after RESUME: `Mandate: AGENTS.md Rules 17/18 (route to cheapest correct lane; never self-implement); tool contract: docs/agent-guides/47-AGENT-TOOL-CONTRACT.md`. Register the same script under Codex `SessionStart` and Gemini `SessionStart`.

**G7** `delegate-to-codex`: when `MODEL` is empty, read `tiers.openai.<tier>` the way `delegate-to-claude:67,475` reads Anthropic tiers. Update `~/.codex/agents/aq-*.toml` ids to SSOT.

**G9** `docs/architecture/role-matrix.md:166`: "Gemini (Antigravity IDE)" -> "Gemini (headless CLI)". pi/opencode: add a canon target only after confirming an instruction file exists.

**G10** `git config core.hooksPath .githooks`.

## 4. Proposed automated parity check

Extend existing `scripts/governance/tier0.d/check-lane-hook-parity.sh` (report-only today, commit-hook coverage only); no new command. Data-driven `lanes:` key in `canon/canon.yaml`:
```
lanes:
  claude: {instruction: CLAUDE.md, hooks: [aq-bash-tool-policy-hook, aq-hook-session-start], model_source: model-coordinator}
  codex:  {instruction: AGENTS.md, hooks: [same], model_source: model-coordinator}
  gemini: {instruction: GEMINI.md, hooks: [same], model_source: model-coordinator}
  local:  {instruction: .agent/LOCAL-AGENT.md, exception: reduced-grounding, hooks: []}   # sole explicit carve-out
```
Fail on drift when: (a) a non-exception lane's auto-loaded instruction path is missing or lacks canon blocks (reuse `canon-compile.py --check`); (b) a listed hook is absent from the lane's hook config (repo copy is checked; `~/` files checked only when present, WARN in CI which has no home dir); (c) `aq-collab-round` passes `--mode edit` to a reviewer; (d) `aq-delegate` has a bare `"$bin" "$task"` for codex; (e) a non-exception lane wrapper lacks the grounding-SSOT injection. Only `exception:` can skip a check, so the Qwen carve-out is explicit and reviewable. Add a CI job beside `skill-bundle-parity` (`.github/workflows/test.yml:981`) running it. `aq-provider-projection`'s hooks contract is Claude-only (`provider_projection.py:167`); extend `_hooks()` to read the `lanes:` lists. `docs/AGENT-PARITY-MATRIX.md` is a harness-vs-framework feature matrix, not lane parity; do not reuse it.

## 5. Owner acts
- Edit user-level `~/.codex/hooks.json`, `~/.codex/agents/*.toml`, `~/.gemini/settings.json` (or run `aq-rsi-hook-install` after the repo change). No `nixos-rebuild` needed (scripts/config sync from the checkout).
- Decide whether Codex/Gemini bash-policy hooks go blocking immediately (recommended: Codex after one synthetic probe, Gemini after payload probe).
- Confirm the Gemini context-file key and whether pi/opencode lanes exist.
- Run `git config core.hooksPath .githooks`.

## Could not verify
Live behavior of any proposed hook on Codex/Gemini; Gemini hook payload schema; pi/opencode instruction mechanics (only `~/.pi/rules/lean-ctx.md` and `~/.pi/agent/settings.json` exist; settings not read); whether `delegate-to-codex --mode safe` supports collab-round review collection; the "CLAUDE.md changed recently" note (git log shows last change 2026-05-07; canon check is clean; the real file is `.claude/CLAUDE.md`, whose history I did not inspect). Output path note: the brief's main-checkout path is blocked from this isolated worktree, so this file is in the worktree copy of `.agents/delegation/outputs/tool-eval-20261209/` (gitignored; siblings A, C, G are there too).
