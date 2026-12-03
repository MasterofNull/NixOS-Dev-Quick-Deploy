#!/usr/bin/env python3
"""Static test: the Flake Validation job is bounded and its sampler data survives.

Root cause it guards (2026-11-28): `nix flake check --no-build` evaluated every
nixosConfiguration in one nix process (11.2 GB peak RSS on a 16 GB runner), the runner
was lost after ~46 min, and the sampler log was lost with it.

Usage: test-flake-validation-bounds.py [workflow.yml]   (default .github/workflows/test.yml)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def check(workflow: Path) -> list[str]:
    errors: list[str] = []
    job = yaml.safe_load(workflow.read_text())["jobs"]["flake-validation"]

    timeout = job.get("timeout-minutes")
    if not isinstance(timeout, int) or not 0 < timeout <= 40:
        errors.append(f"job needs timeout-minutes <= 40 (got {timeout!r})")

    steps = {s.get("name"): s for s in job["steps"]}
    step = steps.get("Flake show/check")
    if step is None:
        return errors + ["step 'Flake show/check' missing"]
    run = step.get("run", "")
    nix_config = str((step.get("env") or {}).get("NIX_CONFIG", ""))

    if not re.search(r"^\s*max-jobs\s*=\s*[1-4]\s*$", nix_config, re.M):
        errors.append("NIX_CONFIG must bound max-jobs (1-4)")
    if not re.search(r"^\s*cores\s*=\s*[1-4]\s*$", nix_config, re.M):
        errors.append("NIX_CONFIG must bound cores (1-4)")

    if re.search(r"nix flake check", run):
        errors.append("single-process `nix flake check` evaluates all hosts at once; eval per output")
    if "nixosConfigurations" not in run or "system.build.toplevel.drvPath" not in run:
        errors.append("step must still eval every nixosConfiguration toplevel")
    if "--no-build" not in run and "nix build" in run:
        errors.append("step must stay eval-only")

    if ">> .reports" not in run and "tee -a" not in run:
        errors.append("sampler must append samples to a file")
    if "MEM_FLOOR_MB" not in run or "pkill" not in run:
        errors.append("sampler needs a memory floor that stops nix before the runner is lost")

    names = [x.get("name") for x in job["steps"]]
    if "Add 4G swap" in names and names.index("Add 4G swap") > names.index("Flake show/check"):
        errors.append("swap step must run before the flake evals")
    if "Add 4G swap" in names and "swapon" not in steps["Add 4G swap"].get("run", ""):
        errors.append("swap step must enable swap")

    upload = steps.get("Upload flake validation resource samples")
    if not upload or str(upload.get("if", "")).strip() != "always()":
        errors.append("resource samples must be uploaded with if: always()")
    return errors


def main(argv: list[str]) -> int:
    workflow = Path(argv[1]) if len(argv) > 1 else ROOT / ".github/workflows/test.yml"
    errors = check(workflow)
    for e in errors:
        print(f"FAIL: {e}", file=sys.stderr)
    if errors:
        print(f"test-flake-validation-bounds: FAIL ({len(errors)})", file=sys.stderr)
        return 1
    print("test-flake-validation-bounds: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
