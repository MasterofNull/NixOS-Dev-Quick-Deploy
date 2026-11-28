#!/usr/bin/env python3
"""Dependency fast-lane upstream-evidence tests of aq-land (split from test-aq-land.py)."""
import importlib.util
import pathlib
import unittest

_spec = importlib.util.spec_from_file_location("test_aq_land", pathlib.Path(__file__).resolve().parent / "test-aq-land.py")
assert _spec is not None and _spec.loader is not None
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)


class DepFastLaneEvidence(_mod.DepFastLaneBase):
    def test_duplicated_reply_keeps_preamble_out_of_upstream_evidence(self):
        self.dep_branch()
        preamble = "Authority: Nix\n" + self.UNCHANGED_EVIDENCE.removeprefix("- ")
        incomplete = self.UPSTREAM_HEADING + self.UPSTREAM_FIELDS + "- Closure: unchanged\n"
        self.assert_upstream_review(preamble + incomplete + self.UNCHANGED_EVIDENCE, accepted=True)
        self.assert_upstream_review(preamble + incomplete, accepted=False)

    def test_closure_comparison_rejects_flag_operands(self):
        self.dep_branch()
        for comparison in (
            "diff -u /tmp/only-one",
            "diff -u -r /tmp/only-one",
            "git diff --stat --cached HEAD",
            "nix store diff-closures --help /nix/store/a",
            "nix-store --diff-closures -v /nix/store/a",
        ):
            with self.subTest(comparison=comparison):
                body = self.UPSTREAM_HEADING + self.UPSTREAM_FIELDS + "- Closure: unchanged\n"
                self.assert_upstream_review(body + f"- Closure evidence: {comparison}; no differences.\n", accepted=False)

    def test_closure_comparison_accepts_two_operands(self):
        self.dep_branch()
        for comparison in (
            "diff -u /tmp/a /tmp/b",
            "git diff --stat main HEAD",
            "nix store diff-closures /nix/store/a /nix/store/b",
        ):
            with self.subTest(comparison=comparison):
                body = self.UPSTREAM_HEADING + self.UPSTREAM_FIELDS + "- Closure: unchanged\n"
                self.assert_upstream_review(body + f"- Closure evidence: {comparison}; no differences.\n", accepted=True)

    def test_output_file_supplies_evidence_when_stdout_differs(self):
        self.dep_branch()
        complete = self.UPSTREAM_HEADING + self.UPSTREAM_FIELDS + "- Closure: unchanged\n" + self.UNCHANGED_EVIDENCE
        self.assert_upstream_review("Summary only.\n", accepted=False, stdout_body=complete)

    def test_last_upstream_section_includes_subheadings(self):
        self.dep_branch()
        incomplete = self.UPSTREAM_HEADING + self.UPSTREAM_FIELDS + "- Closure: unchanged\n"
        complete = (
            self.UPSTREAM_HEADING + "### pkg 1.0 -> 2.0\n" + self.UPSTREAM_FIELDS
            + "- Closure: unchanged\n" + self.UNCHANGED_EVIDENCE
        )
        self.assert_upstream_review(complete, accepted=True)
        self.assert_upstream_review(incomplete + complete, accepted=True)
        self.assert_upstream_review(complete + incomplete, accepted=False)

    def test_upstream_evidence_stops_at_heading_trailer_or_wrapper(self):
        self.dep_branch()
        incomplete = self.UPSTREAM_HEADING + self.UPSTREAM_FIELDS + "- Closure: unchanged\n"
        for boundary in ("## Findings", "Reviewed-by: Gemini", "[delegate-to-gemini] done", "Output file: review.log"):
            with self.subTest(boundary=boundary):
                self.assert_upstream_review(incomplete + boundary + "\n" + self.UNCHANGED_EVIDENCE, accepted=False)


if __name__ == "__main__":
    unittest.main()
