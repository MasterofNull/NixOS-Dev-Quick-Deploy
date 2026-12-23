#!/usr/bin/env python3
"""Regression tests for offline citation review."""

import json
import subprocess
import sys
from dataclasses import asdict, replace
from pathlib import Path

import pytest

AI_SCRIPTS = Path(__file__).resolve().parents[1] / "ai"
sys.path.insert(0, str(AI_SCRIPTS))

from lib.multi_probe_judge import ProbeFinding, verify_findings, verify_thread_resolutions


@pytest.fixture
def finding(tmp_path):
    (tmp_path / "config.nix").write_text("enabled = false;\n", encoding="utf-8")
    return ProbeFinding(
        "Simurg@probe-nixos", "high", "config.nix", 1,
        ["enabled = false"], "Service is disabled", 0.9,
    )


def test_verified_high_requests_changes(tmp_path, finding):
    verdict = verify_findings([finding], tmp_path)
    assert verdict["schema_version"] == "judge.verdict.v1"
    assert verdict["verdict"] == "REQUEST_CHANGES"
    assert verdict["verified_findings"] == [asdict(finding)]


@pytest.mark.parametrize(("change", "reason"), [
    ({"file": "missing.nix"}, "does not exist"),
    ({"line": 2}, "outside the file"),
    ({"evidence_trace": ["enabled = true"]}, "no evidence_trace"),
    ({"file": "../config.nix"}, "path traversal"),
])
def test_rejected_citations_pass(tmp_path, finding, change, reason):
    verdict = verify_findings([replace(finding, **change)], tmp_path)
    assert verdict["verdict"] == "PASS"
    assert verdict["verified_findings"] == []
    assert reason in verdict["rejected_findings"][0]["reason"]


def test_symlink_escape_rejected(tmp_path, finding):
    root = tmp_path / "repo"
    root.mkdir()
    (root / finding.file).symlink_to(tmp_path / finding.file)
    verdict = verify_findings([finding], root)
    assert "escapes repository" in verdict["rejected_findings"][0]["reason"]


def test_sarif_merge_and_deduplication(tmp_path, finding):
    alert = {
        "level": "error",
        "message": {"text": "Tier-0 alert"},
        "locations": [{"physicalLocation": {
            "artifactLocation": {"uri": finding.file},
            "region": {"startLine": finding.line},
        }}],
    }
    warning = {**alert, "level": "warning"}
    sarif = {"runs": [{"results": [alert, alert, warning]}]}
    verdict = verify_findings([finding, finding], tmp_path, sarif)
    assert verdict["rejected_findings"] == []
    assert [(row["severity"], row["probe_id"]) for row in verdict["verified_findings"]] == [
        ("high", finding.probe_id), ("medium", "tier0-sarif"),
    ]


def test_low_is_followup(tmp_path, finding):
    verdict = verify_findings([replace(finding, severity="low")], tmp_path)
    assert verdict["verdict"] == "PASS_WITH_FOLLOWUPS"


def test_thread_resolution_lock(finding):
    head = "a" * 40
    verified = [asdict(finding)]
    resolution = {**verified[0], "commit_sha": "b" * 40, "test_id": "test_activation"}
    assert verify_thread_resolutions(verified, [resolution], head) == (True, [])
    assert verify_thread_resolutions(verified, [{**resolution, "commit_sha": head}], head) == (True, [])
    for resolutions in ([], [{**resolution, "test_id": " "}], [{**resolution, "commit_sha": "bad"}]):
        passed, problems = verify_thread_resolutions(verified, resolutions, head)
        assert not passed
        assert "config.nix:1" in problems[0]


def test_cli_reports_unresolved_thread(tmp_path, finding):
    input_path = tmp_path / "findings.json"
    input_path.write_text(json.dumps([asdict(finding)]), encoding="utf-8")
    head = "a" * 40
    result = subprocess.run(
        [sys.executable, str(AI_SCRIPTS / "aq-multi-probe-review"),
         "--findings-json", str(input_path), "--commit-sha", head, "--json"],
        cwd=tmp_path, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 1, result.stderr
    verdict = json.loads(result.stdout)
    assert verdict["commit_sha"] == head
    assert verdict["verdict"] == "REQUEST_CHANGES"
    assert not verdict["thread_resolutions"]["passed"]
