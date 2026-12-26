# Contributing to Ouros

Welcome! Pick a task that interests you. You can ask for a pairing partner at any level. Our [Community Charter](../docs/development/COMMUNITY-CHARTER.md) and [zero-slop evidence standard](../docs/development/COMMUNITY-CHARTER.md#zero-slop-evidence-standard) guide reviews.

## Starter

Correct a confusing instruction, share a [hardware profile](../nix/hosts/community/README.md), or file a bug bundle with the version, steps, expected behavior and redacted output.

## Tinkerer

Try a starter pack on a fresh profile, improve a script or polish a UI interaction. Show the before and after for one user journey.

## Systems

Work on NixOS modules, Rust daemons, security or kernel fixes. Include a regression check and recovery steps. Report sensitive vulnerabilities privately to maintainers. For upstream fixes use the [reciprocity template](PULL_REQUEST_TEMPLATE/upstream-reciprocity.md).

## Local validation

From the repository root, run the checks relevant to your change. These cover the community files.

```sh
python3 scripts/testing/test-public-launch-l6-community.py
ruff check scripts/testing/test-public-launch-l6-community.py
nix fmt -- --fail-on-change --no-cache nix/hosts/community/template.nix
```

Open a focused pull request with the problem, your change and the results. If you need help testing, say which setup you lack.
