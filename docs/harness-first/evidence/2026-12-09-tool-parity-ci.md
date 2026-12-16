# PR 972 CI recovery

Automatic receipt reuse considers passing reviews as candidates. An intervening request for changes still blocks reuse, including when two receipts have the same timestamp. The receipt suite passed all 49 cases locally.

Provider projection accepts the shared manifest's lanes field. Skill evaluation skips container directories that hold child skills. The trading CLI regression accepts either hex case in the percent-encoded index ticker.

Recheck the manifest shards and parity scorecard on the reviewed candidate before merging. Local test output alone does not establish hosted CI parity.

## Credentialed curl calls ignore user curl configuration (2026-12-10)

A Codex review found that the credentialed curl calls in `scripts/ai/aq-trading` and `scripts/data/sync-docs-to-ai.sh` read `~/.curlrc`. A `location` line there makes curl follow a redirect and resend the key or document to the redirect target. The origin check covered only the first URL. Every call now passes `--disable` as its first argument plus `--max-redirs 0`. The upload also checks curl's exit status, so a transfer that fails after a 2xx status line counts as failed.

Validation, `python3 scripts/testing/test-pr972-exhaustive-fixes.py`:

- On the pre-fix scripts (ca4bd2265), four new tests fail. They check that `--disable` comes first on every sync-docs call and on aq-trading's call. A stub curl that prints 200 and exits 18 must count as failed. With a `.curlrc` containing `location`, a 307 pointing at a second loopback server must not reach that server. In the old script the upload reached the second server and the run exited 0.
- On the fixed scripts, all 56 tests pass.

## Codex round: MCP cleanup data loss and sync-docs listing/health (2026-12-10)

- `nix/home/base.nix` activation removed every `npx` MCP server and, in `seedClaudeSettings`, one legacy match replaced the whole `mcpServers` map, deleting user-added servers.
  Root cause: the legacy predicate keyed on `command == "npx"` rather than on the entries this repo actually wrote. The predicate now lives once in `nix/home/legacy-mcp.jq`
  (included by all four sites): an entry is legacy only when its command and package match the pair the old generator wrote for that same id (mcp-nixos via `nix run github:utensils/mcp-nixos`;
  filesystem, git, fetch, memory, postgres, github via their exact npx packages), or when `$id == "github"` and the entry carries the placeholder token `set-me`. Migration drops only those entries and adds the managed set; everything else stays.
- `scripts/data/sync-docs-to-ai.sh`: the docs listing is collected to a file first and a failed `find` fails the sync with its diagnostic; the health probe requires a 2xx status (`-w '%{http_code}'`), not a 3xx.
- Tests (`scripts/testing/test-pr972-exhaustive-fixes.py`, 64 tests OK): user npx/non-npx servers survive each legacy entry, malformed entries do not abort the filter, migration keeps user entries, base.nix uses the shared filter,
  3xx health fails, unreadable subdirectory fails. Against the previous commit (`PR972_BASE_NIX`, `PR972_SYNC_SH` pointed at the 536818081 copies, `PR972_LEGACY_MCP_JQ` missing): the 8 new tests fail (5 error on the missing filter, 3 assertion failures); the rest pass.
- `nix eval .#homeConfigurations.hyperd.config.home.activation.{seedClaudeSettings,createMcpConfig}.data` renders the shared filter.
