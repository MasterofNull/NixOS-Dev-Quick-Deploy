#!/usr/bin/env python3
"""Unit tests for Ouros Active Wiring Contract v1 and tier0.d/check-active-wiring.sh."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACT_PATH = REPO_ROOT / "contracts" / "active-wiring-contract-v1.json"
GATE_SCRIPT = REPO_ROOT / "scripts" / "governance" / "tier0.d" / "check-active-wiring.sh"


def test_contract_schema_structure() -> None:
    data = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    assert data["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    required = set(data["required"])
    for field in (
        "schema_version",
        "producer",
        "kind",
        "active_callers",
        "integrates_with",
        "live_traffic_proof",
        "traffic_state",
    ):
        assert field in required, f"missing required field: {field}"
    assert data["properties"]["active_callers"]["minItems"] >= 1
    assert set(data["properties"]["traffic_state"]["enum"]) == {
        "ACTIVE_TRAFFIC",
        "IDLE_HEARTBEAT",
        "DOWN",
    }


def test_gate_script_help_and_staged_pass() -> None:
    r_help = subprocess.run(
        ["bash", str(GATE_SCRIPT), "--help"],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    assert r_help.returncode == 0, f"--help failed: {r_help.stderr}"
    r_staged = subprocess.run(
        ["bash", str(GATE_SCRIPT)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert r_staged.returncode == 0, f"staged check failed: {r_staged.stdout} {r_staged.stderr}"


def main() -> int:
    test_contract_schema_structure()
    test_gate_script_help_and_staged_pass()
    print("PASS: active-wiring-contract-v1.json and tier0.d/check-active-wiring.sh verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
