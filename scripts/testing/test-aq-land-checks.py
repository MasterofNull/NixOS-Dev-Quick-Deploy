#!/usr/bin/env python3
"""Checks tests of aq-land (split from test-aq-land.py)."""
import importlib.util
import pathlib
import unittest

_spec = importlib.util.spec_from_file_location("test_aq_land", pathlib.Path(__file__).resolve().parent / "test-aq-land.py")
assert _spec is not None and _spec.loader is not None
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

Base = _mod.Base
RD_OK = _mod.RD_OK


class Checks(Base):
    def run_checks(self, rollups, required=("test",), jobs=None, expect=0, review=True, **extra):
        if review:
            rollups = [r if any(c.get("name") == "review-disposition" for c in r) or not r else r + [RD_OK] for r in rollups]
        self.gh_state({"rollups": rollups, "required": list(required) if required is not None else None, "jobs": jobs or {}, **extra})
        return self.land(expect=expect)

    def test_transient_network_error_is_retried_within_the_deadline(self):
        self.env["AQ_LAND_RETRY_S"] = "0.05"
        r = self.run_checks([[{"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}]],
                            flaky={"cmd": "pr view", "poll_only": True, "times": 3, "msg": "error connecting to api.github.com\nCheck your internet connection"})
        self.assertEqual(self.ghs()["merges"], 1)
        self.assertEqual(r.stdout.count("transient gh error"), 1)  # one line for the whole outage

    def test_transient_graphql_query_error_is_retried(self):
        self.env["AQ_LAND_RETRY_S"] = "0.05"
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        r = self.run_checks([[ok]], flaky={"cmd": "pr view", "times": 2,
                                         "msg": "GraphQL: Something went wrong while executing your query"})
        self.assertEqual(r.stdout.count("transient gh error"), 1)
        self.assertEqual(self.ghs()["merges"], 1)

    def test_persistent_network_failure_stops_at_the_deadline(self):
        self.env.update({"AQ_LAND_RETRY_S": "0.05", "AQ_LAND_CHECKS_TIMEOUT_S": "1"})
        r = self.run_checks([[]], flaky={"cmd": "pr view", "poll_only": True, "times": 100000, "msg": "error connecting to api.github.com"}, expect=1)
        self.assertIn("still failing", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())

    def test_non_transient_gh_error_stops_at_once(self):
        r = self.run_checks([[]], flaky={"cmd": "pr view", "poll_only": True, "times": 100000, "msg": "HTTP 404: Not Found"}, expect=1)
        self.assertIn("STOP gh: gh pr view failed: HTTP 404", self.stop_line(r))
        self.assertEqual(self.ghs()["n_flaky"], 1)

    def test_empty_rollup_and_unreadable_protection_never_merges(self):
        r = self.run_checks([[]], required=None, review=False, expect=1)
        self.assertIn("timed out waiting for: review-disposition", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())

    def test_other_checks_green_without_review_disposition_never_merges(self):
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        r = self.run_checks([[ok]], required=None, review=False, expect=1)
        self.assertIn("review-disposition", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())

    def test_stuck_in_progress_check_with_succeeded_job_counts_as_passed(self):
        stuck = {"name": "repo-structure-lint", "status": "IN_PROGRESS", "detailsUrl": "https://github.com/o/r/actions/runs/5/job/9"}
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        self.run_checks([[stuck, ok]], required=["test", "repo-structure-lint"], jobs={"9": {"status": "completed", "conclusion": "success"}})
        self.assertEqual(self.ghs()["merges"], 1)

    def test_unfinished_job_is_never_treated_as_passed(self):
        stuck = {"name": "lint", "status": "IN_PROGRESS", "detailsUrl": "https://x/actions/runs/5/job/9"}
        r = self.run_checks([[stuck]], required=["lint"], jobs={"9": {"status": "in_progress", "conclusion": None}}, expect=1)
        self.assertIn("timed out waiting for: lint", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())

    def test_failed_job_behind_a_stuck_check_fails(self):
        stuck = {"name": "lint", "status": "IN_PROGRESS", "detailsUrl": "https://x/actions/runs/5/job/9"}
        r = self.run_checks([[stuck]], required=["lint"], jobs={"9": {"status": "completed", "conclusion": "failure"}}, expect=1)
        self.assertIn("failed: lint", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())

    def test_waits_for_pending_then_merges(self):
        pend = {"name": "test", "status": "IN_PROGRESS", "detailsUrl": "https://x/nojob"}
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        self.run_checks([[pend], [pend], [ok]])
        self.assertEqual(self.ghs()["merges"], 1)

    def test_success_duplicate_cannot_mask_a_pending_check(self):
        self.env["AQ_LAND_CHECKS_TIMEOUT_S"] = "1"
        pending = {"name": "test", "status": "IN_PROGRESS", "detailsUrl": "https://x/actions/runs/45"}
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS", "detailsUrl": "https://x/actions/runs/46"}
        r = self.run_checks([[pending, ok]], expect=1)
        self.assertIn("timed out waiting for: test", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())
        event, = self.failure_events()
        self.assertEqual((event["stage"], event["kind"], event["pr"]), ("checks", "ci_checks_timeout", 77))
        self.assertEqual(event["detail"], "timed out waiting for: test")
        self.assertEqual(event["checks"], [{"name": "test", "run_id": "45", "status": "pending"}])

    def test_success_duplicate_cannot_mask_a_failed_check(self):
        bad = {"name": "test", "status": "COMPLETED", "conclusion": "FAILURE", "detailsUrl": "https://x/actions/runs/47"}
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS", "detailsUrl": "https://x/actions/runs/48"}
        r = self.run_checks([[bad, ok]], expect=1)
        self.assertIn("failed: test", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())
        event, = self.failure_events()
        self.assertEqual((event["stage"], event["kind"], event["pr"]), ("checks", "ci_checks_failed", 77))
        self.assertEqual(event["detail"], "failed: test")
        self.assertEqual(event["checks"], [{"name": "test", "run_id": "47", "status": "fail"}])

    def test_failed_and_missing_required_checks_block_the_merge(self):
        bad = {"name": "test", "status": "COMPLETED", "conclusion": "FAILURE"}
        r = self.run_checks([[bad]], expect=1)
        self.assertIn("failed: test", self.stop_line(r))
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        self.tearDown_state()
        r = self.run_checks([[ok]], required=["test", "never-reported"], expect=1)
        self.assertIn("never-reported", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())

    def test_optional_check_may_fail_but_a_required_one_may_not(self):
        ok = {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}
        flaky = {"name": "flaky", "status": "COMPLETED", "conclusion": "FAILURE"}
        self.gh_state({"rollups": [[ok, flaky, RD_OK]], "required": ["test"]})
        self.land("--optional-check", "flaky", expect=0)

    def test_head_that_is_not_the_one_landed_never_reuses_a_green(self):
        r = self.run_checks([[{"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}]], check_head_override="e" * 40, expect=1)
        self.assertIn("refusing to reuse checks for another head", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())

    def test_review_disposition_failure_is_rerun_after_the_receipt_exists(self):
        bad = {"name": "review-disposition", "status": "COMPLETED", "conclusion": "FAILURE", "detailsUrl": "https://x/actions/runs/12/job/3"}
        ok = {"name": "review-disposition", "status": "COMPLETED", "conclusion": "SUCCESS"}
        self.run_checks([[bad], [ok]], required=["review-disposition"])
        self.assertEqual(self.ghs()["reruns"], ["12"])
        self.assertEqual(self.ghs()["merges"], 1)


if __name__ == "__main__":
    unittest.main()
