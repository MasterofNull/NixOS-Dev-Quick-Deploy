#!/usr/bin/env python3
"""Exercise the verification CLI without building a Nix closure."""

import json
from pathlib import Path
import shlex
import subprocess
import sys


CLI = Path(__file__).resolve().parent / "aq-hermetic-verify"


def invoke(*args):
    return subprocess.run([sys.executable, str(CLI), *args], capture_output=True, text=True)


def test_double_build_dry_run():
    result = invoke("double-build", "--attr", "example", "--dry-run", "--json")
    assert result.returncode == 0, result.stderr
    prefix = ["nix", "--extra-experimental-features", "nix-command flakes", "build"]
    assert json.loads(result.stdout)["commands"] == [
        [*prefix, "--no-link", "--print-out-paths", ".#example"],
        [*prefix, "--rebuild", "--no-link", ".#example"],
    ]


def test_flake_stress_all_pass():
    command = shlex.join([sys.executable, "-c", "print('pass')"])
    result = invoke("flake-stress", "--cmd", command, "--runs", "5", "--json")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["flake_detected"] is False
    assert report["pass_rate"] == 1.0
    assert [run["passed"] for run in report["runs"]] == [True] * 5


def test_flake_stress_detects_third_run_failure(tmp_path):
    counter = tmp_path / "counter"
    script = tmp_path / "flaky.py"
    script.write_text(
        "from pathlib import Path\n"
        "import sys\n"
        "counter = Path(sys.argv[1])\n"
        "run = int(counter.read_text()) + 1 if counter.exists() else 1\n"
        "counter.write_text(str(run))\n"
        "raise SystemExit(int(run == 3))\n",
        encoding="utf-8",
    )
    command = shlex.join([sys.executable, str(script), str(counter)])
    result = invoke("flake-stress", "--cmd", command, "--runs", "5", "--json")
    assert result.returncode == 1, result.stderr
    report = json.loads(result.stdout)
    assert report["flake_detected"] is True
    assert (report["passed"], report["failed"]) == (4, 1)
    assert report["pass_rate"] == 0.8
    assert [run["passed"] for run in report["runs"]] == [True, True, False, True, True]
    assert all(run["duration_seconds"] >= 0 for run in report["runs"])
