#!/usr/bin/env python3
"""Tests for agentic-routing plan (S1/S2/S3): core classification, fail-closed policy,
multi-review receipt validation, and LiteLLM Router work-class dispatch integration.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "ai" / "lib"))

import dispatch  # noqa: E402
import risk_tier as rt  # noqa: E402


class TestAgenticRoutingPlan(unittest.TestCase):
    def test_canon_and_review_gate_paths_classify_core(self) -> None:
        for path in [
            "CLAUDE.md",
            "AGENTS.md",
            ".agent/WORKFLOW-CANON.md",
            "canon/blocks/delivery-workflow.md",
            "scripts/ai/aq-review-receipt",
            "scripts/ai/aq-land",
            "scripts/ai/lib/risk_tier.py",
            "config/factory/risk-tier-policy.json",
        ]:
            res = rt.classify([path])
            self.assertEqual(res["tier"], "core", f"{path} must classify as core: {res}")
            self.assertEqual(res["policy"]["min_reviewers"], 2)
            self.assertTrue(res["policy"]["independent_reviewer_required"])

    def test_fail_closed_on_missing_or_corrupt_policy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "nope.json"
            with self.assertRaises(rt.PolicyError):
                rt.load_policy(missing, strict=True)

            corrupt = Path(tmp) / "corrupt.json"
            corrupt.write_text("{not-json", encoding="utf-8")
            with self.assertRaises(rt.PolicyError):
                rt.load_policy(corrupt, strict=True)

            incomplete = Path(tmp) / "incomplete.json"
            incomplete.write_text(json.dumps({"version": "1.0"}), encoding="utf-8")
            with self.assertRaises(rt.PolicyError):
                rt.load_policy(incomplete, strict=True)

    def test_empty_scope_fails_closed_for_work_class_record(self) -> None:
        with self.assertRaises(rt.PolicyError):
            rt.build_work_class_record([])

    def test_multi_review_receipts_enforcement(self) -> None:
        sha = "abc123def456"
        # Single valid receipt is insufficient for core (needs 2)
        res_one = rt.validate_multi_review_receipts(
            "core",
            [{"reviewer_lane": "codex", "reviewer_model": "gpt-5", "subject_sha": sha, "disposition": "PASS"}],
            author_lane="claude",
            subject_sha=sha,
        )
        self.assertFalse(res_one["ok"])
        self.assertEqual(res_one["valid_count"], 1)

        # Duplicate, stale, and author-conflicting receipts all rejected
        res_bad = rt.validate_multi_review_receipts(
            "core",
            [
                {"reviewer_lane": "codex", "reviewer_model": "gpt-5", "subject_sha": sha, "disposition": "PASS"},
                {"reviewer_lane": "codex", "reviewer_model": "gpt-5", "subject_sha": sha, "disposition": "PASS"},
                {"reviewer_lane": "gemini", "reviewer_model": "pro", "subject_sha": "stale-sha", "disposition": "PASS"},
                {"reviewer_lane": "claude", "reviewer_model": "sonnet", "subject_sha": sha, "disposition": "PASS"},
                {"reviewer_lane": "local", "reviewer_model": "qwen", "subject_sha": sha, "disposition": "REQUEST_CHANGES"},
            ],
            author_lane="claude",
            subject_sha=sha,
        )
        self.assertFalse(res_bad["ok"])
        self.assertEqual(res_bad["valid_count"], 1)
        self.assertTrue(any("duplicate" in e for e in res_bad["errors"]))
        self.assertTrue(any("stale" in e for e in res_bad["errors"]))
        self.assertTrue(any("author-conflicting" in e for e in res_bad["errors"]))
        self.assertTrue(any("non-passing" in e for e in res_bad["errors"]))

        # Two valid independent receipts satisfy core
        res_ok = rt.validate_multi_review_receipts(
            "core",
            [
                {"reviewer_lane": "codex", "reviewer_model": "gpt-5", "subject_sha": sha, "disposition": "PASS"},
                {"reviewer_lane": "gemini", "reviewer_model": "pro", "subject_sha": sha, "disposition": "PASS_WITH_FOLLOWUPS"},
            ],
            author_lane="claude",
            subject_sha=sha,
        )
        self.assertTrue(res_ok["ok"], res_ok)
        self.assertEqual(res_ok["valid_count"], 2)

    def test_dispatch_work_class_record_wires_litellm_and_coordinator(self) -> None:
        rec = dispatch.classify_work_class(
            ["CLAUDE.md"],
            role="implementer",
            complexity="trivial",
            check_reachable=False,
        )
        self.assertEqual(rec["risk"], "core")
        self.assertEqual(rec["complexity"], "trivial")
        self.assertEqual(rec["min_reviewers"], 2)
        self.assertEqual(rec["litellm_model_group"], "remote-review")
        self.assertTrue(rec["routing_endpoint"].startswith("http"))
        self.assertIsInstance(rec["available_coordinator_lanes"], list)


if __name__ == "__main__":
    unittest.main()
