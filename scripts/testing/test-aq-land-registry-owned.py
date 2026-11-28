#!/usr/bin/env python3
"""RegistryLanes and OwnedPaths tests of aq-land (split from test-aq-land.py)."""
import importlib.util
import pathlib
import json
import subprocess
import sys
import unittest

_spec = importlib.util.spec_from_file_location("test_aq_land", pathlib.Path(__file__).resolve().parent / "test-aq-land.py")
assert _spec is not None and _spec.loader is not None
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

Base = _mod.Base
TOOL = _mod.TOOL
sh = _mod.sh


class RegistryLanes(Base):
    """Claude review lanes (opus, sonnet) gated by the lane-eligibility registry and by author independence."""

    LIVE = "2999-01-01T00:00:00Z"

    def down(self, *lanes):
        self.cfg({lane: ({"budget_rc": 3} if lane == "codex" else {"mode": "quota"}) for lane in lanes})

    def claude_calls(self):
        return self.calls("claude")

    def cp(self):
        return json.loads(next((self.S / "state").glob("*/checkpoint.json")).read_text())

    def test_generic_claude_author_excludes_every_anthropic_lane(self):
        self.down("gemini", "codex")
        self.land("--lanes", "gemini,codex,opus,sonnet", expect=1)
        self.assertEqual(self.claude_calls(), [])
        detail = self.failure_events()[-1]["detail"]
        self.assertIn("opus: author's lane", detail)
        self.assertIn("sonnet: author's lane", detail)

    def test_specific_author_model_falls_back_to_the_other_claude_lane_and_flags_it(self):
        self.down("gemini", "codex")
        self.land("--author-lane", "sonnet", expect=0)
        calls = self.claude_calls()
        self.assertEqual(len(calls), 1)
        self.assertIn("--model-tier flagship_fallback", calls[0])  # opus, never the author's own sonnet
        body = self.pr_body()
        self.assertIn("same_vendor_fallback: true", body)
        self.assertIn("Reviewer-model: opus", body)
        self.assertIn("Reviewed-by: claude", body)
        rec = self.cp()["review"]
        self.assertEqual((rec["same_vendor_fallback"], rec["reviewer_model"]), (True, "opus"))

    def test_other_vendor_lane_is_tried_before_same_vendor(self):
        self.down("gemini")
        self.land("--author-lane", "sonnet", expect=0)
        self.assertEqual(self.claude_calls(), [])
        self.assertNotIn("same_vendor_fallback", self.pr_body())

    def test_same_vendor_fallback_switch_off_leaves_no_lane(self):
        self.down("gemini", "codex")
        self.env["AQ_LAND_SAME_VENDOR_FALLBACK"] = "0"
        self.land("--author-lane", "sonnet", "--lanes", "gemini,codex,opus,sonnet", expect=1)
        self.assertEqual(self.claude_calls(), [])
        self.assertIn("same-vendor fallback disabled", self.failure_events()[-1]["detail"])

    def test_claude_lane_is_other_vendor_for_a_non_anthropic_author(self):
        self.down("gemini", "codex")
        self.land("--author-lane", "codex", "--lanes", "gemini,opus", expect=0)
        self.assertEqual(len(self.claude_calls()), 1)
        self.assertNotIn("same_vendor_fallback", self.pr_body())

    def test_expired_or_missing_registry_grant_skips_the_lane_with_a_reason(self):
        self.down("gemini", "codex")
        for opus, sonnet, want in (("2020-01-01T00:00:00Z", self.LIVE, "opus: no live registry grant for reviewer (expired)"),
                                   (self.LIVE, None, "sonnet: no live registry grant for reviewer (not-listed)")):
            self.tearDown_state(); self.gh_state({})
            (self.S / "calls.log").unlink(missing_ok=True)
            self.registry({"gemini": self.LIVE, "codex": self.LIVE, "opus": opus, "sonnet": sonnet})
            self.land("--author-lane", "haiku", "--lanes", "gemini,codex,opus,sonnet", expect=0)
            self.assertIn(want, self.pr_body())
            self.assertEqual(len(self.claude_calls()), 1)  # only the lane that still has a grant ran

    def test_expired_codex_grant_skips_codex(self):
        self.registry({"gemini": self.LIVE, "codex": "2020-01-01T00:00:00Z"})
        self.down("gemini")
        self.land("--lanes", "gemini,codex,local", expect=0)
        self.assertEqual(self.calls("codex"), [])
        self.assertIn("codex: no live registry grant", self.pr_body())

    def test_unreadable_registry_keeps_only_the_original_three_lanes(self):
        self.down("gemini", "codex")
        self.env["AQ_LANE_ELIGIBILITY_REGISTRY"] = str(self.S / "missing.json")
        self.land("--author-lane", "haiku", "--lanes", "gemini,codex,opus,sonnet,local", expect=0)
        self.assertEqual(self.claude_calls(), [])
        self.assertIn("opus: lane-eligibility registry unreadable", self.pr_body())
        self.assertEqual(len(self.calls("local")), 1)  # the original three-lane behaviour is untouched

    def test_trust_critical_change_still_excludes_local_with_claude_lanes_present(self):
        self.change("scripts/governance/new-gate.sh", "#!/bin/sh\n")
        self.cfg({"gemini": {"mode": "quota"}, "codex": {"budget_rc": 3}, "claude": {"mode": "quota"}, "local": {"mode": "ok"}})
        self.land("--author-lane", "haiku", expect=1)
        self.assertIn("needs codex or gemini", self.failure_events()[-1]["detail"])
        self.assertEqual(self.calls("local"), [])
        self.assertEqual(len(self.claude_calls()), 2)  # opus and sonnet were tried, both unavailable

    def test_claude_budget_refusal_falls_through(self):
        self.cfg({"gemini": {"mode": "quota"}, "codex": {"budget_rc": 3}, "claude": {"budget_rc": 3}, "local": {"mode": "ok"}})
        self.land("--author-lane", "haiku", expect=0)
        self.assertIn("opus: budget refused (exit 3)", self.pr_body())
        self.assertEqual(len(self.calls("local")), 1)


