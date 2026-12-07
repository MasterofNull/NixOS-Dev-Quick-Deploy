# Host-local overrides on every deploy path (2026-12-03)

Root cause: `nix/hosts/<host>/deploy-options.local.nix` is gitignored, and `aq-deploy-current` builds
`git+file://$REPO?rev=<HEAD>`, which excludes ignored files, so the overrides never applied. `nixos-quick-deploy.sh`
(`path:` projection) did include them: two entry points built different systems.

## Mechanism chosen: flake input `hostLocal`
- `flake.nix`: input `hostLocal` (`flake = false`, default a pinned nixpkgs rev already in the lock (a relative path: default cannot be locked in a git flake, CI error "lock file contains unlocked input"; it holds no host override)).
- `nix/lib/host-local-modules.nix`: imports `<hostLocal>/<host>/deploy-options.local.nix` if present, else the in-tree
  file (the `path:` build), else nothing. One module, never two, so no duplicate option definitions.
- `aq-deploy-current` stages a copy of ONLY `nix/hosts/hyperd/deploy-options.local.nix` in a temp dir (removed on exit) and passes `--override-input hostLocal path:<stage>`
  when the file exists; other hosts' ignored files (secrets.sops.yaml, facts.nix) never enter the store. The host used for the lookup and the configuration built
  (`hyperd-ai-dev`, home `hyperd`) come from one variable (`AQ_DEPLOY_HOST` was removed: it moved only the lookup). A standalone copy cannot resolve `../../modules/...`,
  so an override with relative path literals is refused with a message rather than diverging from nixos-quick-deploy's full-tree projection. The git rev
  pin of tracked content is unchanged. `nixos-quick-deploy.sh` needs no change: its projection already carries the file
  and the in-tree fallback selects it, so both paths evaluate the same module.
- Why not an `--impure` absolute-path import: it makes every evaluation impure (CI, `nix flake check`, dry-run) and
  is invisible in the lock; the input keeps evaluation pure and the override explicit and auditable (the dry run prints it).
- Cost: one added lock node (`hostLocal`, same narHash as `nixpkgs`, no extra fetch). CI has no local file, so the in-tree/none path is used.
- Note: any mechanism that evaluates the file makes nix copy it into the store (as the existing `path:` flow already did);
  no step here reads, prints or copies its contents.
- Dry run prints `host-local overrides: <path>: applied|absent` (path only) and, when applied, `nix store diff-closures`
  without -> with overrides. A failing `nix store diff-closures` now fails the dry run, and the printed switch command carries the override args. Exercised with a stubbed nix in the test below.

## Tests
`scripts/testing/test-host-local-overrides.sh` (registered in `config/ci-checks.json`, group tests-misc-d-h) uses a temp
fake host dir with probe `environment.etc."aq-local-override-probe"`.

```
$ bash scripts/testing/test-host-local-overrides.sh
PASS: input wins over in-tree
PASS: in-tree fallback (path: build)
PASS: neither present -> no module (CI case)
PASS: flake applies override via hostLocal
PASS: stub default: probe absent, config still evaluates
PASS: no-override flake evaluation works
ALL PASS
$ python3 scripts/testing/test-aq-deploy-current-rev.py
test-aq-deploy-current-rev: all checks passed
$ bash scripts/governance/tier0.d/check-ci-test-coverage.sh
[tier0.d/check-ci-test-coverage] PASS (834 tests: 747 declared, 87 exempt)
```

Review round 1 rewrote the test: the flake case now evaluates through the production pin form (`git+file://<copy of HEAD>?rev=<sha>` with `--override-input`), the
wrapper is run for real (`--dry-run`, stubbed nix/nixos-rebuild/sudo recording argv and the override input's file list at call time), and selection diagnostics are
no longer suppressed.

Fail-before: HEAD (a1e2d43d5, pre-fix) archived to a scratch git repo with the new test copied in:
```
$ git archive -o t.tar HEAD && tar -xf t.tar -C $S && git -C $S add -Af && git -C $S commit -qm head
$ cp scripts/testing/test-host-local-overrides.sh $S/scripts/testing/ && (cd $S && bash scripts/testing/test-host-local-overrides.sh)
FAIL: wrapper: other hosts leaked into the override input
FAIL: wrapper: printed switch command lacks override
FAIL: wrapper: lookup host differs from built host
FAIL: wrapper: failed closure diff was ignored
FAIL: wrapper: relative import override not refused
5 FAILED
```
After the fix: `bash scripts/testing/test-host-local-overrides.sh` -> 16 PASS lines, `ALL PASS`; `python3 scripts/testing/test-aq-deploy-current-rev.py` -> `all checks passed`.

(The earlier transcript's "3 FAILED" was against a different, weaker test and is superseded; the old flake/selection checks fail on origin/main because `nix/lib/host-local-modules.nix` does not exist there.)

## Objective

Make `aq-deploy-current` and `nixos-quick-deploy.sh` build the same system by applying the gitignored `deploy-options.local.nix` on both paths.

## Workflow/Session IDs

Worktree `codex-20261203-110504-na9mgg`, 2026-12-03. No harness run-start workflow ID was recorded for this slice.

## Delegation Decision

Bounded slice delegated by the orchestrator; independent review and landing go through `aq-land`.

## Commands Executed

The command blocks under 'Tests' (`bash scripts/testing/test-host-local-overrides.sh`, `python3 scripts/testing/test-aq-deploy-current-rev.py`, `bash scripts/governance/tier0.d/check-ci-test-coverage.sh`) and the fail-before run against an archived origin/main.

## Validation Evidence

'Tests' (ALL PASS, deploy-current-rev passes) and the fail-before output (5 FAILED on pre-fix HEAD).

## Rollback Plan

Revert the commit (the `hostLocal` flake input, `nix/lib/host-local-modules.nix`, the `aq-deploy-current` override). A rebuild is needed after the revert to drop the lock node.

## Residual Risk

The dry-run `applied` path is exercised with stubbed nix, not with the real file and a real build of the closure diff. Any mechanism that evaluates the file copies it into the store, as the earlier `path:` flow already did.

## Hint Feedback

None.
