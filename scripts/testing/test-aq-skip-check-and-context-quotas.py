#!/usr/bin/env python3
"""Exercise the review classifier and context packet through their CLI entry points."""

import json
from pathlib import Path
import subprocess
import sys

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "ai"


def run(tool, *args, cwd=None):
    return subprocess.run(
        [sys.executable, str(SCRIPTS / tool), "--json", *map(str, args)],
        cwd=cwd, capture_output=True, text=True,
    )


@pytest.mark.parametrize(("paths", "tier", "critical"), [
    ([], "SKIP", []),
    (["docs/guide.md", "README.rst"], "SKIP", []),
    (["dashboard/logo.png", "fixtures/example.bin"], "SKIP", []),
    (["package-lock.json", "nix/flake.lock", ".reports/result.json"], "SKIP", []),
    (["nix/modules/core/options.nix", "docs/guide.md"], "T3_CRITICAL",
     ["nix/modules/core/options.nix"]),
    (["crates/contract-validator/src/main.rs", "scripts/ai/worker"], "T3_CRITICAL",
     ["crates/contract-validator/src/main.rs"]),
    (["./AGENTS.md", "prompts/README.md"], "T3_CRITICAL", ["AGENTS.md", "prompts/README.md"]),
    (["dashboard/app.ts"], "T2_FEATURE", []),
    (["scripts/testing/test_example.py"], "T1_STANDARD", []),
    (["docs/config.yaml"], "T1_STANDARD", []),
])
def test_classification(paths, tier, critical):
    result = run("aq-skip-check", "--files", *paths)
    assert result.returncode == 0, result.stderr
    packet = json.loads(result.stdout)
    assert packet == {
        "tier": tier,
        "skip_llm_review": tier == "SKIP",
        "reason": packet["reason"],
        "files_count": len(paths),
        "matched_t3_paths": critical,
    }
    assert packet["reason"]


def test_git_sources(tmp_path):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init")
    rules = tmp_path / "AGENTS.md"
    rules.write_text("original\n")
    git("add", "AGENTS.md")
    git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
        "-c", "commit.gpgsign=false", "commit", "-m", "initial")
    assert json.loads(run("aq-skip-check", cwd=tmp_path).stdout)["tier"] == "SKIP"
    rules.write_text("updated\n")
    git("add", "AGENTS.md")
    assert json.loads(run("aq-skip-check", cwd=tmp_path).stdout)["tier"] == "SKIP"
    for args in [("--staged",), ("--base", "HEAD")]:
        result = run("aq-skip-check", *args, cwd=tmp_path)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["tier"] == "T3_CRITICAL"
    assert run("aq-skip-check", "--staged", "--files", cwd=tmp_path).returncode != 0


@pytest.mark.parametrize(("options", "cap"), [([], 2500), (["--max-tokens", "1001"], 1001)])
def test_diff_quota_and_output_headroom(tmp_path, options, cap):
    diff_file = tmp_path / "review.diff"
    invariants_file = tmp_path / "invariants.txt"
    invariants_file.write_text("Preserve existing callers.\n")
    source = tmp_path / "sample.py"
    source.write_text("def example():\n    return True\n")
    diff_budget = cap * 45 // 100
    section_prefix = "## Diff\n"
    diff = "+" + "x" * (diff_budget * 4 - len(section_prefix) - 2) + "\n"
    diff_file.write_text(diff)
    args = (*options, "--enforce-quotas", "--diff-file", diff_file,
            "--invariants-file", invariants_file, source, "-s", "example")
    result = run("aq-context-packet", *args)
    assert result.returncode == 0, result.stderr
    packet = json.loads(result.stdout)
    assert packet["diff"] == diff
    assert packet["invariants"] == invariants_file.read_text()
    quota = packet["quotas"]
    assert quota["budgets"] == {
        "invariants": cap * 15 // 100,
        "symbol_graph": cap * 25 // 100,
        "diff": diff_budget,
        "output_headroom": (cap * 15 + 99) // 100,
    }
    assert quota["estimated_tokens"]["diff"] == diff_budget
    for name, estimate in quota["estimated_tokens"].items():
        assert 0 < estimate <= quota["budgets"][name]
    assert quota["headroom"] == cap - packet["header"]["token_estimate"]
    assert quota["headroom"] >= quota["budgets"]["output_headroom"]

    diff_file.write_text(diff + "+\n")
    result = run("aq-context-packet", *args)
    assert result.returncode == 1
    assert not result.stdout
    assert f"diff requires {diff_budget + 1} estimated tokens" in result.stderr
    assert f"{diff_budget}-token budget" in result.stderr


def test_existing_packet_flags(tmp_path):
    source = tmp_path / "sample.py"
    source.write_text("def example():\n    return True\n")
    result = run("aq-context-packet", source, "--symbol", "example", "--max-tokens", "5000")
    assert result.returncode == 0, result.stderr
    packet = json.loads(result.stdout)
    assert packet["header"]["max_tokens"] == 2500
    assert packet["files"][0]["targets"][0]["body"] == "def example():\n    return True"
    assert "quotas" not in packet
