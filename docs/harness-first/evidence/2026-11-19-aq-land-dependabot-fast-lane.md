# aq-land dependency-bump fast review lane (2026-11-19)

## Objective
Give Dependabot manifest-only PRs a purpose-built review path in `scripts/ai/aq-land`: review criteria that require reading upstream release notes for the whole version range, and a default lane order of gemini,codex (local cannot read release notes). Receipt, review record, CI wait, merge and freshness are unchanged; review-disposition still requires a real independent review.

## Workflow/Session IDs
Slice branch `feat/aq-land-dep-fast-lane`, built on PR #838 head b67362577. Owner-approved frozen design; no workflow run id (bounded implementer slice).

## Delegation Decision
Bounded single-file change plus criteria file and tests, implemented by a Sonnet implementer sub-agent (Rule 17). Independent review is required at landing; the author does not review itself.

## Commands Executed
- `python3 scripts/testing/test-aq-land.py`
- `python3 scripts/testing/test-aq-land-outcome.py`
- `python3 scripts/testing/test-aq-land-pre-review-gate.py`
- `scripts/governance/tier0-validation-gate.sh --pre-commit`
- `GITHUB_EVENT_NAME=pull_request GITHUB_BASE_REF=main ./scripts/governance/ci-clean-env.sh --all --only harness-first-static-gates`

## Validation Evidence
Eligibility is decided in review() from the same pinned origin/main...head range as the reviewer diff, on every round (checkpoint `fast_lane` reflects the reviewed head); a malformed policy (non-list or empty globs, bare `*`/`**`) logs `fast-lane: policy invalid, normal review path`. Trigger: `--author-lane dependabot` (case-insensitive) and every file in the net diff vs origin/main matches `dependabot_manifest_exemption.manifest_globs` (same fnmatchcase semantics as the evidence gate). New tests in `DepFastLane`: applies (criteria used, gemini first, local unused, log line, checkpoint `fast_lane`); not with a non-manifest file; not for a non-dependabot author; explicit `--lanes` and `--criteria-file` win. Full command output is in the slice report.
- `codex-20261119-214339-vtqpsv` review fixes: `detect_fast_lane` excludes `.github/workflows/` and `TRUST_CRITICAL` paths, `review()` pins one `origin/main` `base` SHA across `diff` and `detect_fast_lane`, `lane_plan()` skips `local` without `--criteria-file` during `dependency-bump`, and `python3 -m unittest scripts/testing/test-aq-land.py` passes (`91/91`).
- `codex-20261123-130550-yabfvp` review fixes: (1) `config/review-criteria/dependency-bump.md` and `Land.prompt` now keep general correctness, tests, and manifest security/lifecycle-script inspection on the fast lane; (2) `expected_fast_lane`, `effective_criteria`, and `review_valid` recompute expected fast-lane mode, criteria SHA-256, and `upstream_changes` on resume so checkpoint reuse cannot bypass fast-lane or changed-criteria review; (3) `extract_upstream_changes`, `Land.review`, and `Land.body` machine-verify the `"Upstream changes reviewed"` list (rejecting incomplete `PASS` outputs to try the next eligible lane) and publish it once under `### Review record`. Verified with `python3 -m py_compile scripts/ai/aq-land scripts/testing/test-aq-land.py`, `python3 -m unittest scripts/testing/test-aq-land.py` (`94/94`), `python3 scripts/testing/test-aq-land-outcome.py` (`4/4`), and `python3 scripts/testing/test-aq-land-pre-review-gate.py` (`4/4`).
- `codex-20261123-133224-jk85qg` review fixes: (1) `Land.review`, `Land.review_valid`, `Land.stage_receipt`, `Land.settled`, and `Land.locked` now bind checkpoints and receipts to `author_lane`, `run_id`, `reviewer`, and `disposition` via `receipt_meta` and `receipt_matches`, short-circuiting `stage_receipt` only on full metadata match and failing closed before re-review or PR body mutation when a head already holds a published receipt on the append-only `review-receipts` branch; (2) `extract_upstream_changes` adds `UPSTREAM_UNAVAILABLE` and `UPSTREAM_ITEM` to reject unavailable/unverified statements across the entire section and require a package identifier with an explicit `old -> new` version/commit range; (3) `Land.load_criteria_snapshot` snapshots criteria bytes and SHA-256 once pre-dispatch in `Land.review` so mid-review criteria edits cannot taint the stored hash. Verified with `python3 -m py_compile scripts/ai/aq-land scripts/testing/test-aq-land.py`, `ruff check scripts/testing/test-aq-land.py` (`All checks passed!`), `ruff check scripts/ai/aq-land` (0 new findings in edited lines; 6 pre-existing `B904`), `python3 -m unittest scripts/testing/test-aq-land.py` (`97/97` in `286.104s`), `python3 scripts/testing/test-aq-land-outcome.py` (`4/4`), and `python3 scripts/testing/test-aq-land-pre-review-gate.py` (`4/4`).

## Rollback Plan
Revert this commit. The fast lane is inert unless `--author-lane dependabot` is passed, so non-Dependabot landings are unaffected in the meantime.

## Residual Risk
Review quality depends on the reviewer lane having web access to release notes; `aq-land` now rejects fast-lane `PASS` outputs missing `"Upstream changes reviewed"`, publishes the reviewed list into the PR `### Review record`, and validates fast-lane/criteria identity on checkpoint resume, though depth of upstream changelog analysis still relies on the reviewer lane. If the policy file cannot be read the fast lane does not apply (normal path) and aq-land logs `fast-lane: policy unreadable, normal review path`.

## Hint Feedback
No aq-hints were consulted for this slice; nothing to report.
