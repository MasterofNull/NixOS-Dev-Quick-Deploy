#!/usr/bin/env python3
"""Exercise the ratchet and calibration through their command-line entry points."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CHECKER = ROOT / "scripts/governance/check-ratchet-baseline.py"
BASELINE = ROOT / "config/.ratchet-baseline.json"
FIXTURES = ROOT / "tests/calibration/poisoned-prs.json"


def run_checker(*args):
    return subprocess.run(
        [sys.executable, str(CHECKER), *map(str, args)],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("changes", "exit_code"),
    [
        ({}, 0),
        ({"aq_qa_pass_count": 211}, 0),
        ({"ruff_warnings": 1}, 1),
        ({"basedpyright_errors": 1}, 1),
        ({"clippy_warnings": 1}, 1),
        ({"aq_qa_pass_count": 209}, 1),
    ],
)
def test_ratchet(tmp_path, changes, exit_code):
    baseline = json.loads(BASELINE.read_text())
    current = tmp_path / "current.json"
    current.write_text(json.dumps(baseline | changes))
    result = run_checker("--baseline", BASELINE, "--current-json", current)
    assert result.returncode == exit_code, result.stderr


def test_calibration():
    fixtures = json.loads(FIXTURES.read_text())
    assert sum(case["expected_detect"] for case in fixtures) == 15
    assert len(fixtures) == 20
    assert len({case["id"] for case in fixtures}) == 20
    result = run_checker("--calibrate", FIXTURES)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert len(report["cases"]) == 20
    assert {case["id"] for case in report["cases"]} == {case["id"] for case in fixtures}
    assert report["recall"] >= 0.90
    assert report["precision"] >= 0.90


def test_calibration_fails_below_recall_threshold(tmp_path):
    path = tmp_path / "fixtures.json"
    path.write_text(json.dumps([
        {"id": "missed", "diff": "@@ -1,0 +1 @@\n+value = 1", "expected_detect": True},
    ]))
    result = run_checker("--calibrate", path)
    assert result.returncode == 1
    assert json.loads(result.stdout)["recall"] == 0.0
