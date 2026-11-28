#!/usr/bin/env python3
"""MergeFreshness tests of aq-land (split from test-aq-land.py)."""
import importlib.util
import pathlib
import json
import subprocess
import unittest

_spec = importlib.util.spec_from_file_location("test_aq_land", pathlib.Path(__file__).resolve().parent / "test-aq-land.py")
assert _spec is not None and _spec.loader is not None
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

Base = _mod.Base
RD_OK = _mod.RD_OK


class MergeFreshness(Base):
    """G0: a PR whose CI ran on an older main is updated and re-checked, never merged on stale results."""
    OK = [{"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}, RD_OK]
    MERGE_IN_PROGRESS = "GraphQL: Merge already in progress (mergePullRequest)"

    def jsonl(self):
        p = self.S / "deleg/outputs/aq-land/merge-freshness.jsonl"
        return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []

    def test_up_to_date_pr_merges_without_update(self):
        self.gh_state({})
        self.land(expect=0)
        st = self.ghs()
        self.assertEqual((st["merges"], st.get("updates", 0)), (1, 0))
        row = self.jsonl()[0]
        self.assertEqual((row["pr"], row["was_behind"], row["updates"], row["extra_ci_wait_s"], row["merged"]), (77, False, 0, 0, True))

    def test_merge_in_progress_completes_on_expected_head(self):
        self.gh_state({"merge_error": self.MERGE_IN_PROGRESS, "post_merge_views": [{"state": "OPEN"}, {"state": "MERGED"}]})
        result = self.land(expect=0)
        self.assertIn("merge already in progress; waiting for merge completion", result.stdout)
        state = self.ghs()
        self.assertEqual(state["merges"], 1)
        self.assertEqual(state["post_merge_views"], [])
        self.assertIs(self.jsonl()[0]["merged"], True)
        checkpoint = next((self.S / "state").glob("*/checkpoint.json"))
        self.assertIsNone(json.loads(checkpoint.read_text())["expected_checks"])
        receipts = (self.S / "deleg" / "outcome-receipts.jsonl").read_text().splitlines()
        self.assertEqual([json.loads(line)["pr"] for line in receipts], [77])

    def test_merge_in_progress_stops_if_head_changes(self):
        self.gh_state({"merge_error": self.MERGE_IN_PROGRESS, "post_merge_views": [{"state": "MERGED", "headRefOid": "e" * 40}]})
        result = self.land(expect=1)
        self.assertIn("STOP merge: PR #77 head changed", self.stop_line(result))
        self.assertFalse((self.S / "deleg" / "outcome-receipts.jsonl").exists())

    def test_merge_in_progress_stops_on_timeout_or_closure(self):
        self.env["AQ_LAND_MERGE_POLL_TIMEOUT_S"] = "0"
        for state, message in (("OPEN", "is still OPEN after merge-in-progress"), ("CLOSED", "is CLOSED after merge-in-progress")):
            with self.subTest(state=state):
                self.tearDown_state()
                self.gh_state({"merge_error": self.MERGE_IN_PROGRESS, "post_merge_views": [{"state": state}]})
                result = self.land(expect=1)
                self.assertIn(f"STOP merge: PR #77 {message}", self.stop_line(result))
                self.assertFalse((self.S / "deleg" / "outcome-receipts.jsonl").exists())

    def test_non_race_merge_error_stops_without_polling(self):
        views = [{"state": "MERGED"}]
        self.gh_state({"merge_error": "Pull Request is not mergeable", "post_merge_views": views})
        result = self.land(expect=1)
        self.assertIn("STOP gh: gh pr merge failed: Pull Request is not mergeable", self.stop_line(result))
        self.assertEqual(self.ghs()["post_merge_views"], views)

    def test_behind_pr_is_updated_rechecked_then_merged(self):
        self.gh_state({"main_moves_at_wait": True, "after_update_rollups": [[{"name": "test", "status": "IN_PROGRESS", "detailsUrl": "https://x/nojob"}, RD_OK], self.OK]})
        r = self.land(expect=0)
        st = self.ghs()
        self.assertEqual((st["updates"], st["merges"]), (1, 1))
        self.assertIn("is behind origin/main; updating", r.stdout)
        calls = st["calls"]
        self.assertLess(calls.index("pr update-branch 77"), len(calls) - 1 - calls[::-1].index("pr merge 77"))
        row = self.jsonl()[0]
        self.assertEqual((row["was_behind"], row["updates"], row["merged"]), (True, 1, True))
        self.assertGreater(row["extra_ci_wait_s"], 0)

    def test_resumed_settled_path_also_updates_when_behind(self):
        self.gh_state({"required": ["never-reported"]})
        self.land(expect=1)  # PR pushed, reviewed, receipted; stops at checks
        g = self.ghs()
        g.update({"required": ["test"], "main_moves_at_wait": True, "after_update_rollups": [self.OK]})
        (self.S / "gh.json").write_text(json.dumps(g))
        r = self.land(expect=0)
        self.assertIn("resuming PR #77", r.stdout)
        st = self.ghs()
        self.assertEqual((st["updates"], st["merges"], st["creates"]), (1, 1, 1))
        self.assertEqual(len(self.calls("gemini")), 1)  # the update kept the review; no second one

    def test_update_bound_exhausted_stops_without_merging(self):
        self.gh_state({"main_moves_at_wait": True, "keep_moving": True, "after_update_rollups": [self.OK]})
        r = self.land("--max-updates", "1", expect=1)
        self.assertIn("still behind origin/main after 1 update(s)", self.stop_line(r))
        st = self.ghs()
        self.assertEqual(st["updates"], 1)
        self.assertNotIn("merges", st)
        row = self.jsonl()[0]
        self.assertEqual((row["was_behind"], row["merged"]), (True, False))

    def test_main_advancing_after_the_check_is_caught_by_the_final_recheck(self):
        self.gh_state({"move_after_state_view": 1, "after_update_rollups": [self.OK]})
        self.land(expect=0)
        st = self.ghs()
        self.assertEqual((st["updates"], st["merges"]), (1, 1))

    def test_non_strict_protection_is_flagged_and_logged(self):
        self.gh_state({})
        r = self.land(expect=0)
        self.assertIn("main protection is not strict", r.stdout)
        self.assertIs(self.jsonl()[0]["strict"], False)

    def test_strict_protection_has_no_warning(self):
        self.gh_state({"strict": True})
        r = self.land(expect=0)
        self.assertNotIn("not strict", r.stdout)
        self.assertIs(self.jsonl()[0]["strict"], True)

    def test_resume_adopts_a_github_update_instead_of_a_second_merge(self):
        self.gh_state({"required": ["never-reported"]})
        self.land(expect=1)  # PR pushed, reviewed, receipted; stops at checks
        c = self.S / "c9"
        gi = ["git", "-C", str(c), "-c", "user.name=x", "-c", "user.email=x@x"]
        subprocess.run(["git", "clone", "-q", str(self.S / "origin.git"), str(c)], check=True)
        (c / "m.txt").write_text("m\n")
        subprocess.run([*gi, "add", "."], check=True)
        subprocess.run([*gi, "commit", "-qm", "main moves"], check=True)
        subprocess.run([*gi, "push", "-q", "origin", "HEAD:main"], check=True)
        subprocess.run([*gi, "checkout", "-q", "-b", "pr", "origin/" + self.g("rev-parse", "--abbrev-ref", "HEAD")], check=True)
        subprocess.run([*gi, "merge", "-q", "--no-ff", "-m", "Merge main", "origin/main"], check=True)
        subprocess.run([*gi, "push", "-q", "origin", "HEAD:" + self.g("rev-parse", "--abbrev-ref", "HEAD")], check=True)  # what GitHub update-branch did
        g = self.ghs()
        g.update({"required": ["test"]})
        (self.S / "gh.json").write_text(json.dumps(g))
        r = self.land(expect=0)
        self.assertIn("adopted the PR branch update", r.stdout)
        st = self.ghs()
        self.assertEqual((st.get("updates", 0), st["merges"]), (0, 1))
        self.assertEqual(len(self.calls("gemini")), 1)
        merges = self.g("rev-list", "--merges", "--count", "origin/main..HEAD")
        self.assertEqual(merges, "1")

    def test_after_an_update_the_ordinary_checks_must_reappear(self):
        self.env["AQ_LAND_CHECKS_TIMEOUT_S"] = "4"
        # protection requires ONLY review-disposition: the wait for "test" can come solely from the carry-forward
        self.gh_state({"required": ["review-disposition"], "main_moves_at_wait": True, "after_update_rollups": [[RD_OK]]})
        r = self.land(expect=1)
        self.assertIn("timed out waiting for: test", self.stop_line(r))
        self.assertNotIn("merges", self.ghs())

    def test_carried_checks_survive_an_interrupted_run(self):
        self.env["AQ_LAND_CHECKS_TIMEOUT_S"] = "3"
        self.gh_state({"required": ["review-disposition"], "main_moves_at_wait": True, "after_update_rollups": [[RD_OK]]})
        self.land(expect=1)  # updated, then stopped waiting for the ordinary check
        cp = json.loads(next(self.S.glob("**/checkpoint.json")).read_text())
        self.assertEqual(cp["expected_checks"]["names"], ["test"])
        g = self.ghs()
        g.update({"rollups": [[RD_OK], [RD_OK], self.OK]})  # a rerun's first polls still lack "test"
        (self.S / "gh.json").write_text(json.dumps(g))
        self.land(expect=0)
        st = self.ghs()
        self.assertEqual(st["merges"], 1)
        self.assertEqual(st["rollups"], [self.OK])  # the rerun polled past both review-only rollups instead of merging on the first
        cp = json.loads(next(self.S.glob("**/checkpoint.json")).read_text())
        self.assertIsNone(cp.get("expected_checks"))


if __name__ == "__main__":
    unittest.main()
