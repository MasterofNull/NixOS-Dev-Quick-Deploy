# Evidence: Slice D Omarchy-Grade COSMIC Developer HUD (`aq-agent-panel`) & TUI Suite

## Objective
Add `scripts/ai/aq-agent-panel` (live `--once`, `--json`, and 3s refresh HUD showing per-lane dispatches, active local LLM model & catalog swap/download hints, Dashboard/Oracle/Alerts status, and host load/RAM/temp/GPU), wire `aq-workspace panel|hud`, add Omarchy-parity developer TUIs (`btop`, `lazygit`, `lazydocker`, `pulsemixer`, `fastfetch`, `bat`, `eza`, `fd`, `fzf`, `ripgrep`, `zoxide`, `tmux`, `starship`) to `ai-dev.nix`, and add COSMIC desktop launchers in `nix/home/base.nix` without clobbering user themes.

## Workflow/Session IDs
- Orchestrator session: `a7345a84-2cb5-4834-86c0-27122d02df9d`
- Implementer delegation: `claude-20261223-113915-arqeca`
- Branch: `feat/omarchy-cosmic-dev-polish`

## Delegation Decision
- Implemented by Claude (`claude-20261223-113915-arqeca`, `--force-budget`) in isolated worktree after probing `basecamp/omarchy` (`shell/plugins/agents`, `local-models`, `manual/09-the-top-bar.md`); folded into `live-test-all` and verified live on `hyperd`.
- Independent review routed to Gemini (`delegate-to-gemini --role reviewer --mode plan`).

## Commands Executed
- `python3 -m py_compile scripts/ai/aq-agent-panel scripts/testing/test-aq-agent-panel.py`
- `ruff check scripts/ai/aq-agent-panel scripts/testing/test-aq-agent-panel.py`
- `python3 scripts/testing/test-aq-agent-panel.py` (3/3 PASS)
- `nix eval --raw .#nixosConfigurations.hyperd-ai-dev.config.system.build.toplevel.drvPath`
- `nix eval --raw .#homeConfigurations.hyperd-hyperd.activationPackage.drvPath`
- Live on `hyperd`: `python3 scripts/ai/aq-agent-panel --once`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- `test-aq-agent-panel.py`: 3/3 PASS; 0 ruff findings.
- Live `aq-agent-panel --once` on `hyperd`: displays 90 24h dispatches across Claude/Codex/Gemini/Local, live `qwen3.6-35b-mtp` + 7 catalog models, `Dashboard: up`, `Alerts pending: 0`, `Oracle: ok`, `RAM 15.2/27.2GB`, `temp 82.0C`.
- Both NixOS and Home Manager derivations evaluate cleanly.

## Rollback Plan
Revert this PR commit and re-run `sudo nixos-rebuild switch` + `home-manager switch`.

## Residual Risk
Low: `impala` was intentionally omitted because it drives `iwd` and would conflict with COSMIC's NetworkManager (`nmtui` is already available; `bluetui` and `wiremix` are already in `roles/desktop.nix`).

## Hint Feedback
Directly probing `basecamp/omarchy` shell specs let us port the highest-value developer HUD and TUI ergonomics cleanly onto COSMIC without replacing the desktop shell.

## Review Follow-Ups Addressed (Gemini `gemini-20261223-133600-q5xiu9`)
- `scripts/ai/aq-agent-panel`: fixed `render()` so failing `aq-live-oracle` payloads report `fail(...)` instead of `ok`, guarded `sys.path` insertion in `collect_health()`, and updated docstring (`Ctrl-C to quit`).
- `config/ci-checks.json`: added `scripts/ai/aq-agent-panel` to `tests-aq.paths`.
- `nix/home/base.nix`: switched `aq-agent-panel` COSMIC launcher `exec` to `${repoPath}/scripts/ai/aq-agent-panel`.
- `scripts/testing/test-aq-agent-panel.py`: added `test_render_failing_oracle_not_masked` (4/4 PASS).
