# Security catalog slice 1: Opus review fixes

Review head af3309c4d. Merge authorization now counts only alias-assertion rows
(event = 'alias', outcome in linked/quarantined). Merge audit rows carry
event = 'merge' and are never evidence. Regression
test_quarantined_merges_are_not_shared_alias_evidence in
scripts/testing/test-advisory-records.py failed on af3309c4d (merge returned
'merged' instead of 'quarantined') and passes now. link_alias writes on the
redirect root; --triage-revision parsers and replay are covered; --dry-run help
corrected (AQ ids roll back; only the ordinal identity leaves gaps).
