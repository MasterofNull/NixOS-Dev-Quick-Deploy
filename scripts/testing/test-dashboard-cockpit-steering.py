#!/usr/bin/env python3
"""test-dashboard-cockpit-steering.py — Verification for Wave 10 Mission Cockpit & Operator Steering.

Tests:
1. Steering a role/lane target ("orchestrator") is refused with HTTP 422, detail status "unsupported"
2. Collab state endpoint returns resume objective and latest pulse lines for the HUD

Never writes to the real repo: aistack's _repo_root is monkeypatched to a temp repo
seeded with its own PULSE.log and RESUME.json.
"""

import asyncio
from typing import Any
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

from fastapi import HTTPException

# Ensure dashboard backend is importable
repo_root = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(repo_root / "dashboard" / "backend"))

from api.routes import aistack as mod  # noqa: E402


def _sha(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _seed_repo(root: Path) -> None:
    collab = root / ".agent" / "collaboration"
    collab.mkdir(parents=True)
    (collab / "RESUME.json").write_text(
        json.dumps(
            {
                "current_objective": "Wave 10 cockpit steering test objective",
                "phase": "verification",
                "todo_snapshot": [],
                "uncommitted_changes": [],
                "resume_hint": "seeded",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (collab / "PULSE.log").write_text(
        "[2026-01-01T00:00:00+00:00] [test] seeded pulse line one\n"
        "[2026-01-01T00:00:01+00:00] [test] seeded pulse line two\n",
        encoding="utf-8",
    )


async def check_orchestrator_steer_refused(temp_root: Path) -> None:
    pulse = temp_root / ".agent" / "collaboration" / "PULSE.log"
    before = pulse.read_text(encoding="utf-8")
    req = mod.LoopControlRequest(action="steer", agent="orchestrator", message="temp steer")
    try:
        await mod.post_loop_control(req)
    except HTTPException as exc:
        assert exc.status_code == 422, f"expected 422, got {exc.status_code}"
        detail: Any = exc.detail
        assert isinstance(detail, dict), f"expected dict detail, got: {detail!r}"
        assert detail["status"] == "unsupported", f"detail: {detail}"
        assert detail["agent"] == "orchestrator", f"detail: {detail}"
        assert detail.get("reason"), f"detail must carry a reason: {detail}"
    else:
        raise AssertionError("steer agent=orchestrator must raise HTTPException 422")
    assert pulse.read_text(encoding="utf-8") == before, "refused steer must not append to PULSE.log"
    print("✓ steer agent=orchestrator refused with 422 unsupported")


async def check_collab_state_hud(temp_root: Path) -> None:
    collab_state = await mod.get_agent_collab_state()
    assert "resume" in collab_state, "collab_state must contain resume object"
    assert "pulse" in collab_state, "collab_state must contain pulse array"
    assert collab_state["resume"].get("current_objective") == "Wave 10 cockpit steering test objective", (
        f"resume objective not read from temp repo: {collab_state['resume']}"
    )
    assert any("seeded pulse line" in line for line in collab_state["pulse"]), (
        f"seeded pulse lines not returned: {collab_state['pulse']}"
    )
    print("✓ get_agent_collab_state HUD data feed verified against temp repo")


async def main():
    print("Testing Wave 10 Mission Cockpit & Human Intervention Steering...")

    real_pulse = repo_root / ".agent" / "collaboration" / "PULSE.log"
    real_pulse_before = _sha(real_pulse)

    temp_root = Path(tempfile.mkdtemp(prefix="test-cockpit-steering-"))
    saved_repo_root = mod._repo_root
    try:
        _seed_repo(temp_root)
        mod._repo_root = lambda: temp_root
        await check_orchestrator_steer_refused(temp_root)
        await check_collab_state_hud(temp_root)
    finally:
        mod._repo_root = saved_repo_root
        shutil.rmtree(temp_root, ignore_errors=True)

    assert _sha(real_pulse) == real_pulse_before, "real repo PULSE.log was modified by this test"
    print("✓ real repo PULSE.log untouched")

    print("\nALL WAVE 10 COCKPIT STEERING & HUD TESTS PASSED")


if __name__ == "__main__":
    asyncio.run(main())
