#!/usr/bin/env python3
"""Dependency fast-lane normal-review-path tests of aq-land (split from test-aq-land.py)."""
import importlib.util
import pathlib
import json
import subprocess
import sys
import unittest
import unittest.mock

_spec = importlib.util.spec_from_file_location("test_aq_land", pathlib.Path(__file__).resolve().parent / "test-aq-land.py")
assert _spec is not None and _spec.loader is not None
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

ROOT = _mod.ROOT
TOOL = _mod.TOOL


class DepFastLaneNormalPath(_mod.DepFastLaneBase):
    def test_multi_package_diff_uses_normal_review_path(self):
        self.dep_branch()
        self.change("requirements.txt", "pkg>=2.0\nother>=2.0\n")
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
        r = self.land("--author-lane", "dependabot", expect=0)
        self.assertIn("fast-lane: ambiguous or unsupported dependency diff, normal review path", r.stdout)
        self.assertEqual(self.cp().get("fast_lane", ""), "")
        self.assertNotIn("Upstream changes reviewed", (self.S / "prompt-gemini.txt").read_text())

    def test_header_like_lines_in_hunk_use_normal_review_path(self):
        self.g("checkout", "-q", "main")
        self.change("requirements.txt", "pkg>=1.0\n-- extra\n")
        self.g("push", "-q", "origin", "main")
        self.g("checkout", "-q", "feat/x")
        for updated in ("pkg>=2.0\n", "pkg>=2.0\n++ extra\n-- extra\n"):
            with self.subTest(requirements=updated):
                self.tearDown_state()
                self.gh_state({})
                self.g("reset", "-q", "--hard", "origin/main")
                self.change("requirements.txt", updated)
                self.cfg({"gemini": {"mode": "ok"}})
                r = self.land("--author-lane", "dependabot", expect=0)
                self.assertIn("fast-lane: ambiguous or unsupported dependency diff, normal review path", r.stdout)
                self.assertEqual(self.cp()["fast_lane"], "")

    def test_evidence_package_and_range_must_match_actual_diff(self):
        self.dep_branch()
        self.cfg({"gemini": {"mode": "wrong_package_range"}, "codex": {"mode": "ok"}})
        self.land("--author-lane", "dependabot", expect=0)
        self.assertEqual(len(self.calls("codex")), 1)

    def test_criteria_file_help_is_additive(self):
        r = subprocess.run([sys.executable, str(TOOL), "--help"], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("added to dependency-bump criteria", r.stdout)

    def test_fast_lane_accepts_explicit_unchanged_closure_evidence(self):
        self.dep_branch()
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
        self.land("--author-lane", "dependabot", expect=0)
        self.assertEqual(len(self.calls("gemini")), 1)
        self.assertEqual(self.calls("codex"), [])

    def test_fast_lane_accepts_changed_closure_reported_with_successful_comparison(self):
        self.dep_branch()
        self.cfg({"gemini": {"mode": "changed_exit_zero"}, "codex": {"mode": "ok"}})
        self.land("--author-lane", "dependabot", expect=0)
        self.assertEqual(self.calls("codex"), [])

    def test_unsupported_version_constraint_uses_normal_review_path(self):
        for requirement in ("pkg==2.0", "pkg>=2.0,<3"):
            with self.subTest(requirement=requirement):
                self.tearDown_state()
                self.gh_state({})
                self.dep_branch()
                self.change("requirements.txt", requirement + "\n")
                self.cfg({"gemini": {"mode": "ok"}})
                self.land("--author-lane", "dependabot", expect=0)
                self.assertEqual(self.cp()["fast_lane"], "")

    def test_non_manifest_file_means_normal_path(self):
        self.dep_branch()
        self.change("scripts/foo2.py", "print(2)\n")
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
        r = self.land("--author-lane", "dependabot", expect=0)
        self.assertNotIn("fast-lane", r.stdout)
        self.assertEqual(self.cp().get("fast_lane", ""), "")
        self.assertNotIn("Upstream changes reviewed", (self.S / "prompt-gemini.txt").read_text())

    def test_default_criteria_reach_every_reviewer_prompt(self):
        self.dep_branch()
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
        self.land("--author-lane", "claude", expect=0)
        text = (self.S / "prompt-gemini.txt").read_text()
        self.assertIn("Fails-without-the-fix", text)
        self.assertIn("Claims cite measurements", text)
        self.assertNotIn("Upstream changes reviewed", text)

    def test_missing_default_criteria_file_warns_and_falls_back(self):
        # a copy of the tool in a tree without config/review-criteria/default.md (ROOT is derived from the tool's location)
        tree = self.S / "tool-tree"
        (tree / "scripts" / "ai").mkdir(parents=True)
        (tree / "scripts" / "ai" / "lib").symlink_to(ROOT / "scripts/ai/lib")
        (tree / "scripts" / "governance").symlink_to(ROOT / "scripts/governance")
        copy = tree / "scripts" / "ai" / "aq-land"
        copy.write_text(TOOL.read_text())
        self.dep_branch()
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
        with unittest.mock.patch.object(_mod, "TOOL", copy):
            r = self.land("--author-lane", "claude", expect=0)
        self.assertIn("WARN default review criteria unreadable", r.stdout)
        text = (self.S / "prompt-gemini.txt").read_text()
        self.assertIn("Check correctness, tests, and security of the change.", text)
        self.assertNotIn("Fails-without-the-fix", text)

    def test_non_dependabot_author_is_not_fast_laned(self):
        self.dep_branch()
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
        r = self.land("--author-lane", "claude", expect=0)
        self.assertNotIn("fast-lane", r.stdout)
        self.assertEqual(self.cp().get("fast_lane", ""), "")

    def test_explicit_lanes_win_and_custom_criteria_retains_dependency_baseline(self):
        self.dep_branch()
        crit = self.S / "crit.md"
        crit.write_text("MY CRITERIA\n")
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}, "local": {"mode": "ok"}})
        r = self.land("--author-lane", "dependabot", "--lanes", "local", "--criteria-file", str(crit), expect=0)
        self.assertIn("fast-lane: dependency-bump", r.stdout)
        self.assertEqual(self.calls("gemini"), [])
        self.assertEqual(len(self.calls("local")), 1)
        text = (self.S / "prompt-local.txt").read_text()
        self.assertIn("MY CRITERIA", text)
        self.assertIn("Upstream changes reviewed", text)

    def test_staged_non_manifest_change_committed_before_review_means_normal_path(self):
        self.dep_branch()
        self.change("scripts/foo3.py", "print(3)\n", commit=False)
        msg = self.S / "msg.txt"
        msg.write_text("feat: x\n")
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
        r = self.land("--author-lane", "dependabot", "--commit-msg-file", str(msg), expect=0)
        self.assertNotIn("fast-lane: dependency-bump", r.stdout)
        self.assertEqual(self.cp()["fast_lane"], "")
        self.assertNotIn("Upstream changes reviewed", (self.S / "prompt-gemini.txt").read_text())

    def test_malformed_policy_globs_use_the_normal_path(self):
        for bad in (None, "*", ["*"], [""]):
            with self.subTest(globs=bad):
                self.tearDown_state(); self.gh_state({})
                pol = self.S / "policy.json"
                pol.write_text(json.dumps({"dependabot_manifest_exemption": {"author": "dependabot[bot]", "manifest_globs": bad}}))
                self.env["AQ_LAND_POLICY_FILE"] = str(pol)
                self.dep_branch()
                self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
                r = self.land("--author-lane", "dependabot", expect=0)
                self.assertIn("fast-lane: policy invalid, normal review path", r.stdout)
                self.assertEqual(self.cp()["fast_lane"], "")


if __name__ == "__main__":
    unittest.main()
