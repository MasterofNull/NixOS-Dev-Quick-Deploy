#!/usr/bin/env python3
"""Unit tests for tier0.d/check-opa-policy.sh (PASS and FAIL cases)."""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GATE = REPO / "scripts/governance/tier0.d/check-opa-policy.sh"


def main() -> int:
    if not shutil.which("conftest"):
        print("SKIP: conftest not installed")
        return 0
    # 1. Known-good repo check
    r = subprocess.run(["bash", str(GATE)], cwd=REPO, capture_output=True, text=True)
    assert r.returncode == 0, f"expected pass on repo, got rc={r.returncode}:\n{r.stdout}\n{r.stderr}"

    # 2. Known-bad temp repo missing required target fails closed
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        subprocess.run(["git", "init", "-q"], cwd=tdp, check=True)
        shutil.copytree(REPO / "config/policies", tdp / "config/policies")
        r_bad = subprocess.run(["bash", str(GATE)], cwd=tdp, capture_output=True, text=True)
        assert r_bad.returncode != 0, f"expected fail when targets missing, got rc=0:\n{r_bad.stdout}"

    print("PASS: tier0.d/check-opa-policy.sh good and fail-closed cases verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
