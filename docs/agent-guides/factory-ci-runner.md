# Factory CI runners

The factory-runner module (default off; enabled per host) gives each private repository a dedicated Unix identity and an ephemeral GitHub Actions runner. Use the workflow labels `[self-hosted, nixos, aq-factory]`. Allow only trusted workflows and contributors. A public repository or an untrusted fork PR could execute arbitrary code on the factory host. Keep workflow token permissions minimal.

In the private repository, open Settings → Actions → Runners → New self-hosted runner for a one-hour registration token. For unattended service, use a fine-grained PAT limited to the one repository with Administration read/write. The upstream runner exchanges it for a fresh registration token at each restart. Rotate it before expiration.

On hyperd, edit the encrypted file with `sops ~/.local/share/nixos-quick-deploy/secrets/hyperd/secrets.sops.yaml`. Set the top-level YAML key `factory-runner-ouroboros` to the token as a single-line scalar. For another private repo, declare a matching root-only sops secret and add an entry under `aq.factory.runner.instances` with its repository URL and the secret's runtime path, following ouroboros in nix/hosts/hyperd/default.nix; the module declares the sops secret only while enabled, and the owner sets aq.factory.runner.enable = true in that file in the same cycle the key is added.

After the change lands and the encrypted key exists, run `sudo nixos-rebuild switch --flake /home/hyperd/Documents/NixOS-Dev-Quick-Deploy#hyperd-ai-dev`. Check the runner is online in the repository settings. Dispatch two trusted jobs in succession and confirm each registers afresh. Inspect `journalctl -u github-runner-ouroboros` for registration or cleanup failures.

## Observability and deferrals
aq-qa check 0.10.72 (harness_qa phase 0; the bash fallback calls the same scripts/ai/lib/factory_runner_qa.py): SKIPs when /etc/aq-factory/runner-instances lists no instance; each configured instance must have an installed, active unit whose journal shows Listening for Jobs (an unreadable journal is a WARN-unverified SKIP, never PASS; error markers count only at the start of a runner status record, so a job name containing e.g. Unauthorized is not a disconnect). Sandbox-denial SKIPs are classified only from failed (nonzero rc) systemctl probes, never from successful unit listings, so an instance named e.g. eperm is checked normally. The dashboard runner-status panel is a dated deferral (2026-12-10, review by 2026-12-24) recorded as dashboard_panel_deferral in config/activation-manifest.json.

tokenFile must be a path under /run/secrets with no empty, . or .. component; the module asserts this and declares the sops secret only for valid paths.
