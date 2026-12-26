#!/usr/bin/env python3
"""Exercise the CLI naming gate against isolated Git histories."""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

GATE = Path(__file__).resolve().parents[2] / "scripts/governance/tier0.d/check-no-new-aq-cli.sh"


def check(case: str, expected: int, *args: str) -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)

        def git(*options: str) -> None:
            subprocess.run(["git", *options], cwd=root, check=True, capture_output=True)

        git("init")
        git("config", "user.name", "Test")
        git("config", "user.email", "test@example.invalid")
        git("config", "commit.gpgsign", "false")
        existing = root / "scripts/ai/aq-existing"
        existing.parent.mkdir(parents=True)
        existing.write_text("original")
        git("add", ".")
        git("commit", "-m", "baseline")
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        if case == "edit":
            existing.write_text("updated")
        elif case == "rename":
            existing.rename(existing.with_name("ouros-existing"))
        elif case != "delete":
            name = "ouros-foo" if case == "ouros" else "aq-foo"
            added = root / "scripts/system" / name
            added.parent.mkdir()
            added.write_text("original")
        git("add", "-A")
        if case == "delete":
            git("update-index", "--force-remove", "scripts/ai/aq-existing")
        if case == "ci committed":
            git("commit", "-m", "addition")
        result = subprocess.run(
            [GATE, *args], cwd=root, env={**os.environ, "REPO_ROOT": directory},
            capture_output=True, text=True, check=False,
        )
        output = result.stdout + result.stderr
        if result.returncode != expected or (expected and "ouros-" not in output):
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
