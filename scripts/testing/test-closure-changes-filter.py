#!/usr/bin/env python3
"""Exercise the security workflow's closure-change filter against Git diffs."""

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from textwrap import dedent

WORKFLOW = Path(__file__).resolve().parents[2] / ".github/workflows/security.yml"
PACKAGED_HELPER = "scripts/ai/lib/network_dns_policy.py"


class ClosureChangesFilterTest(unittest.TestCase):
    def test_pull_request_paths(self) -> None:
        _, _, closure_job = WORKFLOW.read_text(encoding="utf-8").partition("\n  closure-changes:\n")
        script = re.search(r"^        run: \|\n((?: {10}[^\n]*\n|\n)+)", closure_job, re.MULTILINE)
        if script is None:
            self.fail("Missing closure-changes shell step in security.yml")

        cases = {
            "nix/modules/core/options.nix": "true",
            "flake.lock": "true",
            PACKAGED_HELPER: "true",
            "scripts/ai/lib/triage_engine.py": "false",
            "docs/closure notes.md": "false",
        }
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            output = repo / "github-output"
            env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
            env.update(
                GIT_CONFIG_GLOBAL=os.devnull,
                GIT_CONFIG_NOSYSTEM="1",
                GIT_AUTHOR_NAME="CI test",
                GIT_AUTHOR_EMAIL="ci@example.invalid",
                GIT_COMMITTER_NAME="CI test",
                GIT_COMMITTER_EMAIL="ci@example.invalid",
                EVENT="pull_request",
                GITHUB_OUTPUT=str(output),
                RUNNER_TEMP=directory,
            )

            def git(*args: str) -> None:
                subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True)

            git("init", "--quiet", "--template=")
            (repo / "nix").mkdir()
            (repo / "nix/package.nix").write_text(f"../{PACKAGED_HELPER}\n", encoding="utf-8")
            git("add", "--", "nix/package.nix")
            git("commit", "--quiet", "-m", "Base fixture")

            for path, expected in cases.items():
                with self.subTest(path=path):
                    changed = repo / path
                    changed.parent.mkdir(parents=True, exist_ok=True)
                    changed.write_text("changed\n", encoding="utf-8")
                    git("add", "--", path)
                    git("commit", "--quiet", "-m", "Change one file")
                    output.write_text("", encoding="utf-8")
                    result = subprocess.run(
                        ["bash", "-c", dedent(script[1])],
                        cwd=repo,
                        env=env,
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(output.read_text(encoding="utf-8"), f"scan={expected}\n", result.stdout)


if __name__ == "__main__":
    unittest.main()
