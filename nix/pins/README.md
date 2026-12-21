# nix/pins

`nvfetcher.toml` is the single source of truth for every hand-pinned upstream version that is not in
`flake.lock` (Renovate owns `flake.lock`; do not refresh it here). Each entry carries a `# pin: <path>`
comment naming the file that holds the literal pin.

- Adding a hand pin (a `version`/`rev`/`tag` literal next to a fetcher, a VSIX URL, an overlay override)
  requires an entry here; `scripts/governance/tier0.d/check-pin-manifest.sh` fails otherwise. It is offline.
- `llama-cpp.json` is the llama.cpp pin written by `scripts/ai/update-llama-cpp.sh`.

Refresh (uses the repo's locked nixpkgs):

    nix run --inputs-from . nixpkgs#nvfetcher -- -c nix/pins/nvfetcher.toml -o nix/pins/_sources

`.github/workflows/pin-update.yml` does this weekly and opens a PR with an nvd diff. The PR is never
auto-merged. nvfetcher writes `_sources/generated.{nix,json}` (latest upstream versions and hashes); the
`.nix` files still hold the literals, so a maintainer applies the bump and the diff against `generated.json`.
