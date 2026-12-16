# skill-creator hardening: pre-fix evidence (Codex exhaustive audit, scripts + docs half)

Subject: `.agent/skills/skill-creator/` at `d1a5474d3`. Tests added in
`scripts/testing/test-agent-skill-creator-scripts.py` (this half) and, for earlier rounds,
`scripts/testing/test-agent-skill-creator-hardening.py`. Both are registered in `config/ci-checks.json`.

Method: the new test file was copied next to a `git archive d1a5474d3` extract of the skill and run
there. Every check below FAILED on `d1a5474d3`; on the fixed tree the whole file prints `ALL PASSED`.
A check that raises on the old tree (for example a function that does not exist yet) is reported as a
FAIL for its whole group.

## Pre-fix output (d1a5474d3)

```text
[FAIL] package: symlinked file/dir members are not followed into the archive
[FAIL] package: destination symlink is refused and its target untouched
[FAIL] package: output under the source excludes the archive and staging file -- ['my-skill/SKILL.md', 'my-skill/dist/my-skill.skill']
[FAIL] init: path-traversal name refused, nothing created outside
[FAIL] init: absolute-path name refused
[FAIL] init: name that would alter generated source refused
[FAIL] init: valid name produces valid Python with the name as a literal
[FAIL] utils: indented --- and blank lines inside a block scalar are content -- 'first line'
[FAIL] utils: missing description rejected
[FAIL] quick_validate: whitespace-only description rejected
[FAIL] quick_validate: name must match the directory
[FAIL] run_eval: skill name '../../escape' refused before any path is built
[FAIL] run_eval: skill name '/tmp/abs' refused before any path is built
[FAIL] group run_eval aborted -- FileNotFoundError: .../.claude/commands/a/b-skill-ddf88273.md
[FAIL] group run_loop aborted -- AttributeError: module 'scripts.run_loop' has no attribute 'allocate_results_dir'
[FAIL] group improve aborted -- AttributeError: module 'scripts.improve_description' has no attribute 'parse_tagged_description'
[FAIL] group aggregate aborted -- TypeError: load_run_results() takes 1 positional argument but 2 were given
[FAIL] grader.md: untrusted-evidence boundary
[FAIL] analyzer.md: TIE branch
[FAIL] SKILL.md: explicit reviewed state, bounded queue, private run dir, neutral A/B, verified viewer
FAILED: 20
```

The run_eval group aborts on the old tree at the first path-escape probe (the old code writes the
command file under an attacker-chosen name), so its later checks (exact match, stdin, flood bound,
duplicate ids) are not individually recorded pre-fix; they depend on APIs and behaviour that the old
tree lacks.

## Finding to test map

| Finding | Test |
|---|---|
| package_skill H:94, H:87 | `package: symlinked file/dir members...`, `destination symlink...`, `output under the source...`, `republish leaves no staging files`, `symlinked SKILL.md is rejected` |
| init_skill H:206 | `init: path-traversal...`, `absolute-path...`, `name that would alter generated source...`, `valid name produces valid Python...` |
| run_eval H:69 | `run_eval: skill name ... refused before any path is built`, `nothing written outside the private work dir` |
| run_eval M:141 | `near-miss Read path / Skill name is not a trigger (exact match)` |
| run_eval M:162 | `unterminated flood is bounded` |
| run_eval M:87 | `query goes over stdin, not argv` |
| run_eval M:256 | `duplicate/conflicting query text rejected`, `stable case ids assigned` |
| run_loop H:279 | `results dir allocated exclusively, planted symlink not followed`, `concurrent allocation never reuses a directory` |
| run_loop M:37 | `split leaving no training example is refused before any worker runs` |
| run_loop M:223 | labelled, not re-split: output carries `selection_basis: validation` and `best_validation_score` (`best_test_score` is kept for report compatibility) |
| improve_description M:26, M:146 | `rewrite subprocess runs with tools disabled`, `empty private cwd and a minimal env`, `exactly one non-empty tagged description accepted`, `invalid output ... rejected`, `invalid output after retry keeps the last valid candidate` |
| utils M:16 | `utils: indented --- and blank lines inside a block scalar are content`, `missing description rejected` |
| aggregate M:140, M:115 | `duration from grading.json does not suppress tokens`, `output_chars is never reported as tokens`, `missing and invalid runs are reconciled`, `partial benchmark is marked incomplete`, `an unavailable metric is unset` |
| quick_validate L:62 | `whitespace-only description rejected`, `name must match the directory` |
| grader.md M:23, analyzer.md L:13, SKILL.md M:282/M:369/M:171/L:327/L:242 | `grader.md`, `analyzer.md`, and `SKILL.md` text checks |


