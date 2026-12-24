#!/usr/bin/env python3
"""Tests for rebuild-window alert suppression in aq-health-spider and dedup TTL unsticking in aq-oncalld."""
from __future__ import annotations

import asyncio
import importlib.machinery
import importlib.util
import os
import shutil
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "scripts" / "ai" / "lib"))

from oncalld_engine import OnCallDaemonEngine  # noqa: E402


def _load_health_spider_module():
    spider_path = _REPO_ROOT / "scripts" / "ai" / "aq-health-spider"
    loader = importlib.machinery.SourceFileLoader("aq_health_spider_mod", str(spider_path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class TestRebuildGraceWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.spider_mod = _load_health_spider_module()

    def setUp(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="test_rebuild_guard_"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_fresh_mtime_returns_true(self) -> None:
        marker = self.tmp_dir / "current-system"
        marker.write_text("fresh", encoding="utf-8")
        now = time.time()
        os.utime(marker, (now - 5, now - 5))

        in_grace, age = self.spider_mod._in_rebuild_grace_window(
            grace_seconds=60, system_path=str(marker)
        )
        self.assertTrue(in_grace)
        self.assertGreaterEqual(age, 0.0)
        self.assertLess(age, 60.0)

    def test_old_mtime_returns_false(self) -> None:
        marker = self.tmp_dir / "current-system"
        marker.write_text("old", encoding="utf-8")
        old_ts = time.time() - 180
        os.utime(marker, (old_ts, old_ts))

        in_grace, age = self.spider_mod._in_rebuild_grace_window(
            grace_seconds=60, system_path=str(marker)
        )
        self.assertFalse(in_grace)
        self.assertGreaterEqual(age, 175.0)

    def test_fresh_symlink_to_epoch_nix_store_target_returns_true(self) -> None:
        target = self.tmp_dir / "nix-store-system"
        target.write_text("store", encoding="utf-8")
        os.utime(target, (1, 1))  # Nix store normalized epoch mtime
        link = self.tmp_dir / "current-system"
        link.symlink_to(target)

        in_grace, age = self.spider_mod._in_rebuild_grace_window(
            grace_seconds=60, system_path=str(link)
        )
        self.assertTrue(in_grace)
        self.assertLess(age, 60.0)

    def test_missing_path_returns_false(self) -> None:
        in_grace, age = self.spider_mod._in_rebuild_grace_window(
            grace_seconds=60, system_path=str(self.tmp_dir / "does-not-exist")
        )
        self.assertFalse(in_grace)
        self.assertEqual(age, float("inf"))

    def test_suppression_during_grace_window_and_drop_trigger_after(self) -> None:
        spider = self.spider_mod.HealthSpider(interval=60)
        pushed = []
        drop_calls = []

        def fake_push(*args, **kwargs):
            pushed.append(kwargs)
            return "alert-1"

        def fake_drop():
            drop_calls.append(True)

        with (
            mock.patch.object(self.spider_mod, "push", side_effect=fake_push),
            mock.patch.object(self.spider_mod, "_trigger_alert_to_drop", side_effect=fake_drop),
            mock.patch.object(self.spider_mod, "_emit_event"),
            mock.patch.object(self.spider_mod, "_seed_rag", return_value=True),
            mock.patch.object(self.spider_mod, "_push_memory_fact"),
            mock.patch.object(self.spider_mod, "rsi_failure", return_value=""),
            mock.patch.object(spider, "_queue_prsi", new=mock.AsyncMock()),
        ):
            # Inside 60s grace window: service_down, osi-layered, aggregate are suppressed
            with mock.patch.object(self.spider_mod, "_in_rebuild_grace_window", return_value=(True, 12.0)):
                r1 = asyncio.run(spider.handle_anomaly({
                    "type": "service_down", "zone": "aidb", "service": "ai-aidb.service", "state": "activating"
                }))
                r2 = asyncio.run(spider.handle_anomaly({
                    "type": "dashboard_degraded", "zone": "dashboard", "probe": "osi-layered",
                    "url": "http://127.0.0.1:8889/api/health/layered", "reason": "osi_layered_failed=1"
                }))
                r3 = asyncio.run(spider.handle_anomaly({
                    "type": "dashboard_degraded", "zone": "dashboard", "probe": "aggregate",
                    "url": "http://127.0.0.1:8889/api/health/aggregate", "reason": "degraded_services=aidb:down"
                }))
            self.assertFalse(r1)
            self.assertFalse(r2)
            self.assertFalse(r3)
            self.assertEqual(len(pushed), 0)
            self.assertEqual(len(drop_calls), 0)

            # Outside 60s grace window: service_down emits alert AND triggers aq-alert-to-drop
            with mock.patch.object(self.spider_mod, "_in_rebuild_grace_window", return_value=(False, 240.0)):
                r4 = asyncio.run(spider.handle_anomaly({
                    "type": "service_down", "zone": "aidb", "service": "ai-aidb.service", "state": "failed"
                }))
            self.assertTrue(r4)
            self.assertEqual(len(pushed), 1)
            self.assertEqual(len(drop_calls), 1)


class TestOnCallDedupTTL(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="test_oncall_ttl_"))
        self.state_dir = self.tmp_dir / "state"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self._orig_ttl = os.environ.get("ONCALL_DEDUP_TTL_SECONDS")
        self._orig_hc = os.environ.get("ONCALL_DEDUP_HEALTH_CHECK")
        os.environ["ONCALL_DEDUP_HEALTH_CHECK"] = "0"

    def tearDown(self) -> None:
        if self._orig_ttl is None:
            os.environ.pop("ONCALL_DEDUP_TTL_SECONDS", None)
        else:
            os.environ["ONCALL_DEDUP_TTL_SECONDS"] = self._orig_ttl
        if self._orig_hc is None:
            os.environ.pop("ONCALL_DEDUP_HEALTH_CHECK", None)
        else:
            os.environ["ONCALL_DEDUP_HEALTH_CHECK"] = self._orig_hc
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _sample_record(self, inc_id: str, key: str = "aidb:health_check_failure") -> dict:
        return {
            "incident_id": inc_id,
            "source": "aidb",
            "severity": "HIGH",
            "incident_class": "HEALTH_CHECK_FAILURE",
            "confidence": 0.90,
            "correlation_key": key,
            "actionable": True,
            "summary": "aidb health probe failed",
        }

    def test_fresh_deduplicates_and_expired_ttl_unsticks(self) -> None:
        os.environ["ONCALL_DEDUP_TTL_SECONDS"] = "1800"
        engine = OnCallDaemonEngine(repo_root=_REPO_ROOT, state_dir=self.state_dir)

        first = engine.admit_incident(self._sample_record("inc-fresh-1"))
        self.assertIsNotNone(first)
        assert first is not None

        # Fresh active incident must deduplicate
        dup = engine.admit_incident(self._sample_record("inc-fresh-2"))
        self.assertIsNone(dup)

        # Backdate the active incident past ONCALL_DEDUP_TTL_SECONDS (35 min > 30 min)
        stale_ts = (datetime.now(timezone.utc) - timedelta(seconds=2100)).isoformat()
        with engine.storage._get_connection() as conn:
            conn.execute(
                "UPDATE oncall_incidents SET created_at = ?, updated_at = ? WHERE incident_id = ?",
                (stale_ts, stale_ts, first.incident_id),
            )

        # Now admission must expire the stale record and admit fresh evaluation
        unstuck = engine.admit_incident(self._sample_record("inc-fresh-3"))
        self.assertIsNotNone(unstuck)
        assert unstuck is not None
        self.assertEqual(unstuck.incident_id, "inc-fresh-3")
        self.assertEqual(unstuck.status, "ADMITTED")

        # Verify old record was marked RESOLVED with auto_expire audit action
        old = engine.storage.get_incident(first.incident_id)
        self.assertIsNotNone(old)
        assert old is not None
        self.assertEqual(old.status, "RESOLVED")
        actions = old.raw_details.get("operator_actions", [])
        self.assertTrue(any(a.get("action") == "auto_expire" for a in actions))

    def test_target_healthy_probe_unsticks_dedup(self) -> None:
        os.environ["ONCALL_DEDUP_TTL_SECONDS"] = "1800"
        healthy = {"value": False}
        engine = OnCallDaemonEngine(
            repo_root=_REPO_ROOT,
            state_dir=self.state_dir,
            health_probe=lambda _inc: healthy["value"],
        )

        first = engine.admit_incident(self._sample_record("inc-hc-1", key="switchboard:crash"))
        self.assertIsNotNone(first)
        self.assertIsNone(engine.admit_incident(self._sample_record("inc-hc-2", key="switchboard:crash")))

        # Target probe now reports healthy -> stale dedup expires and allows fresh evaluation
        healthy["value"] = True
        unstuck = engine.admit_incident(self._sample_record("inc-hc-3", key="switchboard:crash"))
        self.assertIsNotNone(unstuck)
        assert unstuck is not None
        self.assertEqual(unstuck.incident_id, "inc-hc-3")


if __name__ == "__main__":
    unittest.main(verbosity=2)
