#!/usr/bin/env python3
"""Dependency fast-lane malformed-evidence fallthrough (18 modes, one full landing each) of aq-land (split from test-aq-land.py)."""
import importlib.util
import pathlib
import unittest

_spec = importlib.util.spec_from_file_location("test_aq_land", pathlib.Path(__file__).resolve().parent / "test-aq-land.py")
assert _spec is not None and _spec.loader is not None
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)


class DepFastLaneMalformed(_mod.DepFastLaneBase):
    def test_fast_lane_malformed_dependency_evidence_tries_next_lane(self):
        for mode in ("missing_package", "negated_runtime", "no_deployed_runtime", "placeholder_authority",
                     "negated_authority", "placeholder_closure", "negated_closure", "missing_old",
                     "multi_package", "failed_active", "unhealthy_active", "changed_without_operands",
                     "changed_no_differences", "unchanged_explicitly_changed", "arbitrary_closure",
                     "changed_operand_only", "unchanged_operand_only", "timed_out_active"):
            with self.subTest(mode=mode):
                self.tearDown_state(); self.gh_state({})
                self.dep_branch()
                self.cfg({"gemini": {"mode": mode}, "codex": {"mode": "ok"}})
                self.land("--author-lane", "dependabot", expect=0)
                self.assertEqual(len(self.calls("codex")), 1)


if __name__ == "__main__":
    unittest.main()
