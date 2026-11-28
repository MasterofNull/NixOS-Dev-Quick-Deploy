#!/usr/bin/env python3
"""Lane selection and reviewer-lane tests of aq-land (split from test-aq-land.py to stay under the per-file CI limit)."""
import importlib.util
import pathlib
import fcntl
import json
import os
import unittest

_spec = importlib.util.spec_from_file_location("test_aq_land", pathlib.Path(__file__).resolve().parent / "test-aq-land.py")
assert _spec is not None and _spec.loader is not None
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

Base = _mod.Base
ROOT = _mod.ROOT


class Lanes(Base):
    gemini_lane = json.loads((ROOT / "config/model-coordinator.json").read_text())["tiers"]["google"]["gemini_lane"]
    gemini_models = (gemini_lane["role_map"]["reviewer"], gemini_lane["fallback"], gemini_lane["baseline_fallback"])

    def gemini_model_calls(self):
        return [call.split("--model ", 1)[1].split()[0] for call in self.calls("gemini")]

    def test_stall_and_budget_fall_through_to_local_and_are_recorded(self):
        self.cfg({"codex": {"mode": "silent"}, "local": {"mode": "ok"}})
        self.land("--lanes", "codex,local", expect=0)
        body = self.pr_body()
        self.assertIn("codex: stall", body)
        self.assertIn("Reviewed-by: local-direct", body)
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"budget_rc": 3}, "local": {"mode": "ok"}})
        self.tearDown_state(); self.gh_state({})
        self.land("--lanes", "codex,local", expect=0)
        self.assertIn("codex: budget refused", self.pr_body())
        self.assertEqual(self.calls("codex"), [])  # budget refused: never dispatched
        self.assertNotIn("--force-budget", (self.S / "calls.log").read_text())

    def test_gemini_has_no_stall_limit_a_silent_review_hits_the_hard_limit(self):
        # gemini -p prints only its final answer, so silence is normal for minutes; stall must not kill it
        self.cfg({"gemini": {"mode": "silent"}, "local": {"mode": "ok"}})
        self.land("--lanes", "gemini,local", expect=0)
        body = self.pr_body()
        self.assertIn("gemini: timeout after 4s", body)
        self.assertNotIn("gemini: stall", body)

    def test_gemini_gets_an_explicit_model_default_and_override(self):
        self.land(expect=0)
        self.assertEqual(self.gemini_model_calls(), [self.gemini_models[0]])
        self.tearDown_state(); self.gh_state({})
        self.env["AQ_LAND_GEMINI_MODEL"] = "gemini-x-custom"
        self.land(expect=0)
        self.assertEqual(self.gemini_model_calls(), ["gemini-x-custom"])

    def test_gemini_quota_retries_once_on_the_fallback_model_and_records_it(self):
        primary, fallback, _ = self.gemini_models
        self.cfg({"gemini": {"mode": "ok", "quota_models": [primary]}})
        self.land(expect=0)
        self.assertEqual(self.gemini_model_calls(), [primary, fallback])
        body = self.pr_body()
        self.assertIn(f"gemini: model {primary} quota error; retried with {fallback}", body)
        self.assertIn("Reviewed-by: gemini", body)

    def test_gemini_quota_on_all_models_falls_through_to_local(self):
        primary, fallback, baseline = self.gemini_models
        self.cfg({"gemini": {"mode": "quota"}, "local": {"mode": "ok"}})
        self.land("--lanes", "gemini,local", expect=0)
        self.assertEqual(self.gemini_model_calls(), list(self.gemini_models))
        body = self.pr_body()
        self.assertIn(f"gemini: model {primary} quota error; retried with {fallback}", body)
        self.assertIn(f"gemini: model {fallback} quota error; retried with {baseline}", body)
        self.assertIn("gemini: quota error", body)
        self.assertIn("Reviewed-by: local-direct", body)

    def test_gemini_quota_walks_all_configured_pools_before_leaving_lane(self):
        primary, fallback, baseline = self.gemini_models
        self.cfg({"gemini": {"mode": "ok", "quota_models": [primary, fallback]}})
        self.land("--lanes", "gemini", expect=0)
        self.assertEqual(self.gemini_model_calls(), list(self.gemini_models))
        body = self.pr_body()
        self.assertIn(f"gemini: model {primary} quota error; retried with {fallback}", body)
        self.assertIn(f"gemini: model {fallback} quota error; retried with {baseline}", body)
        self.assertIn("Reviewed-by: gemini", body)

    def test_gemini_fallback_override_is_ordered_deduplicated_and_capped(self):
        self.env["AQ_LAND_GEMINI_MODEL"] = "gemini-custom-primary"
        self.env["AQ_LAND_GEMINI_FALLBACK_MODELS"] = (
            " gemini-custom-primary, gemini-custom-first, , gemini-custom-first, gemini-custom-second, gemini-custom-third "
        )
        self.cfg({"gemini": {"mode": "quota"}, "local": {"mode": "ok"}})
        self.land("--lanes", "gemini,local", expect=0)
        self.assertEqual(self.gemini_model_calls(), ["gemini-custom-primary", "gemini-custom-first", "gemini-custom-second"])
        self.assertIn("Reviewed-by: local-direct", self.pr_body())

    def test_reviewer_prompt_points_at_the_worktree_and_runs_there(self):
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
        self.land("--lanes", "gemini", expect=0)
        wd = str(self.wd)
        text = (self.S / "prompt-gemini.txt").read_text()
        self.assertIn(f"under the worktree path {wd}", text)
        self.assertIn("main checkout", text)
        self.assertIn("out of date", text)
        self.assertIn("Do not run test suites", text)
        self.assertIn("## Findings", text)
        self.assertIn("No findings.", text)
        self.assertIn("Reviewed files:", text)
        self.assertLess(text.index("## Findings"), text.index("Review-Disposition:"))
        cwd = [l for l in (self.S / "cwd.log").read_text().splitlines() if l.startswith("gemini ")][0].split(" ", 1)[1]
        self.assertEqual(os.path.realpath(cwd), os.path.realpath(wd))
        self.tearDown_state(); self.gh_state({})
        self.land("--lanes", "local", expect=0)
        self.assertNotIn("worktree path", (self.S / "prompt-local.txt").read_text())

    def test_codex_wrapper_runs_in_the_directory_aq_land_names(self):
        self.land("--lanes", "codex", expect=0)
        self.assertIn("--shared", self.calls("codex")[0])
        src = (ROOT / "scripts/ai/delegate-to-codex").read_text()
        self.assertGreaterEqual(src.count("${AQ_DELEGATE_CWD:-$REPO_ROOT}"), 3)

    def test_hard_timeout_and_quota_error_fall_through(self):
        self.cfg({"gemini": {"mode": "hang"}, "codex": {"mode": "quota"}, "local": {"mode": "ok"}})
        self.land(expect=0)
        body = self.pr_body()
        self.assertIn("gemini: timeout after 4s", body)
        self.assertIn("codex: quota error", body)

    def test_transport_failure_is_retried_once_and_not_called_quota(self):
        self.cfg({"gemini": {"mode": "transport"}, "local": {"mode": "ok"}})
        self.env["AQ_LAND_TRANSPORT_WAIT_S"] = "0"
        self.land(expect=0)
        body = self.pr_body()
        self.assertIn("gemini: transport error", body)
        self.assertNotIn("gemini: quota error", body)
        self.assertEqual(len(self.calls("gemini")), 2)

    def test_local_cap_is_labelled_and_not_retried(self):
        self.cfg({"gemini": {"mode": "cap"}, "local": {"mode": "ok"}})
        self.land(expect=0)
        self.assertIn("gemini: local cap", self.pr_body())
        self.assertEqual(len(self.calls("gemini")), 1)

    def test_no_eligible_lane_stops_and_releases_the_lock(self):
        self.cfg({"gemini": {"mode": "quota"}, "codex": {"budget_rc": 3}, "local": {"mode": "quota"}})
        r = self.land(expect=1)
        self.assertIn("STOP review: no eligible independent lane", self.stop_line(r))
        with open(self.S / "state/lock", "a+") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)  # raises if still held
        self.assertEqual(self.ghs()["prs"], [])
        event, = self.failure_events()
        self.assertEqual((event["stage"], event["kind"]), ("review", "review_exhausted"))
        self.assertIn("gemini: quota error", event["detail"])
        self.assertIn("codex: budget refused (exit 3)", event["detail"])
        self.assertIn("local: quota error", event["detail"])

    def test_never_the_authors_lane(self):
        r = self.land("--author-lane", "gemini", "--lanes", "gemini", expect=1)
        self.assertIn("author's lane", self.stop_line(r))
        self.assertEqual(self.calls("gemini"), [])

    def test_negative_review_stops_without_falling_back(self):
        self.cfg({"gemini": {"mode": "negative"}})
        r = self.land(expect=1)
        self.assertIn("returned REQUEST_CHANGES", self.stop_line(r))
        self.assertEqual(self.calls("codex") + self.calls("local"), [])
        event, = self.failure_events()
        self.assertEqual((event["stage"], event["kind"]), ("review", "review_negative"))
        self.assertEqual((event["lane"], event["run_id"], event["detail"]), ("gemini", "gemini-20261106-120001-abc1", "REQUEST_CHANGES"))

    def test_could_not_run_request_changes_stops_with_a_rerun_hint_never_falls_through(self):
        self.cfg({"gemini": {"mode": "real"}, "codex": {"mode": "ok"}, "local": {"mode": "ok"}})
        r = self.land("--lanes", "gemini,codex,local", expect=1)
        line = self.stop_line(r)
        self.assertIn("returned REQUEST_CHANGES but its reply says it could not run", line)
        self.assertIn("re-run with --lanes codex,local", line)
        self.assertEqual(self.calls("codex") + self.calls("local"), [])
        self.assertEqual(self.ghs()["prs"], [])
        self.assertIn("could not run", json.loads((next((self.S / "state").glob("*/checkpoint.json"))).read_text())["review_suspect"])

    def test_could_not_run_on_the_only_lane_says_no_other_lane_is_left(self):
        self.cfg({"gemini": {"mode": "real"}})
        r = self.land("--lanes", "gemini", expect=1)
        self.assertIn("no other eligible lane is left", self.stop_line(r))

    def test_mixed_finding_and_could_not_run_reply_stops_plain(self):
        self.cfg({"gemini": {"mode": "mixed"}, "local": {"mode": "ok"}})
        r = self.land("--lanes", "gemini,local", expect=1)
        line = self.stop_line(r)
        self.assertIn("returned REQUEST_CHANGES; fix the findings", line)
        self.assertNotIn("re-run with", line)
        self.assertEqual(self.calls("local"), [])

    def test_request_changes_with_findings_stop_plain(self):
        for mode in ("finding", "prose", "bullet"):
            self.tearDown_state(); self.gh_state({})
            self.cfg({"gemini": {"mode": mode}, "local": {"mode": "ok"}})
            r = self.land("--lanes", "gemini,local", expect=1)
            self.assertIn("returned REQUEST_CHANGES; fix the findings", self.stop_line(r), mode)
            self.assertEqual(self.calls("local"), [], mode)

    def test_trust_critical_change_never_goes_to_local_alone(self):
        self.change("scripts/governance/new-gate.sh", "#!/bin/sh\n")
        self.cfg({"gemini": {"mode": "quota"}, "codex": {"budget_rc": 3}, "local": {"mode": "ok"}})
        r = self.land(expect=1)
        line = self.stop_line(r)
        self.assertIn("needs codex or gemini", line)
        self.assertEqual(self.calls("local"), [])

    def test_local_has_a_small_diff_limit(self):
        self.cfg({"gemini": {"mode": "quota"}, "codex": {"budget_rc": 3}, "local": {"mode": "ok"}})
        self.env["AQ_LAND_LOCAL_MAX_DIFF"] = "10"
        r = self.land(expect=1)
        self.assertIn("over the small-diff limit", self.stop_line(r))
        self.assertEqual(self.calls("local"), [])


if __name__ == "__main__":
    unittest.main()
