#!/usr/bin/env python3
"""Tests for SOTA 20-Layer Factory Scorecard API route and dashboard wiring."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[2]


def _client() -> TestClient:
    import sys

    backend = str(REPO / "dashboard" / "backend")
    if backend not in sys.path:
        sys.path.insert(0, backend)
    from api.routes.factory_scorecard import router

    app = FastAPI()
    app.include_router(router, prefix="/api")
    return TestClient(app)


def test_empty_repo_reports_honest_unavailable(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AQ_FACTORY_REPO_ROOT", str(tmp_path))
    monkeypatch.setenv("AQ_HALT_STATE_DIR", str(tmp_path / "halt"))
    res = _client().get("/api/factory/scorecard")
    assert res.status_code == 200
    body = res.json()
    assert body["schema_version"] == "factory.scorecard.v1"
    for key in ("ratchet", "workflow_dag", "halt_state", "taint_rules", "calibration"):
        assert body[key]["available"] is False


def test_populated_repo_and_active_halt(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "config" / "semgrep").mkdir(parents=True)
    (tmp_path / "factory").mkdir(parents=True)
    (tmp_path / "tests" / "calibration").mkdir(parents=True)
    halt_dir = tmp_path / "halt"
    halt_dir.mkdir(parents=True)

    (tmp_path / "config" / ".ratchet-baseline.json").write_text(
        json.dumps({"schema_version": "ratchet.baseline.v1", "metrics": {"aq_qa_pass_count": 210}}),
        encoding="utf-8",
    )
    (tmp_path / "factory" / "factory.yaml").write_text(
        "workers: [foreman, researcher, task-worker]\nworkflow:\n  stages: [triage, spec, implement, review]\n  edges: []\n",
        encoding="utf-8",
    )
    (tmp_path / "config" / "semgrep" / "aq-os-taint.yaml").write_text(
        "rules:\n  - id: aq-os-python-command-injection\n  - id: aq-os-python-path-traversal\n",
        encoding="utf-8",
    )
    (tmp_path / "tests" / "calibration" / "poisoned-prs.json").write_text(
        json.dumps({"fixtures": [{"expected_detect": True}, {"expected_detect": True}, {"expected_detect": False}]}),
        encoding="utf-8",
    )
    (halt_dir / "halt-state.json").write_text(
        json.dumps({"active": True, "epoch": 3, "reason": "drill"}),
        encoding="utf-8",
    )

    monkeypatch.setenv("AQ_FACTORY_REPO_ROOT", str(tmp_path))
    monkeypatch.setenv("AQ_HALT_STATE_DIR", str(halt_dir))
    res = _client().get("/api/factory/scorecard")
    assert res.status_code == 200
    body = res.json()
    assert body["ratchet"]["available"] is True
    assert body["ratchet"]["metrics"]["aq_qa_pass_count"] == 210
    assert body["workflow_dag"]["stage_count"] == 4
    assert body["taint_rules"]["rule_count"] == 2
    assert body["calibration"]["poisoned_count"] == 2
    assert body["calibration"]["benign_count"] == 1
    assert body["halt_state"]["halted"] is True
    assert body["halt_state"]["epoch"] == 3


def test_dashboard_frontend_references_scorecard() -> None:
    html = (REPO / "dashboard.html").read_text(encoding="utf-8")
    js = (REPO / "assets" / "dashboard.js").read_text(encoding="utf-8")
    assert 'id="factory-scorecard-card"' in html
    assert "/api/factory/scorecard" in js
