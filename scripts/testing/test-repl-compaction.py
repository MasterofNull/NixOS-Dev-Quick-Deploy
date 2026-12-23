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

    def test_over_turn_limit_preserves_system_and_summarizes(self):
        msgs = [{"role": "system", "content": "pin me"}]
        for i in range(30):
            msgs.append({"role": "user", "content": f"question {i}"})
            msgs.append({"role": "assistant", "content": f"answer {i}"})
        out, compacted, before, after = MOD.compact_messages(msgs, max_turns=25, max_tokens=50000, keep_recent=8)
        self.assertTrue(compacted)
        self.assertEqual(out[0], {"role": "system", "content": "pin me"})
        self.assertTrue(out[1]["content"].startswith("[AUTO-COMPACT SUMMARY:"))
        self.assertEqual(len(out), 1 + 1 + 8)
        self.assertEqual(out[-1]["content"], "answer 29")
        self.assertLessEqual(after, before)

    def test_over_token_limit_trims_recent_until_within_budget(self):
        msgs = [{"role": "system", "content": "sys"}]
        for i in range(10):
            msgs.append({"role": "user", "content": f"u{i} " + ("x" * 4000)})
            msgs.append({"role": "assistant", "content": f"a{i} " + ("y" * 4000)})
        out, compacted, before, after = MOD.compact_messages(msgs, max_turns=25, max_tokens=3000, keep_recent=12)
        self.assertTrue(compacted)
        self.assertLess(after, before)
        self.assertLessEqual(after, 3000)
        self.assertGreaterEqual(len(out), 4)

    def test_recompaction_replaces_old_summary(self):
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "system", "content": "[AUTO-COMPACT SUMMARY: evicted 4 earlier message(s) (~100 tokens)]"},
        ]
        for i in range(6):
            msgs.append({"role": "user", "content": f"q{i}"})
            msgs.append({"role": "assistant", "content": f"a{i}"})
        out, compacted, _, _ = MOD.compact_messages(msgs, max_turns=4, max_tokens=50000, keep_recent=4)
        self.assertTrue(compacted)
        summaries = [m for m in out if str(m.get("content", "")).startswith("[AUTO-COMPACT SUMMARY:")]
        self.assertEqual(len(summaries), 1)


if __name__ == "__main__":
    unittest.main()
