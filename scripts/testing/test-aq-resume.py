#!/usr/bin/env python3
"""Regression checks for aq-resume catch-up queue discovery."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
ENTRYPOINT = REPO_ROOT / "scripts" / "ai" / "aq-resume"
QUEUE_FILE = REPO_ROOT / ".agent" / "collaboration" / "AGENT-CATCHUP-QUEUE.md"


def run_resume(entrypoint: Path, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(entrypoint)],
        cwd=cwd,
        check=False,
        text=True,
        capture_output=True,
    )


def test_present_queue_from_any_cwd() -> None:
    assert QUEUE_FILE.is_file(), f"missing test fixture: {QUEUE_FILE}"
    with tempfile.TemporaryDirectory() as temp_dir:
        result = run_resume(ENTRYPOINT, Path(temp_dir))

    assert result.returncode == 0, result.stderr
    assert f"Catch-up Queue: {QUEUE_FILE}" in result.stdout


def test_absent_queue_is_not_claimed() -> None:
    with tempfile.TemporaryDirectory() as temp_dir:
        fixture_root = Path(temp_dir) / "fixture"
        fixture_entrypoint = fixture_root / "scripts" / "ai" / "aq-resume"
        fixture_entrypoint.parent.mkdir(parents=True)
        shutil.copy2(ENTRYPOINT, fixture_entrypoint)
        other_cwd = Path(temp_dir) / "other-cwd"
        other_cwd.mkdir()
        result = run_resume(fixture_entrypoint, other_cwd)

    assert result.returncode == 0, result.stderr
    assert "Catch-up Queue:" not in result.stdout


def main() -> int:
    test_present_queue_from_any_cwd()
    test_absent_queue_is_not_claimed()
    print("PASS: aq-resume catch-up queue discovery")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
