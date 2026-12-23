#!/usr/bin/env python3
"""Hermetic contract checks for Tier0's local-agent regression-suite gate."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
GATE = ROOT / "scripts/governance/tier0-validation-gate.sh"
REQUIRED_SUITES = (
    "test-context-assembler.py",
    "test-read-file-gate.py",
    "test-reread-intervention.py",
    "test-noaction-intervention.py",
    "test-edit-feedback.py",
    "test-write-region.py",
    "test-tool-call-grammar.py",
    "test-llm-cassette.py",
    "test-agent-loop-bounds.py",
    "test-local-shell-sandbox.py",
    "test-local-inference-l2b.py",
    "test-local-model-promotion-contract.py",
    "test-local-agent-capability-reachability.py",
    "test-local-skill-projection.py",
    "test-llama-apparmor-contract.py",
    "test-commit-review-disposition-hook.py",
    "test-tier0-agent-harness-regression-gate.py",
    "test-enabled-external-mcp-candidates.py",
)


def extract_gate_function() -> str:
    return extract_named_gate_function("gate_agent_harness_regression_suites")


def extract_named_gate_function(name: str) -> str:
    lines = GATE.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"{name}()"))
    depth = 0
    extracted: list[str] = []
    for line in lines[start:]:
        extracted.append(line)
        stripped = line.strip()
        if stripped.endswith("{"):
            depth += 1
        elif stripped == "}":
            depth -= 1
            if depth == 0:
                return "\n".join(extracted)
    raise AssertionError(f"could not extract {name}")


def manifest_suites() -> tuple[str, ...]:
    function = extract_gate_function()
    match = re.search(r'local suites=\(\n(?P<body>.*?)\n  \)', function, re.DOTALL)
    assert match, "could not find the required suite manifest"
    return tuple(re.findall(r'"([^"]+)"', match.group("body")))


def run_gate(suite_names: tuple[str, ...], *, fake_timeout: bool = False) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        suite_dir = root / "scripts/testing"
        suite_dir.mkdir(parents=True)
        for name in suite_names:
            path = suite_dir / name
            path.write_text("print('suite ok')\n", encoding="utf-8")

        bin_dir = root / "bin"
        bin_dir.mkdir()
        if fake_timeout:
            timeout = bin_dir / "timeout"
            timeout.write_text("#!/usr/bin/env bash\necho simulated timeout >&2\nexit 124\n", encoding="utf-8")
            timeout.chmod(0o755)

        harness = root / "run-gate.sh"
        harness.write_text(
            "set -u\n"
            "pass() { printf 'PASS:%s\\n' \"$*\"; }\n"
            "fail() { printf 'FAIL:%s\\n' \"$*\"; }\n"
            "log() { printf 'LOG:%s\\n' \"$*\"; }\n"
            f"source {ROOT}/scripts/governance/lib/clean-git-env.sh\n"
            f"REPO_ROOT={root!s}\n"
            f"{extract_gate_function()}\n"
            "gate_agent_harness_regression_suites\n",
            encoding="utf-8",
        )
        return subprocess.run(
            ["bash", str(harness)],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
            env={"PATH": f"{bin_dir}:{os.environ['PATH']}"},
        )


def run_evidence_collector_gate(*, suite_present: bool) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        suite_dir = root / "scripts/testing"
        suite_dir.mkdir(parents=True)
        if suite_present:
            (suite_dir / "test-aq-evidence-collector.py").write_text("print('evidence suite ok')\n", encoding="utf-8")
        harness = root / "run-evidence-gate.sh"
        harness.write_text(
            "set -u\n"
            "pass() { printf 'PASS:%s\\n' \"$*\"; }\n"
            "fail() { printf 'FAIL:%s\\n' \"$*\"; }\n"
            "log() { printf 'LOG:%s\\n' \"$*\"; }\n"
            f"source {ROOT}/scripts/governance/lib/clean-git-env.sh\n"
            f"REPO_ROOT={root!s}\n"
            f"{extract_named_gate_function('gate_evidence_collector')}\n"
            "gate_evidence_collector\n",
            encoding="utf-8",
        )
        return subprocess.run(
            ["bash", str(harness)],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )


def run_pythonpath_filter(value: str) -> str:
    source = GATE.read_text(encoding="utf-8")
    match = re.search(r'^if \[\[ -n "\$\{PYTHONPATH:-\}" \]\]; then\n.*?^fi$', source, re.M | re.S)
    assert match, "gate must filter inherited PYTHONPATH"
    result = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", match.group(0) + '\nprintf %s "${PYTHONPATH-unset}"'],
        env={**os.environ, "PYTHONPATH": value},
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def main() -> int:
    source = GATE.read_text(encoding="utf-8")
    assert manifest_suites() == REQUIRED_SUITES, "gate manifest must exactly match the required contracts"
    assert "Harness regression suite missing (required)" in source
    assert "Evidence-collector suite missing (required)" in source
    assert "Evidence-collector suite (skipped — test suite absent)" not in source
    assert 'clean_git_env_run timeout "${suite_timeout_seconds}s" python3' in source
    assert "Harness regression diagnostics" in source
    assert '".claude/settings.json"' in source

    passing = run_gate(REQUIRED_SUITES)
    assert passing.returncode == 0, passing.stderr or passing.stdout

    missing = run_gate(REQUIRED_SUITES[:-1])
    assert missing.returncode != 0
    assert "missing (required): test-enabled-external-mcp-candidates.py" in missing.stdout

    timed_out = run_gate(REQUIRED_SUITES, fake_timeout=True)
    assert timed_out.returncode != 0
    assert "timed out after 180s" in timed_out.stdout
    assert "simulated timeout" in timed_out.stderr

    evidence_passing = run_evidence_collector_gate(suite_present=True)
    assert evidence_passing.returncode == 0, evidence_passing.stderr or evidence_passing.stdout
    assert "Evidence-collector suite (offline suite passed)" in evidence_passing.stdout

    evidence_missing = run_evidence_collector_gate(suite_present=False)
    assert evidence_missing.returncode != 0
    assert "Evidence-collector suite missing (required)" in evidence_missing.stdout

    assert run_pythonpath_filter("/home/x/main/scripts:/nix/store/a/lib::/nix/store/b/lib:") == (
        "/nix/store/a/lib:/nix/store/b/lib"
    )
    assert run_pythonpath_filter("/home/x/main/scripts:") == "unset"

    print("PASS: Tier0 harness and VF-7 evidence suites fail closed when required coverage is absent")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
