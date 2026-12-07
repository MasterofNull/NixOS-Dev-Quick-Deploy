# system.configurationRevision recorded when deploying with --override-input

## Objective
After `nixos-rebuild switch --flake git+file://<wt>?rev=<sha>#hyperd-ai-dev --override-input hostLocal path:<repo>/nix/hosts`,
`nixos-version --configuration-revision` printed `unknown`.

## Root cause
`flake.nix` set `system.configurationRevision = self.rev or self.dirtyRev or "unknown"`. Any `--override-input`
modifies the in-memory lock relative to the pinned commit, and Nix then omits `self.rev`/`self.dirtyRev` (reproduced:
`nix eval ...configurationRevision --override-input hostLocal ...` -> `unknown`; without the override -> the sha;
`nix flake metadata` still shows `Revision: <sha>`).

## Fix
New flake input `deployRev` (flake=false, default a pinned nixpkgs rev already in the lock (no `rev` file, so "unknown" unless overridden; a relative path: default cannot be locked)). `aq-deploy-current` sets `DEPLOY_REV="$(git rev-parse HEAD)"`
(used for the `FLAKE` pin and the recorded revision, so they cannot differ), writes it to `rev` in a 0700 `mktemp -d` stage and passes
`--override-input deployRev path:<stage>/rev` together with the hostLocal override. The flake uses
`self.rev or self.dirtyRev or <rev file, only if exactly 40 lowercase hex> or "unknown"`. flake.lock gained the `deployRev` node.

## Review round 1 (opus REQUEST_CHANGES) -> fixes
- blocker: `$DEPLOY_REV` was never set, so with a host-local file present `set -u` aborted the script. Now defined next to `FLAKE=`.
- major: no probe ran the script's host-local branch. `scripts/testing/test-host-local-overrides.sh` now runs the real `aq-deploy-current --dry-run` with stubbed nix/nixos-rebuild/sudo
  and asserts the `--override-input deployRev` argument and that the staged `rev` equals HEAD.
- minor: predictable `/tmp/aq-deploy-rev/<sha>` fallback (symlink plant). Replaced by `mktemp -d` (0700, unpredictable).
- nit: flake accepted any string. Now requires 40 lowercase hex, else `unknown` (test: `not-a-revision` -> `unknown`).

This branch is stacked on fix/deploy-host-local-overrides; the host-local fixes from that branch's review (staged single-file input, one host for lookup and build, relative-import refusal,
failed closure diff, wrapper test) are carried here too and merge cleanly once that branch lands.

## Workflow/Session IDs
This evidence originated in the deploy-revision stream. The Codex host MVP integrated the
work in commit `798557662df1c80d072f554e125be468509799e1`. The original reviewer session
ID was not available in the inherited evidence.

## Delegation Decision
The original stream records an Opus review and fixes above. Codex integrated the existing
work into the host MVP and preserved the original evidence.

## Commands Executed
- `nix eval` for `system.configurationRevision` with and without the host override.
- `bash scripts/testing/test-host-local-overrides.sh`
- `python3 scripts/testing/test-aq-deploy-current-rev.py`

## Validation Evidence
Fail-before: pre-fix HEAD (0511938dc) archived to a scratch git repo with the new test copied in:
```
$ (cd $S && bash scripts/testing/test-host-local-overrides.sh)
FAIL: malformed deployRev accepted (got 'not-a-revision')
FAIL: wrapper: dry run did not complete (... DEPLOY_REV: unbound variable)
... (10 FAILED in total)
```
After: `bash scripts/testing/test-host-local-overrides.sh` -> 20 PASS, `ALL PASS` (flake evaluated through `git+file://<copy of the staged tree>?rev=<sha>`; configurationRevision == that sha under
`--override-input`); `python3 scripts/testing/test-aq-deploy-current-rev.py` -> all checks passed.

## Rollback Plan
Before activation, leave the running generation in place. After activation, the owner can
select the previous NixOS generation if the deployment must be withdrawn.

## Residual Risk
The wrapper probe used stubbed privileged commands. Its revision assertions do not attest
that a live host switch or post-switch QA ran.

## Hint Feedback
Use the version printed by the running generation to check that deployment selected the
intended Git commit. A revision shown by flake metadata alone does not prove this.
