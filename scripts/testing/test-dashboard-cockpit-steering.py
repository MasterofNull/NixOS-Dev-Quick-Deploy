#!/usr/bin/env python3
"""test-dashboard-cockpit-steering.py — Verification for Wave 10 Mission Cockpit & Operator Steering.

Tests:
1. Loop control 'steer' with role target 'orchestrator' fails closed with HTTPException(422)
   and delivery_status == 'unsupported' without polluting PULSE.log
2. Collab state endpoint returns resume and pulse cleanly for the HUD
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from fastapi import HTTPException

# Ensure dashboard backend is importable
repo_root = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(repo_root / "dashboard" / "backend"))

from api.routes.aistack import (  # noqa: E402
    LoopControlRequest,
    get_agent_collab_state,
    post_loop_control,
)


async def main() -> None:
    print("Testing Wave 10 Mission Cockpit & Human Intervention Steering...")

    # 1. Test Steering Action fails closed for role target 'orchestrator'
    pulse_log = repo_root / ".agent" / "collaboration" / "PULSE.log"
    pulse_before = pulse_log.read_text(encoding="utf-8") if pulse_log.is_file() else None

    test_msg = "SOTA Wave 10 Automated Verification Steering Test"
    req = LoopControlRequest(action="steer", agent="orchestrator", message=test_msg)
    try:
        res = await post_loop_control(req)
    except HTTPException as exc:
        assert exc.status_code == 422, f"Expected status_code 422, got: {exc.status_code} ({exc.detail})"
        assert isinstance(exc.detail, dict), f"Expected dict detail, got: {exc.detail!r}"
        assert exc.detail.get("delivery_status") == "unsupported", (
            f"Expected delivery_status 'unsupported', got: {exc.detail}"
        )
        assert exc.detail.get("status") == "unsupported", (
            f"Expected status 'unsupported', got: {exc.detail}"
        )
        assert exc.detail.get("agent") == "orchestrator", (
            f"Expected agent 'orchestrator', got: {exc.detail}"
        )
        assert exc.detail.get("reason"), f"Expected non-empty reason, got: {exc.detail}"
    else:
        raise AssertionError(f"Expected HTTPException(422) for agent='orchestrator', got: {res}")
    print("✓ post_loop_control steer action fails closed with 422 unsupported")

    # Verify PULSE.log was not polluted by the rejected steer request
    pulse_after = pulse_log.read_text(encoding="utf-8") if pulse_log.is_file() else None
    assert pulse_after == pulse_before, "Rejected steer request must not modify PULSE.log"
    if pulse_after is not None:
        assert test_msg not in pulse_after, "Rejected steer message must not appear in PULSE.log"
    print("✓ PULSE.log remained unmodified")

    # 2. Test Collab State Endpoint for Cockpit HUD
    collab_state = await get_agent_collab_state()
    assert "resume" in collab_state, "collab_state must contain resume object"
    assert isinstance(collab_state["resume"], dict), "collab_state resume must be a dict"
    assert "pulse" in collab_state, "collab_state must contain pulse array"
    assert isinstance(collab_state["pulse"], list), "collab_state pulse must be a list"
    print("✓ get_agent_collab_state HUD data feed verified")

    print("\nALL WAVE 10 COCKPIT STEERING & HUD TESTS PASSED")


if __name__ == "__main__":
    asyncio.run(main())
