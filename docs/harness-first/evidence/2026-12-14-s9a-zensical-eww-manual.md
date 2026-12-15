# S9a validation

## Objective

Package `pkgs.zensical` (`0.0.43`) and `pkgs.eww` (`0.6.0-unstable`) declaratively in `nix/home/base.nix`, harden `aq-ledger-sync.service` in `nix/modules/roles/ai-stack.nix` (`Type=exec`, `Restart=on-failure`, `RestartSec=30s`) against wake-from-sleep DNS races, and add the Owner User Manual + System Cheat Sheet (`docs/manual/zensical.toml`, `docs/manual/docs/index.md`, `docs/manual/docs/cheat-sheet.md`) with regression test `scripts/testing/test-manual-and-hud-packaging.py`.

## Workflow/Session IDs

- Implementer run: `codex-20261214-210327-cetbtw`
- Plan: `.agents/plans/token-efficiency-yield-plane/DESIGN.md` (Slice S9a)

## Delegation Decision

- Routed implementation to Codex (`--context-profile lean`, isolated worktree `delegate/codex-20261214-210327-cetbtw`) per Rule 17; independent review routed to Gemini via `aq-land --lanes gemini`.

## Commands Executed

Baseline uses the new test against the two declarations from local origin/main at `c828e442e5068baf6e2f68bbe8d2eb5ec514f4c6`. The systemd check isolates the edited service directives.

## Validation Evidence

```bash
baseline=$(mktemp -d)
mkdir -p "$baseline"/{nix/home,nix/modules/roles,scripts/testing}
git show origin/main:nix/home/base.nix > "$baseline/nix/home/base.nix"
git show origin/main:nix/modules/roles/ai-stack.nix > "$baseline/nix/modules/roles/ai-stack.nix"
cp scripts/testing/test-manual-and-hud-packaging.py "$baseline/scripts/testing/"
python3 "$baseline/scripts/testing/test-manual-and-hud-packaging.py"
```

Exit 1. Combined output:

```text
Missing or incorrect: zensical, eww, ledger service type, ledger restart policy, ledger retry delay
```

```bash
python3 -m py_compile scripts/testing/test-manual-and-hud-packaging.py
```

Exit 0. Combined output:

```text
```

```bash
python3 scripts/testing/test-manual-and-hud-packaging.py
```

Exit 0. Combined output:

```text
PASS: packages, ledger retry settings and manual navigation
```

```bash
ruff check scripts/testing/test-manual-and-hud-packaging.py
```

Exit 0. Combined output:

```text
All checks passed!
```

```bash
bash scripts/governance/check-script-header-standards.sh
```

Exit 0. Combined output:

```text
[script-header] PASS: header standards validated (1 files checked).
```

```bash
bash scripts/governance/tier0.d/check-ci-test-coverage.sh
```

Exit 0. Combined output:

```text
[tier0.d/check-ci-test-coverage] PASS (861 tests: 774 declared, 87 exempt)
```

```bash
nix-instantiate --parse nix/home/base.nix >/dev/null
```

Exit 0. Combined output:

```text
```

```bash
nix-instantiate --parse nix/modules/roles/ai-stack.nix >/dev/null
```

Exit 0. Combined output:

```text
```

```bash
unitdir=$(mktemp -d)
{
  echo '[Service]'
  sed -n '/systemd.services.aq-ledger-sync = {/,/User = cfg.primaryUser;/p' nix/modules/roles/ai-stack.nix | sed -nE 's/^ +((Type|Restart|RestartSec)) = "([^"]+)";/\1=\3/p'
  echo 'ExecStart=/run/current-system/sw/bin/true'
} > "$unitdir/aq-ledger-sync.service"
systemd-analyze verify "$unitdir/aq-ledger-sync.service"
```

Exit 0. Combined output:

```text
/etc/systemd/system/cups.socket:5: ListenStream= references a path below legacy directory /var/run/, updating /var/run/cups/cups.sock → /run/cups/cups.sock; please update the unit file accordingly.
```

## Rollback Plan

Revert this PR commit and re-run `scripts/maintenance/aq-deploy-current` (or roll back to the previous NixOS generation).

## Residual Risk

- `zensical` static site build and `eww` COSMIC Wayland window-focus HUD (`aq-window-focusd`, Slice S9b) activate after the next owner NixOS + Home Manager rebuild (`scripts/maintenance/aq-deploy-current`).

## Hint Feedback

- Harness-first static gate verified required evidence headings before `tier0` and review.