class OwnedPaths(Base):
    def owned(self, *globs):
        p = self.S / "owned.txt"
        p.write_text("# slice scope\n" + "\n".join(globs) + "\n")
        return str(p)

    def refusals(self):
        p = self.S / "state" / "owned-path-refusals.jsonl"
        return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []

    def test_in_scope_change_passes_and_is_recorded_as_declared(self):
        self.land("--owned", self.owned("scripts/*.py"), expect=0)
        self.assertEqual(self.refusals(), [])

    def test_out_of_scope_stops_before_any_review_and_lists_files(self):
        self.change("config/other.json", "{}\n")
        r = self.land("--owned", self.owned("scripts/"), expect=1)
        line = self.stop_line(r)
        self.assertIn("outside the slice's owned paths", line)
        self.assertIn("config/other.json", line)
        self.assertNotIn("scripts/foo.py", line)
        self.assertEqual(self.calls("gemini"), [])
        rows = self.refusals()
        self.assertEqual([(x["branch"], x["files"]) for x in rows], [("feat/x", ["config/other.json"])])

    def test_declaration_file_in_the_branch_and_evidence_are_always_allowed(self):
        self.change(".agents/delegation/owned/feat_x.txt", "scripts/*.py\n")
        self.change("docs/harness-first/evidence/2026-11-18-x.md", "e\n")
        self.land(expect=0)

    def test_undeclared_warns_and_does_not_block(self):
        r = self.land(expect=0)
        self.assertIn("WARN no owned-path declaration", r.stdout + r.stderr)
        cp = json.loads(next((self.S / "state").glob("*/checkpoint.json")).read_text())
        self.assertEqual(cp["owned_paths"], "undeclared")

    def test_missing_owned_file_stops(self):
        r = self.land("--owned", str(self.S / "nope.txt"), expect=1)
        self.assertIn("--owned file not found", self.stop_line(r))

    def test_committed_rename_from_an_unowned_path_stops(self):
        self.g("checkout", "-q", "main")
        self.change("config/example.json", "{\"a\": 1, \"b\": 2, \"c\": 3}\n")
        self.g("push", "-q", "origin", "main")
        self.g("checkout", "-q", "feat/x")
        self.g("merge", "-q", "--no-edit", "main")
        self.g("mv", "config/example.json", "scripts/example.json")
        self.g("commit", "-qm", "move")
        r = self.land("--owned", self.owned("scripts/"), expect=1)
        self.assertIn("config/example.json", self.stop_line(r))

    def test_staged_rename_from_an_unowned_path_stops(self):
        self.g("checkout", "-q", "main")
        self.change("config/example.json", "{\"a\": 1, \"b\": 2, \"c\": 3}\n")
        self.g("push", "-q", "origin", "main")
        self.g("checkout", "-q", "feat/x")
        self.g("merge", "-q", "--no-edit", "main")
        self.g("mv", "config/example.json", "scripts/example.json")
        r = self.land("--owned", self.owned("scripts/"), expect=1)
        self.assertIn("config/example.json", self.stop_line(r))

    def test_relative_owned_path_resolves_against_the_callers_cwd(self):
        self.owned("scripts/*.py")
        args = [sys.executable, str(TOOL), "--worktree", str(self.wd), "--title", "t", "--body-file", str(self.S / "body.md"),
                "--owned", "owned.txt"]
        r = subprocess.run(args, capture_output=True, text=True, env=self.env, cwd=self.S, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_commit_added_during_review_outside_the_scope_stops_before_a_second_review_and_push(self):
        self.cfg({"gemini": {"mode": "ok", "side": "local_commit"}})  # adds extra.txt after the first review
        r = self.land("--owned", self.owned("scripts/"), expect=1)
        self.assertIn("extra.txt", self.stop_line(r))
        self.assertEqual(len(self.calls("gemini")), 1)
        self.assertEqual(self.published(), [])
        self.assertEqual(self.refusals()[-1]["files"], ["extra.txt"])

    def test_non_ascii_and_tab_filenames_match_their_real_paths(self):
        names = ["café ü.py", "a\tb.py"]
        for n in names:
            self.change("scripts/" + n, "x\n")
        self.land("--owned", self.owned("scripts/"), expect=0)
        self.tearDown_state()
        for n in names:
            self.change("config/" + n, "x\n")
        r = self.land("--owned", self.owned("scripts/"), expect=1)
        line = self.stop_line(r)
        self.assertIn("config/café ü.py", line)
        self.assertIn("config/a\tb.py", line)

    def test_merging_main_into_the_branch_does_not_count_mains_files(self):
        c2 = self.S / "c2"
        sh(self.S, "git", "clone", "-q", str(self.origin), str(c2))
        (c2 / "other.txt").write_text("o\n")
        sh(c2, "git", "add", ".")
        sh(c2, "git", "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qm", "main moves")
        sh(c2, "git", "push", "-q", "origin", "HEAD:main")
        self.g("fetch", "-q", "origin")
        self.g("merge", "-q", "--no-edit", "origin/main")
        self.land("--owned", self.owned("scripts/*.py"), expect=0)


if __name__ == "__main__":
    unittest.main()
