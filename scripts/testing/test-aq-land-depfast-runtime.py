#!/usr/bin/env python3
"""Dependency fast-lane runtime, lane-order and normal-path tests of aq-land (split from test-aq-land.py)."""
import importlib.util
import pathlib
import unittest
import unittest.mock

_spec = importlib.util.spec_from_file_location("test_aq_land", pathlib.Path(__file__).resolve().parent / "test-aq-land.py")
assert _spec is not None and _spec.loader is not None
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

ROOT = _mod.ROOT
TOOL = _mod.TOOL


class DepFastLaneRuntime(_mod.DepFastLaneBase):
    def test_deployed_runtime_distinguishes_flags_and_names_from_negation(self):
        self.dep_branch()
        changed = self.UPSTREAM_HEADING + self.UPSTREAM_FIELDS + (
            "- Closure: changed\n"
            "- Closure evidence: nix store diff-closures /nix/store/old /nix/store/new; differences found.\n"
        )
        for runtime, accepted in (
            ("systemctl --no-pager is-active ai-hybrid-coordinator.service", True),
            ("nix build --no-write-lock-file .#runtime", True),
            ("systemctl --no-legend is-active ai-no-cache-not-ready.service", True),
            ("no deployed service was run", False),
            ("systemctl is-active pkg.service (no check performed)", False),
            ("not run", False),
        ):
            with self.subTest(runtime=runtime):
                self.assert_upstream_review(
                    changed + f"- Deployed runtime: {runtime}\n- Runtime result: passed\n",
                    accepted=accepted,
                )

    def test_empty_dependency_lanes_uses_default_remote_order(self):
        self.dep_branch()
        self.env["AQ_LAND_DEP_LANES"] = ""
        self.cfg({"gemini": {"mode": "cap"}, "codex": {"mode": "ok"}, "local": {"mode": "ok"}})
        self.land("--author-lane", "dependabot", expect=0)
        self.assertEqual(self.cp()["fast_lane"], "dependency-bump")
        self.assertEqual(len(self.calls("gemini")), 1)
        self.assertEqual(len(self.calls("codex")), 1)
        self.assertEqual(self.calls("local"), [])

    def test_dependency_lane_exhaustion_stops_without_local(self):
        self.dep_branch()
        self.env["AQ_LAND_DEP_LANES"] = ""
        self.cfg({"gemini": {"mode": "cap"}, "codex": {"mode": "cap"}, "local": {"mode": "ok"}})
        r = self.land("--author-lane", "dependabot", expect=1)
        self.assertIn("STOP review: no eligible independent lane", self.stop_line(r))
        self.assertEqual(self.cp()["fast_lane"], "dependency-bump")
        self.assertEqual(len(self.calls("gemini")), 1)
        self.assertEqual(len(self.calls("codex")), 1)
        self.assertEqual(self.calls("local"), [])

    def test_dependabot_manifest_only_uses_fast_lane(self):
        self.dep_branch()
        self.cfg({"gemini": {"mode": "ok"}, "codex": {"mode": "ok"}})
        r = self.land("--author-lane", "Dependabot", expect=0)
        self.assertIn("fast-lane: dependency-bump (pkg 1.0 -> 2.0)", r.stdout)
        self.assertEqual(self.cp()["fast_lane"], "dependency-bump")
        self.assertEqual(len(self.calls("gemini")), 1)
        self.assertEqual(self.calls("local"), [])
        self.assertIn("Upstream changes reviewed", (self.S / "prompt-gemini.txt").read_text())

    def test_fast_lane_malformed_pass_tries_next_lane(self):
        self.dep_branch()
        self.cfg({"gemini": {"mode": "missing_upstream_evidence"}, "codex": {"mode": "ok"}})
        self.land("--author-lane", "dependabot", expect=0)
        self.assertEqual(self.cp().get("rc_rounds", 0), 0)
        self.assertEqual(len(self.calls("codex")), 1)
        self.assertTrue(any(note.startswith("gemini: malformed PASS") for note in self.cp()["review"]["notes"]))


if __name__ == "__main__":
    unittest.main()
