# Security catalog slice 1: Opus review fixes

Review head af3309c4d. Merge authorization now counts only alias-assertion rows
(event = 'alias', outcome in linked/quarantined). Merge audit rows carry
event = 'merge' and are never evidence. Regression
test_quarantined_merges_are_not_shared_alias_evidence in
scripts/testing/test-advisory-records.py failed on af3309c4d (merge returned
'merged' instead of 'quarantined') and passes now. link_alias writes on the
redirect root; --triage-revision parsers and replay are covered; --dry-run help
corrected (AQ ids roll back; only the ordinal identity leaves gaps).

## Codex review fixes (3db763114)
Audit events (event = merge) now enter the assertion fingerprint so they cannot collide with alias claims. A second publisher confirming a linked alias now writes an advisory_aliases row (outcome confirmed), which merge shared_alias reads per publisher.

Pre-fix failure command (run on 3db763114 with the two new tests added):
`nix shell --impure --expr "let p=import <nixpkgs> {}; in p.python3.withPackages (ps: [ps.psycopg ps.pyyaml])" -c python3 scripts/testing/test-advisory-records.py`
Output lines:
- `AssertionError: Lists differ: [alias] != [alias, merge]` (test_alias_claim_and_merge_audit_events_do_not_collide; quotes elided)
- `AssertionError: quarantined != merged` (test_second_publisher_confirmation_is_merge_evidence; quotes elided)
Summary: Ran 14 tests, FAILED (failures=2). After the fix: Ran 14 tests, OK.
