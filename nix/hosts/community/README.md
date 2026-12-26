# Community hardware profiles

From the repository root, inspect the local recommendation.

```sh
scripts/deploy/aq-hw-profile --nix
```

Copy [template.nix](template.nix) to a descriptive filename such as `amd-integrated-16gb.nix`. Replace the example values with your observed facts and tested roles. Review generated settings before inclusion. Omit serial numbers, hostnames, private paths and credentials.

## Submission checklist

- Report the machine model, CPU, GPU, RAM, driver, Ouros revision and tested workload in the PR.
- For local inference, use `ouros-bench` if installed or run `scripts/ai/aq-model-bench --no-save --json` against your configured local server. Include the model, quantization, command, throughput and any failures. Mark skipped runs explicitly.
- Run `nix fmt` and `nix-instantiate --parse` on your profile. Report which roles you actually exercised and any limitations.
