#!/usr/bin/env python3
"""Unit tests for Owner Authorization Brief (/api/pm/owner-brief, aq-owner-brief)
and Collaboration & Decision Governance summary upgrades.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "ai" / "lib"))


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_collaboration_route() -> Any:
    """Import collaboration.py cleanly even without full dashboard runtime deps."""
    mod_path = ROOT / "dashboard" / "backend" / "api" / "routes" / "collaboration.py"
    stub_names = (
        "DynamicTeamFormation",
        "AgentCommunicationProtocol",
        "CollaborativePlanning",
        "QualityConsensus",
        "CollaborationPatterns",
        "TeamPerformanceMetrics",
        "AgentProfile",
        "AgentCapability",
        "AgentRole",
        "TaskRequirements",
        "MessageType",
        "MessagePriority",
        "PlanningMode",
        "ConsensusThreshold",
        "VoteType",
        "TaskCharacteristic",
        "CollaborationPatternType",
    )
    stub = types.ModuleType("agents")
    for name in stub_names:
        setattr(stub, name, type(name, (), {}))
    prev = sys.modules.get("agents")
    sys.modules["agents"] = stub
    try:
        return _load_module("test_collaboration_route", mod_path)
    finally:
        if prev is None:
            sys.modules.pop("agents", None)
        else:
            sys.modules["agents"] = prev


def _load_pm_route() -> Any:
    mod_path = ROOT / "dashboard" / "backend" / "api" / "routes" / "pm.py"
    return _load_module("test_pm_route", mod_path)


def _create_fixture_repo(base: Path) -> Path:
    plans = base / ".agents" / "plans"
    # 1. Plan with SHIPPED unverified items + legacy schema 1.0 round.json
    p1 = plans / "wave-b-verification-factory-20261202"
    p1.mkdir(parents=True)
    (p1 / "round.json").write_text(
        json.dumps({"round_id": p1.name, "state": "COLLECTED", "schema_version": "1.0"}),
        encoding="utf-8",
    )
    (p1 / "tracker.json").write_text(
        json.dumps(
            {
                "plan_id": p1.name,
                "title": "Wave B Verification Factory",
                "items": [
                    {
                        "id": "b1",
                        "name": "Shipped item awaiting crypto sign-off",
                        "status": "SHIPPED",
                        "acceptance": {"status": "accepted", "by": "hyperd"},
                    },
                    {
                        "id": "b2",
                        "name": "Already owner verified item",
                        "status": "SHIPPED",
                        "acceptance": {
                            "status": "accepted",
                            "by": "hyperd",
                            "signature": {"alg": "ed25519", "sig": "abc"},
                        },
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    # 2. Second unclosed legacy round + CLOSED legacy round + schema 2.0 round
    p2 = plans / "older-legacy-round"
    p2.mkdir(parents=True)
    (p2 / "round.json").write_text(
        json.dumps({"round_id": p2.name, "state": "DISPATCHED", "schema_version": "1.0"}),
        encoding="utf-8",
    )
    # Ensure p1 is strictly newer than p2
    os.utime(p2 / "round.json", (1_700_000_000, 1_700_000_000))
    os.utime(p1 / "round.json", (1_800_000_000, 1_800_000_000))

    p3 = plans / "closed-legacy-round"
    p3.mkdir(parents=True)
    (p3 / "round.json").write_text(
        json.dumps({"round_id": p3.name, "state": "CLOSED", "schema_version": "1.0"}),
        encoding="utf-8",
    )

    # 3. Attention queue with 1 pending and 1 resolved alert
    attn_dir = base / ".agents" / "attention"
    attn_dir.mkdir(parents=True)
    (attn_dir / "ATTENTION.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "alerts": [
                    {
                        "id": "attn-test001",
                        "source": "health-spider",
                        "severity": "high",
                        "autonomy_boundary": "human_gate",
                        "title": "Service restart required",
                        "status": "pending",
                        "created_at": "2026-12-25T00:00:00Z",
                    },
                    {
                        "id": "attn-test002",
                        "source": "health-spider",
                        "severity": "low",
                        "autonomy_boundary": "auto_ok",
                        "title": "Already resolved",
                        "status": "approved",
                        "created_at": "2026-12-24T00:00:00Z",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    # 4. Beads issues.jsonl with 2 open and 1 closed
    beads_dir = base / ".beads"
    beads_dir.mkdir(parents=True)
    (beads_dir / "issues.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"id": "b-1", "status": "open", "title": "Open task 1"}),
                json.dumps({"id": "b-2", "status": "in_progress", "title": "In progress task"}),
                json.dumps({"id": "b-3", "status": "closed", "title": "Closed task"}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return base


def test_decision_governance_summary_fields_and_backcompat() -> None:
    collab = _load_collaboration_route()
    with tempfile.TemporaryDirectory(prefix="test-gov-") as tmp:
        repo = _create_fixture_repo(Path(tmp))
        orig_root = collab._REPO_ROOT
        orig_round = collab._ROUND_ROOT
        try:
            collab._REPO_ROOT = repo
            collab._ROUND_ROOT = repo / ".agents" / "plans"
            gov = collab._decision_governance_summary()
        finally:
            collab._REPO_ROOT = orig_root
            collab._ROUND_ROOT = orig_round

    # Backward-compatible keys
    assert gov["decision_stage"] == "COLLECTED", gov
    assert gov["evidence_condition"] == "LEGACY_UNTRUSTED", gov
    assert gov["block_reason"] == "OWNER_AUTHORIZATION_REQUIRED", gov
    # New keys
    assert gov["source_round"] == "wave-b-verification-factory-20261202", gov
    assert gov["source_file"] == ".agents/plans/wave-b-verification-factory-20261202/round.json", gov
    assert gov["legacy_round_count"] == 2, gov
    assert len(gov["legacy_rounds"]) == 2, gov
    assert gov["legacy_rounds"][0]["round_id"] == "wave-b-verification-factory-20261202"
    assert gov["owner_brief_url"] == "/api/pm/owner-brief"


def test_owner_brief_route_and_schema() -> None:
    pm = _load_pm_route()
    with tempfile.TemporaryDirectory(prefix="test-brief-") as tmp:
        repo = _create_fixture_repo(Path(tmp))
        orig_root = pm._REPO_ROOT
        orig_cache = dict(pm._PROGRESS_CACHE)
        orig_env_attn = os.environ.pop("ATTENTION_QUEUE_DIR", None)
        try:
            pm._REPO_ROOT = repo
            pm._PROGRESS_CACHE["data"] = None
            t0 = time.monotonic()
            data = asyncio.run(pm.get_pm_owner_brief())
            elapsed_ms = (time.monotonic() - t0) * 1000.0
        finally:
            pm._REPO_ROOT = orig_root
            pm._PROGRESS_CACHE.update(orig_cache)
            if orig_env_attn is not None:
                os.environ["ATTENTION_QUEUE_DIR"] = orig_env_attn

    assert elapsed_ms < 500.0, f"owner-brief too slow: {elapsed_ms:.1f}ms"
    assert set(data.keys()) >= {
        "generated_at",
        "latency_ms",
        "summary",
        "shipped_awaiting_acceptance",
        "pending_alerts",
        "legacy_rounds",
    }
    summary = data["summary"]
    assert summary["shipped_count"] == 1, summary
    assert summary["pending_alerts_count"] == 1, summary
    assert summary["legacy_rounds_count"] == 2, summary
    assert summary["total_action_items"] == 4, summary
    assert summary["active_plans"] == 1, summary
    assert summary["open_beads_tasks"] == 2, summary

    shipped = data["shipped_awaiting_acceptance"]
    assert len(shipped) == 1
    assert shipped[0]["plan_id"] == "wave-b-verification-factory-20261202"
    assert shipped[0]["ui_url"] == "/assets/aqos-progress-tracker.html"
    assert "aq-owner-sign" in shipped[0]["cli_hint"]

    alerts = data["pending_alerts"]
    assert len(alerts) == 1
    assert alerts[0]["id"] == "attn-test001"
    assert alerts[0]["severity"] == "high"
    assert "aq-review attn-test001" in alerts[0]["recommended_action"]
    assert "aq-approve attn-test001" in alerts[0]["recommended_action"]

    rounds = data["legacy_rounds"]
    assert len(rounds) == 2
    assert rounds[0]["round_id"] == "wave-b-verification-factory-20261202"
    assert rounds[0]["schema_version"] == "1.0"


def test_aq_owner_brief_cli_help_and_json() -> None:
    cli = ROOT / "scripts" / "ai" / "aq-owner-brief"
    assert cli.is_file() and os.access(cli, os.X_OK), "aq-owner-brief must be executable"

    help_proc = subprocess.run(
        [sys.executable, str(cli), "--help"],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert help_proc.returncode == 0, help_proc.stderr
    assert "--json" in help_proc.stdout

    with tempfile.TemporaryDirectory(prefix="test-cli-") as tmp:
        repo = _create_fixture_repo(Path(tmp))
        env = {k: v for k, v in os.environ.items() if k != "ATTENTION_QUEUE_DIR"}
        json_proc = subprocess.run(
            [sys.executable, str(cli), "--local", "--repo-root", str(repo), "--json"],
            capture_output=True,
            text=True,
            env=env,
            timeout=10,
            check=False,
        )
        assert json_proc.returncode == 0, json_proc.stderr
        payload = json.loads(json_proc.stdout)
        assert payload["summary"]["total_action_items"] == 4
        assert payload["summary"]["open_beads_tasks"] == 2

        text_proc = subprocess.run(
            [sys.executable, str(cli), "--local", "--repo-root", str(repo)],
            capture_output=True,
            text=True,
            env=env,
            timeout=10,
            check=False,
        )
        assert text_proc.returncode == 0, text_proc.stderr
        assert "Owner Authorization Brief" in text_proc.stdout
        assert "aq-owner-sign" in text_proc.stdout


def test_dashboard_js_governance_card_uses_safe_dom_only() -> None:
    js_path = ROOT / "assets" / "dashboard.js"
    src = js_path.read_text(encoding="utf-8")
    start = src.index("// ─── OPERATIONS: COLLABORATION METRICS")
    end = src.index("// ─── SECURITY", start)
    block = src[start:end]
    assert "innerHTML" not in block, "Collaboration & Decision Governance card must not use innerHTML"
    assert "/pm/owner-brief" in block
    assert "Source Round" in block
    assert "/assets/aqos-progress-tracker.html" in block


def main() -> int:
    tests = [
        test_decision_governance_summary_fields_and_backcompat,
        test_owner_brief_route_and_schema,
        test_aq_owner_brief_cli_help_and_json,
        test_dashboard_js_governance_card_uses_safe_dom_only,
    ]
    for fn in tests:
        fn()
        print(f"PASS: {fn.__name__}")
    print(f"All {len(tests)} owner-brief tests passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