## Viewer and HTML half (Codex exhaustive audit)

Files: `eval-viewer/generate_review.py`, `eval-viewer/viewer.html`, `assets/eval_review.html`,
`scripts/generate_report.py`. Test: `scripts/testing/test-agent-skill-creator-viewer.py`, registered in
`config/ci-checks.json` next to the hardening tests. JS behaviour runs under node with a DOM shim; without
node those 10 checks print SKIP and need manual verification (open a static viewer built with `--static` and
exercise the benchmark tab, save failure by stopping the server, and Submit).

Pre-fix proof: the test was run against commit d1a5474d3 (`git archive d1a5474d3 .agent/skills/skill-creator`
extracted to a temp dir, `SKILL_CREATOR_ROOT` pointing at it). All 31 checks fail there. Note that the
round-3 Host/Origin check is part of fbcffb2af, so its check also fails on d1a5474d3 by design. Several
JS checks fail on the old tree with a runtime error (a missing `n/a` path throws on null stats) rather than
a wrong value, which is the same defect seen from the test side.

```
[FAIL] H discovery: symlinked dirs and cycles are not followed
[FAIL] H discovery: symlinked outputs dir is skipped
[FAIL] H reads: metadata/transcript/grading symlinks are not read
[FAIL] H feedback: symlinked feedback.json is neither read nor truncated
[FAIL] H feedback: write is an atomic private replace
[FAIL] H report: every string is escaped
[FAIL] H report: non-numeric counts are rejected -- TypeError: unsupported operand type(s) for +=: 'int' and 'str'
[FAIL] H eval_review: renderer is script-safe -- AttributeError: module 'gr_under_test' has no attribute 'render_eval_review'
[FAIL] H eval_review: renderer validates inputs -- AttributeError: module 'gr_under_test' has no attribute 'render_eval_review'
[FAIL] H eval_review: template has no raw placeholders in HTML, no innerHTML/inline handlers
[FAIL] M server: Content-Length validated, bad requests get 4xx -- IndexError: list index out of range
[FAIL] M server: read timeout configured
[FAIL] M discovery: budgets bound file and page size
[FAIL] M viewer: no spreadsheet parsing and no innerHTML
[FAIL] M sort: missing eval_id tolerated -- TypeError: '<' not supported between instances of 'NoneType' and 'int'
[FAIL] M ids: run IDs are injective
[FAIL] M feedback: full schema validated, 4xx on invalid
[FAIL] M feedback: malformed legacy file reported
[FAIL] M feedback: stale revision rejected
[FAIL] R round-3: Host/Origin/Content-Type checks preserved
[FAIL] report: incomplete shown as n/a and validation labelled
[FAIL] H viewer: benchmark rows built without markup injection -- RuntimeError: evalmachine.<anonymous>:586
[FAIL] H viewer: grades built without markup injection
[FAIL] M viewer: null stats render n/a, missing/invalid shown
[FAIL] M viewer: current feedback loads despite previous workspace
[FAIL] M viewer: failed save is not shown as saved and edits are kept
[FAIL] M viewer: submit success needs HTTP ok and ack -- RuntimeError: evalmachine.<anonymous>:1
[FAIL] M viewer: no in_progress write after complete
[FAIL] M viewer: writes serialized with advancing revision
[FAIL] L eval_review: new row focused by id; run_id exported; name via textContent -- RuntimeError: TypeError: Cannot read properties of undefined (re
[FAIL] H eval_review: invalid run_id blocks export
31 failed
```

