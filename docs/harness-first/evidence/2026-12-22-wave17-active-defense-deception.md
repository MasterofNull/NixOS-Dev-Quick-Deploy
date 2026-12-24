# Wave 17 Evidence — Active Defense & Cyber Deception

Date: 2026-12-22
Branch: `feat/wave17-active-defense-deception`

## Objective
Add first-class declarative active defense and cyber deception to NixOS-Dev-Quick-Deploy: a sandboxed `endlessh-go` SSH tarpit with loopback Prometheus telemetry, an `auditd`-monitored honey-token canary vault (`/var/lib/aq-canary`), a passive RDAP/ASN threat attribution & owner-reviewed abuse report drafter (`scripts/ai/aq-threat-attrib`), unified `aq-workspace defense` control-plane wiring, and `aq-qa` Phase 75 verification.

## Workflow/Session IDs
- Branch: `feat/wave17-active-defense-deception`
- Independent reviewer lane: `claude` (`delegate-to-claude --role review`)

## Delegation Decision
- **Author lane**: `gemini` in isolated worktree `wave17-active-defense-deception`
- **Independent reviewer lane**: `claude` (`delegate-to-claude --role review --model-tier balanced`)

## Commands Executed
- `nix eval --json "path:${PWD}#nixosConfigurations.hyperd-ai-dev.config.mySystem.security.activeDefense"`
- `scripts/ai/aq-workspace defense status --json`
- `scripts/ai/aq-workspace defense lookup 127.0.0.1 --json`
- `scripts/ai/aq-qa 75`
- `python3 scripts/testing/test-aq-threat-attrib.py`
- `python3 scripts/testing/test-aq-workspace.py`
- `bash scripts/testing/check-harness-first-pr-evidence-gate.sh`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`

## Validation Evidence
- `nix eval` evaluated `mySystem.security.activeDefense` cleanly with `enable: true`, `tarpitBindAddress: "127.0.0.1"`, `tarpitPort: 2222`, `tarpitMetricsPort: 9228`, `canaryDir: "/var/lib/aq-canary"`.
- `aq-workspace defense status --json` returned valid `aq.active_defense.v1` JSON (`auditd_active: true`, `crowdsec_active: true`).
- `aq-workspace defense lookup 127.0.0.1 --json` returned `routable: false, rdap_queried: false` (SSRF-safe); `--metrics-url` forbids redirects (`_NoRedirectHandler`) and enforces loopback-only destinations; RDAP redirects allowlist only the 5 IANA RIR RDAP hosts over HTTPS; RDAP contacts guard non-list `roles` and filter strictly by `abuse`; `draft-report` emits `<OPERATOR_EVIDENCE_REQUIRED>` when `--evidence` is omitted.
- `aq-qa 75` ran cleanly: 4 passed, 0 failed, 1 skipped (75.2 skips honestly on unprivileged `PermissionError` via `.stat()` rather than assuming decoys exist; active tarpit scrape errors fail instead of skipping).
- `test-aq-threat-attrib.py`: PASS (Prometheus open/closed metric parsing with spaced labels, SSRF validation, RDAP role extraction & markdown sanitization, canary stat/no-iterdir/permission-denied handling, and mocked `ausearch --input-logs` hit/miss/permission-denied checks).
- `test-aq-workspace.py`: 23/23 tests PASS.

## Rollback Plan
Set `mySystem.security.activeDefense.enable = false;` in the host profile or revert the Wave 17 merge commit and run `nixos-rebuild switch`.

## Residual Risk
`ai-ssh-tarpit.service` binds strictly to `127.0.0.1:2222` by default until the owner explicitly widens `tarpitBindAddress` and opens firewall ingress; abuse report drafts are never auto-sent and require explicit owner review.

## Hint Feedback
- Verified `endlessh-go` CLI flags directly via `nix run nixpkgs#endlessh-go -- -h` before authoring the systemd unit.
