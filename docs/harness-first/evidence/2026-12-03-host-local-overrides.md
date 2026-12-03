# Host-local overrides on every deploy path (2026-12-03)

Root cause: `nix/hosts/<host>/deploy-options.local.nix` is gitignored, and `aq-deploy-current` builds
`git+file://$REPO?rev=<HEAD>`, which excludes ignored files, so the overrides never applied. `nixos-quick-deploy.sh`
(`path:` projection) did include them: two entry points built different systems.

## Mechanism chosen: flake input `hostLocal`
- `flake.nix`: input `hostLocal` (`flake = false`, default `path:./nix/hosts/local-stub`, an empty in-repo stub).
- `nix/lib/host-local-modules.nix`: imports `<hostLocal>/<host>/deploy-options.local.nix` if present, else the in-tree
  file (the `path:` build), else nothing. One module, never two, so no duplicate option definitions.
- `aq-deploy-current` passes `--override-input hostLocal path:$REPO/nix/hosts` when the host file exists; the git rev
  pin of tracked content is unchanged. `nixos-quick-deploy.sh` needs no change: its projection already carries the file
  and the in-tree fallback selects it, so both paths evaluate the same module.
- Why not an `--impure` absolute-path import: it makes every evaluation impure (CI, `nix flake check`, dry-run) and
  is invisible in the lock; the input keeps evaluation pure and the override explicit and auditable (the dry run prints it).
- Cost: one added lock node (`hostLocal`, no hash, nothing fetched). CI has no local file, so the stub is used.
- Note: any mechanism that evaluates the file makes nix copy it into the store (as the existing `path:` flow already did);
  no step here reads, prints or copies its contents.
- Dry run prints `host-local overrides: <path>: applied|absent` (path only) and, when applied, `nix store diff-closures`
  without -> with overrides. (Not exercised here: needs the real file; only the code path was reviewed.)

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

Fail-before (origin/main archived to a scratch dir, new test copied in):
```
error: path '.../nix/lib/host-local-modules.nix' does not exist
FAIL: flake override not applied (got '')
3 FAILED
```
(the 4th/5th checks pass on main trivially because the probe cannot appear without the override.)
