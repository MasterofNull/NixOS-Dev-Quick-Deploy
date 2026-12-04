# aq-baseline: registry_model_known_share verify reproducible

## Details
`aq-baseline status --json` reported verify fail for the day-0 snapshot (`system-day0`, 2026-11-27):
`recomputed rows differ from stored rows (19 vs 19): registry_model_known_share`.

## Root cause
Not a live-registry read: the registry input IS retained (`baseline-inputs/<sha256>`) and verify already recomputes
from it. The stored row differs from the recomputed row in exactly one field, `eligibility_filter`: the snapshot was
captured when the row's definition was "dated dispatches with model_effective not unknown/n/a"; the producer later
changed to "model_id (or legacy model_effective)" without bumping any row definition marker, so verify recomputed
under the new definition and compared against a row captured under the old one. (Diagnosis: recomputed vs stored
row diffed field by field; only `eligibility_filter` differed, values 27/1060 identical.)

## Fix
`scripts/ai/lib/aq_baseline.py`: `_model_known_row(..., legacy=False)`; `verify_snapshot` recomputes a stored
`registry_model_known_share` row that carries the legacy filter text under the legacy definition
(model_effective only). All other rows, and any genuine mismatch of this row, still fail. The day-0 snapshot is not
re-taken or modified. Rows with the current filter use the current definition, so future definition changes need
the same explicit legacy handling (the filter text is the definition marker).

## Tests
`scripts/testing/test-aq-baseline.py::test_model_known_row_verifies_under_its_captured_definition`
- legacy-filter row verifies from retained inputs; a live registry change (new model_id data) does not flip verify
- inflating the stored numerator still fails verify naming `registry_model_known_share`
- fail-before: head `aq_baseline.py` + new test -> `AssertionError: recomputed rows differ from stored rows (17 vs 17): registry_model_known_share`
- after: `python3 scripts/testing/test-aq-baseline.py` -> `PASS: test-aq-baseline`
- live: `verify_snapshot(root, 12147c029949...)` -> `(True, '19 rows recomputed from 7 retained inputs; 4 rows not in snapshot ...')`

Note: all inputs for the row were retained in this snapshot, so no `unverifiable: input not retained` path was needed.
