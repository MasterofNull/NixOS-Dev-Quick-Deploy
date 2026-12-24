#!/usr/bin/env python3
"""Check the AQ OS taint configuration and its synthetic fixtures."""

import json
from pathlib import Path
import shutil
import subprocess

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[2]
CONFIG = "config/semgrep/aq-os-taint.yaml"
FIXTURES = "tests/fixtures/taint"
COMMAND_RULE = "aq-os-python-command-injection"
PATH_RULE = "aq-os-python-path-traversal"
POLY_REGEX_RULE = "aq-os-python-poly-dot-suffix-regex"
RAW_EXC_RULE = "aq-os-python-raw-exc-in-response"


def test_taint_rule_config():
    rules = yaml.safe_load((ROOT / CONFIG).read_text())["rules"]
    by_id = {rule["id"]: rule for rule in rules}
    assert len(rules) == len(by_id) == 4
    for rule_id, cwe, owasp in (
        (COMMAND_RULE, "CWE-78", "A03:2021"),
        (PATH_RULE, "CWE-22", "A01:2021"),
    ):
        rule = by_id[rule_id]
        assert rule["mode"] == "taint"
        assert rule["severity"] == "ERROR"
        assert rule["metadata"]["cwe"] == cwe
        assert rule["metadata"]["owasp"].startswith(owasp)
        for field in ("pattern-sources", "pattern-sinks", "pattern-sanitizers"):
            assert isinstance(rule[field], list) and rule[field]
    for rule_id, cwe, owasp in (
        (POLY_REGEX_RULE, "CWE-1333", "A03:2021"),
        (RAW_EXC_RULE, "CWE-209", "A04:2021"),
    ):
        rule = by_id[rule_id]
        assert rule["severity"] == "WARNING"
        assert rule["metadata"]["cwe"] == cwe
        assert rule["metadata"]["owasp"].startswith(owasp)


def test_semgrep_fixture_findings():
    if shutil.which("semgrep"):
        command = ["semgrep"]
    elif shutil.which("aq-tool"):
        command = ["aq-tool", "semgrep"]
        probe = subprocess.run(
            [*command, "--version"], cwd=ROOT, capture_output=True, text=True
        )
        if probe.returncode:
            pytest.skip("Semgrep is unavailable through PATH and aq-tool")
    else:
        pytest.skip("Semgrep and aq-tool are unavailable on PATH")

    fixture_names = {
        "safe_shell.py",
        "safe_path.py",
        "vulnerable_shell.py",
        "vulnerable_path.py",
    }
    # Explicit targets keep Semgrep's default test-directory ignores from
    # skipping the fixtures.
    targets = [f"{FIXTURES}/{name}" for name in sorted(fixture_names)]
    scan = subprocess.run(
        [*command, "--config", CONFIG, "--json", *targets],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert scan.returncode == 0, scan.stderr
    report = json.loads(scan.stdout)
    assert not report["errors"], report["errors"]
    assert {Path(path).name for path in report["paths"]["scanned"]} == fixture_names
    assert {
        (Path(result["path"]).name, result["check_id"].split(".")[-1])
        for result in report["results"]
    } == {
        ("vulnerable_shell.py", COMMAND_RULE),
        ("vulnerable_path.py", PATH_RULE),
    }
