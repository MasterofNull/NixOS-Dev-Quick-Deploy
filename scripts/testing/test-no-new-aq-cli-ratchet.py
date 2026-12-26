#!/usr/bin/env python3
"""Exercise the CLI naming gate against isolated Git histories."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
GATE = REPO_ROOT / "scripts/governance/tier0.d/check-no-new-aq-cli.sh"
sys.path.insert(0, str(REPO_ROOT / "scripts/governance/lib"))
from clean_git_env import clean_git_env  # type: ignore[import-not-found]


def check(
    case: str,
    expected: int,
    *args: str,
    extra_env: dict[str, str] | None = None,
    drop_origin_main: bool = False,
) -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        base_env = clean_git_env(os.environ)

        def git(*options: str) -> None:
            subprocess.run(
                ["git", *options], cwd=root, env=base_env, check=True, capture_output=True
            )

        git("init")
        git("config", "user.name", "Test")
        git("config", "user.email", "test@example.invalid")
        git("config", "commit.gpgsign", "false")
        existing = root / "scripts/ai/aq-existing"
        existing.parent.mkdir(parents=True)
        existing.write_text("original")
        git("add", ".")
        git("commit", "-m", "baseline")
        if not drop_origin_main:
            git("update-ref", "refs/remotes/origin/main", "HEAD")
        if case == "edit":
            existing.write_text("updated")
        elif case == "rename":
            existing.rename(existing.with_name("ouros-existing"))
        elif case not in ("delete", "missing origin/main"):
            name = "ouros-foo" if case == "ouros" else "aq-foo"
            added = root / "scripts/system" / name
            added.parent.mkdir()
            added.write_text("original")
        git("add", "-A")
        if case == "delete":
            git("update-index", "--force-remove", "scripts/ai/aq-existing")
        if case in ("ci committed", "tier0_ci committed", "pre-deploy committed"):
            git("commit", "-m", "addition")
        gate_env = {**base_env, "REPO_ROOT": directory, **(extra_env or {})}
        result = subprocess.run(
            [GATE, *args], cwd=root, env=gate_env,
            capture_output=True, text=True, check=False,
        )
        output = result.stdout + result.stderr
        if result.returncode != expected:
            raise AssertionError((case, result.returncode, output))
        if expected and case != "missing origin/main" and "ouros-" not in output:
            raise AssertionError((case, result.returncode, output))
        if case == "missing origin/main" and "origin/main" not in output:
            raise AssertionError((case, result.returncode, output))
        print(f"{case}: exit {expected} {output.strip()}")


if __name__ == "__main__":
    subprocess.run(["bash", "-n", GATE], check=True)
    print("bash -n: PASS")
    if shutil.which("shellcheck"):
        subprocess.run(["shellcheck", GATE], check=True)
        print("shellcheck: PASS")
    check("aq", 1)
    for scenario in ("ouros", "edit", "delete", "rename"):
        check(scenario, 0, "--pre-commit")
    check("ci committed", 1, "--ci")
    check("ci staged", 1, "--ci")
    check("tier0_ci committed", 1, "--pre-commit", extra_env={"TIER0_CI": "1"})
    check("pre-deploy committed", 1, "--pre-deploy")
    check("missing origin/main", 1, "--pre-commit", extra_env={"TIER0_CI": "1"}, drop_origin_main=True)
