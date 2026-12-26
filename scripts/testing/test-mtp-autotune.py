#!/usr/bin/env python3
"""Unit tests for scripts/ai/aq-mtp-autotune."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "ai" / "aq-mtp-autotune"


def _load_autotune_module():
    loader = importlib.machinery.SourceFileLoader("aq_mtp_autotune", str(SCRIPT_PATH))
    spec = importlib.util.spec_from_loader("aq_mtp_autotune", loader)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestMtpAutotune(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load_autotune_module()

    def test_high_mtp_acceptance_steps_up_draft_n_max(self) -> None:
        rec = self.mod.evaluate_policy(
            mtp_acceptance=0.99,
            current_draft_n_max=2,
            current_kv_cache_type="q8_0",
            context_size=8192,
            mem_available_gib=12.0,
            decode_tok_s=4.0,
        )
        self.assertEqual(rec["mtp"]["action"], "step_up")
        self.assertEqual(rec["mtp"]["recommended_draft_n_max"], 3)
        self.assertEqual(
            rec["mtp"]["nix_option"],
            "mySystem.aiStack.llamaCpp.specDraftNMax = 3;",
        )
        self.assertGreater(rec["mtp"]["expected_decode_gain_pct"], 0.0)
        self.assertGreater(rec["mtp"]["projected_decode_tok_s"], 4.0)
        self.assertTrue(rec["changes_recommended"])

    def test_low_mtp_acceptance_steps_down_draft_n_max(self) -> None:
        rec = self.mod.evaluate_policy(
            mtp_acceptance=0.50,
            current_draft_n_max=3,
            current_kv_cache_type="q8_0",
            context_size=8192,
            mem_available_gib=12.0,
            decode_tok_s=3.2,
        )
        self.assertEqual(rec["mtp"]["action"], "step_down")
        self.assertEqual(rec["mtp"]["recommended_draft_n_max"], 2)
        self.assertEqual(
            rec["mtp"]["nix_option"],
            "mySystem.aiStack.llamaCpp.specDraftNMax = 2;",
        )
        self.assertTrue(rec["changes_recommended"])

    def test_tight_ram_recommends_q4_0_kv_cache(self) -> None:
        rec = self.mod.evaluate_policy(
            mtp_acceptance=0.80,
            current_draft_n_max=2,
            current_kv_cache_type="q8_0",
            context_size=8192,
            mem_available_gib=4.5,
        )
        self.assertEqual(rec["kv_cache"]["action"], "downshift")
        self.assertEqual(rec["kv_cache"]["recommended_kv_cache_type"], "q4_0")
        self.assertEqual(
            rec["kv_cache"]["nix_option"],
            'mySystem.aiStack.llamaCpp.kvCacheType = "q4_0";',
        )
        self.assertTrue(rec["changes_recommended"])

    def test_large_context_recommends_q4_0_kv_cache(self) -> None:
        rec = self.mod.evaluate_policy(
            mtp_acceptance=0.80,
            current_draft_n_max=2,
            current_kv_cache_type="q8_0",
            context_size=16384,
            mem_available_gib=14.0,
        )
        self.assertEqual(rec["kv_cache"]["recommended_kv_cache_type"], "q4_0")

    def test_prometheus_metrics_parsing(self) -> None:
        sample = """
# HELP llamacpp:spec_decode_num_draft_tokens_total Total draft tokens
# TYPE llamacpp:spec_decode_num_draft_tokens_total counter
llamacpp:spec_decode_num_draft_tokens_total 1000
llamacpp:spec_decode_num_accepted_tokens_total 920
llamacpp:spec_decode_num_drafts_total 500
llamacpp:spec_decode_num_accepted_tokens_per_pos_total{position="0"} 480
llamacpp:spec_decode_num_accepted_tokens_per_pos_total{position="1"} 440
llamacpp:tokens_predicted_total 1500
llamacpp:tokens_predicted_seconds_total 300.0
llamacpp:prompt_tokens_total 2000
llamacpp:prompt_seconds_total 100.0
"""
        parsed = self.mod.parse_prometheus_metrics(sample)
        self.assertAlmostEqual(parsed["mtp_acceptance"], 0.92, places=4)
        self.assertAlmostEqual(parsed["decode_tok_s"], 5.0, places=3)
        self.assertAlmostEqual(parsed["prompt_tok_s"], 20.0, places=3)
        self.assertEqual(parsed["per_position_accepted"], {"0": 480.0, "1": 440.0})

    def test_dry_run_json_cli_output(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "--dry-run", "--json"],
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(proc.stdout)
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["slot"], "local-flagship")
        self.assertIn("recommendation", data)
        self.assertIn("mtp", data["recommendation"])
        self.assertIn("kv_cache", data["recommendation"])
        self.assertIn("nix_snippets", data["recommendation"])
        self.assertEqual(data["recommendation"]["mtp"]["action"], "observe")


if __name__ == "__main__":
    unittest.main()
