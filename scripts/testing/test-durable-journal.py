#!/usr/bin/env python3
"""Unit test proving crash-safe idempotent replay for durable_step_journal.StepJournal."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "ai" / "lib"))

from durable_step_journal import StepJournal, latest_journal_summary  # noqa: E402


def test_crash_safe_idempotent_replay() -> None:
    with tempfile.TemporaryDirectory(prefix="durable-journal-test-") as tmp:
        jdir = Path(tmp)
        calls = {"fetch": 0, "transform": 0, "flaky": 0}

        def fetch(x: int) -> dict[str, int]:
            calls["fetch"] += 1
            return {"fetched": x * 10}

        def transform(val: int, bonus: int = 1) -> int:
            calls["transform"] += 1
            return val + bonus

        # Instance 1: run steps 1 and 2
        j1 = StepJournal("wf-replay-demo", journal_dir=jdir)
        r1 = j1.run_step("step-fetch", fetch, 4)
        r2 = j1.run_step("step-transform", transform, r1["fetched"], bonus=2)
        assert r1 == {"fetched": 40}, f"unexpected r1: {r1}"
        assert r2 == 42, f"unexpected r2: {r2}"
        assert calls == {"fetch": 1, "transform": 1, "flaky": 0}

        # Verify append-only JSONL record fields
        lines = j1.journal_path.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 2, f"expected 2 JSONL lines, got {len(lines)}"
        rec0 = json.loads(lines[0])
        for key in ("ts", "workflow_id", "step_id", "status", "duration_ms", "result"):
            assert key in rec0, f"missing field {key} in {rec0}"
        assert rec0["workflow_id"] == "wf-replay-demo"
        assert rec0["step_id"] == "step-fetch"
        assert rec0["status"] == "ok"

        # Simulate crash leaving a truncated trailing line in the JSONL file
        with j1.journal_path.open("a", encoding="utf-8") as fh:
            fh.write('{"ts":"2026-12-24T00:00:00Z","step_id":"partial-crash"')

        # Instance 2: replay same workflow — steps MUST NOT re-execute
        j2 = StepJournal("wf-replay-demo", journal_dir=jdir)
        r1_replay = j2.run_step("step-fetch", fetch, 999)
        r2_replay = j2.run_step("step-transform", transform, 999, bonus=999)
        assert r1_replay == {"fetched": 40}, f"cached r1 mismatch: {r1_replay}"
        assert r2_replay == 42, f"cached r2 mismatch: {r2_replay}"
        assert calls["fetch"] == 1, f"step-fetch re-executed: {calls['fetch']}"
        assert calls["transform"] == 1, f"step-transform re-executed: {calls['transform']}"

        # Step 3 fails first, then succeeds on retry
        def flaky(should_fail: bool) -> str:
            calls["flaky"] += 1
            if should_fail:
                raise RuntimeError("transient network error")
            return "recovered"

        try:
            j2.run_step("step-flaky", flaky, True)
            raise AssertionError("expected RuntimeError")
        except RuntimeError:
            pass

        s_fail = j2.summary()
        assert s_fail["workflow_id"] == "wf-replay-demo"
        assert s_fail["completed_steps"] == 2
        assert s_fail["failed_steps"] == 1
        assert s_fail["last_step"] == "step-flaky"
        assert s_fail["updated_at"]

        # Retry with a fresh instance -> failed step executes and recovers
        j3 = StepJournal("wf-replay-demo", journal_dir=jdir)
        r3 = j3.run_step("step-flaky", flaky, False)
        assert r3 == "recovered"
        assert calls["flaky"] == 2

        # Replay again -> now cached, does not re-execute
        assert j3.run_step("step-flaky", flaky, True) == "recovered"
        assert calls["flaky"] == 2

        s_ok = j3.summary()
        assert s_ok["completed_steps"] == 3, f"expected 3 completed, got {s_ok}"
        assert s_ok["failed_steps"] == 0, f"expected 0 failed, got {s_ok}"
        assert s_ok["last_step"] == "step-flaky"

        # latest_journal_summary helper
        latest = latest_journal_summary(journal_dir=jdir)
        assert latest is not None and latest["workflow_id"] == "wf-replay-demo"
        assert latest["completed_steps"] == 3

        # Path traversal sanitization stays inside journal_dir
        j_safe = StepJournal("../../etc/passwd", journal_dir=jdir)
        assert j_safe.journal_path.parent.resolve() == jdir.resolve()


if __name__ == "__main__":
    test_crash_safe_idempotent_replay()
    print("PASS: test-durable-journal.py (crash-safe idempotent replay verified)")
