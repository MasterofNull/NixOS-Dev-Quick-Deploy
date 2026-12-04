#!/usr/bin/env python3
"""Test run-ci-checks.sh --maintenance behavior (W6-S7).

Verifies:
1. --maintenance runs all checks and sets mode to 'all'.
2. Missing tools under CI=true produce FAIL in normal mode, but WARN under --maintenance mode.
"""
import os
import subprocess
import sys
import tempfile
import json

def test_maintenance_flag_missing_tool_surfaces_warn():
    # Setup temporary manifest
    with tempfile.TemporaryDirectory() as tmpdir:
        manifest_path = os.path.join(tmpdir, "ci-checks.json")
        manifest_data = {
            "checks": [
                {
                    "id": "nonexistent-tool-check",
                    "paths": ["**/*"],
                    "needs": ["nonexistent_binary_xyz_12345"],
                    "cmd": "true"
                }
            ]
        }
        with open(manifest_path, "w") as f:
            json.dump(manifest_data, f)

        runner = os.path.abspath("scripts/governance/run-ci-checks.sh")

        # Test 1: CI=true, normal --all mode -> FAIL on missing tool
        env_ci = os.environ.copy()
        env_ci["CI"] = "true"
        env_ci["CI_CHECKS_MANIFEST"] = manifest_path
        p1 = subprocess.run([runner, "--all"], capture_output=True, text=True, env=env_ci)
        assert p1.returncode != 0, f"Expected non-zero exit code under CI=true, got {p1.returncode}"
        assert "[FAIL] nonexistent-tool-check: missing tool" in p1.stdout, f"Expected FAIL in output, got: {p1.stdout}"

        # Test 2: CI=true, --maintenance mode -> WARN on missing tool, exit code 0
        p2 = subprocess.run([runner, "--maintenance"], capture_output=True, text=True, env=env_ci)
        assert p2.returncode == 0, f"Expected 0 exit code under --maintenance, got {p2.returncode}. Output:\n{p2.stdout}\n{p2.stderr}"
        assert "[WARN] nonexistent-tool-check: missing tool" in p2.stdout, f"Expected WARN in output, got: {p2.stdout}"

    print("PASS: test_maintenance_flag_missing_tool_surfaces_warn")

def test_pass_keeps_per_file_timing_lines():
    """A PASSing check must still surface run-test-group's per-file timeout/wall lines (they were swallowed with captured stdout)."""
    with tempfile.TemporaryDirectory() as tmpdir:
        script = os.path.join(tmpdir, "emit.sh")
        with open(script, "w") as f:
            f.write("echo 'scripts/testing/test-x.py timeout=225s wall=12.3s'\necho unrelated noise\n")
        manifest_path = os.path.join(tmpdir, "ci-checks.json")
        with open(manifest_path, "w") as f:
            json.dump({"checks": [{"id": "timing-check", "paths": ["**/*"], "cmd": script}]}, f)
        env = os.environ.copy()
        env["CI_CHECKS_MANIFEST"] = manifest_path
        runner = os.path.abspath("scripts/governance/run-ci-checks.sh")
        p = subprocess.run([runner, "--all"], capture_output=True, text=True, env=env)
        assert p.returncode == 0, p.stdout + p.stderr
        assert "[PASS] timing-check:" in p.stdout, p.stdout
        assert "scripts/testing/test-x.py timeout=225s wall=12.3s" in p.stdout, p.stdout
        assert "unrelated noise" not in p.stdout, p.stdout
    print("PASS: test_pass_keeps_per_file_timing_lines")


if __name__ == "__main__":
    test_maintenance_flag_missing_tool_surfaces_warn()
    test_pass_keeps_per_file_timing_lines()