Post-fix: `python3 -I scripts/testing/test-agent-skill-creator-viewer.py` prints `All viewer checks passed`
(31 checks).

| Finding | Fix | Test |
|---|---|---|
| H generate_review:77 | anchored discovery with `os.lstat`/`os.scandir(follow_symlinks=False)`, visited (dev, inode) set, depth cap; every metadata/transcript/grading/output read goes through `read_regular_bytes` (lstat regular, realpath inside root, `O_NOFOLLOW`) | `discovery: symlinked dirs and cycles`, `symlinked outputs dir`, `metadata/transcript/grading symlinks` |
| H generate_review:386 | feedback.json read only as a contained regular file; write via `mkstemp` in the workspace plus `os.replace` | `symlinked feedback.json is neither read nor truncated`, `write is an atomic private replace` |
| H viewer:1293 (+1133, 1173, 1229, 1318) | benchmark and grades built with DOM helpers and `textContent`, `title` set as a property, numbers via `num()` | `benchmark rows built without markup injection`, `grades built without markup injection` |
| H generate_report:160 (+253) | `validate_report_data` schema check (ValueError, exit 1 from the CLI), `esc()` on every dynamic value | `every string is escaped`, `non-numeric counts are rejected` |
| H eval_review:63 (+6, 41, 42) | single renderer `render_eval_review` (one-pass substitution of script-safe JSON, validated inputs); name and description assigned with `textContent`; `__RUN_ID_PLACEHOLDER__` embedded and validated | `renderer is script-safe`, `renderer validates inputs`, `template has no raw placeholders...`, JS `new row focused...`, `invalid run_id blocks export` |
| M generate_review:380 | Content-Length required, digits only, 1 MiB cap (411/400/413), short body 400, socket timeout 10 s (408) | `Content-Length validated`, `read timeout configured` |
| M generate_review:170 | per-file (text 1 MiB whole, else 64 KiB preview; binary 2 MiB), per-page 32 MiB, 1000-file, 500-run budgets; oversized entries are `omitted` | `budgets bound file and page size` |
| M viewer:833 | spreadsheet preview removed (SheetJS script tag and parser dropped); xlsx is a download only, because decompressed size and dimensions cannot be bounded without a worker and a CDN-hosted parser | `no spreadsheet parsing and no innerHTML` |
| M generate_review:61 | sort key `(missing, numeric, id)` | `missing eval_id tolerated` |
| M generate_review:116 | run ID is the relative POSIX path; duplicates raise | `run IDs are injective` |
| M generate_review:384 | `validate_feedback` full schema; 400 on invalid; malformed legacy file returns a `warning` and is replaceable | `full schema validated`, `malformed legacy file reported` |
| M viewer:662 | current feedback always loads; previous feedback is comparison-only | JS `current feedback loads despite previous workspace` |
| M viewer:1017, 1049 | success only on HTTP ok plus `{ok:true, revision}` ack; edits stay in `feedbackMap` for retry | JS `failed save is not shown as saved...`, `submit success needs HTTP ok and ack` |
| M viewer:683, 1064 | timer cancelled on submit, writes serialized through one promise chain, `base_revision` checked by the server (409), dismissal is UI-only | JS `no in_progress write after complete`, `writes serialized with advancing revision`, py `stale revision rejected` |
| L eval_review:119 | new row focused by stable item ID | JS `new row focused by id` |
| handoff (b) | viewer renders `null` stats as `n/a` and shows missing/invalid counts and the incomplete flag | JS `null stats render n/a, missing/invalid shown` |
| handoff (c) | report labels the score from `selection_basis`/`best_validation_score`; incomplete queries are `n/a`, not a failure | `incomplete shown as n/a and validation labelled` |

Behaviour changes to note: run IDs are now relative paths such as `eval-0/with_skill` (were `eval-0-with_skill`);
the eval-set editor exports `{"run_id": ..., "eval_set": [...]}` instead of a bare list; feedback.json gains a
`revision` field and POSTs must carry `base_revision`.
