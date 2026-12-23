#!/usr/bin/env python3
"""Unit tests for scripts/ai/lib/repl_compaction.py."""

import importlib.util
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
LIB_PATH = REPO_ROOT / "scripts" / "ai" / "lib" / "repl_compaction.py"

SPEC = importlib.util.spec_from_file_location("repl_compaction", LIB_PATH)
assert SPEC and SPEC.loader
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


class ReplCompactionTests(unittest.TestCase):
    def test_under_budget_is_noop(self):
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi there"},
        ]
        out, compacted, before, after = MOD.compact_messages(msgs, max_turns=25, max_tokens=50000)
        self.assertFalse(compacted)
        self.assertEqual(out, msgs)
        self.assertEqual(before, after)

    def test_over_turn_limit_preserves_system_and_uses_assistant_summary(self):
        msgs = [{"role": "system", "content": "[AUTO-COMPACT SUMMARY: genuine system prompt]"}]
        for i in range(30):
            msgs.append({"role": "user", "content": f"question {i}"})
            msgs.append({"role": "assistant", "content": f"answer {i}"})
        out, compacted, before, after = MOD.compact_messages(msgs, max_turns=25, max_tokens=50000, keep_recent=8)
        self.assertTrue(compacted)
        self.assertEqual(out[0], {"role": "system", "content": "[AUTO-COMPACT SUMMARY: genuine system prompt]"})
        self.assertEqual(out[1]["role"], "assistant")
        self.assertTrue(out[1]["content"].startswith("[AUTO-COMPACT SUMMARY:"))
        self.assertEqual(out[2]["role"], "user")
        self.assertEqual(len(out), 1 + 1 + 8)
        self.assertEqual(out[-1]["content"], "answer 29")
        self.assertLessEqual(after, before)

    def test_over_token_limit_keeps_turn_pairs_and_enforces_hard_ceiling(self):
        msgs = [{"role": "system", "content": "sys"}]
        for i in range(10):
            msgs.append({"role": "user", "content": f"u{i} " + ("x" * 4000)})
            msgs.append({"role": "assistant", "content": f"a{i} " + ("y" * 4000)})
        out, compacted, before, after = MOD.compact_messages(msgs, max_turns=25, max_tokens=3500, keep_recent=12)
        self.assertTrue(compacted)
        self.assertLess(after, before)
        self.assertLessEqual(after, 3500)
        non_summary = [m for m in out[1:] if not str(m.get("content", "")).startswith("[AUTO-COMPACT SUMMARY:")]
        self.assertEqual(non_summary[0]["role"], "user")

    def test_oversized_final_pair_still_enforces_budget(self):
        msgs = [
            {"role": "user", "content": "u " + ("x" * 120000)},
            {"role": "assistant", "content": "a " + ("y" * 120000)},
        ]
        out, compacted, before, after = MOD.compact_messages(msgs, max_turns=25, max_tokens=50000)
        self.assertTrue(compacted)
        self.assertGreater(before, 50000)
        self.assertLessEqual(after, 50000)
        self.assertIn("[truncated by auto-compact]", out[-1]["content"])

    def test_recompaction_replaces_old_summary(self):
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "assistant", "content": "[AUTO-COMPACT SUMMARY: evicted 4 earlier message(s) (~100 tokens)]"},
        ]
        for i in range(6):
            msgs.append({"role": "user", "content": f"q{i}"})
            msgs.append({"role": "assistant", "content": f"a{i}"})
        out, compacted, _, _ = MOD.compact_messages(msgs, max_turns=4, max_tokens=50000, keep_recent=4)
        self.assertTrue(compacted)
        summaries = [
            m for m in out if m.get("role") == "assistant" and str(m.get("content", "")).startswith("[AUTO-COMPACT SUMMARY:")
        ]
        self.assertEqual(len(summaries), 1)

    def test_exhausted_reservation_drops_history_cleanly(self):
        msgs = [{"role": "user", "content": "x" * 2000}]
        out, compacted, _, after = MOD.compact_messages(msgs, max_turns=25, max_tokens=50000, reserved_tokens=49999)
        self.assertTrue(compacted)
        self.assertEqual(out, [])
        self.assertEqual(after, 0)


if __name__ == "__main__":
    unittest.main()
