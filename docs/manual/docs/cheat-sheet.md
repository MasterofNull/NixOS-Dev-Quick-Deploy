# System, Language & CLI Cheat Sheet

## 1. Nix, NixOS and flakes

| Question | Command |
|---|---|
| What outputs does the flake expose? | `nix flake show` |
| Which inputs are locked? | `nix flake metadata` |
| Can this host configuration build before activation? | `nix build --no-link '.#nixosConfigurations.HOST.config.system.build.toplevel'` (replace HOST) |
| Which generation is active? | `readlink -f /run/current-system` |

## 2. Linux, systemd and Wayland diagnostics

| Question | Command |
|---|---|
| Which services failed? | `systemctl --failed` and `systemctl --user --failed` |
| What happened during this boot? | `journalctl -b -u UNIT` |
| Which processes own listening sockets? | `ss -ltnp` |
| Is this terminal in the compositor session? | `printenv XDG_SESSION_TYPE WAYLAND_DISPLAY XDG_RUNTIME_DIR` |
| Which Eww windows are open? | `eww active-windows` |

## 3. Git worktrees and PR forensics

| Question | Command |
|---|---|
| Where is each branch checked out? | `git worktree list --porcelain` |
| What changed since the common ancestor? | `git diff --stat origin/main...HEAD` |
| What revision and checks does a PR have? | `gh pr view NUMBER --json headRefOid,reviewDecision,statusCheckRollup` |
| Which CI step failed? | `gh pr checks NUMBER`, then `gh run view RUN_ID --log-failed` |

## 4. Languages, databases and AQ operations

| Task | Command or lookup |
|---|---|
| Check Python syntax / lint | `python3 -m py_compile FILE.py` / `ruff check FILE.py` |
| Type-check Rust / run tests | `cargo check --locked` / `cargo test --locked` |
| Inspect SQLite journal mode | `sqlite3 -readonly DB 'PRAGMA journal_mode;'`. For a live WAL database, use SQLite’s backup API to capture committed pages in the WAL. |
| Inspect PostgreSQL waits | `psql -c 'SELECT pid, state, wait_event FROM pg_stat_activity'` |
| Find relevant runbooks / triage alerts | `aq-hints --help` / `aq-alerts --help` |
| Check live ports | `ss -ltn`. Core AI stack defaults come from `nix/modules/core/options.nix`. The Help Center default of 8890 is declared by `options.mySystem.services.helpCenter.port` in `nix/modules/services/aq-help-center.nix`. |

| Service | Default port |
|---|---:|
| llama.cpp / embeddings | 8080 / 8081 |
| AIDB / coordinator | 8002 / 8003 |
| Switchboard / CLI bridge | 8085 / 8089 |
| Dashboard / Help Center | 8889 / 8890 |
