#!/usr/bin/env python3
"""
scripts/testing/test-agent-work-durability.py

Bucket D Wave 2 unit tests for agent-work-durability-20261119:
- s0b-retention: verified zstd archiving + SHA-256 sidecar before source reclaim
- s3-boot-resume: Temporal-pattern idempotent step replay & boot_id reconciliation
- s6-coordinator-state: durable non-tmpfs coordinator state dir (rejects /tmp, /dev/shm)
- s7-coordinator-reconcile: phantom running records reconciled idempotently via aq-boot-reconcile
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LIB_DIR = REPO_ROOT / "scripts" / "ai" / "lib"
CLI_PATH = REPO_ROOT / "scripts" / "ai" / "aq-boot-reconcile"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from durable_step_journal import (
    StepJournal,
    archive_old_journals_zstd,
    default_coordinator_state_dir,
    reconcile_boot_journals,
)


class TestAgentWorkDurability(unittest.TestCase):
    def test_s6_coordinator_state_rejects_tmpfs(self) -> None:
        for bad in ("/tmp/coord-state", "/dev/shm/coord-state", "/var/tmp/coord-state"):  # noqa: S108
            with self.assertRaises(ValueError):
                default_coordinator_state_dir(bad)

        with tempfile.TemporaryDirectory(prefix="aq-dur-s6-") as raw_tmp:
            # Verify an explicit non-tmpfs path (under repo/.agents or user state) is accepted
            state_dir = Path.home() / ".local" / "state" / "ouros" / "test-s6-coord-state"
            resolved = default_coordinator_state_dir(state_dir)
            self.assertEqual(resolved, state_dir.resolve())
            self.assertTrue(raw_tmp)

    def test_s3_and_s7_boot_resume_and_phantom_reconcile(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aq-dur-s3-") as tmp:
            jdir = Path(tmp) / "journals"
            jdir.mkdir()

            # Workflow 1: completed step + phantom running step from an old boot_id and dead PID
            j = StepJournal("wf-boot-resume", journal_dir=jdir)
            calls = {"s1": 0, "s2": 0}

            def step1() -> dict[str, int]:
                calls["s1"] += 1
                return {"v": 42}

            self.assertEqual(j.run_step("step-1", step1), {"v": 42})
            self.assertEqual(calls["s1"], 1)

            # Simulate an abrupt crash mid-step-2 during a prior boot
            j._append_record(
                {
                    "ts": "2026-12-24T00:00:00.000+00:00",
                    "workflow_id": "wf-boot-resume",
                    "step_id": "step-2",
                    "status": "running",
                    "boot_id": "prior-boot-uuid-0000",
                    "pid": 999999,
                }
            )

            # Reconcile on new boot -> marks phantom running step as interrupted
            report1 = reconcile_boot_journals(journal_dir=jdir, current_boot_id="current-boot-uuid-1111")
            self.assertEqual(report1["reconciled_count"], 1)
            self.assertEqual(report1["reconciled"][0]["step_id"], "step-2")
            self.assertEqual(report1["reconciled"][0]["reason"], "boot_id_changed")
            self.assertIn("wf-boot-resume", report1["resumable_workflows"])

            # Idempotent second pass -> 0 new reconciliations
            report2 = reconcile_boot_journals(journal_dir=jdir, current_boot_id="current-boot-uuid-1111")
            self.assertEqual(report2["reconciled_count"], 0)

            # Resume workflow: step-1 replays from cache without re-running; step-2 executes
            j_resumed = StepJournal("wf-boot-resume", journal_dir=jdir)
            self.assertEqual(j_resumed.run_step("step-1", step1), {"v": 42})
            self.assertEqual(calls["s1"], 1, "completed step must replay idempotently")

            def step2() -> str:
                calls["s2"] += 1
                return "resumed-ok"

            self.assertEqual(j_resumed.run_step("step-2", step2), "resumed-ok")
            self.assertEqual(calls["s2"], 1)
            self.assertEqual(j_resumed.summary()["running_steps"], 0)
            self.assertEqual(j_resumed.summary()["completed_steps"], 2)

    def test_s0b_zstd_retention_verifies_before_reclaim(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aq-dur-s0b-") as tmp:
            jdir = Path(tmp) / "journals"
            adir = Path(tmp) / "archive"
            jdir.mkdir()

            old_j = StepJournal("wf-aged-done", journal_dir=jdir)
            old_j.run_step("s1", lambda: "done")
            old_mtime = time.time() - 10 * 86400
            os.utime(old_j.journal_path, (old_mtime, old_mtime))

            recent_j = StepJournal("wf-recent-done", journal_dir=jdir)
            recent_j.run_step("s1", lambda: "fresh")

            inflight_j = StepJournal("wf-aged-running", journal_dir=jdir)
            inflight_j._append_record(
                {
                    "ts": "2026-12-01T00:00:00.000+00:00",
                    "workflow_id": "wf-aged-running",
                    "step_id": "active",
                    "status": "running",
                    "boot_id": "boot-x",
                    "pid": os.getpid(),
                }
            )
            os.utime(inflight_j.journal_path, (old_mtime, old_mtime))

            res = archive_old_journals_zstd(journal_dir=jdir, archive_dir=adir, max_age_days=7.0)
            self.assertEqual(len(res["archived"]), 1)
            item = res["archived"][0]
            self.assertEqual(item["status"], "archived")
            zst_path = Path(item["archive"])
            sha_path = Path(f"{zst_path}.sha256")
            self.assertTrue(zst_path.is_file())
            self.assertTrue(sha_path.is_file())
            self.assertIn(item["sha256"], sha_path.read_text(encoding="utf-8"))
            # Source reclaimed only for the archived completed journal
            self.assertFalse(old_j.journal_path.exists())
            self.assertTrue(recent_j.journal_path.exists())
            self.assertTrue(inflight_j.journal_path.exists())

    def test_cli_aq_boot_reconcile_json(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aq-dur-cli-") as tmp:
            jdir = Path(tmp) / "journals"
            jdir.mkdir()
            j = StepJournal("wf-cli", journal_dir=jdir)
            j._append_record(
                {
                    "ts": "2026-12-24T00:00:00.000+00:00",
                    "workflow_id": "wf-cli",
                    "step_id": "s1",
                    "status": "running",
                    "boot_id": "stale-boot",
                    "pid": 999998,
                }
            )
            proc = subprocess.run(
                [sys.executable, str(CLI_PATH), "--reconcile", "--journal-dir", str(jdir), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["reconcile"]["reconciled_count"], 1)

    def test_s6_hybrid_coordinator_config_uses_default_coordinator_state_dir(self) -> None:
        """Rule 23: verify hybrid-coordinator core/config.py falls back to default_coordinator_state_dir() when DATA_DIR is unset."""
        hc_dir = REPO_ROOT / "ai-stack" / "mcp-servers" / "hybrid-coordinator"
        shared_dir = REPO_ROOT / "ai-stack" / "mcp-servers"
        for p in (str(hc_dir), str(shared_dir)):
            if p not in sys.path:
                sys.path.insert(0, p)
        old_strict = os.environ.get("AI_STRICT_ENV")
        old_data = os.environ.pop("DATA_DIR", None)
        old_state = os.environ.get("AQ_COORDINATOR_STATE_DIR")
        try:
            os.environ["AI_STRICT_ENV"] = "false"
            target_dir = Path.home() / ".local" / "state" / "ouros" / "test-s6-hc-config"
            os.environ["AQ_COORDINATOR_STATE_DIR"] = str(target_dir)
            from core import config as hc_config

            resolved = hc_config.resolve_coordinator_data_dir()
            self.assertEqual(resolved, target_dir.resolve())
        finally:
            if old_strict is None:
                os.environ.pop("AI_STRICT_ENV", None)
            else:
                os.environ["AI_STRICT_ENV"] = old_strict
            if old_data is not None:
                os.environ["DATA_DIR"] = old_data
            if old_state is None:
                os.environ.pop("AQ_COORDINATOR_STATE_DIR", None)
            else:
                os.environ["AQ_COORDINATOR_STATE_DIR"] = old_state


if __name__ == "__main__":
    unittest.main()
