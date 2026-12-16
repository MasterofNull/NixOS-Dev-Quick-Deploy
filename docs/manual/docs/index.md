# Owner User Manual

## Bookend Sovereignty

At entry, record your intent, the permitted changes and one observable success condition. At exit, ask for the yield: what changed, what passed, what remains, and where to inspect the evidence. The owner decides whether to accept the result.

```mermaid
flowchart LR
    A[Owner sets intent] --> B[Run the bounded change]
    B --> C[Inspect evidence]
    C --> D[Owner accepts or requests recovery]
```

## Clean-slate rebuild on an installed host

1. From the deployment checkout, run `git status --short --branch` and `git log -1 --oneline`. Confirm the intended revision and local host configuration.
2. Record the current generation with `readlink -f /run/current-system`. Check `systemctl list-jobs` and confirm database maintenance has finished before switching.
3. As owner, run `scripts/maintenance/aq-deploy-current` from the checkout. Inspect its exit status before continuing.
4. Run `systemctl --failed`, then `systemctl --user --failed` in the owner session. Check `zensical --version` and `eww --version` there. From `docs/manual`, run `zensical serve` and open the address it prints.

## Triage and recovery

Open the local Dashboard on port **8889** for live state and the Help Center on **8890** for runbooks. Run `aq-alerts --help` to select the supported alert view. Match the alert timestamp and unit to `journalctl -b -u UNIT` before intervening.

For a ledger sync failure after wake, inspect `journalctl -b -u aq-ledger-sync.service` and `systemctl list-timers aq-ledger-sync.timer`. Failed runs retry after 30 seconds, subject to the start limit. If DNS has recovered and the unit hit its limit, the owner can run `sudo systemctl reset-failed aq-ledger-sync.service` followed by `sudo systemctl start aq-ledger-sync.service`. Check the journal for the actual sync result.

If activation broke the host, select the recorded working generation in the boot menu. From a running system, the owner can switch back one generation with `sudo nixos-rebuild switch --rollback`. Verify the active generation and service state again. A generation rollback restores system configuration; preserve separate backups for database and user data.

[System, Language & CLI Cheat Sheet](cheat-sheet.md)
