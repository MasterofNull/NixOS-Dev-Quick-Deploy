#!/usr/bin/env python3
"""Regression tests for PENDING.json stale-running lock reaper."""
from datetime import datetime, timedelta, timezone
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import pytest


loader = SourceFileLoader(
    "pending_update", str(Path(__file__).resolve().parents[1] / "ai/lib/pending-update")
)
spec = spec_from_loader(loader.name, loader)
assert spec is not None
pending_update = module_from_spec(spec)
loader.exec_module(pending_update)


NOW = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)


def running_at(dispatched_at):
    return {"status": "running", "dispatched_at": dispatched_at.isoformat()}


@pytest.mark.parametrize("age_hours", [23, 24])
def test_preserves_running_task_within_age_limit(age_hours):
    task = running_at(NOW - timedelta(hours=age_hours))
    assert pending_update.reap_stale_running({"in_flight": [task]}, now=NOW) == 0
    assert task["status"] == "running"
    assert "expired_at" not in task


def test_decay_expires_stale_task_before_capping_finished_entries():
    task = running_at(NOW - timedelta(hours=25))
    finished = [{"id": i, "status": "done"} for i in range(100)]
    data = {"in_flight": [task, *finished]}

    assert pending_update._decay(data)["in_flight"] == finished
    assert task["status"] == "expired"
    assert datetime.fromisoformat(task["expired_at"].replace("Z", "+00:00"))


@pytest.mark.parametrize("dispatch_fields", [{}, {"dispatched_at": "invalid"}, {"dispatched_at": None}])
def test_expires_running_task_with_missing_or_malformed_timestamp(dispatch_fields):
    task = {"status": "running", **dispatch_fields}
    assert pending_update.reap_stale_running({"in_flight": [task]}, now=NOW) == 1
    assert task["status"] == "expired"
    assert task["expired_at"] == "2026-12-21T12:00:00Z"


def test_decay_keeps_running_and_newest_100_finished_entries():
    running = [running_at(datetime.now(timezone.utc)) for _ in range(2)]
    finished = [{"id": i, "status": "done"} for i in range(125)]
    data = {"in_flight": [running[0], *finished, running[1]]}

    assert pending_update._MAX_COMPLETED == 100
    assert pending_update._decay(data)["in_flight"] == running + finished[-100:]
