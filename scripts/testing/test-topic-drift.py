#!/usr/bin/env python3
"""Tests for Athena A2: rate-limited EWMA topic-drift memory nudge."""
from __future__ import annotations

import random
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
HC_ROOT = REPO_ROOT / "ai-stack" / "mcp-servers" / "hybrid-coordinator"
sys.path.insert(0, str(HC_ROOT))

from knowledge.topic_drift import (  # noqa: E402
    CONSTANT_MEMORY_NUDGE,
    TopicDriftConfig,
    TopicDriftTracker,
    install_vector_holder,
    offer_query_vector,
    reset_vector_holder,
)


class TestTopicDrift(unittest.TestCase):
    def test_j2_pivot_nudge_hint_vs_observe(self) -> None:
        topic_a = [1.0, 0.0, 0.0, 0.0]
        topic_b = [0.0, 1.0, 0.0, 0.0]
        counts: list[tuple[str, str]] = []

        # observe mode: counts would_nudge, returns None
        obs_cfg = TopicDriftConfig(mode="observe", threshold=0.47, jitter=0.0, cooldown_turns=8, max_nudges=4)
        obs = TopicDriftTracker(config=obs_cfg, rng=random.Random(1))
        for _ in range(9):
            self.assertIsNone(obs.commit_turn("sess-1", topic_a, count=lambda e, m: counts.append((e, m))))
        res_obs = obs.commit_turn("sess-1", topic_b, count=lambda e, m: counts.append((e, m)))
        self.assertIsNone(res_obs)
        self.assertIn(("would_nudge", "observe"), counts)

        # hint mode: returns constant memory_nudge after cooldown on pivot
        hint_cfg = TopicDriftConfig(mode="hint", threshold=0.47, jitter=0.0, cooldown_turns=8, max_nudges=4)
        hint = TopicDriftTracker(config=hint_cfg, rng=random.Random(1))
        for _ in range(8):
            self.assertIsNone(hint.commit_turn("sess-2", topic_a))
        nudge = hint.commit_turn("sess-2", topic_b)
        self.assertIsNotNone(nudge)
        assert nudge is not None
        self.assertEqual(nudge["message"], CONSTANT_MEMORY_NUDGE)
        self.assertEqual(nudge["nudge_index"], 1)
        self.assertGreater(nudge["velocity"], 0.47)

        # Immediate second pivot blocked by cooldown
        self.assertIsNone(hint.commit_turn("sess-2", topic_a))

    def test_max_nudges_and_invalid_inputs_noop(self) -> None:
        cfg = TopicDriftConfig(mode="hint", threshold=0.4, jitter=0.0, cooldown_turns=1, max_nudges=2)
        tracker = TopicDriftTracker(config=cfg, rng=random.Random(2))

        # Invalid session_id / zero vector / non-finite / dim mismatch
        self.assertIsNone(tracker.commit_turn("", [1.0, 0.0]))
        self.assertIsNone(tracker.commit_turn("bad session id!", [1.0, 0.0]))
        self.assertIsNone(tracker.commit_turn("valid-1", [0.0, 0.0]))
        self.assertIsNone(tracker.commit_turn("valid-1", [float("nan"), 1.0]))

        # Hit max_nudges=2
        vecs = [[1.0, 0.0], [0.0, 1.0], [-1.0, 0.0], [0.0, -1.0], [1.0, 0.0]]
        nudges = [tracker.commit_turn("valid-cap", v) for v in vecs]
        fired = [n for n in nudges if n is not None]
        self.assertLessEqual(len(fired), 2)

        # Dimension mismatch is a no-op
        self.assertIsNone(tracker.commit_turn("valid-cap", [1.0, 0.0, 0.0]))

    def test_contextvar_holder_first_vector_wins(self) -> None:
        tok, holder = install_vector_holder()
        try:
            offer_query_vector([1.0, 2.0])
            offer_query_vector([9.0, 9.0])
            self.assertEqual(holder, [[1.0, 2.0]])
        finally:
            reset_vector_holder(tok)


if __name__ == "__main__":
    unittest.main()
