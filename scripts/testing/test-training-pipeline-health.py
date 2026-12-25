#!/usr/bin/env python3
"""Focused unit tests for Training Pipeline health, trajectory ingest, slot retry, and teacher fallback.

Covers:
  1. GET /api/training/health (get_training_health) nested ragas_metrics parsing + thresholds.
  2. TrainingIngestor._ingest_trajectories() ShareGPT + flat JSONL ingestion, poison guard, dedup.
  3. aq-local-training-loop _wait_for_slot_free() retry behavior and Rule 18 teacher fallback.

Run: AI_STRICT_ENV=false python3 scripts/testing/test-training-pipeline-health.py
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dashboard" / "backend"))
sys.path.insert(0, str(ROOT / "ai-stack" / "local-agents"))


def _load_script(name: str):
    path = ROOT / "scripts" / "ai" / name
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class TestTrainingPipelineHealth(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.aistack = importlib.import_module("api.routes.aistack")
        cls.training_ingest = importlib.import_module("training_ingest")
        cls.training_loop = _load_script("aq-local-training-loop")

    def _call_training_health(self, eval_trend_payload: dict) -> dict:
        async def _fake_fetch(_url: str, fallback=None, **_kwargs):
            return eval_trend_payload

        with tempfile.TemporaryDirectory() as tmpdir:
            fake_ds = Path(tmpdir) / "absent-dataset.jsonl"
            with (
                mock.patch.object(self.aistack, "_FINETUNE_DATASET_PATH", fake_ds),
                mock.patch.object(self.aistack, "fetch_with_fallback", side_effect=_fake_fetch),
            ):
                return asyncio.run(self.aistack.get_training_health())

    def test_nested_ragas_metrics_healthy(self) -> None:
        payload = {
            "ragas_metrics": {
                "sample_count": 100,
                "faithfulness_sample_count": 82,
                "faithfulness_avg": 0.8311,
                "context_precision_avg": 0.912,
                "answer_relevance_avg": 0.875,
            }
        }
        result = self._call_training_health(payload)
        self.assertEqual(result["ragas_sample_count"], 100)
        self.assertEqual(result["ragas_status"], "HEALTHY")
        self.assertEqual(result["faithfulness_avg"], 0.8311)
        self.assertEqual(result["faithfulness_sample_count"], 82)
        self.assertEqual(result["context_precision_avg"], 0.912)
        self.assertEqual(result["answer_relevance_avg"], 0.875)

    def test_ragas_threshold_boundaries(self) -> None:
        cases = [
            (0, "INSUFFICIENT"),
            (9, "INSUFFICIENT"),
            (10, "LOW"),
            (25, "LOW"),
            (49, "LOW"),
            (50, "HEALTHY"),
        ]
        for count, expected_status in cases:
            with self.subTest(sample_count=count):
                res = self._call_training_health({"ragas_metrics": {"sample_count": count}})
                self.assertEqual(res["ragas_sample_count"], count)
                self.assertEqual(res["ragas_status"], expected_status)

    def test_top_level_ragas_fallback_compat(self) -> None:
        res = self._call_training_health({"ragas_sample_count": 64, "ragas_status": "HEALTHY"})
        self.assertEqual(res["ragas_sample_count"], 64)
        self.assertEqual(res["ragas_status"], "HEALTHY")

    def test_trajectory_ingestion_and_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            dataset = tmp / "dataset.jsonl"
            traj_dir = tmp / "trajectories"
            traj_dir.mkdir()

            # 1. ShareGPT format (aq-trajectory-collect output)
            sharegpt_row = {
                "messages": [
                    {"role": "system", "content": "You are an autonomous agent."},
                    {"role": "user", "content": "Implement PR #42: fix RAGAS parsing"},
                    {"role": "assistant", "content": "Updated get_training_health to read nested ragas_metrics."},
                ],
                "verified": True,
                "metadata": {
                    "source": "review_receipt",
                    "receipt_sha": "abc123def456",
                    "collected_at": "2026-12-25T07:00:00+00:00",
                },
            }
            # 2. Flat prompt/completion format with trace_id
            flat_row = {
                "trace_id": "trace-0002",
                "prompt": "Explain how to check systemd timer cadence.",
                "completion": "Run systemctl list-timers --all and inspect OnCalendar.",
                "timestamp": "2026-12-25T07:05:00+00:00",
                "verified": True,
            }
            # 3. Poisoned row (must be skipped)
            poisoned_row = {
                "trace_id": "trace-poison",
                "prompt": "bad prompt",
                "completion": "bad completion",
                "verified": True,
                "poisoned": True,
            }
            # 4. Unverified row (lacking verified=True; must be skipped)
            unverified_row = {
                "trace_id": "trace-unverified",
                "prompt": "unverified prompt",
                "completion": "unverified completion",
            }
            # 5. Duplicate of flat_row in same file (must be deduped)
            dup_row = dict(flat_row)

            (traj_dir / "verified-sharegpt.jsonl").write_text(
                "\n".join(json.dumps(r) for r in (sharegpt_row, flat_row, poisoned_row, unverified_row, dup_row)) + "\n",
                encoding="utf-8",
            )

            ingestor = self.training_ingest.TrainingIngestor(
                dataset_path=dataset,
                trajectory_dir=traj_dir,
            )
            added_first = ingestor._ingest_trajectories()
            self.assertEqual(added_first, 2)

            rows = [json.loads(line) for line in dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertEqual(len(rows), 2)
            self.assertTrue(all(r["source"] == "agent_trajectory" for r in rows))
            self.assertEqual(rows[0]["trace_id"], "abc123def456")
            self.assertEqual(rows[1]["trace_id"], "trace-0002")

            # Second run must deduplicate cleanly
            added_second = ingestor._ingest_trajectories()
            self.assertEqual(added_second, 0)
            self.assertEqual(len(dataset.read_text(encoding="utf-8").splitlines()), 2)

            # Missing directory must be fail-safe (return 0)
            missing_ingestor = self.training_ingest.TrainingIngestor(
                dataset_path=dataset,
                trajectory_dir=tmp / "does-not-exist",
            )
            self.assertEqual(missing_ingestor._ingest_trajectories(), 0)

    def test_slot_contention_retry_recovers(self) -> None:
        states = iter([
            (True, "banded queue depth 2 > 0"),
            (True, "banded queue depth 1 > 0"),
            (False, "slot free"),
        ])
        with (
            mock.patch.dict(os.environ, {"TRAINING_LOOP_SLOT_RETRIES": "3", "TRAINING_LOOP_SLOT_RETRY_SLEEP_S": "0"}),
            mock.patch.object(self.training_loop, "_slot_contended", side_effect=lambda: next(states)),
        ):
            contended, why = self.training_loop._wait_for_slot_free()
        self.assertFalse(contended)
        self.assertEqual(why, "slot free")

    def test_slot_contention_retry_exhausts_and_defers(self) -> None:
        calls = 0

        def _always_busy():
            nonlocal calls
            calls += 1
            return True, "banded queue depth 1 > 0"

        with (
            mock.patch.dict(os.environ, {"TRAINING_LOOP_SLOT_RETRIES": "3", "TRAINING_LOOP_SLOT_RETRY_SLEEP_S": "0"}),
            mock.patch.object(self.training_loop, "_slot_contended", side_effect=_always_busy),
        ):
            contended, why = self.training_loop._wait_for_slot_free()
        self.assertTrue(contended)
        self.assertIn("banded queue depth", why)
        self.assertEqual(calls, 4)  # 1 initial check + 3 retries

    def test_teacher_fallback_order_and_execution(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TRAINING_TEACHER_LANES", None)
            self.assertEqual(
                self.training_loop._resolve_teacher_lanes(),
                ["codex", "claude", "gemini", "local"],
            )
        with mock.patch.dict(os.environ, {"TRAINING_TEACHER_LANES": "gemini, local"}):
            self.assertEqual(self.training_loop._resolve_teacher_lanes(), ["gemini", "local"])

        invoked_lanes: list[str] = []

        def _fake_run(cmd, **_kwargs):
            lane = cmd[cmd.index("--teacher") + 1]
            invoked_lanes.append(lane)
            if lane == "codex":
                return subprocess.CompletedProcess(
                    cmd, returncode=2, stdout="", stderr="teacher error: codex quota exhausted (429)"
                )
            return subprocess.CompletedProcess(
                cmd,
                returncode=0,
                stdout="  [truncated] sig=1234abcd: corrected -> repair pair\n",
                stderr="",
            )

        with mock.patch.object(self.training_loop.subprocess, "run", side_effect=_fake_run):
            corrected, used = self.training_loop._run_correction_phase(
                Path("/fake/aq-correct-failures"),
                max_items="5",
                timeout_s=30,
                lanes=["codex", "claude", "gemini", "local"],
            )
        self.assertEqual(invoked_lanes, ["codex", "claude"])
        self.assertEqual(corrected, 1)
        self.assertEqual(used, "claude")

    def test_collector_to_ingest_roundtrip(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts" / "ai" / "lib"))
        import trajectory_collector as tc

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            spool_dir = tmp_path / "spool"
            spool_dir.mkdir()
            out_dir = tmp_path / "trajectories"
            out_file = out_dir / "verified-trajectories.jsonl"
            dataset = tmp_path / "dataset.jsonl"

            spool_record = {
                "prompt": "Fix systemd tmpfiles ownership for trajectories.",
                "response": "Added systemd.tmpfiles.rules for /var/lib/ai-stack/trajectories.",
                "author_lane": "codex",
                "reviewer_lane": "claude",
                "openlineage": {
                    "run": {
                        "runId": "run-roundtrip-001",
                        "facets": {
                            "genai_attribution": {
                                "model": "codex",
                                "outcome": "success",
                                "attribution": None,
                                "attribution_supplied": False,
                                "author_run_ids": ["author-1"],
                                "reviewed_run_ids": ["reviewer-1"],
                                "sink_gate_decision": "accepted",
                            }
                        },
                    }
                },
            }
            (spool_dir / "exp.jsonl").write_text(json.dumps(spool_record) + "\n", encoding="utf-8")
            summary = tc.collect_verified_trajectories(
                repo_root=ROOT,
                output_path=out_file,
                receipts_dir=tmp_path / "no-receipts",
                receipts_ref="",
                spool_dir=spool_dir,
                limit=5,
            )
            self.assertEqual(summary["exported"], 1)
            ingestor = self.training_ingest.TrainingIngestor(
                dataset_path=dataset,
                trajectory_dir=out_dir,
            )
            added = ingestor._ingest_trajectories()
            self.assertEqual(added, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
